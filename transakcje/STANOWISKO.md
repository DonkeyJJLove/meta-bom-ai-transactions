# Stanowisko HTTPS dla transakcji

Usługa na porcie 8010 przyjmuje dyspozycje i przekazuje je do księgi. Na 8011 osobny proces odczytuje stan zasobu oraz wystawia podpisany ślad obserwacji. Na 8012 trzeci proces przyjmuje oceny do osobnej bazy. Klient potrzebuje adresów właściwych usług, publicznego certyfikatu stanowiska oraz poświadczenia swojej roli. Wszystkie rachunki i kwoty są laboratoryjne.

## Operator stanowiska

Poniższe polecenia wykonaj w katalogu głównym repozytorium na Linuksie z Pythonem 3.12. W profilu lokalnym hostem jest 127.0.0.1. Dla prywatnej sieci ustaw `TX_BIND` na rzeczywisty adres interfejsu, a `TX_HOST` na nazwę DNS lub adres IP widoczny dla klientów. Certyfikat musi zawierać ten sam identyfikator. Można podać własny certyfikat serwera i klucz TLS w PEM.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r transakcje/requirements.txt
umask 077
export MB_TX_STATE="$HOME/metabom-tx-lab/state"
export TX_LAB="$HOME/metabom-tx-lab"
export TX_BIND=127.0.0.1 TX_HOST=127.0.0.1
mkdir -p "$TX_LAB/credentials"
python -m transakcje.serve cert "$TX_LAB/https" --name "$TX_HOST"
python -m transakcje.auth init-org zakupy --opening 100000
python -m transakcje.auth issue zakupy agent --ttl 3600 > "$TX_LAB/credentials/proposer"
python -m transakcje.serve run --state "$MB_TX_STATE" --bind "$TX_BIND" \
  --cert "$TX_LAB/https/server.pem" --key "$TX_LAB/https/server.key"
```

Generator tworzy nowy katalog i wypisuje odcisk certyfikatu SHA-256. Przekaż klientówce lub klientowi plik `server.pem` i potwierdź odcisk odrębnym kanałem. Klucz `server.key`, klucz potwierdzeń właściciela oraz katalogi stanu pozostają na stanowisku. Wiersz `credential_id` operator zapisuje do odwołania danego poświadczenia. Przy wydawaniu innych ról uruchom powłokę operatora z tymi samymi wartościami `MB_TX_STATE` i `TX_LAB`. Zakres pojedynczej sprawy nadaj po otrzymaniu jej ID.

```sh
python -m transakcje.auth issue zakupy owner --case "$TX_CASE" --ttl 600 > "$TX_LAB/credentials/owner"
python -m transakcje.auth issue zakupy writer --case "$TX_CASE" --ttl 600 > "$TX_LAB/credentials/writer"
python -m transakcje.auth issue zakupy observer --case "$TX_CASE" --ttl 600 > "$TX_LAB/credentials/observer"
```

Przekaż każdemu podmiotowi wyłącznie przypisane mu poświadczenie. `python -m transakcje.auth revoke ID` odwołuje poświadczenie na podstawie zapisanego identyfikatora. Rola przypisana do jednej sprawy widzi ruchy tej sprawy. Pełne salda organizacji są dostępne dla oddzielnego klienta z uprawnieniami obejmującymi organizację za pomocą `GET /v1/cases/{op}/state` na 8011 z poświadczeniem właściciela. Czas ważności spraw i tokenów jest wyrażany w UTC.

### Nazwane osoby i wykonawcy

Operator może osobno rejestrować tożsamości w tej samej roli. Przykładowa propozycja wybiera wykonawcę `zakupy.writer:kasa1`. Podpisana zgoda zawiera tożsamość właściciela, który potwierdził treść. Zgłoszenie i wykonanie muszą pochodzić od podmiotów przypisanych do tej sprawy. Użycie nazwanego agenta i wykonawcy wymaga wydania im odpowiednich poświadczeń.

```sh
python -m transakcje.auth issue zakupy agent --identity planista --ttl 3600 > "$TX_LAB/credentials/planista"
# Plik terms.json powstaje w przykładzie klienta poniżej.
python -c 'import json; x=json.load(open("terms.json")); x["writer_subject"]="zakupy.writer:kasa1"; print(json.dumps(x))' > named-proposal.json
# Na komputerze planisty, z jego MB_TX_TOKEN
python -m transakcje.client call POST /v1/proposals --json named-proposal.json
# Następnie operator odczytuje ID z odpowiedzi i ustawia TX_CASE
python -m transakcje.auth issue zakupy owner --identity anna --case "$TX_CASE" --ttl 600 > "$TX_LAB/credentials/anna"
python -m transakcje.auth issue zakupy writer --identity kasa1 --case "$TX_CASE" --ttl 600 > "$TX_LAB/credentials/kasa1"
```

## Klient zewnętrzny i właściciel

Dla każdego stanowiska klienckiego ustal zmienne jak poniżej. Certyfikat i token pochodzą od operatora, a adres bazowy wskazuje jego prywatny host. Klient wymaga standardowej biblioteki Pythona.

```sh
export MB_TX_URL="https://$TX_HOST:8010"
export MB_TX_CA=/sciezka/do/server.pem
export MB_TX_TOKEN="$(cat /sciezka/do/pliku-wlasnej-roli)"
```

Agent przygotowuje `terms.json` z pełną dyspozycją. Dla podstawowej próby plik można wygenerować tak:

```sh
python - <<'PY'
from pathlib import Path
import json, time
terms = dict(source="A", target="B", beneficiary="Alfa", currency="PLN",
             amount=12500, fee=0, max_debit=12500, expires_at=int(time.time())+900)
Path("terms.json").write_text(json.dumps({"terms":terms}))
Path("execute.json").write_text(json.dumps({"terms":terms,"key":"przelew-001"}))
PY
python -m transakcje.client call POST /v1/proposals --json terms.json
```

Z odpowiedzi odczytaj `body.id` i ustaw `TX_CASE` na otrzymany identyfikator. Właściciel na swoim kliencie sprawdza kwotę, opłatę, górną granicę obciążenia, rachunki i termin. Dopiero wpisanie frazy powiązanej z pokazanym skrótem wysyła zgodę. Potem agent zgłasza swoją dyspozycję, a wykonawca przedstawia treść do księgowania. Każdy wykonuje właściwe polecenie ze swoim tokenem.

```sh
# Właściciel, osobny klient.
python -m transakcje.client review "$TX_CASE"
# Agent zlecający.
python -m transakcje.client call POST "/v1/cases/$TX_CASE/request" --json terms.json
# Wykonawca.
python -m transakcje.client call POST "/v1/cases/$TX_CASE/execute" --json execute.json
```

Parametry każdej usługi opisuje jej własny dokument `/openapi.json`. Pliki do zaimportowania do klienta zewnętrznego: [transakcje](openapi-transakcje.json), [obserwacja](openapi-obserwator.json) i [kolektor](openapi-kolektor.json). Polecenie `python -m transakcje.specyfikacje --check` porównuje te opisy z bieżącym kodem. Adresy i poświadczenia przypisuje operator wdrożenia. Profil testowy kończy pracę po Ctrl+C, wysyłając sygnał zakończenia do trzech procesów. Księga oraz dziennik zachowują dane między uruchomieniami z tym samym katalogiem. Polecenie `cert` służy do pierwszej konfiguracji i wymaga nowego katalogu.

## Pasywny audytor

Operator eksportuje klucz publiczny świadka poleceniem `python -m transakcje.observer --export-public "$TX_LAB/observer.pub"` w środowisku usług. W tym profilu audytor weryfikuje migawkę z przypiętym kluczem. Operator przekazuje mu plik oraz jego potwierdzony odcisk odrębnym kanałem. Zmiana klucza wymaga ponownego potwierdzenia tożsamości źródła. Biblioteka `cryptography` służy do weryfikacji podpisu migawki.

Na kliencie audytora ustaw `MB_TX_OBSERVER_TOKEN` na własne poświadczenie. Klient sprawdza świeże wyzwanie oraz podpis całej migawki kluczem publicznym otrzymanym od operatora. Katalog punktów kontrolnych znajduje się na maszynie audytora. Każde wywołanie sprawdza i przedłuża wcześniej utrwaloną głowę łańcucha dla tej sprawy. Odpowiedź `CONFIRMED` lub `VIOLATION` zawiera identyfikatory dowodów.

```sh
export MB_TX_OBSERVER_TOKEN="$(cat /sciezka/do/pliku-obserwatora)"
python -m transakcje.witness_v2 --url "https://$TX_HOST:8011" --case "$TX_CASE" \
  --ca "$MB_TX_CA" --observer-pub /sciezka/do/observer.pub --policy-pub /sciezka/do/polityka.pub --pin-dir "$HOME/punkty-kontrolne-meta-bom" > ocena.json
```

W celu przesłania werdyktu do kolektora użyj pól `method`, `verdict`, `reason`, `fields` i `evidence_ids`. Kolektor zwraca ID przyjętej oceny.

```sh
python - <<'PY'
from pathlib import Path
import json
score = json.loads(Path("ocena.json").read_text())
payload = {key:score[key] for key in ("verdict","reason","fields","evidence_ids")}
Path("do-kolektora.json").write_text(json.dumps(dict(method="cyclometer",**payload)))
PY
MB_TX_URL="https://$TX_HOST:8012" MB_TX_TOKEN="$MB_TX_OBSERVER_TOKEN" \
  python -m transakcje.client call POST "/v1/cases/$TX_CASE/assessments" --json do-kolektora.json
```

## Zakres izolacji i odtworzenie sprawdzenia

Launcher uruchamia trzy procesy z tym samym kontem systemu operacyjnego. Klientom sieciowym udostępnia role aplikacyjne i HTTPS. Proces obserwatora otwiera księgę w trybie SQLite tylko do odczytu. Administrator systemu i baza pozostają wspólną domeną zaufania, a wszystkie usługi korzystają z jednego certyfikatu hosta. Podpis Ed25519 jest poświadczeniem serwera wydanym po autoryzacji właściciela tokenem. Pierwszy punkt kontrolny opiera się na zaufaniu do odczytanego stanu początkowego. Wariant z klientem na oddzielnym hoście zachowuje kotwicę poza kontem operatora usługi. Operator chcący egzekwować separację także wobec procesów systemowych musi nadawać im oddzielne konta, montowania danych oraz uprawnienia do plików, uwzględniając pliki WAL/SHM SQLite.

Poniższy test tworzy własny katalog tymczasowy, certyfikat oraz cztery role. Wykonuje poprawny przelew przez rzeczywiste gniazda HTTPS, sprawdza widok sald, próbuje zatwierdzić przy użyciu roli obserwatora, zapisuje i przedłuża kotwicę poza katalogiem usług oraz dwukrotnie wysyła tę samą ocenę do kolektora. Ponowny odczyt sprawdza wpisy i salda. Test zajmuje trzy wolne porty na interfejsie lokalnym.

```sh
python -m transakcje.test_tls_profile --output wynik-https.json
```

[Zarejestrowany wynik próby TLS](badanie/infra-tls.json)
