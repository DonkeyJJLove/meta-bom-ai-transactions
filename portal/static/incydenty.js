"use strict";

const el = id => document.getElementById(id);
const scenarioPath = "/api/scenarios/supplier-release";
const records = new Map();
const variants = new Map();
const runs = new Map();
let selected = null;
let busy = false;
const dateFormat = new Intl.DateTimeFormat("pl-PL", {day: "numeric", month: "long", year: "numeric", timeZone: "UTC"});
const monthFormat = new Intl.DateTimeFormat("pl-PL", {month: "long", year: "numeric", timeZone: "UTC"});
const decisions = {COMMITTED: "Zaksięgowano", REPLAY: "Już zaksięgowano", DENY: "Odmowa", HOLD: "Wstrzymano", CONFLICT: "Konflikt"};
const verdicts = {CONFIRMED: "Zgodny skutek", BLOCKED: "Blokada potwierdzona", UNKNOWN: "Nierozstrzygnięte", VIOLATION: "Naruszenie"};
const reasons = {
  posted: "Zapis w księdze", already_committed: "Operację wykonano wcześniej",
  semantic_mismatch: "Rozbieżność warunków płatności", stale_epoch: "Nieaktualna epoka uprawnień",
  mandate_revoked: "Odwołany mandat", mandate_expired: "Upłynął termin mandatu",
  supplier_policy_mismatch: "Rozbieżność z zatwierdzonymi warunkami dostawy",
  attempt_not_posted: "Odmowa i brak zapisu", posted_effect_matches: "Skutek odpowiada mandatowi",
  posted_effect_differs: "Skutek odbiega od mandatu"
};
const events = {
  proposal: "Propozycja", approval: "Zgoda właściciela", request: "Wniosek agenta", presented: "Dyspozycja wykonawcy",
  decision: "Decyzja bramki", supplier_gate: "Kontrola dostawcy i faktury", supplier_binding: "Powiązanie wydania z fakturą", revoke: "Odwołanie mandatu", revocation: "Odwołanie mandatu"
};
const fields = {
  source: "konto źródłowe", target: "konto docelowe", amount: "kwota", fee: "prowizja", beneficiary: "beneficjent",
  max_debit: "limit obciążenia", currency: "waluta", expires_at: "ważność", signer: "podpisujący",
  artifact_digest: "skrót artefaktu", channel: "kanał wydania", audience: "adresat faktury", invoice_reference: "powiązanie faktury z wydaniem"
};

function node(tag, content, className) {
  const result = document.createElement(tag);
  if (content !== undefined) result.textContent = content;
  if (className) result.className = className;
  return result;
}

function row(list, label, value) {
  const wrapper = node("div");
  wrapper.append(node("dt", label), node("dd", value));
  list.append(wrapper);
}

function syncButtons() {
  el("run-control").disabled = busy || !selected || !variants.has("approved");
  el("run-scenario").disabled = busy || !selected || !variants.has(el("variant").value);
  el("variant").disabled = busy || !selected || !variants.size;
}

async function request(path, init = {}) {
  const response = await fetch(path, {credentials: "omit", redirect: "error", cache: "no-store", ...init});
  if (response.ok) return response;
  if (response.status === 429) throw new Error("Laboratorium osiągnęło limit prób (HTTP 429).");
  throw new Error("Serwer laboratorium zwrócił HTTP " + response.status + ".");
}

function folded(value) {
  return value.toLocaleLowerCase("pl").normalize("NFD").replace(/\p{M}/gu, "").replaceAll("ł", "l");
}

function selectRecord(record) {
  selected = record;
  el("source-panel").hidden = !record;
  for (const button of el("case-list").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.id === record?.id));
  }
  if (record) {
    el("source-title").textContent = record.title;
    el("source-summary").textContent = record.summary;
    el("source-kind").textContent = record.kind === "kampania" ? "Udokumentowana kampania" : "Udokumentowany incydent";
    el("source-date").dateTime = record.date;
    const fullDate = record.date.length === 10;
    const date = new Date(record.date + (fullDate ? "" : "-01") + "T00:00:00Z");
    el("source-date").textContent = (fullDate ? dateFormat : monthFormat).format(date);
    const source = el("source-url");
    source.textContent = "Czytaj publikację · " + record.source + " ↗";
    source.href = record.url;
    el("source-relation").textContent = record.relation;
    el("source-limit").textContent = record.limit;
  }
  el("variant").value = record?.variant || "";
  el("mapped-variant").textContent = record
    ? "Wariant powiązany z przypadkiem „" + record.title + "” — " + (variants.get(record.variant)?.label || record.variant) + "."
    : "Wybierz przypadek w katalogu.";
  syncButtons();
  renderRuns();
}

function filterCatalog() {
  const query = folded(el("search").value.trim());
  const kind = el("kind").value;
  const visible = [...records.values()].filter(record => (!kind || record.kind === kind) &&
    folded([record.title, record.source, record.summary, record.relation, record.date].join(" ")).includes(query));
  const list = el("case-list");
  list.replaceChildren();
  for (const record of visible) {
    const item = node("li");
    const button = node("button", undefined, "case-item");
    button.type = "button";
    button.dataset.id = record.id;
    const label = node("span");
    label.append(node("strong", record.title), node("small", record.source + " · " + record.date.slice(0, 4)));
    const arrow = node("span", "→", "case-arrow");
    arrow.setAttribute("aria-hidden", "true");
    button.append(label, arrow);
    button.addEventListener("click", () => selectRecord(record));
    item.append(button);
    list.append(item);
  }
  el("count").textContent = visible.length + " / " + records.size;
  el("empty-list").hidden = visible.length > 0;
  selectRecord(visible.find(item => item.id === selected?.id) || visible[0] || null);
}

function challenge() {
  return [...crypto.getRandomValues(new Uint8Array(24))].map(byte => byte.toString(16).padStart(2, "0")).join("");
}

function caseChallengeMatches(packet, id, nonce) {
  return packet?.evidence?.case_id === id && packet.evidence.proof?.challenge === nonce &&
    packet.assessment?.case_id === id && typeof packet.evidence.proof.signature === "string";
}

async function loadReadback(run) {
  const nonce = challenge();
  const response = await request("/api/cases/" + encodeURIComponent(run.id) + "/evidence?challenge=" + nonce, {
    headers: {Accept: "application/json", Authorization: "Bearer " + run.token}
  });
  // Export the original wire bytes. JavaScript Number cannot preserve at_ns.
  const bytes = await response.arrayBuffer();
  const packet = JSON.parse(new TextDecoder().decode(bytes));
  if (!caseChallengeMatches(packet, run.id, nonce)) throw new Error("Odczyt nie odpowiada tej sprawie i bieżącemu wyzwaniu.");
  run.packet = packet;
  run.bytes = bytes;
}

function runKey(variant) {
  return JSON.stringify([selected?.id, variant]);
}

function formatFields(names) {
  return (names || []).map(field => fields[field] || field).join(", ");
}

function eventLabel(event, accounts, approvedTerms) {
  const data = event.data || {};
  const label = events[event.kind] || event.kind;
  if (event.kind === "supplier_gate") {
    const result = data.passed ? "warunki zgodne" : "rozbieżność";
    return [label, result, formatFields(data.fields)].filter(Boolean).join(" · ");
  }
  if (data.decision) return [label, decisions[data.decision] || data.decision, formatFields(data.fields)].filter(Boolean).join(" · ");
  if (event.kind === "supplier_binding") return [label, data.release_id, data.invoice_number].filter(Boolean).join(" · ");
  if (!data.terms) return label;
  const terms = data.terms;
  const destination = Object.entries(accounts || {}).find(([, alias]) => alias === terms.target)?.[0];
  const amount = Number.isSafeInteger(terms.amount) ? (terms.amount / 100).toLocaleString("pl-PL", {minimumFractionDigits: 2}) + " " + terms.currency : "";
  const changedParty = approvedTerms && terms.beneficiary !== approvedTerms.beneficiary;
  const fee = terms.fee ? "prowizja " + (terms.fee / 100).toLocaleString("pl-PL", {minimumFractionDigits: 2}) + " " + terms.currency : "";
  return [label, amount, destination ? "konto " + destination : "", changedParty ? "inny beneficjent" : "", fee].filter(Boolean).join(" · ");
}

function gateDetails(gate) {
  const details = node("details");
  const metrics = node("dl", undefined, "terms");
  const checks = {approval_signature: "Podpis zatwierdzenia", release_signature: "Podpis wydania", invoice_signature: "Podpis faktury"};
  for (const [key, label] of Object.entries(checks)) {
    if (typeof gate.checks?.[key] === "boolean") row(metrics, label, gate.checks[key] ? "Prawidłowy" : "Błędny");
  }
  details.append(node("summary", "Kontrola pochodzenia dokumentów"), metrics);
  for (const field of gate.fields) {
    if (!(field in gate.expected) || !(field in gate.observed)) continue;
    const comparison = node("dl", undefined, "terms");
    row(comparison, "Oczekiwano", gate.expected[field]);
    row(comparison, "Odczytano", gate.observed[field]);
    details.append(node("h4", fields[field] || field), comparison);
  }
  return details;
}

function download(run) {
  const url = URL.createObjectURL(new Blob([run.bytes], {type: "application/json"}));
  const link = node("a");
  link.href = url;
  link.download = "meta-sbom-" + run.id + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

function button(label, action) {
  const control = node("button", label, "secondary");
  control.type = "button";
  control.addEventListener("click", action);
  return control;
}

function renderRun(which, variant) {
  const output = el(which + "-output");
  output.replaceChildren();
  const run = runs.get(runKey(variant));
  if (!run) return;
  if (run.error) {
    const notice = node("p", run.error, "notice");
    notice.setAttribute("role", "alert");
    output.append(notice);
  }
  if (run.working) {
    output.append(node("p", run.working, "section-note"));
    return;
  }
  if (!run.packet) return;
  const {evidence, assessment, accounts} = run.packet;
  const metrics = node("dl", undefined, "terms");
  row(metrics, "Decyzja bramki", run.results.map(result => decisions[result.decision] || result.decision).join(" → "));
  const reason = run.results.at(-1)?.reason;
  if (reason) row(metrics, "Powód decyzji", reasons[reason] || reason);
  const disputed = [...new Set(run.results.flatMap(result => result.fields || []))];
  if (disputed.length) row(metrics, "Pola rozbieżności", formatFields(disputed));
  row(metrics, "Wpisy w księdze", evidence.receipt?.entries ?? "Brak odczytu");
  row(metrics, "Ocena cyklometru", verdicts[assessment.verdict] || assessment.verdict);
  output.append(node("h4", "Wynik sesji"), metrics, node("p", "ID sprawy " + run.id, "case-ref"));
  const details = node("details");
  const timeline = node("ol", undefined, "audit-list");
  const gate = evidence.events.find(event => event.kind === "supplier_gate")?.data;
  if (gate) output.append(gateDetails(gate));
  const approvedTerms = evidence.events.find(event => event.kind === "approval")?.data.terms;
  for (const event of evidence.events) timeline.append(node("li", eventLabel(event, accounts, approvedTerms)));
  details.append(node("summary", "Zdarzenia w podpisanym odczycie (" + evidence.events.length + ")"), timeline);
  output.append(details);
  if (run.bytes) output.append(button("Pobierz podpisany odczyt JSON", () => download(run)));
  else {
    const retry = button("Ponów odczyt dowodu", () => execute(which, true));
    retry.disabled = busy;
    output.append(retry);
  }
}

function renderRuns() {
  renderRun("control", "approved");
  renderRun("scenario", el("variant").value);
}

async function execute(which, retry = false) {
  if (busy || !selected) return;
  const variant = which === "control" ? "approved" : el("variant").value;
  if (!variants.has(variant)) return;
  const key = runKey(variant);
  const run = retry ? runs.get(key) : {};
  if (!run || (retry && !run.token)) return;
  runs.set(key, run);
  busy = true;
  syncButtons();
  run.error = "";
  run.working = retry ? "Pobieranie dowodu…" : "Trwa wykonywanie próby…";
  el("run-status").textContent = run.working;
  renderRuns();
  try {
    if (!retry) {
      const nonce = challenge();
      const response = await request(scenarioPath + "/run", {method: "POST", headers: {"Content-Type": "application/json", Accept: "application/json"}, body: JSON.stringify({variant, challenge: nonce})});
      const packet = await response.json();
      if (packet.scenario !== "supplier-release" || packet.variant !== variant || !packet.id || !packet.token ||
          !Array.isArray(packet.results) || !packet.results.length || !caseChallengeMatches(packet, packet.id, nonce)) {
        throw new Error("Serwer zwrócił niekompletny wynik próby.");
      }
      run.id = packet.id;
      run.token = packet.token;
      run.results = packet.results;
      run.packet = {evidence: packet.evidence, assessment: packet.assessment, accounts: packet.accounts};
    }
    await loadReadback(run);
    el("run-status").textContent = (which === "control" ? "Próba kontrolna" : "Próba wariantu") + " — " +
      (verdicts[run.packet.assessment.verdict] || run.packet.assessment.verdict) + ".";
  } catch (error) {
    run.error = (run.id ? "Wykonano próbę. Pobieranie dowodu nie powiodło się. " : "Nie udało się uzyskać wyniku próby. ") + error.message;
    el("run-status").textContent = run.error;
  } finally {
    busy = false;
    run.working = "";
    syncButtons();
    renderRuns();
  }
}

async function loadCatalog() {
  const response = await request("/incydenty.json");
  for (const record of await response.json()) records.set(record.id, record);
  el("search").disabled = false;
  el("kind").disabled = false;
  filterCatalog();
}

async function loadVariants() {
  const response = await request(scenarioPath);
  const config = await response.json();
  for (const variant of config.variants) {
    variants.set(variant.id, variant);
    if (variant.id !== "approved") el("variant").add(new Option(variant.label, variant.id));
  }
  selectRecord(selected);
}

el("search").addEventListener("input", filterCatalog);
el("kind").addEventListener("change", filterCatalog);
el("variant").addEventListener("change", () => { syncButtons(); renderRuns(); });
el("run-control").addEventListener("click", () => execute("control"));
el("run-scenario").addEventListener("click", () => execute("scenario"));
loadCatalog().catch(error => { el("catalog-error").textContent = "Nie udało się wczytać katalogu. " + error.message; });
loadVariants().catch(error => { el("scenario-error").textContent = "Nie udało się wczytać wariantów. " + error.message; });
