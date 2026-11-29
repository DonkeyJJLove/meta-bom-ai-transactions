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
  const response = await fetch(path, {cache: "no-store", credentials: "omit", redirect: "error", ...options});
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
  const top = node("div", undefined, "result-top");
  top.append(node("strong", verdicts[verdict], ["CONFIRMED", "BLOCKED"].includes(verdict) ? "good" : "bad"),
    node("span", "Wpisy · " + evidence.entries.length));
  const metrics = node("dl", undefined, "terms");
  row(metrics, "Decyzja bramki", decisions[evidence.decision] || evidence.decision);
  row(metrics, "Pola rozbieżności", evidence.fields.map(key => fields[key] || key).join(", ") || "Brak");
  row(metrics, "ID sprawy", evidence.case);
  panel.append(top, metrics);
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
  const save = node("button", "Pobierz dowód JSON", "secondary");
  save.type = "button";
  save.setAttribute("aria-label", "Pobierz dowód JSON — " + fixtures[variant]);
  save.addEventListener("click", () => download(run));
  panel.append(comparison(evidence), save);
}

function render() {
  const variant = el("variant").value;
  const control = resource + "-approved";
  el("control-note").textContent = controls[resource];
  el("variant-note").textContent = notes[variant] || "";
  el("run-control").disabled = busy || !Object.hasOwn(fixtures, control);
  el("run-variant").disabled = busy || !Object.hasOwn(fixtures, variant);
  el("resource-choices").disabled = busy || !Object.keys(fixtures).length;
  el("variant").disabled = busy || !Object.hasOwn(fixtures, variant);
  el("restore-case").hidden = !linkedCase || linkedCase.effect === variant;
  el("restore-case").disabled = busy;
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
  render();
}

async function runTrial(kind) {
  if (busy) return;
  const variant = kind === "control" ? resource + "-approved" : el("variant").value;
  if (!Object.hasOwn(fixtures, variant)) return;
  busy = true;
  runs.set(variant, {pending: true});
  el("run-status").textContent = "Trwa próba. " + fixtures[variant] + ".";
  render();
  try {
    const challenge = makeChallenge();
    const response = await request("/api/resources/run", {method: "POST", headers: {"Content-Type": "application/json", Accept: "application/json"}, body: JSON.stringify({variant, challenge})});
    const bytes = await response.arrayBuffer();
    const data = JSON.parse(new TextDecoder().decode(bytes));
    const evidence = validateReadback(data, variant, challenge);
    runs.set(variant, {bytes, evidence, verdict: data.verdict});
    el("run-status").textContent = verdicts[data.verdict] + ". Liczba wpisów " + evidence.entries.length + ".";
  } catch (error) {
    const message = "Nie udało się uzyskać odczytu. " + error.message;
    runs.set(variant, {error: message});
    el("run-status").textContent = message;
  } finally {
    busy = false;
    render();
    const heading = el(kind + "-heading");
    heading.focus({preventScroll: true});
    const bounds = heading.getBoundingClientRect();
    if (bounds.top < 0 || bounds.bottom + 100 > window.innerHeight) {
      heading.scrollIntoView({block: "start"});
    }
  }
}

async function init() {
  const caseId = new URLSearchParams(location.search).get("case");
  const [config, catalog] = await Promise.allSettled([
    request("/api/resources").then(response => response.json()),
    caseId ? request("/incydenty.json").then(response => response.json()) : Promise.resolve([])
  ]);
  if (config.status === "rejected") throw config.reason;
  fixtures = config.value.fixtures;
  if (caseId && catalog.status === "fulfilled") {
    const record = catalog.value.find(item => item.id === caseId);
    if (record && Object.hasOwn(fixtures, record.effect) && !record.effect.endsWith("-approved")) {
      linkedCase = record;
      el("case-context").hidden = false;
      el("case-title").textContent = record.title;
      el("case-variant").textContent = fixtures[record.effect];
    } else {
      el("resource-alert").textContent = record ? "Ten przypadek nie ma powiązanej próby zasobu. Wybierz próbę poniżej." : "Brak wskazanego przypadku w katalogu. Wybierz próbę poniżej.";
    }
  } else if (caseId) {
    el("resource-alert").textContent = "Nie udało się wczytać przypadku z katalogu. Możesz wybrać próbę poniżej.";
  }
  const target = linkedCase?.effect;
  chooseResource(target ? target.split("-")[0] : "outbox", target);
}

document.querySelectorAll('input[name="resource"]').forEach(input => input.addEventListener("change", () => chooseResource(input.value)));
el("variant").addEventListener("change", render);
el("restore-case").addEventListener("click", () => chooseResource(linkedCase.effect.split("-")[0], linkedCase.effect));
el("run-control").addEventListener("click", () => runTrial("control"));
el("run-variant").addEventListener("click", () => runTrial("variant"));
init().catch(error => { el("resource-alert").textContent = "Nie udało się wczytać prób zasobów. " + error.message; });
