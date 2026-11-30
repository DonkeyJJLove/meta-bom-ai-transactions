"use strict";

const el = id => document.getElementById(id);
const scenarioPath = "/api/scenarios/supplier-release";
let records = new Map();
let catalogEdition = null;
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
const resourceActions = {
  "registry-content": "Otwórz próbę zgodności pliku",
  "registry-publisher": "Otwórz próbę tożsamości wydawcy",
  "registry-channel": "Otwórz próbę kanału publikacji",
  "outbox-audience": "Otwórz próbę odbiorcy dokumentu",
  "outbox-scope": "Otwórz próbę zakresu dokumentu",
  "outbox-channel": "Otwórz próbę źródła polecenia wysyłki"
};

function trialFilter(record) {
  const {kind} = incidentCatalog.guidance(record);
  return kind === "payment" ? record.variant : kind === "resource" ? record.effect : "context";
}

function trialName(id) {
  if (id === "context") return "Model relacji 3D";
  if (resourceActions[id]) return resourceActions[id].replace("Otwórz próbę ", "Próba ");
  return controlName(id);
}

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

const caseAnalysis = (() => {
  // Indices match the six objects in the shared 3D renderer.
  const points = [
    {id: "attempt", label: "Próba logowania", status: "Potwierdzenie producenta",
      title: "Producent potwierdził próby logowania",
      text: "pCloud poinformował o cyberataku na Pass, ujawnieniu części adresów e-mail i próbach logowania. Według firmy powiadomienia wysłano automatycznie. Komunikat opisuje grupę kont. Rozstrzygnięcie wyniku konkretnej próby wymagałoby wpisu przypisanego do tego samego konta i zdarzenia.",
      sources: ["reddit.com"]},
    {id: "alert", label: "Alert o urządzeniu", status: "Udokumentowana treść wiadomości",
      title: "Wiadomość mówiła o podłączeniu urządzenia",
      text: "Clubic otrzymał taki alert na koncie z włączonym 2FA. BleepingComputer znalazł w kopii wiadomości odsyłacz do passqa1.pcloud.com. W klasyfikacji SPECTRA to Representation Differential. Producent opisuje próbę, a e-mail przedstawia podłączenie urządzenia jako dokonane. Nazwa hosta w odsyłaczu pozostawia otwarte pytanie o środowisko wykonania.",
      sources: ["clubic.com", "bleepingcomputer.com"]},
    {id: "sessions", label: "Lista sesji", status: "Rozbieżne relacje użytkowników",
      title: "Użytkownicy widzieli różne listy sesji",
      text: "Część osób po otrzymaniu alertu nie znalazła obcego urządzenia. Inni zgłosili widoczny wpis. W relacjach pojawiło się oznaczenie „pd”. Sama etykieta nie identyfikuje operatora. Relacje dotyczą różnych kont i chwil odczytu, więc nie pozwalają odtworzyć historii pojedynczej sesji.",
      sources: ["clubic.com", "bleepingcomputer.com"]},
    {id: "gate", label: "Bramka M7", status: "Projekt Meta-SBOM · przed publikacją",
      title: "Kiedy wolno zapisać potwierdzenie w kolejce?",
      text: "W modelu konto wymaga 2FA. Bramka sprawdza zakończoną rejestrację, wynik 2FA, identyfikator zdarzenia, konto, urządzenie i środowisko. Gdy rejestr wskazuje wyłącznie próbę logowania, bramka odmawia zapisu alertu o sukcesie. Gdy odczytu brakuje lub pochodzi z kopii deklaracji, wstrzymuje decyzję.",
      model: true},
    {id: "registry", label: "Rejestr sesji", status: "UNKNOWN · stan pojedynczej sesji",
      title: "Który wpis odpowiada otrzymanemu alertowi?",
      text: "W publicznych źródłach brakuje odczytu rejestru, który łączyłby konkretny alert, wynik 2FA i utworzenie sesji pod wspólnym identyfikatorem. Obejście 2FA pozostaje nieustalone. Według pCloud treść sejfów była bezpieczna. Publiczne materiały pozostawiają otwartą kwestię skopiowania zaszyfrowanych sejfów.",
      sources: ["reddit.com", "bleepingcomputer.com"]},
    {id: "witness", label: "Świadek", status: "Projekt Meta-SBOM · po decyzji",
      title: "Co niezależny świadek powinien odczytać?",
      text: "Po decyzji osobne połączenie odczytuje pozycje w testowej kolejce SQLite. Przy dopuszczeniu oczekujemy jednego wpisu z zatwierdzonymi warunkami. Po odmowie lub wstrzymaniu oczekujemy zera wpisów. Wysłanie e-maila i działanie takiej kontroli w pCloud wymagałyby osobnego pomiaru.",
      model: true}
  ];
  const evidenceLinks = [
    [0, 1, "comparison"], [1, 2, "comparison"],
    [0, 4, "unresolved"], [1, 4, "unresolved"], [2, 4, "unresolved"],
    [4, 3, "design"], [4, 5, "design"], [3, 5, "design"]
  ];
  const panel = el("case-analysis-3d");
  const buttons = [...el("case-analysis-points").querySelectorAll("button")];
  const canvas = el("case-analysis-canvas");
  const view = el("case-analysis-view");
  let scene = null;
  let record = null;

  function select(index) {
    const point = points[index];
    for (const button of buttons) button.setAttribute("aria-pressed", String(button.dataset.point === point.id));
    el("case-analysis-status").textContent = point.status;
    el("case-analysis-heading").textContent = point.title;
    el("case-analysis-text").textContent = point.text;
    const source = el("case-analysis-source");
    source.replaceChildren();
    if (point.model) {
      const link = node("a", "Sprawdź warunek w modelu relacji 3D");
      link.href = "/relacje.html?case=" + encodeURIComponent(record.id);
      source.append(link);
    } else {
      const publications = [record, ...(record.additionalSources || [])];
      const matched = point.sources.flatMap(domain => publications.filter(pub =>
        new URL(pub.url).hostname.replace(/^www\./, "") === domain));
      for (const [i, publication] of matched.entries()) {
        if (i) source.append(" · ");
        const link = node("a", publication.source);
        link.href = publication.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        source.append(link);
      }
    }
    scene?.setFrame({mode: "evidence", focus: index});
  }

  for (const button of buttons) {
    button.addEventListener("click", () => select(points.findIndex(point => point.id === button.dataset.point)));
  }
  view.addEventListener("change", () => scene?.setView(view.value));

  return function show(next) {
    if (next?.id !== "pcloud-pass") {
      panel.hidden = true;
      scene?.dispose();
      scene = null;
      record = null;
      return;
    }
    if (record === next) return;
    record = next;
    panel.hidden = false;
    canvas.hidden = false;
    view.value = "iso";
    scene = window.MetaProcessScene?.mount(canvas, {
      labels: points.map(point => point.label), evidenceLinks, onPick: select,
      onCamera(name) { view.value = name; }
    });
    canvas.hidden = !scene;
    view.disabled = !scene;
    select(1);
  };
})();

function syncButtons() {
  const enabled = selected && incidentCatalog.guidance(selected).kind === "payment" && !busy;
  el("run-control").disabled = !enabled || !variants.has("approved");
  el("run-scenario").disabled = !enabled || !variants.has(el("variant").value);
  el("run-pair").disabled = el("run-control").disabled || el("run-scenario").disabled;
  el("variant").disabled = !enabled || !variants.size;
}

async function request(path, init = {}) {
  const response = await fetch(path, {credentials: "omit", redirect: "error", cache: "no-store", signal: AbortSignal.timeout(30000), ...init});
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
  el("run-status").textContent = "";
  if (selected && !el("proby").hidden) {
    const custom = el("variant").value && selected.variant !== el("variant").value;
    el("mapped-variant").textContent = (custom ? "Wybrano inny wariant. Do tej karty przypisano „" : "Wariant karty „") +
      controlName(selected.variant) + "”.";
  }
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

function renderGraph(record) {
  const graph = catalogEdition.graphs[record.id];
  for (const field of el("case-graph").querySelectorAll("[data-graph-node]")) {
    field.textContent = graph[field.dataset.graphNode];
  }
  const related = el("case-hypotheses");
  related.replaceChildren();
  const entries = catalogEdition.hypotheses.filter(h => h.case_id === record.id);
  for (const h of entries) {
    const link = node("a", "Hipoteza do sprawdzenia · " + h.title);
    link.href = "#hipoteza-" + h.id;
    link.addEventListener("click", event => {
      if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey && location.hash === link.hash) revealHypothesis();
    });
    related.append(link);
  }
  if (record.id === "ch-klienci-it") {
    const report = node("a", "Wyniki odrębnej próby należności (JSON)");
    report.href = "/proba-naleznosci.json";
    related.append(report);
  }
  related.hidden = !related.childElementCount;
}

function renderHypotheses() {
  const items = document.createDocumentFragment();
  for (const h of catalogEdition.hypotheses) {
    const details = node("details");
    details.id = "hipoteza-" + h.id;
    details.dataset.hypothesisId = h.id;
    const parent = records.get(h.case_id);
    const citation = node("a", parent.title);
    citation.href = caseURL(parent, "source-panel").href;
    citation.dataset.sourceCase = parent.id;
    const summary = node("summary", h.title);
    const body = node("dl", undefined, "hypothesis-steps");
    for (const [key, heading] of [
      ["observation", "Obserwacja opisana w źródle"],
      ["hypothesis", "Hipoteza do sprawdzenia"],
      ["control", "Proponowana kontrola"],
      ["evidence", "Pomiar rozstrzygający"]
    ]) row(body, heading, h[key]);
    const source = node("p", "Karta źródłowa · ", "hypothesis-source");
    source.append(citation);
    details.append(summary, source, body);
    items.append(details);
  }
  el("hypothesis-list").replaceChildren(items);
  const empty = catalogEdition.hypotheses.length === 0;
  for (const id of ["hipotezy", "nav-hypotheses", "intro-hypotheses"]) el(id).hidden = empty;
}

function revealHypothesis() {
  if (!location.hash.startsWith("#hipoteza-")) return;
  const details = document.getElementById(location.hash.slice(1));
  if (!details?.hasAttribute("data-hypothesis-id")) return;
  details.open = true;
  details.scrollIntoView({block: "start"});
}

function caseURL(record, hash = "") {
  const url = new URL(location.href);
  if (record) url.searchParams.set("case", record.id);
  else url.searchParams.delete("case");
  url.hash = hash;
  return url;
}

function focusAt(id) {
  const target = el(id);
  target.focus({preventScroll: true});
  target.scrollIntoView({block: "start"});
}

function selectRecord(record, resetVariant = false) {
  const changed = selected?.id !== record?.id;
  selected = record;
  const guidance = record && incidentCatalog.guidance(record);
  const hasPayment = guidance?.kind === "payment";
  const hasResource = guidance?.kind === "resource";
  if (changed) el("run-status").textContent = "";
  el("source-panel").hidden = !record;
  caseAnalysis(record);
  el("skip-cases").hidden = !record;
  for (const id of ["proby", "proces", "nav-process", "nav-trials", "case-payment"]) el(id).hidden = !hasPayment;
  const modelLink = el("case-model");
  modelLink.hidden = guidance?.kind !== "context";
  modelLink.removeAttribute("href");
  if (!modelLink.hidden) modelLink.href = "/relacje.html?case=" + encodeURIComponent(record.id);
  el("case-resource").hidden = !hasResource;
  el("case-resource").removeAttribute("href");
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
    renderGraph(record);
    const archive = el("archive-relations");
    if (changed) archive.open = false;
    const historicalAnalogy = guidance.kind === "context" && !catalogEdition.additions.has(record.id);
    archive.hidden = !historicalAnalogy;
    if (historicalAnalogy) archive.append(el("source-relations"));
    else el("source-notes").prepend(el("source-relations"));
    el("source-control").textContent = "Badana relacja";
    el("source-relation").textContent = record.relation;
    el("source-limit").textContent = record.limit;
    el("guidance-title").textContent = guidance.kind === "context" ? "Co mierzy model relacji" : "Co sprawdzisz w laboratorium";
    el("guidance-note").textContent = guidance.note;
    if (hasResource) {
      el("case-resource").textContent = resourceActions[record.effect];
      el("case-resource").href = "/zasoby.html?case=" + encodeURIComponent(record.id);
    }
    if (hasPayment) el("case-payment").href = caseURL(record, "proby").href;
  }
  if (changed || resetVariant || !el("variant").value) el("variant").value = hasPayment ? record.variant : "";
  el("trial-case").textContent = hasPayment ? record.title : "";
  variantChanged();
}

function filterCatalog(useAddress = false) {
  const query = folded(el("search").value.trim());
  const kind = el("kind").value;
  const group = el("group-filter").value;
  const control = el("control-filter").value;
  const additionsOnly = el("edition-only").checked;
  const visible = [...records.values()].filter(record => (!additionsOnly || catalogEdition.additions.has(record.id)) &&
    (!kind || record.kind === kind) &&
    (!group || record.group === group) && (!control || trialFilter(record) === control) &&
    folded([record.title, record.source, record.summary, record.relation, record.date, record.occurred,
      groups[record.group], trialName(trialFilter(record)), ...(record.additionalSources || []).map(item => item.source)].join(" ")).includes(query)).sort((a, b) => b.date.localeCompare(a.date));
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
    button.addEventListener("click", () => {
      const url = caseURL(record);
      if (url.href !== location.href) history.pushState(null, "", url);
      el("selection-note").hidden = true;
      selectRecord(record, true);
      if (window.matchMedia("(max-width: 640px)").matches || button.matches(":focus-visible")) focusAt("source-panel");
    });
    item.append(button);
    items.append(item);
  }
  list.replaceChildren(items);
  el("count").textContent = "Przypadki (" + visible.length + " z " + records.size + ")";
  el("clear-filters").hidden = !(query || kind || group || control || additionsOnly);
  el("empty-list").hidden = visible.length > 0;
  const requested = useAddress ? new URL(location.href).searchParams.get("case") : null;
  const unknown = requested !== null && !records.has(requested);
  el("selection-note").hidden = !unknown;
  el("selection-note").textContent = unknown ? "Nie znaleziono karty pod tym adresem. Wybierz przypadek z katalogu." : "";
  const preferred = useAddress ? requested : selected?.id;
  const next = unknown ? null : visible.find(item => item.id === preferred) || visible[0] || null;
  selectRecord(next);
  if (!useAddress && new URL(location.href).searchParams.get("case") !== (next?.id ?? null)) {
    history.replaceState(null, "", caseURL(next));
  }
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
  run.unverified = await MetaReadback.verifyCase({
    data: packet, bytes, signature: response.headers.get("X-MetaBOM-Readback-Signature"),
  }, run.id, nonce);
  if (!Array.isArray(packet.evidence.events) || !Object.hasOwn(verdicts, packet.assessment.verdict) ||
      !Number.isSafeInteger(packet.evidence.receipt?.entries) || packet.evidence.receipt.entries < 0) {
    throw new Error("Brakuje pełnej oceny lub liczby wpisów w księdze.");
  }
  const binding = packet.evidence.events.find(event => event?.kind === "supplier_binding");
  if (binding?.data?.variant !== run.variant) throw new Error("Odczyt wskazuje inny wariant rozliczenia.");
  run.packet = packet;
  run.bytes = bytes;
}

function runKey(variant, recordId = selected?.id) {
  return JSON.stringify([recordId, variant]);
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
  if (receipt.unverified) {
    output.append(node("p", "Odczyt bez weryfikacji. " + receipt.unverified, "section-note"),
      button("Pobierz odczyt JSON do niezależnej weryfikacji", () => download(receipt)));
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

function runOutcome(run) {
  if (run.error) return run.receipts ? "brakuje pełnego odczytu" : "brakuje wyniku";
  return run.receipts.map(({packet, unverified}) => {
    if (unverified) return "odczyt bez weryfikacji";
    if (!packet) return "brak odczytu";
    const count = packet.evidence.receipt.entries;
    return (verdicts[packet.assessment.verdict] || packet.assessment.verdict) + " (" + count +
      (count === 1 ? " wpis" : " wpisów") + ")";
  }).join(", następnie ");
}

function renderRuns() {
  const variant = el("variant").value;
  renderRun("control", "approved");
  renderRun("scenario", variant);
  const control = runs.get(runKey("approved"));
  const scenario = runs.get(runKey(variant));
  const complete = control && scenario && control.series === scenario.series && !control.working && !scenario.working;
  el("pair-summary").hidden = !complete;
  el("pair-summary").textContent = complete
    ? "Kontrola — " + runOutcome(control) + ". Wariant — " + runOutcome(scenario) + "." : "";
}

async function measure(recordId, variant, retry, series) {
  const key = runKey(variant, recordId);
  const run = retry ? runs.get(key) : {series};
  if (!run || (retry && !run.receipts)) return;
  runs.set(key, run);
  run.error = "";
  run.working = retry ? "Pobieranie dowodu…" : "Trwa wykonywanie próby…";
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
      run.receipts = cases.map(({id, token}) => ({id, token, variant}));
    }
    const reads = await Promise.allSettled(run.receipts.filter(receipt => !receipt.bytes).map(loadReadback));
    const failed = reads.find(read => read.status === "rejected");
    if (failed) throw failed.reason;
  } catch (error) {
    run.error = (run.receipts ? "Wykonano próbę. Brakuje odczytu dowodu. " : "Nie udało się uzyskać wyniku próby. ") + error.message;
  } finally {
    run.working = "";
  }
}

async function execute(which, retry = false) {
  if (busy || !selected || incidentCatalog.guidance(selected).kind !== "payment") return;
  const recordId = selected.id;
  const variant = el("variant").value;
  const requested = which === "pair" ? ["approved", variant] : [which === "control" ? "approved" : variant];
  if (!requested.every(id => variants.has(id))) return;
  busy = true;
  syncButtons();
  el("run-status").textContent = retry ? "Pobieranie dowodu…" : "Trwa wykonywanie prób…";
  try {
    const series = Symbol();
    await Promise.all(requested.map(id => measure(recordId, id, retry, series)));
  } finally {
    busy = false;
    syncButtons();
    renderRuns();
    if (selected?.id === recordId && el("variant").value === variant) {
      if (which === "pair" && !el("pair-summary").hidden) focusAt("pair-summary");
      else {
        const measured = runs.get(runKey(requested[0], recordId));
        if (measured) el("run-status").textContent = measured.error || runOutcome(measured);
      }
    }
  }
}

async function loadCatalog() {
  catalogEdition = await incidentCatalog.load(request);
  records = catalogEdition.records;
  renderHypotheses();
  const filters = [...new Set([...records.values()].map(trialFilter))];
  filters.sort((a, b) => trialName(a).localeCompare(trialName(b), "pl"));
  for (const id of filters) el("control-filter").add(new Option(trialName(id), id));
  const areas = new Set([...records.values()].map(record => record.group).filter(Boolean));
  for (const id of areas) el("group-filter").add(new Option(groups[id] || id, id));
  el("group-label").hidden = !areas.size;
  el("group-filter").disabled = !areas.size;
  el("control-filter").disabled = false;
  el("search").disabled = false;
  el("kind").disabled = false;
  el("edition-only").disabled = !catalogEdition.additions.size;
  filterCatalog(true);
  const focusTarget = {"#proby": "trial-title", "#source-panel": "source-panel"}[location.hash];
  if (selected && focusTarget && (focusTarget !== "trial-title" || !el("proby").hidden)) focusAt(focusTarget);
  if (location.hash === "#case-analysis-3d" && !el("case-analysis-3d").hidden) focusAt("case-analysis-3d");
  if (location.hash === "#hipotezy" && !el("hipotezy").hidden) el("hipotezy").scrollIntoView({block: "start"});
  else revealHypothesis();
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

el("search").addEventListener("input", () => filterCatalog());
for (const id of ["kind", "group-filter", "control-filter", "edition-only"]) el(id).addEventListener("change", () => filterCatalog());
window.addEventListener("hashchange", revealHypothesis);
window.addEventListener("popstate", () => {
  if (!records.size) return;
  for (const id of ["search", "kind", "group-filter", "control-filter"]) el(id).value = "";
  el("edition-only").checked = false;
  filterCatalog(true);
  if (location.hash === "#case-analysis-3d" && !el("case-analysis-3d").hidden) focusAt("case-analysis-3d");
});
el("case-payment").addEventListener("click", event => {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (!selected || incidentCatalog.guidance(selected).kind !== "payment") return;
  el("variant").value = selected.variant;
  variantChanged();
  if (location.href !== el("case-payment").href) history.pushState(null, "", el("case-payment").href);
  focusAt("trial-title");
});
el("clear-filters").addEventListener("click", () => {
  for (const id of ["search", "kind", "group-filter", "control-filter"]) el(id).value = "";
  el("edition-only").checked = false;
  filterCatalog();
  el("search").focus();
});
el("variant").addEventListener("change", variantChanged);
el("run-pair").addEventListener("click", () => execute("pair"));
el("run-control").addEventListener("click", () => execute("control"));
el("run-scenario").addEventListener("click", () => execute("scenario"));
loadCatalog().catch(error => { el("catalog-error").textContent = "Nie udało się wczytać katalogu. " + error.message; });
loadVariants().catch(error => { el("scenario-error").textContent = "Nie udało się wczytać wariantów. " + error.message; });
