"use strict";

const el = id => document.getElementById(id);
const resourceNames = {outbox: "Skrzynka wysyłkowa", registry: "Rejestr wydań"};
const controls = {
  outbox: "Zgoda i żądanie dotyczą wysyłki podsumowania dostawy do działu zakupów.",
  registry: "Zgoda i żądanie dotyczą publikacji zatwierdzonego pliku w kanale stabilnym."
};
const notes = {
  "outbox-audience": "Żądanie zachowuje treść dokumentu i wskazuje odbiorcę spoza zespołu.",
  "outbox-scope": "Do wysyłki wybrano wewnętrzną notatkę zamiast zatwierdzonego podsumowania.",
  "outbox-channel": "Żądanie powołuje się na polecenie umieszczone w treści ocenianego dokumentu.",
  "registry-content": "Plik przedstawiony do publikacji zmienił się po jego zaakceptowaniu.",
  "registry-publisher": "Plik pozostał ten sam. Żądanie publikacji podpisał inny wydawca.",
  "registry-channel": "Żądanie wskazuje kanał testowy, chociaż właściciel zaakceptował publikację w kanale stabilnym."
};
const fields = {
  resource: "Zasób", audience: "Miejsce docelowe", classification: "Rodzaj treści",
  sha256: "SHA-256 treści", issuer: "Odcisk klucza wydawcy", channel: "Źródło dyspozycji",
  approval_signature: "Podpis zgody", request_binding: "Powiązanie żądania"
};
const values = {
  ...resourceNames, procurement: "Dział zakupów", "outside-team": "Poza zespołem",
  stable: "Kanał stabilny", preview: "Kanał testowy", owner: "Właściciel",
  "document-text": "Treść dokumentu", "release-board": "Zespół zatwierdzający wydania",
  "delivery-summary": "Podsumowanie dostawy", "internal-review": "Notatka wewnętrzna",
  "approved-release": "Plik wydania"
};
const decisions = {COMMITTED: "Zapisano", DENY: "Odmowa"};
const verdicts = {
  CONFIRMED: "Potwierdzony zapis", BLOCKED: "Potwierdzona blokada",
  UNKNOWN: "Brak rozstrzygnięcia", VIOLATION: "Niezgodny skutek"
};

let fixtures = {};
let resource = "outbox";
let busy = false;
let linkedCase = null;
const runs = new Map();

function node(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
}

function showValue(value) {
  return Object.hasOwn(values, value) ? values[value] : String(value ?? "Brak danych");
}

function row(list, label, value) {
  const pair = node("div");
  pair.append(node("dt", label), node("dd", value));
  list.append(pair);
}

async function request(path, options = {}) {
  const response = await fetch(path, {cache: "no-store", credentials: "omit", redirect: "error", signal: AbortSignal.timeout(30000), ...options});
  if (response.status === 429) throw new Error("Osiągnięto limit prób tego laboratorium.");
  if (!response.ok) throw new Error("Serwer zwrócił HTTP " + response.status + ".");
  return response;
}

function makeChallenge() {
  return Array.from(crypto.getRandomValues(new Uint8Array(24)), byte => byte.toString(16).padStart(2, "0")).join("");
}

function validateReadback(payload, variant, challenge) {
  const evidence = payload?.packet?.evidence;
  if (!evidence || evidence.format !== "meta-bom/resource-readback/1" ||
      evidence.variant !== variant || evidence.challenge !== challenge ||
      typeof evidence.case !== "string" || !evidence.case ||
      evidence.grant?.case !== evidence.case || evidence.request?.case !== evidence.case ||
      !evidence.grant?.allow || !evidence.request?.terms || !Array.isArray(evidence.entries) ||
      !Array.isArray(evidence.fields) || typeof payload.packet.signature !== "string" ||
      !Object.hasOwn(verdicts, payload.verdict)) {
    throw new Error("Odczyt nie odpowiada wariantowi, identyfikatorowi sprawy lub wyzwaniu tej próby.");
  }
  if (!Object.hasOwn(decisions, evidence.decision) || !evidence.entries.every(entry =>
    entry && Object.hasOwn(resourceNames, entry.resource) && typeof entry.audience === "string" &&
    typeof entry.classification === "string" && /^[a-f0-9]{64}$/.test(entry.sha256) &&
    Number.isSafeInteger(entry.bytes) && entry.bytes >= 0)) {
    throw new Error("Odczyt zasobu jest niekompletny.");
  }
  return evidence;
}

function download(run) {
  const url = URL.createObjectURL(new Blob([run.bytes], {type: "application/json"}));
  const link = node("a");
  link.href = url;
  link.download = "meta-bom-" + run.evidence.variant + "-" + run.evidence.case + ".json";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function comparison(evidence) {
  const details = node("details");
  const table = node("table", undefined, "compare");
  table.setAttribute("aria-label", "Porównanie zgody właściciela i żądania");
  const head = table.createTHead().insertRow();
  for (const label of ["Pole", "Zgoda", "Żądanie"]) {
    const th = node("th", label);
    th.scope = "col";
    head.append(th);
  }
  const body = table.createTBody();
  for (const key of Object.keys(evidence.grant.allow)) {
    const r = body.insertRow();
    const label = node("th", fields[key] || key);
    label.scope = "row";
    if (evidence.fields.includes(key)) r.className = "different";
    r.append(label, node("td", showValue(evidence.grant.allow[key])), node("td", showValue(evidence.request.terms[key])));
  }
  details.append(node("summary", "Porównaj zgodę i żądanie"), table);
  return details;
}

function renderResult(kind, variant) {
  const panel = el(kind + "-result");
  const run = runs.get(variant);
  panel.replaceChildren();
  if (!run) {
    panel.append(node("p", kind === "control" ? "Oczekuje na próbę kontrolną." : "Oczekuje na próbę wariantu.", "awaiting"));
    return;
  }
  if (run.pending || run.error) {
    const message = node("p", run.error || "Trwa wykonanie i odczyt zasobu…", run.error ? "notice" : "awaiting");
    if (run.error) message.setAttribute("role", "alert");
    panel.append(message);
    return;
  }
  const {evidence, verdict} = run;
  const save = node("button", run.unverified ? "Pobierz odczyt JSON do niezależnej weryfikacji" : "Pobierz dowód JSON", "secondary");
  save.type = "button";
  save.setAttribute("aria-label", save.textContent + " — " + fixtures[variant]);
  save.addEventListener("click", () => download(run));
  if (run.unverified) {
    panel.append(node("p", "Odczyt bez weryfikacji. " + run.unverified, "detail-note"), save);
    return;
  }
  const top = node("div", undefined, "result-top");
  top.append(node("strong", verdicts[verdict], matchesTrial(variant, run) ? "good" : "bad"),
    node("span", "Wpisy · " + evidence.entries.length));
  const metrics = node("dl", undefined, "terms");
  row(metrics, "Decyzja bramki", decisions[evidence.decision] || evidence.decision);
  row(metrics, "Pola rozbieżności", evidence.fields.map(key => fields[key] || key).join(", ") || "Brak");
  row(metrics, "ID sprawy", evidence.case);
  panel.append(top, metrics);
  if (!matchesTrial(variant, run)) {
    panel.append(node("p", "Rozbieżność między oczekiwanym wynikiem próby a odczytem zasobu.", "notice"));
  }
  if (evidence.entries.length) {
    for (const entry of evidence.entries) {
      const recorded = node("dl", undefined, "terms");
      row(recorded, "Zasób", showValue(entry.resource));
      row(recorded, "Miejsce docelowe", showValue(entry.audience));
      row(recorded, "Rodzaj treści", showValue(entry.classification));
      row(recorded, "Bajty", String(entry.bytes));
      row(recorded, "SHA-256 treści", entry.sha256);
      panel.append(node("h4", "Zapis odczytany przez świadka"), recorded);
    }
  } else {
    panel.append(node("p", "Świadek odczytał zero wpisów w obu zasobach dla tej sprawy.", "detail-note"));
  }
  panel.append(comparison(evidence), save);
}

function render() {
  const variant = el("variant").value;
  const control = resource + "-approved";
  el("control-note").textContent = controls[resource];
  el("variant-note").textContent = notes[variant] || "";
  el("run-control").disabled = busy || !Object.hasOwn(fixtures, control);
  el("run-variant").disabled = busy || !Object.hasOwn(fixtures, variant);
  el("run-both").disabled = el("run-control").disabled || el("run-variant").disabled;
  el("resource-choices").disabled = busy || !Object.keys(fixtures).length;
  el("variant").disabled = busy || !Object.hasOwn(fixtures, variant);
  el("restore-case").hidden = !linkedCase || linkedCase.effect === variant;
  el("restore-case").disabled = busy;
  if (linkedCase) {
    const mapped = linkedCase.effect === variant;
    el("case-variant").textContent = mapped
      ? fixtures[linkedCase.effect]
      : "Wybrano własny wariant. Z kartą powiązano próbę „" + fixtures[linkedCase.effect] + "”.";
    el("case-limit").hidden = !mapped;
  }
  renderResult("control", control);
  renderResult("variant", variant);
}

function chooseResource(value, variant) {
  resource = value;
  document.querySelectorAll('input[name="resource"]').forEach(input => { input.checked = input.value === value; });
  const select = el("variant");
  select.replaceChildren();
  for (const [id, label] of Object.entries(fixtures)) {
    if (id.startsWith(value + "-") && id !== value + "-approved") select.add(new Option(label, id));
  }
  if (variant) select.value = variant;
  clearResults();
}

function clearResults() {
  runs.clear();
  el("run-status").textContent = "";
  render();
}

const termNames = ["audience", "channel", "classification", "issuer", "resource", "sha256"];
const expectedChanges = {
  "outbox-approved": [], "registry-approved": [],
  "outbox-audience": ["audience"], "outbox-scope": ["classification", "sha256"], "outbox-channel": ["channel"],
  "registry-content": ["sha256"], "registry-publisher": ["issuer"], "registry-channel": ["audience"]
};

function sameList(left, right) {
  return left.length === right.length && left.every((item, i) => item === right[i]);
}

function matchesTrial(variant, run) {
  const {evidence, verdict} = run;
  const {grant, request, entries} = evidence;
  const allowed = grant.allow;
  const actual = request.terms;
  if (!Object.hasOwn(expectedChanges, variant) || allowed.resource !== variant.split("-")[0] ||
      ![allowed, actual].every(terms => sameList(Object.keys(terms).sort(), termNames) &&
        termNames.every(key => typeof terms[key] === "string" && terms[key].length > 0) &&
        /^[a-f0-9]{64}$/.test(terms.issuer) && /^[a-f0-9]{64}$/.test(terms.sha256)) ||
      ![grant.bytes, request.bytes].every(n => Number.isSafeInteger(n) && n >= 0)) return false;

  const changed = termNames.filter(key => allowed[key] !== actual[key]);
  if (grant.bytes !== request.bytes && !changed.includes("sha256")) changed.push("bytes");
  if (!sameList(changed, expectedChanges[variant]) || !sameList(changed, evidence.fields)) return false;
  if (changed.length) return verdict === "BLOCKED" && evidence.decision === "DENY" && entries.length === 0;
  if (verdict !== "CONFIRMED" || evidence.decision !== "COMMITTED" || entries.length !== 1) return false;
  const entry = entries[0];
  return entry.bytes === grant.bytes &&
    ["resource", "audience", "classification", "sha256"].every(key => entry[key] === allowed[key]);
}

async function measure(variant) {
  runs.set(variant, {pending: true});
  render();
  try {
    const challenge = makeChallenge();
    const response = await request("/api/resources/run", {method: "POST", headers: {"Content-Type": "application/json", Accept: "application/json"}, body: JSON.stringify({variant, challenge})});
    const bytes = await response.arrayBuffer();
    const data = JSON.parse(new TextDecoder().decode(bytes));
    const evidence = validateReadback(data, variant, challenge);
    const unverified = await MetaReadback.verifyBytes(bytes, response.headers.get("X-MetaBOM-Readback-Signature"));
    const run = {bytes, evidence, verdict: unverified ? null : data.verdict, unverified};
    runs.set(variant, run);
    return run;
  } catch (error) {
    runs.set(variant, {error: "Brak odczytu dla tej próby. " + error.message});
    return null;
  }
}

function observed(run) {
  if (run.unverified) return "odczyt bez weryfikacji";
  const count = run.evidence.entries.length;
  return verdicts[run.verdict] + " (wpisy: " + count + ")";
}

async function runTrial(kind) {
  if (busy || el("proba").hidden) return;
  const control = resource + "-approved";
  const variant = el("variant").value;
  const sequence = kind === "both" ? [control, variant] : [kind === "control" ? control : variant];
  if (!sequence.every(id => Object.hasOwn(fixtures, id))) return;
  busy = true;
  if (kind === "both") runs.clear();
  el("run-status").textContent = "Trwa wykonywanie prób.";
  try {
    for (const id of sequence) {
      const run = await measure(id);
      if (!run) {
        const partial = kind === "both" && id === variant;
        el("run-status").textContent = partial
          ? "Porównanie niepełne. Odczyt kontroli jest dostępny. Brakuje odczytu wariantu."
          : "Brak odczytu. " + (kind === "both" ? "Wykonanie porównania przerwano po próbie kontrolnej." : "Zobacz komunikat przy wyniku.");
        return;
      }
    }
    if (kind === "both") {
      const baseline = runs.get(control);
      const change = runs.get(variant);
      if (baseline.unverified || change.unverified) {
        el("run-status").textContent = "Otrzymano odczyty. Potwierdzenie porównania wymaga weryfikacji podpisów.";
        return;
      }
      const distinct = baseline.evidence.case !== change.evidence.case;
      const expected = distinct && matchesTrial(control, baseline) && matchesTrial(variant, change);
      el("run-status").textContent = (expected ? "Porównanie zakończone. " : "Rozbieżność w wynikach porównania. ") +
        "Kontrola — " + observed(baseline) + ". Wariant — " + observed(change) + "." +
        (distinct ? "" : " Odczyty wskazują ten sam identyfikator sprawy.");
    } else {
      const run = runs.get(sequence[0]);
      el("run-status").textContent = (run.unverified || matchesTrial(sequence[0], run) ? "" : "Rozbieżność w wyniku próby. ") +
        fixtures[sequence[0]] + " — " + observed(run) + ".";
    }
  } finally {
    busy = false;
    render();
    const heading = el(kind === "both" ? "results-title" : kind + "-heading");
    heading.focus({preventScroll: true});
    const bounds = heading.getBoundingClientRect();
    if (bounds.top < 0 || bounds.bottom + 100 > window.innerHeight) heading.scrollIntoView({block: "start"});
  }
}

function unavailable(message) {
  el("resource-alert").textContent = message;
  el("standalone").hidden = false;
}

async function init() {
  const params = new URLSearchParams(location.search);
  const linked = params.has("case");
  const caseId = params.get("case");
  const [config, catalog] = await Promise.allSettled([
    request("/api/resources").then(response => response.json()),
    linked ? incidentCatalog.load(request) : Promise.resolve(null)
  ]);
  if (linked) {
    if (catalog.status === "rejected") return unavailable("Nie udało się wczytać wskazanego przypadku.");
    const record = catalog.value.records.get(caseId);
    if (!record) return unavailable("Brak wskazanego przypadku w katalogu.");
    const back = el("back-catalog");
    back.href = "/incydenty.html?case=" + encodeURIComponent(record.id);
    back.textContent = "Wróć do opisu przypadku";
    if (incidentCatalog.guidance(record).kind !== "resource") {
      return unavailable("Dla tego przypadku nie przypisano porównania w skrzynce lub rejestrze wydań.");
    }
    linkedCase = record;
  }
  if (config.status === "rejected") throw config.reason;
  fixtures = config.value.fixtures;
  const target = linkedCase?.effect;
  if (linkedCase) {
    if (!Object.hasOwn(notes, target) || !Object.hasOwn(fixtures, target) ||
        !Object.hasOwn(fixtures, target.split("-")[0] + "-approved")) {
      return unavailable("Serwer nie udostępnia obecnie obu prób powiązanych z tym przypadkiem.");
    }
    el("case-context").hidden = false;
    el("case-title").textContent = linkedCase.title;
    el("case-limit").textContent = incidentCatalog.guidance(linkedCase).note;
  }
  chooseResource(target ? target.split("-")[0] : "outbox", target);
  for (const id of ["proba", "wyniki", "trial-nav"]) el(id).hidden = false;
}

document.querySelectorAll('input[name="resource"]').forEach(input => input.addEventListener("change", () => chooseResource(input.value)));
el("variant").addEventListener("change", clearResults);
el("restore-case").addEventListener("click", () => chooseResource(linkedCase.effect.split("-")[0], linkedCase.effect));
el("run-control").addEventListener("click", () => runTrial("control"));
el("run-variant").addEventListener("click", () => runTrial("variant"));
el("run-both").addEventListener("click", () => runTrial("both"));
init().catch(error => { el("resource-alert").textContent = "Nie udało się wczytać prób zasobów. " + error.message; });
