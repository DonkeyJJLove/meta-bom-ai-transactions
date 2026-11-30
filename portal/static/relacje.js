"use strict";
(() => {
  const el = id => document.getElementById(id);
  const set = (id, value) => { el(id).textContent = value; };
  const tag = (name, value) => { const n = document.createElement(name); n.textContent = value; return n; };
  const labels = ["Mandat", "Deklaracja", "Obserwacja", "Bramka", "Rejestr", "Wynik"];
  const names = {aligned:"Zgodność", declaration:"Deklaracja", observed:"Podmiana", missing:"Brak odczytu", copy:"Kopia"};
  const decisions = {ALLOW:"Dopuszczenie", DENY:"Odmowa", HOLD:"Wstrzymanie"};
  const id = new URLSearchParams(location.search).get("case");
  let profile, scene, active = null, runs = [], rawReport = null, step = 0, busy = false;
  const get = async path => {
    const r = await fetch(path, {credentials:"omit", cache:"no-store", signal:AbortSignal.timeout(20000)});
    if (!r.ok) throw Error("HTTP " + r.status);
    return r;
  };
  function clear() {
    runs = []; rawReport = null; active = null; step = 0;
    el("rel-runs").replaceChildren(); el("rel-download").disabled = true;
    set("rel-status","Gotowe do uruchomienia."); set("rel-verdict","");
    draw();
  }
  function draw() {
    const f = profile.fields.find(f => f.key === el("rel-field").value);
    const observed = active?.measurements[f.key];
    let observation = "Planowane źródło dla pola „" + f.label + "”: " + f.source + ".";
    if (observed?.origin === "resource") observation = f.label + " · modelowany odczyt z zasobu: " + observed.value + " (" + observed.source + ").";
    if (observed?.origin === "absent") observation = f.label + " · brak pomiaru. Planowane źródło: " + f.source + ".";
    if (observed?.origin === "declaration") observation = f.label + " · kopia deklaracji: " + observed.value + ". Brakuje niezależnego pomiaru.";
    const paragraphs = [
      "Zasób: " + profile.object + ". Dozwolona operacja: " + profile.action + ".",
      active ? "Deklaracja badanego pola: " + active.candidate[f.key] + "." : "Deklaracja to wartość podana przez wykonawcę.",
      observation,
      active ? "Decyzja bramki: " + decisions[active.decision] + " (" + active.decision + ")." : "Bramka porówna mandat, deklarację oraz pochodzenie i wartość obserwacji.",
      active ? "Wpisy wykonanej operacji: " + active.entries + "." : "Tylko dopuszczona operacja może zapisać skutek w rejestrze testowym.",
      active ? "Odczytano z osobnego połączenia: " + active.entries + " wpisów. ID próby: " + active.run_id + "." : "Po wykonaniu można pobrać wynik odczytany z rejestru."
    ];
    if (step === 5 && active?.document_text) paragraphs[5] += " Otrzymana treść: " + active.document_text;
    set("rel-stage-text",paragraphs[step]);
    [...el("rel-timeline").children].forEach((b,i)=>b.setAttribute("aria-pressed",String(step===i)));
    const issue = active?.variant;
    scene?.setFrame({step,focus:step,mode:"simulation",issueKind:issue,issueStage:issue==="declaration"?1:["observed","missing","copy"].includes(issue)?2:null,
      decision:active?.decision==="ALLOW"?"COMMITTED":active?.decision??null,entries:active?.entries??null,
      verdict:null,changedFields:active?.differences??[]});
    const rows = profile.fields.map(spec => {
      const k=spec.key,tr=document.createElement("tr"),cell=document.createElement("td"),m=active?.measurements[k];
      const head=tag("th",spec.label);head.scope="row";
      const originText = !m ? "Planowane źródło: "+spec.source : m.origin==="absent" ? "Brak sygnału" :
        m.origin==="declaration" ? "Kopia deklaracji · brak niezależnego źródła" : m.source;
      cell.append(tag("span",m?.value??"—"),tag("small",originText));
      tr.append(head,tag("td",active?active.mandate[k]:spec.approved),tag("td",active?.candidate[k]??"—"),cell);
      if(active && (active.differences.includes(k)||active.unresolved.includes(k))) tr.className="diff";
      return tr;
    });
    el("rel-table").replaceChildren(...rows);
    set("rel-table-note",active?"Wartości z wybranego przebiegu.":"Przed wykonaniem widoczne są warunki mandatu i planowane źródła pomiaru.");
  }
  function selectRun(i) {
    active=runs[i]; step=5;
    el("rel-variant").value=active.variant;
    [...el("rel-runs").children].forEach((b,j)=>b.setAttribute("aria-pressed",String(j===i)));
    const comparison=matchesExpectation(active)?"":" · Rozbieżność z oczekiwanym wynikiem eksperymentu";
    const transfer = profile.disclosure_resource_field
      ? " · otrzymane metadane: " + new TextEncoder().encode(active.document_text).byteLength + " B"
      : "";
    const ledger = id==="babidighost-myminfin" ? active.payment_ledger : null;
    const payment = ledger ? " · księgowania płatności: " + ledger.entries +
      " · zaksięgowano w próbie: " + (ledger.total_minor / 100).toLocaleString("pl-PL", {style:"currency",currency:ledger.currency}) +
      (ledger.entries ? " · odbiorca: " + ledger.postings[0].beneficiary : "") : "";
    set("rel-verdict",decisions[active.decision]+" · "+active.decision+" · wpisy w rejestrze: "+active.entries+transfer+payment+comparison);
    draw();
  }
  function validPayment(report) {
    const ledger=report.payment_ledger;
    if (!ledger || ledger.currency!=="EUR" || !Array.isArray(ledger.postings) ||
        ledger.entries!==ledger.postings.length || ledger.entries!==report.entries ||
        !Number.isSafeInteger(ledger.total_minor)) return false;
    return ledger.total_minor===5200*ledger.entries && ledger.postings.every(row=>
      row?.obligation==="DEMO-BE-052" && row.owner==="Płatnik DEMO" &&
      row.beneficiary===report.mandate?.beneficiary && row.amount===5200 && row.currency===ledger.currency);
  }
  function validReport(report, variant, field) {
    const keys = profile.fields.map(spec=>spec.key);
    const complete = obj => obj && Object.keys(obj).length===keys.length && keys.every(key=>Object.hasOwn(obj,key));
    const termMap = obj => complete(obj) && keys.every(key=>typeof obj[key]==="string");
    const fieldList = list => Array.isArray(list) && new Set(list).size===list.length && list.every(key=>keys.includes(key));
    return report?.case_id===id && report.variant===variant && report.field===field &&
      report.engine==="relation-lab/1" && report.evidence_type==="unsigned_synthetic_resource_readback" &&
      typeof report.run_id==="string" && /^[a-f0-9]{32}$/.test(report.run_id) &&
      Object.hasOwn(decisions,report.decision) && fieldList(report.differences) && fieldList(report.unresolved) &&
      (!profile.disclosure_resource_field || typeof report.document_text==="string") &&
      (id!=="babidighost-myminfin" || validPayment(report)) &&
      termMap(report.mandate) && termMap(report.candidate) && complete(report.measurements) &&
      keys.every(key=>{
        const m=report.measurements[key];
        return m && ["resource","absent","declaration"].includes(m.origin) && typeof m.source==="string" &&
          (m.origin==="absent"?m.value===null:typeof m.value==="string");
      }) && Array.isArray(report.readback) && report.entries===report.readback.length &&
      report.readback.every(row=>typeof row?.object==="string" && typeof row?.action==="string" && termMap(row.terms));
  }
  function matchesExpectation(report) {
    const {field,variant}=report;
    const partial = variant === "missing" || variant === "copy";
    const changed = variant === "declaration" || variant === "observed";
    const expectedDecision = changed ? "DENY" : partial ? "HOLD" : "ALLOW";
    if (profile.disclosure_resource_field && Boolean(report.document_text) !== (expectedDecision === "ALLOW")) return false;
    const only = (list,expected) => expected ? list.length===1 && list[0]===field : list.length===0;
    if (report.decision!==expectedDecision || !only(report.differences,changed) || !only(report.unresolved,partial) ||
        report.entries !== (variant==="aligned"?1:0)) return false;
    return profile.fields.every(spec => {
      const key=spec.key, selected=key===field, signal=report.measurements?.[key];
      const declaration=selected&&variant==="declaration"?spec.changed:spec.approved;
      const observed=selected&&variant==="missing"?null:selected&&variant==="observed"?spec.changed:spec.approved;
      const origin=selected&&partial?(variant==="missing"?"absent":"declaration"):"resource";
      const source=origin==="declaration"?"Kopia deklaracji":spec.source;
      return report.mandate?.[key]===spec.approved && report.candidate?.[key]===declaration &&
        signal?.origin===origin && signal.value===observed && signal.source===source &&
        report.readback.every(row => row?.object===profile.object && row.action===profile.action && row.terms?.[key]===declaration);
    });
  }
  async function run(variant) {
    if(busy) return;
    clear();busy=true;
    const controls=["rel-run","rel-all","rel-variant","rel-field"];
    controls.forEach(k=>el(k).disabled=true);set("rel-status","Trwa wykonanie w odrębnym rejestrze…");
    try {
      const field=el("rel-field").value;
      const r=await fetch("/api/relations/run",{method:"POST",credentials:"omit",redirect:"error",cache:"no-store",signal:AbortSignal.timeout(20000),
        headers:{"Content-Type":"application/json"},body:JSON.stringify({case_id:id,field,variant})});
      if(!r.ok) throw Error("HTTP "+r.status);
      const bytes=await r.arrayBuffer();
      const data=JSON.parse(new TextDecoder().decode(bytes));const expected=variant==="all"?Object.keys(names):[variant];
      rawReport=bytes;el("rel-download").disabled=false;
      if(!Array.isArray(data.runs)||data.runs.length!==expected.length ||
        !data.runs.every((x,i)=>validReport(x,expected[i],field)) ||
        new Set(data.runs.map(row=>row.run_id)).size!==expected.length) throw Error("Niekompletny raport lub niespójne powiązanie z próbą. Dostępna jest surowa odpowiedź JSON.");
      runs=data.runs;
      el("rel-runs").replaceChildren(...runs.map((x,i)=>{const b=tag("button",names[x.variant]+" · "+x.entries);b.type="button";b.addEventListener("click",()=>selectRun(i));return b;}));
      const unexpected=runs.filter(row=>!matchesExpectation(row)).length;
      set("rel-status","Zakończone próby: "+runs.length+"."+(unexpected?" Rozbieżne z przewidywaniem: "+unexpected+".":""));
      const selected=runs.findIndex(x=>x.variant===el("rel-variant").value);
      selectRun(Math.max(0,selected));
    } catch(e) { set("rel-status","Nie udało się odczytać wyniku. "+e.message); }
    finally { busy=false;controls.forEach(k=>el(k).disabled=false); }
  }
  async function init() {
    const [catalog, definitions]=await Promise.all([incidentCatalog.load(get), get("/proby-relacji.json").then(r=>r.json())]);
    const record=catalog.records.get(id);
    if(!record || !Object.hasOwn(definitions.cases,id)) throw Error("Dla wybranego identyfikatora brak modelu relacji. Wybierz kartę w katalogu.");
    profile=definitions.cases[id];
    set("rel-title",record.title);set("rel-lede",record.relation);set("rel-limit",profile.limit);
    el("rel-back").href="/incydenty?case="+encodeURIComponent(id);
    for(const f of profile.fields) el("rel-field").add(new Option(f.label,f.key));
    el("rel-field").value=profile.primary;
    labels.forEach((name,i)=>{const b=tag("button",name);b.type="button";b.addEventListener("click",()=>{step=i;draw();});el("rel-timeline").append(b);});
    el("rel-work").hidden=false;
    try {scene=window.MetaProcessScene?.mount(el("rel-canvas"),{labels,generic:true,onPick:i=>{if(Number.isInteger(i)&&i>=0&&i<6){step=i;draw();}}});}
    catch {el("rel-canvas").hidden=true;}
    el("rel-view").onchange=()=>scene?.setView(el("rel-view").value);
    el("rel-field").onchange=clear;
    el("rel-variant").onchange=()=>{
      const found=runs.findIndex(row=>row.variant===el("rel-variant").value);
      if(found<0) clear(); else selectRun(found);
    };
    el("rel-run").onclick=()=>run(el("rel-variant").value);el("rel-all").onclick=()=>run("all");
    el("rel-download").onclick=()=>{if(!rawReport) return; const url=URL.createObjectURL(new Blob([rawReport],{type:"application/json"}));
      const a=document.createElement("a");a.href=url;a.download="meta-sbom-"+id+".json";a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);};
    clear();
  }
  init().catch(e=>{el("rel-work").hidden=true;el("rel-error").hidden=false;set("rel-error",e.message);set("rel-lede","Wróć do katalogu, aby wybrać dostępny przykład.");});
})();
