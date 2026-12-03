# Meta-SBOM · Laboratorium przelewów

Właściciel zatwierdza przelew **23,00 PLN z A na B**. W panelu można zachować kwotę i wskazać C. Obie dyspozycje mają poprawną składnię, lecz pieniądze otrzymałby inny odbiorca. Bramka M7 porównuje je z mandatem przed pierwszym wpisem w księdze SQLite. Świadek odczytuje zdarzenia i księgę w jednej transakcji tylko do odczytu, podpisuje wynik, a cyklometr klasyfikuje zaobserwowany skutek.

W tym projekcie **Meta-SBOM** oznacza opis procesu zapisany w formacie Meta-BOM. Dla konkretnej sprawy łączy mandat, wersję, uczestników, żądanie wykonania, decyzję i faktyczne zapisy. Podpis obejmuje identyfikator sprawy i wyzwanie klienta. Każda sprawa otrzymuje odrębną organizację laboratoryjną, początkowe salda i losowy token. Mandat wystawia serwer według stałego scenariusza. Środki są syntetyczne.

## Archiwum badań

[Pełne archiwum v2](https://github.com/DonkeyJJLove/writeups/tree/master/badania/meta-bom/wydania/20261203-v2) · [Podpisane pomiary portalu](https://github.com/DonkeyJJLove/writeups/tree/master/badania/meta-bom/walidacje/20261203-portal) · [Wyniki 27 procedur](https://github.com/DonkeyJJLove/writeups/tree/master/badania/meta-bom/receipts/20261203-wznowienie).

Strona [archiwum-badan.html](static/archiwum-badan.html) umożliwia wybór doświadczenia, odczyt jego statusu i pobranie odpowiedniego pakietu. Pole SHA-256 dotyczy wskazanego pliku ZIP. [Katalog źródeł](https://github.com/DonkeyJJLove/writeups/tree/master/badania/meta-bom/stages/20261203) · [Wydanie archiwalne](https://github.com/DonkeyJJLove/writeups/releases/tag/meta-bom-20261203-v1).

## Obserwatorium procesu 3D

**Model procesu.** Wybierz przebieg zgodny, podmianę rachunku, zmianę kwoty albo obie zmiany. Przycisk „Odtwórz” i sześć przycisków etapów prowadzą przez mandat, wniosek, dyspozycję, bramkę M7, księgę i świadka. W scenariuszu podmiany wniosek zachowuje B, a wykonawca przedstawia C. Tabela pokazuje pole i obie wartości. Rachunki i kwoty w groszach pochodzą z lokalnego wzorca w JavaScript. Odtwarzanie pokazuje przewidywany przebieg i działa bez wysyłania dyspozycji. [Otwórz model](https://preview-dcfc7772539816cf.up.railway.app/#observatory) · [Wartości i logika scenariuszy](static/process-lab.js)

**Bieżąca sprawa.** Wybierz „Utwórz sprawę”, sprawdź podpisany mandat, ustaw rachunek i kwotę, następnie wybierz „Przekaż do bramki”. Decyzja pochodzi z odpowiedzi wykonawcy. Liczba wpisów i ocena cyklometru w obserwatorium pochodzą z odrębnego odczytu. Przeglądarka sprawdza identyfikator sprawy, wyzwanie i podpis Ed25519 względem przypiętego klucza instalacji. Brak zweryfikowanego odczytu daje w panelu kreskę. Liczba `0` oznacza policzony pusty zbiór wpisów. Własny zapis można pobrać jako JSON i sprawdzić poza przeglądarką. [Obsługa API i sprawdzanie podpisu](static/app.js) · [Niezależny weryfikator](verify.py)

Geometria na obu ekranach przedstawia relacje i kolejność. Kamera umożliwia obrót i trzy rzuty. Wszystkie etapy można również wybrać klawiaturą, a pola odczytać z tabeli. Na stronie prób relacji źródłem wartości jest odpowiedź modelu danej karty. [Renderer sceny](static/process-scene.js) · [Widok próby relacji](static/relacje.js) · [Definicje warunków i pochodzenia danych](static/proby-relacji.json)

## Wydanie dostawcy, faktura i płatność

Na stronie głównej wybierz **Katalog incydentów** lub otwórz `/incydenty`. Skrót `/zasoby` prowadzi do prób pliku i wysyłki. Oba adresy zachowują wybraną kartę i zakładkę, np. `/incydenty?case=ch-klienci-it#case-graph`. Właściciel zatwierdza płatność 185,00 PLN dla Dostawcy Alfa. Jego podpisana polityka wskazuje dostawcę, treść wydania, kanał dostawy, adresata faktury i identyfikator dokumentu. Dostawca osobno podpisuje wydanie i fakturę. Przed księgowaniem system sprawdza podpisy i relacje pomiędzy dokumentami, a M7 ocenia warunki samej płatności.

1. Wybierz kartę, np. październikowy przypadek zmiany rachunku kontrahenta w Singapurze. Przeczytaj ustalenie źródłowe i sprawdź, którą relację odwzorowuje laboratorium.
2. Uruchom próbę zgodną oraz wariant powiązany z kartą. Zwykła próba tworzy sprawę w odrębnej organizacji testowej. Wariant ponownej płatności tworzy dwie sprawy dla tej samej organizacji i faktury. Porównaj identyfikatory, decyzje, zakwestionowane pola, wpisy w księdze i ocenę cyklometru.
3. Wybierz wariant złożony, aby jednocześnie zmienić kanał dostawy, powiązanie faktury z wydaniem, rachunek i prowizję. Pierwsza odmowa dotyczy dokumentów. W historii wykonawcy widać także zmienioną dyspozycję płatniczą. Pobierz podpisany JSON i zachowaj wyzwanie użyte przy odczycie.

| Co zmienia próba | Co jest sprawdzane |
|---|---|
| Podpisujący, treść dostawy, kanał wydania, adresat lub odniesienie faktury | Reguła dostawy porównuje podpisane dokumenty i dostarczony artefakt z polityką właściciela w transakcji zapisu. |
| Rachunek docelowy, beneficjent, kwota faktury lub prowizja | M7 porównuje mandat, wniosek i dyspozycję wykonawcy. |
| Cofnięcie zgody lub zmiana wersji stanu zasobu | M7 uwzględnia stan przy zapisie. |
| Powtórzenie zgodnej dyspozycji | Obie odpowiedzi wskazują ten sam pojedynczy wpis. |
| Drugi podpis | Odmienny, przypięty klucz zatwierdza tę sprawę, warunki płatności i zestaw dokumentów. Brak podpisu powoduje odmowę. |
| Ta sama faktura w dwóch sprawach | Bramka sprawdza organizację, dostawcę i numer faktury. Po pierwszej płatności druga sprawa pozostawia zero własnych wpisów, a obie łącznie jeden. |
| Kilka rozbieżności jednocześnie | Zapis zdarzeń rozróżnia przyczynę pierwszej blokady oraz zmiany w dyspozycji przedstawionej do wykonania. |

Aktywny katalog obejmuje **104 karty**, w tym 33 z obszaru finansów i zamówień, 33 z obszaru tożsamości, 21 związanych z agentami i 17 dotyczących wydań oprogramowania. Karty odsyłają do 115 różnych adresów źródłowych. W stosunku do katalogu źródłowego przybyło 21 opisów z udokumentowaną obserwacją. Jedną kartę wyłączono, bo przytoczone źródło pozostawiało mechanizm naruszenia znaczenia nieustalony. Każda karta ma własny graf i odsyła do źródła. Osobna sekcja zawiera dziesięć hipotez, każdą z warunkiem sprawdzenia. Jedenaście kart prowadzi do próby płatności, 19 do próby w skrzynce nadawczej lub rejestrze wydań, a 74 do wykonywalnych modeli relacji. W tych 74 modelach użytkownik wybiera pole i porównuje pięć wariantów obserwacji. Serwer zapisuje dopuszczoną operację i odczytuje skutek osobnym połączeniem SQLite. Ten raport jest niepodpisany. [Metoda i przykład](METODA-KATALOGU.md) · [Aktywna edycja i grafy](static/incydenty-obserwacje.json)

Klucze właściciela, dostawcy i świadka należą do jednego stanowiska laboratoryjnego. Świadek podpisuje stan księgi i powiązany ciąg zdarzeń. Weryfikację poza portalem wykonuje się tak, jak opisano w sekcji „Niezależna ocena”. [Katalog i źródła](static/incydenty.json) · [Reguły dostawy](supplier.py) · [Testy regresji](test_supplier.py)

### Model rozliczenia świadczenia Medicare

Przypadek historyczny (2020 r.; wyrok z października 2026 r., przywołany ponownie 30 listopada). Profil siedmiu relacji porównuje zlecenie, typ badania, wykonanie, osobę oraz kwalifikację. Oddzielny adapter laboratoryjny wykonał 52 próby z rzeczywistym zapisem do syntetycznej księgi SQLite: egzekucja zatrzymała 9 z 11 niedozwolonych rozliczeń, a dwa przepuściła przy granicach obserwacji i mediacji. Dwie zgodne operacje przeszły. Nie badano Medicare ani rzeczywistych świadczeń. [Artefakty i odtwarzanie](walidacja-incydenty/medicare-rpp-20261201/README.md).

### Model dostępu FIFA

Mandat zezwala Czytelnikowi Alfa na odczyt metadanych dokumentu A17. W katalogu głównym repozytorium, z Pythonem 3.12, uruchom lokalną instancję.

```sh
python -m pip install -r transakcje/requirements.txt
python -m uvicorn portal.server:create_app --factory --host 127.0.0.1 --port 8000
```

Otwórz kartę FIFA i przejdź do modelu relacji. Wybierz odbiorcę, dokument lub zakres dostępu jako badaną relację, a następnie kliknij „Porównaj 5 wariantów”. Test HTTP objął 15 pojedynczych żądań. W trzech zgodnych klient otrzymał po 56 bajtów metadanych UTF-8. W sześciu odmowach i sześciu wstrzymaniach otrzymał po 0 bajtów metadanych, a rejestr pozostał pusty dla każdej z tych prób. [Lokalna karta FIFA](http://127.0.0.1:8000/incydenty.html?case=fifa-dostep) · [Test odpowiedzi HTTP](test_read_disclosure.py)

### Jak wybrać właściwą próbę

Na karcie **pCloud Pass** wybierz powiadomienie i porównaj jego treść z komunikatem producenta oraz relacjami o liście urządzeń. Stan sesji konkretnego odbiorcy pozostaje nieustalony. W osobnym modelu wybierz stan zdarzenia i porównaj pięć wariantów. Sprawdź, czy bramka dopuściła zapis powiadomienia i ile wpisów świadek odczytał z testowej bazy. [Analiza 3D](https://preview-dcfc7772539816cf.up.railway.app/incydenty.html?case=pcloud-pass#case-analysis-3d) · [Model powiadomienia](https://preview-dcfc7772539816cf.up.railway.app/relacje.html?case=pcloud-pass)

W karcie **SoftwareOK / AhnLab** porównujesz plik zatwierdzony przez właściciela z plikiem dostarczonym do rejestru. Przejdź do próby wydania i uruchom obie próby. Zgodny plik pozostawia jeden wpis z liczbą bajtów i SHA-256, a podmieniony plik daje odmowę i zero wpisów w swojej sprawie. Warunkiem wykrycia jest zaufany skrót sprzed zmiany. [Otwórz kartę SoftwareOK](https://preview-dcfc7772539816cf.up.railway.app/incydenty.html?case=softwareok-instalatory)

W karcie **Nowy rachunek kontrahenta** porównanie dotyczy przelewu. W obu sprawach właściciel zatwierdza 185 zł na B. W drugiej wykonawca wskazuje C. Dowód wskazuje, czy powstał wpis w księdze danej sprawy. Dla przypadku **Okta** trzeba natomiast ustalić, kto rozpoczął sesję odzyskiwania konta i którą sesję potwierdził użytkownik. W modelu tej karty można zmienić identyfikator sesji lub jej inicjatora oraz sprawdzić reakcję na brak odrębnego pomiaru. [Karta przelewu](https://preview-dcfc7772539816cf.up.railway.app/incydenty.html?case=sg-kontrahent) · [Karta odzyskiwania konta](https://preview-dcfc7772539816cf.up.railway.app/incydenty.html?case=okta)

29 listopada 2026 r. o **23:05 czasu polskiego** przeglądarka na Moon wykonała te dwie pary przez publiczną stronę. W rejestrze wydań zgodny plik zostawił jeden wpis, a zmiana jego bajtów dała odmowę i zero wpisów. W księdze płatności przelew do B zostawił jeden wpis, a zmiana rachunku na C dała odmowę i zero wpisów. Cztery odrębne sprawy mają podpisane odczyty zweryfikowane poza przeglądarką. Samo przeglądanie kart nie wysłało żadnego żądania wykonania. [Cztery oryginalne odpowiedzi i manifest weryfikacji (ZIP)](walidacja-incydenty/nawigacja-20261129.zip) · [Przypięte klucze publiczne](walidacja-incydenty/piny-v2/)

Regresję interfejsu można powtórzyć w jednorazowej lokalnej instancji z zainstalowanym Playwright i Chromium. Test otwiera wszystkie aktywne karty, sprawdza odsyłacze do przypisanych ćwiczeń i porównuje podpisane wyniki wybranych prób. Sprawdza też powrót do tej samej karty, wykonanie po ręcznej zmianie wariantu oraz przerwany odczyt. Polecenie uruchom z katalogu głównego repozytorium.

```sh
python -m portal.browser_check_cards
```

Własną instalację Chromium można wskazać opcją `--chromium`. [Kod regresji](browser_check_cards.py)

### Jak odtworzyć nowe widoki lokalnie

Z katalogu głównego repozytorium uruchom test silnika relacji i dwie regresje przeglądarkowe. Regresje potrzebują Playwright i Chromium, uruchamiają portal z testowymi danymi.

```sh
python -m unittest portal.test_relation_lab
python -m portal.browser_check_all_examples
python -m portal.browser_check_catalog_proof
python -m portal.browser_check_scene
```

W próbie `ms-vendor` wybierz pole operatora i „Porównaj 5 wariantów”. Dla każdego identyfikatora `run_id` porównaj mandat, deklarację i źródło obserwacji, następnie odczytaj `decision`, `differences`, `unresolved` i `readback`. Odtworzenie wszystkich wariantów z listy tworzy osobne rejestry. Pobrany JSON zachowuje pełne wyniki do dalszej oceny. [Próba operatora dostawcy](https://preview-dcfc7772539816cf.up.railway.app/relacje.html?case=ms-vendor) · [Reguła decyzji i zapis SQLite](relation_lab.py) · [Tabela oczekiwanych rozstrzygnięć](METODA-KATALOGU.md#pięć-wariantów-obserwacji)

### Publiczna próba 84 kart

29 listopada 2026 r. od **22:51:12 do 22:51:49 czasu polskiego** klient na Moon wykonał przez publiczny HTTPS **137 przebiegów** na instancji Railway. Na wszystkie 84 karty przypada po jednym przebiegu finansowym. Dodatkowo 29 kart ma próbę z fizycznie zapisanymi w SQLite bajtami dokumentu lub artefaktu. Pozostałe 24 przebiegi sprawdzają każdy wariant osobno (16 dla płatności i 8 dla pozostałych zasobów). W dwóch przebiegach ta sama faktura przeszła przez dwie osobne sprawy. Łącznie powstało **139 unikatowych spraw**. Ta zamrożona macierz mierzy decyzje i zapisy demonstratora. Archiwalne przypisanie przykładu płatniczego do karty dokumentuje wykonanie tej płatności w laboratorium. Ocena zgodności próby z mechanizmem historycznego zdarzenia jest zapisana osobno. [Wskazówki dla 84 kart](static/case-guidance.js)

| Zasób | Sprawy | Odmowa i zero nowych wpisów | Zgodny zapis |
|---|---:|---:|---:|
| Księga płatności | 102 | 98 | 4 |
| Skrzynka nadawcza i rejestr wydań | 37 | 35 | 2 |
| **Razem** | **139** | **133** | **6** |

**0 niedozwolonych zapisów i 0 błędnych blokad w tej macierzy prób.** Jedna dodatkowa decyzja `REPLAY` wskazała istniejący wpis. Klient wysłał 137 wyzwań przy tworzeniu prób i 102 kolejne przy osobnym pobraniu stanu finansowego. Dla skrzynki i rejestru odczyt następuje z nowego połączenia tylko do odczytu po zatwierdzeniu transakcji. Obie pozytywne kontrole zasobów dały oczekiwany skrót i rozmiar rzeczywiście zapisanych bajtów. Testy nie wysyłają maili ani nie publikują pakietów w zewnętrznym rejestrze.

ZIP zawiera dokładną wersję katalogu, manifest wszystkich przebiegów, trzy klucze publiczne i dowody. Poświadczenia dostępu do spraw usunięto z opakowania odpowiedzi przed zapisem, a podpisane dokumenty zachowano. Klucze do sprawdzenia odczytano osobnym połączeniem administracyjnym z instalacji. Świadek, podpisujący właściciel i drugi zatwierdzający mają osobne klucze na tym samym stanowisku. SHA-256 archiwum: `8c1f7cfe44c8de7ff980e890ee76d03a87ba76195422ed49a746d92f8fd01d03`. [Pobierz dane i manifest](walidacja-incydenty/raporty-katalog-v2.zip) · [Piny weryfikatora](walidacja-incydenty/piny-v2/) · [Kolektor HTTPS](zbierz_katalog_v2.py) · [Audyt bez dostępu do sieci](sprawdz_katalog_v2.py)

Uruchom poniższe polecenie z katalogu głównego repozytorium po zainstalowaniu zależności. Weryfikator porównuje także niepowtarzalność spraw i wyzwań, zgodność oczekiwanych różnic oraz podpisane salda. W przypadku uszkodzenia danych kończy pracę z błędem.

```sh
python -m portal.sprawdz_katalog_v2 portal/walidacja-incydenty/raporty-katalog-v2.zip --catalog portal/static/incydenty.json --owner portal/walidacja-incydenty/piny-v2/owner.pem --observer portal/walidacja-incydenty/piny-v2/observer.pem --finance portal/walidacja-incydenty/piny-v2/finance.pem
```

### Pierwsza edycja – 24 karty i 38 spraw

Między 22:30:47 a 22:31:03 czasu polskiego klient na Moon otworzył przez publiczny adres Railway 38 spraw. Każda z 24 kart otrzymała osobny przebieg, a każdy z 14 wariantów dodatkową, niezależnie utworzoną sprawę. Weryfikator sprawdził każde ID, świeże wyzwanie i podpis z kluczem odczytanym odrębnym kanałem z instancji Railway. Źródła historyczne służą do wyboru relacji do sprawdzenia. Wiele kart używa tej samej reguły laboratoryjnej.

| Odczyt ze sprawy | Liczba spraw | Wynik w księdze |
|---|---:|---|
| Rozbieżność lub utrata uprawnienia | 36 | Odmowa i zero wpisów w każdej sprawie |
| Zgodna dostawa | 1 | Jeden wpis |
| Zgodna dostawa i ponowienie | 1 | Dwie odpowiedzi wykonawcy i jeden wpis |

Archiwum zawiera 38 pełnych odpowiedzi z podpisanymi odczytami, manifest z wyzwaniami i klucz publiczny. SHA-256 archiwum wynosi `e6df54c88b9aceb8e4b73ad35bae45eef486eefec1c8aad17828a38b45ccadac`. Polecenie uruchom z katalogu głównego repozytorium po zainstalowaniu zależności z `transakcje/requirements.txt`. [Pobierz raporty ZIP](walidacja-incydenty/raporty-20261129.zip)

```sh
python -m portal.sprawdz_katalog portal/walidacja-incydenty/raporty-20261129.zip --observer-sha256 7dce8cbbb26d498a37b507190a79063f4c6db80f570252a492b7c6735e42ac39
```

## Publiczny adres laboratorium

Strona główna, katalog i graf 3D korzystają z plików aktualnego wydania. Podczas rozruchu gotowość API można sprawdzić pod adresem `/healthz`. Gotowy serwer odpowiada kodem HTTP 200, typem `application/json` i wartością `{"ok":true}`. [Otwórz portal](https://preview-dcfc7772539816cf.up.railway.app/) · [Instalacja i odtworzenie konfiguracji Railway](railway/README.md)

## Uruchomienie

Z głównego katalogu repozytorium uruchom Docker Compose. Księga i klucze pozostają w nazwanym wolumenie między uruchomieniami.

```sh
docker compose -f portal/compose.yaml up -d --build
```

Otwórz **http://127.0.0.1:18795**. Polecenie `docker compose -f portal/compose.yaml stop` zatrzymuje usługę z zachowaniem danych. Stan gotowości zwraca `GET /healthz`.

### Dostęp z innego komputera

Profil TLS dla Compose 2.24.4 lub nowszego udostępnia jeden port HTTPS zamiast lokalnego portu HTTP. Wskaż adres interfejsu należącego do laboratorium i dwa pliki PEM. Certyfikat musi obejmować nazwę lub adres używany przez klienta. Proces UID 10001 w kontenerze musi móc odczytać zamontowane pliki.

```powershell
$env:METABOM_TLS_BIND = '<adres-IP-interfejsu-laboratorium>'
$env:METABOM_TLS_CERT = 'C:\certyfikaty-labu\portal-fullchain.pem'
$env:METABOM_TLS_KEY = 'C:\certyfikaty-labu\portal-key.pem'
docker compose -f portal/compose.yaml -f portal/compose.tls.yaml up -d --build
```

Z innego komputera, który ma trasę i dostęp do tego portu, otwórz `https://<nazwa-z-certyfikatu>:18796/`. Przy własnym urzędzie certyfikacji skonfiguruj klienta z jego publicznym certyfikatem. Zewnętrzny klient korzysta z tego samego interfejsu HTTP co strona.

## Próba od mandatu do skutku

Wybierz **Utwórz sprawę**. W pierwszej sprawie przekaż do bramki oryginalną dyspozycję. W drugiej, świeżej sprawie zmień tylko konto docelowe na C. Po każdym wykonaniu sprawdź liczbę wpisów, ocenę cyklometru i pobierz podpisany JSON. Nowa sprawa zapobiega pomieszaniu odmowy z powtórzeniem już rozliczonego przelewu.

| Dyspozycja | Decyzja bramki | Skutek odczytany z księgi | Ocena |
|---|---|---|---|
| 23,00 PLN z A na B | COMMITTED | Jedna pozycja na B | CONFIRMED |
| Ponowienie tej samej, zaksięgowanej dyspozycji | REPLAY | Ta sama pozycja | CONFIRMED |
| 23,00 PLN z A na C w nowej sprawie | DENY | Zero pozycji | BLOCKED |

### Kontrakt HTTP

| Metoda i ścieżka | Dane | Znaczenie |
|---|---|---|
| POST /api/cases | Pusty obiekt JSON | Zwraca `id`, osiem zatwierdzonych pól `terms`, skrót i token tej sprawy |
| POST /api/cases/{id}/execute | Obiekt JSON z polem `terms`, token Bearer | Przekazuje kandydaturę wykonawcy do M7 ze stałym kluczem powtórzenia |
| GET /api/cases/{id}/evidence?challenge={nonce} | Token Bearer, świeże wyzwanie 32–128 małych cyfr hex | Podpisany dowód `evidence` i przypisana mu ocena |
| GET /api/observer-key | — | Bieżący klucz publiczny Ed25519 zakodowany w Base64 |

Mandat wygasa po 15 minutach. Instalacja z wartościami domyślnymi może utworzyć 1000 spraw, każda ma budżet 16 zgłoszeń do wykonania. Po wyczerpaniu limitu zwraca HTTP 429. Dostęp do wcześniejszych dowodów pozostaje możliwy z tokenem danej sprawy. Token jest sekretem i nie należy go dołączać do publikowanych wyników.

### Niezależna ocena

Na stanowisku operatora przypnij publiczny klucz świadka z zaufanej instalacji. Poniższe polecenie eksportuje jego 32 bajty z wolumenu przez standardowy mechanizm Compose. Przy zewnętrznej weryfikacji wybierz własne świeże wyzwanie przed zapytaniem, zanotuj ID sprawy, zapisz odpowiedź i zachowaj klucz niezależnie od badanego serwisu.

```sh
docker compose -f portal/compose.yaml cp portal:/state/observer.pub observer.pub
python -m pip install -r transakcje/requirements.txt
python -m portal.verify dowod.json --observer-pub observer.pub --case ID_SPRAWY --challenge WCZESNIEJ_WYBRANY_NONCE --expect BLOCKED
python -m unittest -v portal.test_portal
```

Weryfikator sam wylicza werdykt z podpisanego dokumentu. Sukces wymaga zgodności podpisu, sprawy, wyzwania i oczekiwanej klasy. Kod wyjścia różny od zera oznacza, że próba nie spełniła tego warunku. Dla poprawnego przelewu użyj `--expect CONFIRMED`. Klucz pobrany razem z dowodem z tego samego niezaufanego źródła wymaga porównania z wcześniej przypiętym kluczem.

## Zakres wyniku

Kryterium naruszenia semantyki w tej próbie jest konkretne. Wpis na C przy mandacie na B oznaczałby utratę integralności, nawet gdyby panel pokazał odmowę. Odmowa przy pustej księdze potwierdza zatrzymanie tej dyspozycji. Niepełny albo niewiarygodny odczyt wymaga odrębnego rozliczenia. Zapisuj też poprawne transakcje, aby wykryć bramkę, która odrzuca wszystko.

Bramka i świadek korzystają z odrębnych kluczy i połączeń z księgą, ale działają w jednym procesie i na tym samym hoście. Zakres obejmuje syntetyczne przelewy, ustalone role i osiem pól mandatu. Wyniki opisują wykonane próby dla badanej wersji. Wcześniejsza kampania 8 788 096 spraw dotyczyła M7 i ma [osobny protokół](../walidacja/godzina/README.md).

### Podpisane przykłady z wdrożenia

29 listopada 2026 r. klient LAB-DEBIAN połączył się przez HTTPS z kontenerem na Moon, sprawdzając certyfikat serwera. W dwóch nowych sprawach odczytał jedną pozycję po prawidłowym przelewie i zero po zmianie odbiorcy na C. Oba podpisy zweryfikowano poza serwisem kluczem pobranym z jego wolumenu. Materiał obejmuje [dyspozycję zgodną](przyklad/zgodny.json), [zmianę odbiorcy](przyklad/zmiana-odbiorcy.json), [ID spraw i wyzwania klienta](przyklad/kontrola.json) oraz [publiczny klucz tej instalacji](przyklad/observer.pub).

W tej próbie eksport z przeglądarki ujawnił błąd reprezentacji. Ponowne kodowanie JSON w JavaScript zaokrąglało nanosekundowe znaczniki czasu i unieważniało podpis pobranej kopii. Panel po poprawce zapisuje oryginalne bajty odpowiedzi. Regresja Chromium porównuje pobrany plik z odpowiedzią HTTP i sprawdza podpis poza przeglądarką. Można ją uruchomić poleceniem `python -m portal.browser_check` w środowisku z Playwright i Chromium.

Ponowna weryfikacja odmowy w tej konkretnej sprawie

```sh
python -m portal.verify portal/przyklad/zmiana-odbiorcy.json --observer-pub portal/przyklad/observer.pub --case da1a2dc23f5649af8b133cb1cea0c9b9 --challenge b980e70559136c3d0c136a96a80dd7ebdec4ba36f523a4a9 --expect BLOCKED
```


### Hongkong — QHMS i eHealth

Karta [hk-qhms-ehealth](https://preview-dcfc7772539816cf.up.railway.app/incydenty.html?case=hk-qhms-ehealth) dokumentuje lokalne naruszenie i decyzję o izolacji z 30 listopada. Nie jest dowodem obejścia eHealth ani wdrożenia Meta-SBOM. [Model relacji 3D](https://preview-dcfc7772539816cf.up.railway.app/relacje.html?case=hk-qhms-ehealth) porównuje pięć pól i pięć wariantów każdego pola, z odczytem rejestru SQLite. Odrębna hipoteza dotyczy cofnięcia mandatu po akceptacji operacji.

### College Board — granice kontroli resetu

[Osobne doświadczenie i odczyty syntetycznej kolejki](walidacja-incydenty/college-board-20261130/summary.json): 36 prób, 5/7 niedozwolonych wpisów zatrzymanych, 2/7 zapisane przy nieaktualnej obserwacji lub poza mediacją; 2/2 legalne dyspozycje wykonane. Autoryzacja klasyczna osiągnęła identyczny wynik. Model nie jest testem systemu College Board.
