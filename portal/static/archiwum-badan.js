'use strict';
const choice = document.querySelector('#experiment');
const state = document.querySelector('#state');
function link(text, href) {
  const a = document.createElement('a');
  a.textContent = text;
  a.href = href;
  return a;
}
async function initialize() {
  const response = await fetch('/archiwum-badan.json');
  if (!response.ok) throw new Error('registry');
  const { experiments } = await response.json();
  function render() {
    const item = experiments[choice.value];
    if (!item) throw new Error('experiment');
    const values = { name: item.name, scope: item.notes, eid: item.id, status: item.status,
      size: new Intl.NumberFormat('pl-PL').format(item.bytes) + ' B', digest: item.sha,
      claims: item.evidence.length ? 'Twierdzenia w rejestrze: ' + item.evidence.join(', ') : '' };
    for (const [id, value] of Object.entries(values)) document.getElementById(id).textContent = value;
    const actions = document.querySelector('#links');
    actions.replaceChildren(link('Dokumentacja eksperymentu', item.manifest || item.record + '/manifest.json'), link('Pobierz pakiet wątku', item.package));
    if (item.demo) actions.append(link(item.demo.label, item.demo.url));
    const list = document.querySelector('#files');
    list.replaceChildren();
    for (const f of [...item.sourceFiles, ...item.results]) {
      const row = document.createElement('li');
      row.append(link(f.name, f.url));
      list.append(row);
    }
    const here = new URL(location.href);
    here.searchParams.set('experiment', item.id);
    history.replaceState(null, '', here);
    document.querySelector('#entry').hidden = false;
    state.textContent = '';
  }
  const requested = new URL(location.href).searchParams.get('experiment');
  choice.value = Object.hasOwn(experiments, requested) ? requested : 'MIR-I';
  render();
  choice.addEventListener('change', render);
}
initialize().catch(() => { state.textContent = 'Nie udało się odczytać rejestru. Otwórz centralny katalog badań poniżej.'; });
