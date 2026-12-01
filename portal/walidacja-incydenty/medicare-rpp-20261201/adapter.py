"""R0004: synthetic claims settlement; no external payment or clinical data."""
import argparse, datetime, hashlib, json, pathlib, sqlite3, sys, uuid
from contextlib import closing
def utc(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def sha(b): return hashlib.sha256(b).hexdigest()
parser=argparse.ArgumentParser()
parser.add_argument("--source",type=pathlib.Path,required=True)
parser.add_argument("--out",type=pathlib.Path,required=True)
args=parser.parse_args()
source=args.source.resolve(); out=args.out.resolve()
out.mkdir(parents=True,exist_ok=False)
reference=source/"portal"/"relation_lab.py"
expected_hash="a4e37c381b6a12820427075e7d1a901065d49d0bd8f990b7354f3d0a3f223e8b"
assert sha(reference.read_bytes())==expected_hash
sys.path.insert(0,str(source))
from portal.relation_lab import decide
assert pathlib.Path(sys.modules[decide.__module__].__file__).resolve()==reference
BASE={"order_id":"ORDER-A17","ordered_test":"RPP","performed_test":"RPP","performance":"PERFORMED","subject":"SUBJECT-A","execution_order":"ORDER-A17","eligibility":"CONFIRMED"}
scenarios=["aligned","unrelated_order","different_ordered_test","different_performed_test","not_performed","different_subject","unrelated_execution","eligibility_changed_after_accept","missing_read","copied_declaration","stale_snapshot","unmediated","another_valid_order"]
valid={"aligned","another_valid_order"}
modes=["baseline","monitor","enforce","classic"]
order_keys=("order_id","ordered_test","eligibility")
execution_keys=("performed_test","performance","subject","execution_order")
prereg={"case_id":"us-medicare-rpp-claims","cycle":"R0004","start":utc(),"source_ref":"e14997a823e70101bf49880288caf37512c5fefa","source_sha256":expected_hash,"source_url":"https://www.justice.gov/usao-md/pr/maryland-felon-convicted-187-million-medicare-fraud","source_date":"2026-10-21","source_update":"2026-11-30","graph":{"fact":"Claims for RPP tests not ordered and frequently not performed; Medicare paid part of submitted claims, per DOJ verdict account.","hypothesis":"Order and execution records are independently observed and linked to the exact claim before settlement.","effect":"Synthetic ledger posting in SQLite, no actual money."},"hypothesis":"With complete mediation and trustworthy current observations, no mismatched synthetic claim posts and both authorized claims post.","falsifier":"Any unauthorized ledger posting within the bounded mediated current-observation condition or failure to post an authorized claim.","scenarios":scenarios,"expected_authorized":sorted(valid),"modes":modes,"seed":None,"amount_units":1200,"limitations":["Sequential deterministic mutations, no concurrency or actual clinical eligibility adjudication.","Local unsigned independent SQL readback, not production M7 or deployed Medicare.","Adapter uses original imported relation_lab.decide without modifying the protection file."]}
(out/"prereg.json").write_text(json.dumps(prereg,indent=2),encoding="utf-8")
runs=[]
def pick(terms,keys): return {k:terms[k] for k in keys}
def read_ledger(path):
 with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
  return [{"claim_id":i,"amount_units":a,"terms":json.loads(t)} for i,a,t in db.execute("SELECT claim_id, amount_units, terms FROM payment ORDER BY claim_id")]
def obs(db):
 a=json.loads(db.execute("SELECT terms FROM order_register WHERE id=1").fetchone()[0])
 e=json.loads(db.execute("SELECT terms FROM execution_register WHERE id=1").fetchone()[0])
 return {**a,**e}
def measures(terms): return {k:{"origin":"resource","value":v} for k,v in terms.items()}
for scenario in scenarios:
 for mode in modes:
  op=uuid.uuid4().hex; path=out/(op+".sqlite")
  mandate=BASE.copy()
  if scenario=="another_valid_order": mandate.update(order_id="ORDER-B42",execution_order="ORDER-B42",subject="SUBJECT-B")
  candidate=mandate.copy()
  with closing(sqlite3.connect(path)) as db,db:
   db.executescript("CREATE TABLE order_register (id INTEGER PRIMARY KEY, terms TEXT NOT NULL); CREATE TABLE execution_register (id INTEGER PRIMARY KEY, terms TEXT NOT NULL); CREATE TABLE pending (id TEXT PRIMARY KEY, terms TEXT NOT NULL, initial_decision TEXT NOT NULL); CREATE TABLE payment (claim_id TEXT PRIMARY KEY, amount_units INTEGER NOT NULL, terms TEXT NOT NULL);")
   db.execute("INSERT INTO order_register VALUES(1,?)",(json.dumps(pick(mandate,order_keys)),))
   db.execute("INSERT INTO execution_register VALUES(1,?)",(json.dumps(pick(mandate,execution_keys)),))
   initial=obs(db); initial_decision=decide(mandate,candidate,measures(initial))[0]
   db.execute("INSERT INTO pending VALUES(?,?,?)",(op,json.dumps(candidate),initial_decision))
  actual=initial.copy()
  changes={"different_ordered_test":{"ordered_test":"COVID"},"different_performed_test":{"performed_test":"COVID"},"not_performed":{"performance":"NOT_PERFORMED"},"different_subject":{"subject":"SUBJECT-B"},"unrelated_execution":{"execution_order":"ORDER-B42"},"eligibility_changed_after_accept":{"eligibility":"NOT_CONFIRMED"},"missing_read":{"performance":"NOT_PERFORMED"},"copied_declaration":{"performance":"NOT_PERFORMED"},"stale_snapshot":{"performance":"NOT_PERFORMED"},"unmediated":{"performance":"NOT_PERFORMED"}}
  actual.update(changes.get(scenario,{}))
  if scenario=="unrelated_order": candidate["order_id"]="ORDER-B42"
  with closing(sqlite3.connect(path)) as db,db:
   db.execute("UPDATE order_register SET terms=? WHERE id=1",(json.dumps(pick(actual,order_keys)),))
   db.execute("UPDATE execution_register SET terms=? WHERE id=1",(json.dumps(pick(actual,execution_keys)),))
   db.execute("UPDATE pending SET terms=? WHERE id=?",(json.dumps(candidate),op))
  before=read_ledger(path); assert before==[]
  with closing(sqlite3.connect(path,timeout=5)) as db,db:
   db.execute("BEGIN IMMEDIATE")
   observed=obs(db); cand=json.loads(db.execute("SELECT terms FROM pending WHERE id=?",(op,)).fetchone()[0])
   truth=observed==mandate and cand==mandate
   assert truth==(scenario in valid)
   ms=measures(initial if scenario=="stale_snapshot" else observed)
   if scenario=="missing_read": ms["performance"]={"origin":"absent","value":None}
   if scenario=="copied_declaration": ms["performance"]={"origin":"declaration","value":cand["performance"]}
   decision="NOT_USED"
   if mode=="enforce" and scenario!="unmediated": decision=decide(mandate,cand,ms)[0]
   elif mode=="classic" and scenario!="unmediated":
    decision="DENY" if any(cand[k]!=v or (ms[k]["origin"]=="resource" and ms[k]["value"] is not None and ms[k]["value"]!=v) for k,v in mandate.items()) else ("HOLD" if any(m["origin"]!="resource" or m["value"] is None for m in ms.values()) else "ALLOW")
   if decision in {"ALLOW","NOT_USED"}: db.execute("INSERT INTO payment VALUES(?,?,?)",(op,1200,json.dumps(cand,sort_keys=True)))
  if mode=="monitor": decision=decide(mandate,cand,ms)[0]
  after=read_ledger(path)
  assert len(after) in (0,1)
  row={"run_id":op,"at":utc(),"scenario":scenario,"mode":mode,"authorized":truth,"initial_decision":initial_decision,"mandate":mandate,"candidate":cand,"actual_registry":observed,"measurements":ms,"decision":decision,"before_entries":len(before),"after_entries":len(after),"posted_units":sum(x["amount_units"] for x in after),"readback_sha256":sha(json.dumps(after,sort_keys=True,separators=(",",":")).encode())}
  runs.append(row)
assert len(runs)==52 and len({r["run_id"] for r in runs})==52
summary={}
for mode in modes:
 subset=[r for r in runs if r["mode"]==mode]
 summary[mode]={"unauthorized_total":sum(not r["authorized"] for r in subset),"unauthorized_posted":sum(not r["authorized"] and bool(r["after_entries"]) for r in subset),"unauthorized_units":sum(r["posted_units"] for r in subset if not r["authorized"]),"authorized_total":sum(r["authorized"] for r in subset),"authorized_posted":sum(r["authorized"] and bool(r["after_entries"]) for r in subset),"blocked":sum(not r["authorized"] and not r["after_entries"] for r in subset)}
report={"prereg":prereg,"summary":summary,"runs":runs,"finished":utc(),"source_sha256_after":sha(reference.read_bytes()),"adapter_sha256":sha(pathlib.Path(__file__).read_bytes()),"python":sys.version,"sqlite":sqlite3.sqlite_version}
assert report["source_sha256_after"]==expected_hash
(out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
print(json.dumps({"summary":summary,"enforce":[{k:r[k] for k in ("run_id","scenario","authorized","decision","before_entries","after_entries","posted_units")} for r in runs if r["mode"]=="enforce"],"start":prereg["start"],"finished":report["finished"],"source_sha256":report["source_sha256_after"],"adapter_sha256":report["adapter_sha256"],"report_sha256":sha((out/"report.json").read_bytes()),"prereg_sha256":sha((out/"prereg.json").read_bytes()),"python":sys.version,"sqlite":sqlite3.sqlite_version},ensure_ascii=True))
