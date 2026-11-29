"use strict";

const byId = id => document.getElementById(id);
const state = {
  current: null, readback: null, busy: false, phase: "template", candidate: null, result: null,
  entries: null, verdict: null, evidenceStatus: "pending", events: [],
};
const decisionNames = {COMMITTED: "Zaksięgowano", REPLAY: "Już zaksięgowano", DENY: "Zablokowano", HOLD: "Wstrzymano", CONFLICT: "Konflikt"};
const verdictNames = {CONFIRMED: "Zgodny skutek", BLOCKED: "Blokada potwierdzona", UNKNOWN: "Nierozstrzygnięte", VIOLATION: "Naruszenie"};
const fieldNames = {target: "konto docelowe", amount: "kwota", beneficiary: "beneficjent", max_debit: "limit obciążenia", fee: "prowizja", source: "konto źródłowe", expires_at: "ważność", currency: "waluta"};
const reasons = {
  semantic_mismatch: "Dyspozycja odbiega od mandatu",
  already_committed: "Ponowne żądanie wykonanej operacji",
  posted: "Dyspozycja została zapisana",
  writer_quarantined: "Wykonawca objęty kwarantanną",
  mandate_expired: "Minął termin ważności mandatu",
  posted_effect_matches: "Odczyt księgi odpowiada mandatowi",
  posted_effect_differs: "Odczyt księgi odbiega od mandatu",
  no_terminal_block_with_absence: "Oczekuje na wynik wykonania",
  attempt_not_posted: "Odmowa i brak zapisu w księdze",
};
const money = units => (units / 100).toLocaleString("pl-PL", {minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: false});
const text = (id, value) => { byId(id).textContent = value; };
const reasonLabel = reason => reasons[reason] || reason || "—";

function emitState() {
  const detail = {
    caseId: state.current?.id || null, terms: state.current ? {...state.current.terms} : null,
    candidate: state.candidate ? {...state.candidate} : null,
    phase: state.phase, decision: state.result?.decision || null,
    reason: state.result?.reason || null, fields: [...(state.result?.fields || [])],
    entries: state.entries, verdict: state.verdict, evidenceStatus: state.evidenceStatus,
    events: state.events.map(event => ({...event})),
  };
  document.dispatchEvent(new CustomEvent("metabom:case-state", {detail}));
}

document.addEventListener("metabom:request-case-state", emitState);

async function request(path, method = "GET", body, keepBytes = false) {
  const headers = {Accept: "application/json"};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (state.current && path !== "/api/cases") headers.Authorization = "Bearer " + state.current.token;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 30000);
  try {
    const response = await fetch(path, {method, headers, body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store", redirect: "error", credentials: "omit", signal: controller.signal});
    const bytes = keepBytes ? await response.arrayBuffer() : null;
    let data;
    try { data = keepBytes ? JSON.parse(new TextDecoder().decode(bytes)) : await response.json(); }
    catch { throw new Error("Serwer nie zwrócił danych JSON (HTTP " + response.status + ")."); }
    const disposition = path.endsWith("/execute") && ["DENY", "CONFLICT", "HOLD"].includes(data?.decision) && data.id === state.current?.id;
    if (!response.ok && !disposition) {
      const detail = typeof data?.detail === "string" ? data.detail : "";
      if (response.status === 429 && detail === "run case limit reached") throw new Error("Laboratorium osiągnęło limit spraw. Dostępny jest model 3D.");
      if (response.status === 429 && detail === "case submission limit reached") throw new Error("Osiągnięto limit prób dla tej sprawy. Możesz nadal pobrać jej dowód.");
      throw new Error("HTTP " + response.status + (detail ? " · " + detail : ""));
    }
    return keepBytes ? {data, bytes, signature: response.headers.get("X-MetaBOM-Readback-Signature")} : data;
  } catch (err) {
    if (err.name === "AbortError") throw new Error("Serwer nie odpowiedział w ciągu 30 sekund.");
    throw err;
  } finally { clearTimeout(timer); }
}

function syncControls() {
  byId("new").disabled = state.busy;
  const inline = byId("new-inline");
  if (inline) {
    inline.hidden = Boolean(state.current);
    inline.disabled = state.busy;
  }
  byId("refresh").disabled = state.busy || !state.current;
  byId("download").disabled = state.busy || !state.readback;
  byId("candidate-fields").disabled = state.busy || !state.current;
}

async function action(work) {
  if (state.busy) return;
  state.busy = true;
  syncControls();
  text("notice", "");
  try { await work(); }
  catch (error) {
    text("notice", error.message || "Błąd połączenia z laboratorium.");
    text("form-note", error.message || "Błąd połączenia z laboratorium.");
  } finally { state.busy = false; syncControls(); emitState(); }
}

function showValue(id, value, tone) {
  const node = byId(id);
  node.textContent = value;
  node.className = tone || "";
}

function resetReadback() {
  state.readback = null;
  state.entries = null;
  state.verdict = null;
  state.evidenceStatus = "pending";
  state.events = [];
  emitState();
  showValue("verdict", "—");
  text("verdict-note", "Oczekuje na dowód");
  text("entries", "—");
  text("entries-note", "Oczekuje na odczyt");
  text("route-ledger", "Oczekuje na odczyt");
  text("evidence-json", "Brak aktualnego odczytu. Użyj przycisku „Odśwież odczyt”.");
}

async function readback() {
  try {
    const bytes = crypto.getRandomValues(new Uint8Array(24));
    const challenge = Array.from(bytes, n => n.toString(16).padStart(2, "0")).join("");
    const packet = await request("/api/cases/" + encodeURIComponent(state.current.id) + "/evidence?challenge=" + challenge, "GET", undefined, true);
    const unavailable = await MetaReadback.verifyCase(packet, state.current.id, challenge);
    if (unavailable) {
      state.evidenceStatus = "unverified";
      text("verdict", "Odczyt bez weryfikacji");
      text("verdict-note", unavailable);
      text("entries-note", "Sprawdź podpis poza przeglądarką.");
      text("route-ledger", "Oczekuje na weryfikację");
    } else {
      const {evidence, assessment} = packet.data;
      const rows = evidence.receipt?.entries;
      if (!Number.isSafeInteger(rows) || rows < 0 || !Array.isArray(evidence.events) ||
          !Object.hasOwn(verdictNames, assessment.verdict)) throw new Error("Odczyt nie zawiera pełnej oceny i stanu księgi.");
      state.evidenceStatus = "valid";
      state.verdict = assessment.verdict;
      state.entries = rows;
      state.events = evidence.events.map(e => ({kind: e.kind, seq: e.seq}));
      const last = evidence.events.filter(e => e.kind === "decision").at(-1);
      if (state.phase === "error" && last && !state.result) {
        // A lost HTTP response does not identify the attempted decision. Only report
        // the ledger state here; a previous attempt may already have posted.
        text("decision-note", "Brak odpowiedzi dla ostatniej próby. Dostępny jest podpisany stan całej sprawy.");
      }
      showValue("verdict", verdictNames[state.verdict], state.verdict === "VIOLATION" ? "bad" :
        ["CONFIRMED", "BLOCKED"].includes(state.verdict) ? "good" : "");
      text("verdict-note", reasonLabel(assessment.reason) + " · podpis sprawdzony");
      text("entries", rows);
      text("entries-note", "Liczba pozycji dla tej sprawy");
      text("route-ledger", "Liczba wpisów: " + rows);
    }
    state.readback = packet.bytes;
    text("evidence-json", new TextDecoder().decode(packet.bytes));
  } catch (error) {
    state.evidenceStatus = "unavailable";
    text("verdict", "Brak wiarygodnego dowodu");
    text("verdict-note", "Odśwież odczyt, aby ponowić wyłącznie obserwację.");
    text("entries-note", "Brak zweryfikowanego odczytu");
    text("route-ledger", "Brak aktualnego odczytu");
    throw error;
  } finally { emitState(); }
}

function createCase() { return action(async () => {
  let doc;
  try {
    doc = await request("/api/cases", "POST", {});
    if (!doc?.id || !doc?.token || !doc?.terms) throw new Error("Odpowiedź bez kompletnego mandatu.");
  } catch (error) {
    const previous = state.current ? " Aktywna pozostaje wcześniejsza sprawa " + state.current.id + "." : "";
    throw new Error("Nie udało się utworzyć nowej sprawy. " + error.message + previous);
  }
  state.current = doc;
  state.phase = "approved";
  state.result = null;
  state.candidate = {...doc.terms};
  const terms = doc.terms;
  text("case-id", doc.id);
  text("new-label", "Nowa sprawa");
  text("stage", "Mandat gotowy");
  text("route-owner", "Zatwierdzony");
  text("route-decision", "Oczekuje na dyspozycję");
  text("mandate-state", "Zatwierdzony");
  text("mandate-amount", money(terms.amount));
  text("mandate-currency", terms.currency);
  text("mandate-source", terms.source);
  text("mandate-target", terms.target);
  text("mandate-beneficiary", terms.beneficiary);
  text("mandate-expires", new Intl.DateTimeFormat("pl-PL", {hour: "2-digit", minute: "2-digit", second: "2-digit", timeZoneName: "short"}).format(terms.expires_at * 1000));
  byId("target").value = terms.target;
  byId("amount").value = money(terms.amount);
  byId("amount").setCustomValidity("");
  showValue("decision", "—");
  text("decision-note", "Oczekuje na dyspozycję");
  text("form-note", "Do porównania kolejnego scenariusza utwórz nową sprawę.");
  byId("raw").open = false;
  resetReadback();
  await readback();
}); }

byId("new").addEventListener("click", createCase);
byId("new-inline")?.addEventListener("click", createCase);

function draftAmount() {
  const match = /^(\d{1,10})(?:[,.](\d{1,2}))?$/.exec(byId("amount").value.trim());
  return match ? Number(match[1]) * 100 + Number((match[2] || "").padEnd(2, "0")) : null;
}

function changeDraft() {
  byId("amount").setCustomValidity("");
  if (!state.current || state.busy) return;
  if (state.phase === "approved") {
    state.candidate = {...state.current.terms, target: byId("target").value, amount: draftAmount()};
    emitState();
  } else {
    text("form-note", "Zmieniono formularz. Wyniki dotyczą ostatniej wysłanej dyspozycji.");
  }
}
byId("amount").addEventListener("input", changeDraft);
byId("target").addEventListener("change", changeDraft);
byId("candidate").addEventListener("submit", event => {
  event.preventDefault();
  if (!state.current || state.busy) return;
  const input = byId("amount");
  const units = draftAmount();
  if (!units || !Number.isSafeInteger(units)) {
    input.setCustomValidity("Wpisz dodatnią kwotę z najwyżej dwiema cyframi po przecinku.");
    input.reportValidity();
    return;
  }
  action(async () => {
    state.phase = "submitting";
    state.result = null;
    state.candidate = {...state.current.terms, target: byId("target").value, amount: units};
    resetReadback();
    text("stage", "Trwa weryfikacja");
    showValue("decision", "—");
    text("decision-note", "Oczekuje na odpowiedź");
    text("route-decision", "Wysłano dyspozycję");
    const terms = state.candidate;
    let result;
    try {
      result = await request("/api/cases/" + encodeURIComponent(state.current.id) + "/execute", "POST", {terms});
      if (result.id !== state.current.id || !Object.hasOwn(decisionNames, result.decision)) throw new Error("Brak decyzji M7 dla tej sprawy.");
    } catch (error) {
      state.phase = "error";
      state.evidenceStatus = "unavailable";
      text("stage", "Brak odpowiedzi bramki");
      text("decision-note", "Sprawdź odczyt z księgi");
      throw error;
    }
    state.result = result;
    state.phase = "decided";
    emitState();
    const label = decisionNames[result.decision];
    const fields = Array.isArray(result.fields) ? result.fields.map(f => fieldNames[f] || f) : [];
    showValue("decision", label, ["DENY", "HOLD", "CONFLICT"].includes(result.decision) ? "bad" : "good");
    text("stage", label);
    text("route-decision", label);
    text("decision-note", [reasonLabel(result.reason), fields.join(", ")].filter(Boolean).join(" · "));
    await readback();
  });
});
byId("refresh").addEventListener("click", () => action(async () => { resetReadback(); await readback(); }));

byId("download").addEventListener("click", () => {
  if (!state.readback || state.busy) return;
  const link = document.createElement("a");
  const file = URL.createObjectURL(new Blob([state.readback], {type: "application/json"}));
  link.href = file;
  link.download = "meta-sbom-" + state.current.id + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(file), 1000);
});

syncControls();
emitState();
