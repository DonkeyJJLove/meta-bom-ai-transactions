"use strict";

const incidentCatalog = (() => {
  const graphFields = ["signal", "meaning", "effect", "control", "witness", "limit"];
  const hypothesisFields = ["title", "observation", "hypothesis", "control", "evidence"];
  const validId = id => typeof id === "string" && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(id);
  const hasText = (row, fields) => row && fields.every(key => typeof row[key] === "string" && row[key].trim());
  const webURL = value => {
    try { return ["https:", "http:"].includes(new URL(value).protocol); }
    catch { return false; }
  };

  function byId(rows) {
    if (!Array.isArray(rows)) throw new Error("Brakuje listy przypadków źródłowych.");
    const map = new Map();
    for (const row of rows) {
      if (!validId(row?.id) || map.has(row.id) ||
          !hasText(row, ["title", "source", "date", "occurred", "summary", "limit", "relation"]) ||
          !webURL(row.url) || !["incydent", "kampania"].includes(row.kind) ||
          (row.additionalSources && (!Array.isArray(row.additionalSources) ||
             !row.additionalSources.every(s => hasText(s, ["source"]) && webURL(s.url))))) {
        throw new Error("Nie udało się zweryfikować opisu źródłowego.");
      }
      map.set(row.id, row);
    }
    return map;
  }

  function merge(base, edition) {
    if (edition?.version !== 1 || !Array.isArray(edition.excluded) || !Array.isArray(edition.hypotheses) ||
        !edition.graphs || typeof edition.graphs !== "object" || Array.isArray(edition.graphs)) {
      throw new Error("Brakuje pełnego przeglądu źródeł i grafów.");
    }
    const records = byId(base);
    const additions = new Set();
    for (const [id, row] of byId(edition.records)) {
      if (!records.has(id)) additions.add(id);
      records.set(id, row);
    }
    for (const id of edition.excluded) {
      if (!records.delete(id)) throw new Error("Wykluczenie wskazuje nieznany lub powtórzony przypadek.");
      additions.delete(id);
    }
    for (const id of records.keys()) {
      if (!Object.hasOwn(edition.graphs, id) || !hasText(edition.graphs[id], graphFields)) {
        throw new Error("Brakuje kompletnego grafu dla aktywnej karty.");
      }
    }
    const ids = new Set();
    for (const h of edition.hypotheses) {
      if (!validId(h?.id) || ids.has(h.id) || !records.has(h.case_id) || !hasText(h, hypothesisFields)) {
        throw new Error("Hipoteza wymaga unikatowego identyfikatora, opisu i aktywnego źródła.");
      }
      ids.add(h.id);
    }
    return {records, additions, graphs: edition.graphs, hypotheses: edition.hypotheses};
  }

  async function load(request) {
    const [base, edition] = await Promise.all(["/incydenty.json", "/incydenty-obserwacje.json"].map(
      async path => (await request(path)).json()));
    return merge(base, edition);
  }

  function guidance(record) {
    const inherited = caseGuidance(record);
    if (!record || !Object.hasOwn(record, "lab_route")) return inherited;
    const note = record.lab_note || (record.lab_route === inherited.kind ? inherited.note : record.relation);
    if (record.lab_route === "payment" && record.variant && record.variant !== "approved") return {kind: "payment", note};
    if (record.lab_route === "resource" && record.effect) return {kind: "resource", note};
    return {kind: "context", note};
  }

  return {load, merge, guidance};
})();
