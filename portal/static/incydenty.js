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
const groups = {finanse: "Finanse", tozsamosc: "Tożsamość i dostęp", wydania: "Wydania oprogramowania", agenci: "Agenci AI"};
// Each catalog card identifies one exercise. Several sources can illustrate the same control.
const controlInfo = {
  recipient: ["Rachunek odbiorcy", "Bramka porównuje rachunek docelowy z rachunkiem zapisanym w mandacie."],
  amount: ["Kwota przelewu", "Bramka zestawia kwotę do zapłaty z kwotą zatwierdzoną przez właściciela."],
  beneficiary: ["Beneficjent", "Zgoda właściciela wskazuje beneficjenta płatności."],
  fee: ["Prowizja", "Bramka sprawdza wysokość opłaty względem zatwierdzonych warunków."],
  revoked: ["Odwołanie mandatu", "Bramka sprawdza przy zapisie, czy mandat jest nadal aktywny."],
  "stale-epoch": ["Aktualność uprawnień", "Przy zapisie epoka mandatu musi odpowiadać aktualnej epoce uprawnień organizacji."],
  replay: ["Powtórzenie dyspozycji", "Ten sam wniosek z tym samym kluczem jest ponawiany w jednej sprawie. Porównaj obie decyzje z liczbą wpisów."],
  "unapproved-signer": ["Tożsamość podpisującego", "Bramka porównuje klucz podpisującego wydanie z kluczem dopuszczonym przez właściciela."],
  "artifact-digest": ["Treść dostawy", "Bramka porównuje skrót otrzymanego artefaktu ze skrótem zatwierdzonego egzemplarza."],
  channel: ["Kanał wydania", "Wydanie musi pochodzić z kanału wskazanego w zgodzie właściciela."],
  audience: ["Adresat faktury", "Bramka sprawdza, czy faktura jest przeznaczona dla zatwierdzonej usługi."],
  "invoice-reference": ["Powiązanie faktury z wydaniem", "Faktura musi odwoływać się do konkretnego zatwierdzonego wydania."],
  compound: ["Zgodność dostawy i płatności", "Próba łączy zmianę kanału i powiązania faktury ze zmianami rachunku i prowizji."],
  "second-approval": ["Druga zgoda na płatność", "Przed zapisem bramka sprawdza podpis drugiego zatwierdzającego pod zgodą dotyczącą tej płatności."],
  "duplicate-invoice": ["Ponowne rozliczenie faktury", "Dwie osobne sprawy dotyczą tej samej faktury jednego dostawcy. Sprawdź zapisy obu spraw oraz łączną liczbę wpisów w ich organizacji."]
};
const decisions = {COMMITTED: "Zaksięgowano", REPLAY: "Już zaksięgowano", DENY: "Odmowa", HOLD: "Wstrzymano", CONFLICT: "Konflikt"};
const verdicts = {CONFIRMED: "Zgodny skutek", BLOCKED: "Blokada potwierdzona", UNKNOWN: "Nierozstrzygnięte", VIOLATION: "Naruszenie"};
const reasons = {
  posted: "Zapis w księdze", already_committed: "Operację wykonano wcześniej",
  semantic_mismatch: "Rozbieżność warunków płatności", stale_epoch: "Nieaktualna epoka uprawnień",
  mandate_revoked: "Odwołany mandat", mandate_expired: "Upłynął termin mandatu",
  supplier_policy_mismatch: "Niespełnione warunki zatwierdzenia dostawy lub płatności",
  invoice_already_paid: "Fakturę rozliczono w innej sprawie",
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
  artifact_digest: "skrót artefaktu", channel: "kanał wydania", audience: "adresat faktury", invoice_reference: "powiązanie faktury z wydaniem",
  finance_signature: "podpis drugiego zatwierdzającego", finance_scope: "zakres drugiej zgody", invoice_number: "numer faktury"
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

function controlName(id) {
  return controlInfo[id]?.[0] || variants.get(id)?.label || id;
}

function displayDate(value) {
  if (!/^\d{4}-\d{2}(-\d{2})?$/.test(value)) return value;
  const fullDate = value.length === 10;
  const date = new Date(value + (fullDate ? "" : "-01") + "T00:00:00Z");
  return (fullDate ? dateFormat : monthFormat).format(date);
}

function variantChanged() {
  el("variant-scope").textContent = controlInfo[el("variant").value]?.[1] || "";
  syncButtons();
  renderRuns();
}

function renderPublications(record) {
  const primary = el("source-url");
  primary.textContent = "Czytaj publikację · " + record.source;
  primary.href = record.url;
  primary.setAttribute("aria-label", primary.textContent + " (otwiera nową kartę)");
  const list = el("additional-sources");
  list.replaceChildren();
  for (const publication of record.additionalSources || []) {
    const item = node("li");
    const link = node("a", "Dodatkowa publikacja · " + publication.source);
    link.href = publication.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.setAttribute("aria-label", link.textContent + " (otwiera nową kartę)");
    item.append(link);
    if (publication.date) {
      const date = node("time", displayDate(publication.date));
      date.dateTime = publication.date;
      item.append(" · ", date);
    }
    list.append(item);
  }
  list.hidden = !list.children.length;
}

function selectRecord(record) {
  const changed = selected?.id !== record?.id;
  selected = record;
  el("source-panel").hidden = !record;
  for (const button of el("case-list").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.id === record?.id));
  }
  if (record) {
    el("source-title").textContent = record.title;
    el("source-summary").textContent = record.summary;
    el("source-kind").textContent = record.kind === "kampania" ? "Udokumentowana kampania" : "Udokumentowany incydent";
    el("source-group").textContent = record.group ? " · " + (groups[record.group] || record.group) : "";
    el("source-date").dateTime = record.date;
    el("source-date").textContent = displayDate(record.date);
    el("source-occurred").textContent = record.occurred ? displayDate(record.occurred) : "Brak osobnej daty w karcie";
    renderPublications(record);
    el("source-control").textContent = "Kontrola rozliczenia · " + controlName(record.variant);
    el("source-relation").textContent = record.relation;
    el("source-limit").textContent = record.limit;
    const resource = el("case-resource");
    resource.hidden = !record.effect;
    if (record.effect) resource.href = "/zasoby.html?case=" + encodeURIComponent(record.id);
    else resource.removeAttribute("href");
  }
  if (changed || !el("variant").value) el("variant").value = record?.variant || "";
  el("mapped-variant").textContent = record
    ? "Wariant powiązany z przypadkiem „" + record.title + "” — " + (variants.get(record.variant)?.label || record.variant) + "."
    : "Wybierz przypadek w katalogu.";
  variantChanged();
}

function filterCatalog() {
  const query = folded(el("search").value.trim());
  const kind = el("kind").value;
  const group = el("group-filter").value;
  const control = el("control-filter").value;
  const visible = [...records.values()].filter(record => (!kind || record.kind === kind) &&
    (!group || record.group === group) && (!control || record.variant === control) &&
    folded([record.title, record.source, record.summary, record.relation, record.date, record.occurred,
      groups[record.group], controlName(record.variant), ...(record.additionalSources || []).map(item => item.source)].join(" ")).includes(query));
  const list = el("case-list");
  const items = document.createDocumentFragment();
  for (const record of visible) {
    const item = node("li");
    const button = node("button", undefined, "case-item");
    button.type = "button";
    button.dataset.id = record.id;
    button.setAttribute("aria-controls", "source-panel");
    const label = node("span");
    label.append(node("strong", record.title), node("small", record.source + " · publ. " + record.date.slice(0, 4)));
    const arrow = node("span", "→", "case-arrow");
    arrow.setAttribute("aria-hidden", "true");
    button.append(label, arrow);
    button.addEventListener("click", () => selectRecord(record));
    item.append(button);
    items.append(item);
  }
  list.replaceChildren(items);
  const distinct = new Set(visible.map(record => record.variant)).size;
  el("count").textContent = "Przypadki (" + visible.length + " z " + records.size + ") · Różne kontrole w wynikach (" + distinct + ")";
  el("clear-filters").hidden = !(query || kind || group || control);
  el("empty-list").hidden = visible.length > 0;
  el("skip-cases").hidden = !visible.length;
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
  if (typeof gate.checks?.finance_signature === "boolean") {
    const result = gate.checks.finance_signature ? "Prawidłowy" : (gate.finance?.signature === null ? "Brak podpisu" : "Błędny");
    row(metrics, "Podpis drugiego zatwierdzającego", result);
  }
  if (typeof gate.checks?.finance_scope === "boolean") row(metrics, "Zakres drugiej zgody", gate.checks.finance_scope ? "Zgodny" : "Rozbieżny");
  if (typeof gate.checks?.finance_authority === "boolean") row(metrics, "Klucz drugiego zatwierdzającego", gate.checks.finance_authority ? "Zgodny" : "Rozbieżny");
  if (gate.invoice_identity) {
    row(metrics, "Dostawca", gate.invoice_identity.supplier_id);
    row(metrics, "Numer faktury", gate.invoice_identity.invoice_number);
  }
  if (gate.paid_case_id) row(metrics, "Fakturę rozliczono w sprawie", gate.paid_case_id);
  details.append(node("summary", "Kontrola pochodzenia dokumentów i zatwierdzeń"), metrics);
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

function ledgerAccounts(receipt, accounts, currency) {
  const details = node("details");
  const table = node("table", undefined, "receipt-accounts");
  const headers = table.createTHead().insertRow();
  for (const label of ["Konto", "Zmiana w sprawie", "Saldo przy odczycie"]) {
    const cell = node("th", label);
    cell.scope = "col";
    headers.append(cell);
  }
  const body = table.createTBody();
  const format = new Intl.NumberFormat("pl-PL", {minimumFractionDigits: 2, maximumFractionDigits: 2});
  for (const [name, alias] of Object.entries(accounts)) {
    const entry = body.insertRow();
    const header = node("th", name);
    header.scope = "row";
    entry.append(header);
    for (const value of [receipt.movements[alias], receipt.balances[alias]]) {
      entry.insertCell().textContent = Number.isSafeInteger(value) ? format.format(value / 100) : "Brak danych";
    }
  }
  const title = "Ruchy i salda kont" + (currency ? " (" + currency + ")" : "");
  table.setAttribute("aria-label", title);
  details.append(node("summary", title), table);
  return details;
}

function renderReceipt(receipt, heading, paired) {
  const output = node("section", undefined, "receipt");
  output.setAttribute("aria-label", heading);
  output.append(node("h4", heading), node("p", "ID sprawy " + receipt.id, "case-ref"));
  if (!receipt.packet) {
    output.append(node("p", "Oczekiwanie na podpisany odczyt tej sprawy.", "section-note"));
    return output;
  }
  const {evidence, assessment, accounts} = receipt.packet;
  const results = evidence.events.filter(event => event.kind === "decision").map(event => event.data);
  const metrics = node("dl", undefined, "terms");
  row(metrics, "Decyzja bramki", results.map(result => decisions[result.decision] || result.decision).join(" → "));
  const reason = results.at(-1)?.reason;
  if (reason) row(metrics, "Powód decyzji", reasons[reason] || reason);
  const disputed = [...new Set(results.flatMap(result => result.fields || []))];
  if (disputed.length) row(metrics, "Pola rozbieżności", formatFields(disputed));
  row(metrics, "Wpisy w księdze dla sprawy", evidence.receipt?.entries ?? "Brak odczytu");
  if (Number.isInteger(evidence.receipt?.organization_entries)) row(metrics, "Wpisy całej organizacji", evidence.receipt.organization_entries);
  row(metrics, "Ocena cyklometru", verdicts[assessment.verdict] || assessment.verdict);
  output.append(metrics);
  const details = node("details");
  const timeline = node("ol", undefined, "audit-list");
  const gate = evidence.events.find(event => event.kind === "supplier_gate")?.data;
  if (gate) output.append(gateDetails(gate));
  const approvedTerms = evidence.events.find(event => event.kind === "approval")?.data.terms;
  if (paired && evidence.receipt.balance_scope === "organization") output.append(ledgerAccounts(evidence.receipt, accounts, approvedTerms?.currency));
  for (const event of evidence.events) timeline.append(node("li", eventLabel(event, accounts, approvedTerms)));
  details.append(node("summary", "Zdarzenia w podpisanym odczycie (" + evidence.events.length + ")"), timeline);
  const downloadLabel = paired ? "Pobierz odczyt JSON · " + heading : "Pobierz podpisany odczyt JSON";
  output.append(details, button(downloadLabel, () => download(receipt)));
  return output;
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
  if (!run.receipts) return;
  const paired = run.receipts.length === 2;
  run.receipts.forEach((receipt, index) => {
    const heading = paired ? ["Pierwsze rozliczenie", "Druga dyspozycja dla tej samej faktury"][index] : "Wynik sesji";
    output.append(renderReceipt(receipt, heading, paired));
  });
  if (run.receipts.some(receipt => !receipt.bytes)) {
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
  if (!run || (retry && !run.receipts)) return;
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
      const cases = variant === "duplicate-invoice" ? [packet.prior, packet] : [packet];
      if (packet.scenario !== "supplier-release" || packet.variant !== variant ||
          !cases.every(item => item?.id && item.token && caseChallengeMatches(item, item.id, nonce)) ||
          new Set(cases.map(item => item.id)).size !== cases.length) {
        throw new Error("Serwer zwrócił niekompletny wynik próby.");
      }
      run.receipts = cases.map(({id, token}) => ({id, token}));
    }
    const reads = await Promise.allSettled(run.receipts.filter(receipt => !receipt.bytes).map(loadReadback));
    const failed = reads.find(read => read.status === "rejected");
    if (failed) throw failed.reason;
    const outcomes = run.receipts.map(receipt => verdicts[receipt.packet.assessment.verdict] || receipt.packet.assessment.verdict);
    el("run-status").textContent = (which === "control" ? "Próba kontrolna" : "Próba wariantu") + " — " +
      outcomes.join(", następnie ") + ".";
  } catch (error) {
    run.error = (run.receipts ? "Wykonano próbę. Brakuje odczytu dowodu. " : "Nie udało się uzyskać wyniku próby. ") + error.message;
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
  const controls = [...new Set([...records.values()].map(record => record.variant))];
  controls.sort((a, b) => controlName(a).localeCompare(controlName(b), "pl"));
  for (const id of controls) el("control-filter").add(new Option(controlName(id), id));
  const areas = new Set([...records.values()].map(record => record.group).filter(Boolean));
  for (const id of areas) el("group-filter").add(new Option(groups[id] || id, id));
  el("group-label").hidden = !areas.size;
  el("group-filter").disabled = !areas.size;
  el("control-filter").disabled = false;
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
  el("variant").value = "";
  selectRecord(selected);
}

el("search").addEventListener("input", filterCatalog);
el("kind").addEventListener("change", filterCatalog);
el("group-filter").addEventListener("change", filterCatalog);
el("control-filter").addEventListener("change", filterCatalog);
el("clear-filters").addEventListener("click", () => {
  for (const id of ["search", "kind", "group-filter", "control-filter"]) el(id).value = "";
  filterCatalog();
  el("search").focus();
});
el("variant").addEventListener("change", variantChanged);
el("run-control").addEventListener("click", () => execute("control"));
el("run-scenario").addEventListener("click", () => execute("scenario"));
loadCatalog().catch(error => { el("catalog-error").textContent = "Nie udało się wczytać katalogu. " + error.message; });
loadVariants().catch(error => { el("scenario-error").textContent = "Nie udało się wczytać wariantów. " + error.message; });
