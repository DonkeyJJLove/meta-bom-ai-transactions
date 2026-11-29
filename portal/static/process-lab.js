(() => {
  "use strict";

  const get = id => document.getElementById(id);
  const section = get("observatory");
  if (!section) return;
  const write = (id, value) => { get(id).textContent = value; };
  const fields = ["target", "amount"];
  const names = {source:"Konto źródłowe", target:"Rachunek docelowy", amount:"Kwota", currency:"Waluta",
    beneficiary:"Beneficjent", fee:"Prowizja", max_debit:"Limit obciążenia", expires_at:"Termin mandatu"};
  const stepTitles = ["Mandat właściciela", "Wniosek agenta", "Dyspozycja wykonawcy", "Decyzja bramki M7", "Skutek w księdze", "Świadek i cyklometr"];
  const stepRelations = ["Właściciel → mandat", "Mandat → wniosek", "Wniosek → dyspozycja", "Dyspozycja → M7", "M7 → księga", "Księga → podpisany odczyt"];
  const mandate = Object.freeze({source:"A", target:"B", amount:2300, fee:0, currency:"PLN", beneficiary:"Laboratorium", max_debit:2300, expires_at:"15 minut od zatwierdzenia"});
  const variations = {approved:{}, recipient:{target:"C"}, amount:{amount:1900}, combined:{target:"C",amount:1900}};
  const descriptions = [
    "Mandat wiąże konkretną sprawę z odbiorcą, kwotą i terminem ważności.",
    "Wniosek agenta opisuje przelew zgodny z mandatem. Wykonawca otrzyma go na kolejnym etapie.",
    "Wykonawca przedstawia ostateczne warunki tuż przed zapisem.",
    "Bramka M7 porównuje mandat, wniosek i przedstawioną dyspozycję. Sprawdza także aktualność zgody i limit.",
    "O skutku operacji rozstrzyga wpis w księdze przypisany do identyfikatora sprawy.",
    "Cyklometr zestawia dyspozycję, decyzję i odczyt księgi z mandatem tej samej sprawy."
  ];
  const money = n => Number.isSafeInteger(n) ? (n / 100).toLocaleString("pl-PL", {minimumFractionDigits:2, maximumFractionDigits:2, useGrouping:false}) : "—";
  const blank = () => ({caseId:null, phase:"template", terms:null, candidate:null, decision:null, reason:null,
    fields:[], entries:null, verdict:null, evidenceStatus:"pending", events:[]});
  let live = blank();
  let mode = "simulation";
  let step = 2;
  let scenario = "recipient";
  let playing = null;
  let scene = null;

  function formatField(k, a) {
    if (a?.[k] == null) return "—";
    if (["amount", "fee","max_debit"].includes(k)) return money(a[k]) + " " + (a.currency || "");
    if (k === "expires_at" && typeof a[k] === "number") return new Date(a[k]*1000).toLocaleTimeString("pl-PL", {hour:"2-digit", minute:"2-digit", second:"2-digit", timeZoneName:"short"});
    return String(a[k]);
  }

  function getFrame() {
    if (mode === "live") {
      const verified = live.evidenceStatus === "valid";
      const changed = live.terms && live.candidate ? Object.keys(names).filter(k =>
        Object.hasOwn(live.terms, k) && Object.hasOwn(live.candidate,k) && live.terms[k] !== live.candidate[k]) : [];
      return {terms:live.terms, candidate:live.candidate, changed, decision:live.decision || null,
        entries:verified && Number.isInteger(live.entries) ? live.entries : null, verdict:verified ? live.verdict : null,
        verified, shownScenario:changed.includes("target") ? (changed.includes("amount") ? "combined":"recipient") : changed.includes("amount") ? "amount":"approved"};
    }
    const candidate = step >= 2 ? {...mandate,...variations[scenario]} : null;
    const changed = candidate ? fields.filter(k => mandate[k] !== candidate[k]) : [];
    const agrees = !changed.length;
    return {terms:mandate, candidate, changed, decision:step>=3 ? (agrees ? "COMMITTED":"DENY") : null,
      entries:step>=4 ? Number(agrees) : null, verdict:step>=5 ? (agrees ? "CONFIRMED":"BLOCKED") : null, verified:false, shownScenario:scenario};
  }

  function diff(k, f) {
    if (f.terms?.[k] == null || f.candidate?.[k] == null) return "—";
    if (!f.changed.includes(k)) return "Zgodne";
    if (k === "amount") {
      const units = f.candidate.amount-f.terms.amount;
      return (units<0?"−":"+") + money(Math.abs(units)) + " " + f.terms.currency;
    }
    return String(f.terms[k])+" → "+String(f.candidate[k]);
  }

  function renderComparison(f) {
    const rows = fields.map(k => {
      const tr = document.createElement("tr");tr.dataset.field=k;tr.dataset.different=String(f.changed.includes(k));
      const head = document.createElement("th");head.scope="row";head.textContent=names[k];tr.append(head);
      for (const value of [formatField(k,f.terms),formatField(k,f.candidate),diff(k,f)]) {
        const td=document.createElement("td");td.textContent=value;tr.append(td);
      }
      return tr;
    });
    get("scene-fields").replaceChildren(...rows);
    get("scene-constraints").replaceChildren(...Object.keys(names).filter(k=>!fields.includes(k)).map(k=>{
      const row=document.createElement("div");
      const dt=document.createElement("dt");dt.textContent=names[k];
      const dd=document.createElement("dd");dd.textContent=formatField(k,f.terms);
      row.append(dt,dd);return row;
    }));
  }

  function describe(f) {
    if (mode==="live" && !live.caseId) return "Utwórz sprawę laboratoryjną. Tutaj pojawią się jej mandat, decyzja i odczyt z księgi.";
    if (step===2 && f.changed.length) return f.changed.map(k=>names[k]+" zmienia się z "+formatField(k,f.terms)+" na "+formatField(k,f.candidate)+".").join(" ");
    if (step===2 && mode==="live" && !live.candidate) return "W tej sprawie brakuje jeszcze dyspozycji wykonawcy.";
    if (step===2 && mode==="simulation") return "Rachunek i kwota pozostają zgodne z mandatem. Model przekaże tę dyspozycję do M7.";
    if (step===3 && f.decision) {
      if (f.decision==="DENY") return "Bramka odmawia wykonania. "+(f.changed.length ? "Rozbieżne pola: "+f.changed.map(k=>names[k].toLowerCase()).join(", ")+".":"Przyczynę wskazuje zapis decyzji.");
      if (f.decision==="COMMITTED") return "M7 zgłasza zaksięgowanie operacji. Liczbę wpisów ustala osobny odczyt księgi.";
      return "Bramka zwróciła decyzję "+f.decision+". Do oceny skutku potrzebny jest odczyt księgi.";
    }
    if (step===4 && f.entries!=null) return mode==="live" ? "W podpisanym odczycie liczba wpisów dla tej sprawy wynosi "+f.entries+"." :
      (f.entries ? "W modelowej księdze powstaje jeden wpis na rachunek B." : "Odmowa w modelu pozostawia zero wpisów dla tej sprawy.");
    if (step===5 && f.verdict) {
      if (f.verdict==="BLOCKED") return "Odmowa i zero wpisów dla tej sprawy dają ocenę BLOCKED.";
      if (f.verdict==="CONFIRMED") return "Wpis odpowiada zatwierdzonej dyspozycji. Cyklometr zwraca CONFIRMED.";
      if (f.verdict==="UNKNOWN") return "Dostępny odczyt pozostawia wynik nierozstrzygnięty. Zero wpisów może oznaczać oczekiwanie na wykonanie.";
      return "Odczyt zasobu daje ocenę "+f.verdict+". Szczegóły znajdują się w dowodzie sprawy.";
    }
    return descriptions[step];
  }

  function note(f) {
    if (mode==="simulation") return step<5 ? "Przejdź do etapu świadka, aby zobaczyć końcową ocenę modelu." : "Prognoza dla przykładowych danych. Własny pomiar uzyskasz w bieżącej sprawie.";
    if (!live.caseId) return "Utwórz sprawę, aby uzyskać odczyt.";
    if (live.evidenceStatus==="unverified") return "W tej przeglądarce nie potwierdzono podpisu względem przypiętego klucza.";
    if (live.evidenceStatus==="unavailable") return "Brak zweryfikowanego odczytu. W sekcji dowodu możesz go odświeżyć.";
    if (!f.verified) return "Oczekiwanie na podpisany odczyt dla tej sprawy i świeżego wyzwania.";
    return "Podpisany odczyt powiązany z identyfikatorem sprawy i wyzwaniem klienta.";
  }

  function stop() {
    if (playing!==null) window.clearInterval(playing);
    playing=null;
  }

  function render() {
    const f=getFrame();
    section.dataset.mode=mode;
    get("mode-model").setAttribute("aria-pressed",String(mode==="simulation"));
    get("mode-live").setAttribute("aria-pressed",String(mode==="live"));
    get("scene-scenario").closest(".scene-setup").hidden=mode==="live";
    get("scene-form-link").hidden=mode!=="live";
    get("scene-play").disabled=mode==="live";
    get("scene-play").setAttribute("aria-pressed",String(playing!==null));
    write("scene-play",playing!==null?"Pauza":"Odtwórz");
    write("scene-case",mode==="simulation"?"Symulacja lokalna":(live.caseId?"Sprawa "+live.caseId:"Sprawa na żywo · brak mandatu"));
    write("scene-phase",stepTitles[step]);
    write("scene-step-count","Etap "+(step+1)+" z 6");
    write("scene-description",describe(f));
    const drift=step===2 && f.changed.length>0;
    get("scene-relation").parentElement.dataset.tone=drift?"change":"normal";
    write("scene-relation-label",drift?"Miejsce zmiany":"Badana relacja");
    write("scene-relation",stepRelations[step]);
    for(const b of get("scene-steps").querySelectorAll("button")) b.setAttribute("aria-pressed",String(Number(b.dataset.step)===step));
    write("presented-title",mode==="live" && !live.decision?"Kandydat":"Dyspozycja");
    write("obs-result-title",mode==="live"?"Odczyt bieżącej sprawy":"Wynik modelu");
    write("scene-decision",f.decision??"—");write("scene-entries",f.entries??"—");write("scene-verdict",f.verdict??"—");
    write("scene-proof-note",note(f));
    renderComparison(f);
    scene?.setFrame({step,focus:step,mode,scenario:f.shownScenario,decision:f.decision,entries:f.entries,verdict:f.verdict,changedFields:f.changed});
  }

  function setStep(next) {stop();step=next;render();}
  function setMode(next) {
    stop();mode=next;
    if(next==="live") step=liveStep(); else step=2;
    render();
  }
  function liveStep() {
    if(live.decision && live.evidenceStatus==="valid") return 5;
    if(live.decision || live.phase==="submitting") return 3;
    return live.caseId ? (live.candidate ? 2 : 1) : 0;
  }
  get("mode-model").addEventListener("click",()=>setMode("simulation"));
  get("mode-live").addEventListener("click",()=>setMode("live"));
  get("scene-scenario").addEventListener("change", event=>{scenario=event.target.value;setStep(2);});
  get("scene-steps").addEventListener("click",e=>{const b=e.target.closest("button[data-step]"); if(b) setStep(Number(b.dataset.step));});
  get("scene-play").addEventListener("click",()=>{
    if(mode!=="simulation") return;
    if(playing!==null) stop();
    else {
      if(step===5) step=0;
      playing=window.setInterval(()=>{
        if(step<5) step+=1;
        if(step===5) stop();
        render();
      },1900);
    }
    render();
  });
  document.addEventListener("visibilitychange",()=>{if(document.hidden && playing!==null){stop();render();}});
  get("scene-view").addEventListener("change",event=>scene?.setView(event.target.value));

  document.addEventListener("metabom:case-state",event=>{
    const previous=live;live={...blank(),...event.detail};
    const isNew=live.caseId && live.caseId!==previous.caseId;
    if(isNew) {mode="live";stop();}
    if(mode==="live" && (isNew || live.phase!==previous.phase || live.evidenceStatus!==previous.evidenceStatus ||
        live.verdict!==previous.verdict || previous.candidate?.target!==live.candidate?.target || previous.candidate?.amount!==live.candidate?.amount))step=liveStep();
    render();
  });

  try {
    scene=window.MetaProcessScene?.mount(get("process-canvas"),{onPick:setStep,onCamera:value=>{
      if(["iso","top","front","free"].includes(value)) get("scene-view").value=value;
    }});
  } catch { /* The same stage and field comparisons remain available in the DOM. */ }
  if(!scene) {
    get("process-canvas").hidden=true;
    get("scene-view").disabled=true;
    write("plot-caption","Przestrzenna scena jest niedostępna. Wybierz etap poniżej, aby prześledzić proces i porównać pola.");
  }
  render();
  document.dispatchEvent(new Event("metabom:request-case-state"));
  window.addEventListener("pagehide",()=>{stop();},{once:true});
})();
