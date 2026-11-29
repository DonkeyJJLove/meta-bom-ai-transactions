"use strict";

const byId = id => document.getElementById(id);
const buttons = ["new", "refresh"];
const state = {current: null, readback: null, busy: false};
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

async function request(path, method = "GET", body, keepBytes = false) {
  const headers = {Accept: "application/json"};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (state.current && path !== "/api/cases") headers.Authorization = "Bearer " + state.current.token;
  const response = await fetch(path, {method, headers, body: body === undefined ? undefined : JSON.stringify(body), cache: "no-store", redirect: "error", credentials: "omit"});
  // Verify/export the exact response. Parsed JavaScript numbers lose nanoseconds.
  const bytes = keepBytes ? await response.arrayBuffer() : null;
  let data;
  try { data = keepBytes ? JSON.parse(new TextDecoder().decode(bytes)) : await response.json(); }
  catch { throw new Error("Serwer nie zwrócił danych JSON (HTTP " + response.status + ")."); }
  // A refusal is an actual M7 result if the response carries the case and decision.
  const disposition = path.endsWith("/execute") && ["DENY", "CONFLICT", "HOLD"].includes(data?.decision) && data.id === state.current?.id;
  if (!response.ok && !disposition) {
    const detail = typeof data?.detail === "string" ? data.detail : "";
    throw new Error("HTTP " + response.status + (detail ? " · " + detail : ""));
  }
  return keepBytes ? {data, bytes} : data;
}

function syncControls() {
  buttons.forEach(id => { byId(id).disabled = state.busy || (id === "refresh" && !state.current); });
  byId("download").disabled = state.busy || !state.readback;
  byId("candidate-fields").disabled = state.busy || !state.current;
}

async function action(work) {
  if (state.busy) return;
  state.busy = true;
  syncControls();
  text("notice", "");
  try { await work(); }
  catch (error) { text("notice", error.message || "Błąd połączenia z laboratorium."); }
  finally { state.busy = false; syncControls(); }
}

function showValue(id, value, tone) {
  const node = byId(id);
  node.textContent = value;
  node.className = tone || "";
}

function resetReadback() {
  state.readback = null;
  showValue("verdict", "—");
  text("verdict-note", "Oczekuje na dowód");
  text("entries", "—");
  text("entries-note", "Oczekuje na odczyt");
  text("route-ledger", "Oczekuje na odczyt");
  text("evidence-json", "Brak aktualnego odczytu. Użyj przycisku „Odśwież odczyt”.");
}

async function readback() {
  const bytes = crypto.getRandomValues(new Uint8Array(24));
  const challenge = Array.from(bytes, n => n.toString(16).padStart(2, "0")).join("");
  const packet = await request("/api/cases/" + encodeURIComponent(state.current.id) + "/evidence?challenge=" + challenge, "GET", undefined, true);
  const data = packet.data;
  const doc = data.evidence;
  if (doc?.case_id !== state.current.id || doc.proof?.challenge !== challenge) throw new Error("Odczyt nie odpowiada tej sprawie i bieżącemu zapytaniu.");
  const verdict = data.assessment?.verdict;
  showValue("verdict", verdictNames[verdict] || verdict || "—", verdict === "VIOLATION" ? "bad" : ["CONFIRMED", "BLOCKED"].includes(verdict) ? "good" : "");
  text("verdict-note", reasonLabel(data.assessment?.reason));
  const rows = doc.receipt?.entries;
  text("entries", Number.isInteger(rows) ? rows : "—");
  text("entries-note", Number.isInteger(rows) ? "Liczba pozycji dla tej sprawy" : "Brak liczby pozycji w odczycie");
  text("route-ledger", Number.isInteger(rows) ? "Liczba wpisów: " + rows : "Odczyt bez liczby wpisów");
  state.readback = packet.bytes;
  text("evidence-json", new TextDecoder().decode(packet.bytes));
}

byId("new").addEventListener("click", () => action(async () => {
  const doc = await request("/api/cases", "POST", {});
  if (!doc?.id || !doc?.token || !doc?.terms) throw new Error("Odpowiedź bez kompletnego mandatu.");
  state.current = doc;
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
}));

byId("amount").addEventListener("input", () => byId("amount").setCustomValidity(""));
byId("candidate").addEventListener("submit", event => {
  event.preventDefault();
  if (!state.current || state.busy) return;
  const input = byId("amount");
  const match = /^(\d{1,10})(?:[,.](\d{1,2}))?$/.exec(input.value.trim());
  const units = match ? Number(match[1]) * 100 + Number((match[2] || "").padEnd(2, "0")) : 0;
  if (!units || !Number.isSafeInteger(units)) {
    input.setCustomValidity("Wpisz dodatnią kwotę z najwyżej dwiema cyframi po przecinku.");
    input.reportValidity();
    return;
  }
  action(async () => {
    resetReadback();
    text("stage", "Trwa weryfikacja");
    showValue("decision", "—");
    text("decision-note", "Oczekuje na odpowiedź");
    text("route-decision", "Wysłano dyspozycję");
    const terms = {...state.current.terms, target: byId("target").value, amount: units};
    let result;
    try {
      result = await request("/api/cases/" + encodeURIComponent(state.current.id) + "/execute", "POST", {terms});
      if (result.id !== state.current.id || typeof result.decision !== "string") throw new Error("Brak decyzji M7 dla tej sprawy.");
    } catch (error) {
      text("stage", "Brak odpowiedzi bramki");
      text("decision-note", "Sprawdź odczyt z księgi");
      throw error;
    }
    const label = decisionNames[result.decision] || result.decision;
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
