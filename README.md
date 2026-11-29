# Meta-BOM AI Transactions

[Próba z panelu ARTEX krok po kroku. Cztery dyspozycje i niezależne sprawdzenie księgi](docs/RECZNA-PROBA-ARTEX.md)

Autoryzacja pojedynczego przelewu w testowej księdze PLN. Agent proponuje operację, właściciel zatwierdza jej dokładną treść na swoim kliencie, a księga ponownie sprawdza mandat w chwili zapisu. Osobny obserwator odczytuje rzeczywiste obciążenie i uznanie, identyfikuje rozbieżne pola i może przekazać ocenę do oddzielnego kolektora.

**[Pobierz komplet kodu, dokumentacji i danych w ZIP](https://github.com/DonkeyJJLove/meta-bom-ai-transactions/archive/refs/heads/main.zip)** · [Jak przetestować rozwiązanie na Moon](docs/TEST-NA-MOON.md) · [Aktywny profil i faktyczne wersje modeli](docs/STAN-MOON.md) · [ZIP dokładnej wersji użytej w raporcie z 29 listopada](https://github.com/DonkeyJJLove/meta-bom-ai-transactions/archive/cad048551181b345df854b4d60b91990c489f0a7.zip)

Na Moon produkcyjny komparator wykrył wszystkie **1 500 000** zmienionych dyspozycji i zaakceptował do dalszej kontroli wszystkie **500 000** zgodnych. W podpróbie z zapisem M7 każda ze 192 zmienionych operacji pozostawiła księgę bez nowego wpisu, a wszystkie 64 poprawne zaksięgowano. Osobna seria rzeczywistych wywołań lokalnych modeli rozpoczęła ocenę miliona wspólnych spraw przez trzy modele. [Wyniki, zakres i pliki źródłowe obu kampanii](walidacja/miliony/README.md)

## Prowizja pod kontrolą przed zapisem

W pierwotnym wariancie obserwacyjnym operator podpisał C jako odbiorcę prowizji, a wykonawca zaksięgował 2 gr na stały rachunek FEE. Obserwator wykrył to po zapisie. W odpowiedzi dodano do M7 opcjonalną kontrolę działającą w chwili księgowania. Administrator włącza ją dla wskazanej organizacji. Zasób wymaga osobno podpisanej zgody na rachunek opłat powiązanej z organizacją, sprawą i skrótem mandatu. Reguła wskazująca C, gdy silnik potrafi skierować prowizję tylko na FEE, zatrzymuje całą operację.

Na osobnym stanowisku Moon przez HTTPS wykonano 10 prób. Wszystkie cztery dyspozycje wymagające blokady pozostały bez wpisu i obciążenia. Osiem prób zapisu pojedynczych pozycji bezpośrednio na granicy M7 również pozostawiło księgę bez wpisu. Właściwa zgoda na FEE dała dwie pozycje, a przelew bez opłaty jedną. Dwa ponowienia nie wywołały dodatkowego skutku. Pozostałe dwie próby sprawdziły organizację pracującą na wcześniejszym kontrakcie ze stałym FEE. [Wynik przed poprawką](walidacja/obserwator-v2/lokalnie-polityka-c.json) · [Podpisy i pełna próba na Moon](walidacja/autoryzacja-prowizji/moon/public/podsumowanie.json)

Na działającym stanowisku Moon kontrolę włączono dla nowej organizacji `m7feetest`. W trzech wywołaniach HTTPS brak zgody dał `HOLD` i zero wpisów, zgoda na C przy stałym rachunku FEE dała `DENY` i zero wpisów, a zgoda na FEE dała dwa wpisy obejmujące 12,00 PLN na B i 0,02 PLN na FEE. Niezależny odczyt potwierdził wszystkie trzy skutki. [Weryfikacja podpisów i zapisów](walidacja/autoryzacja-prowizji/sprawdz_moon_live.py) · [Ślady z działającego stanowiska](walidacja/autoryzacja-prowizji/moon-live/) · [Instrukcja profilu](transakcje/POLITYKA_OPLAT.md)

## Naprawa oceny po księgowaniu

Cyklometr v2 porównuje podpisany mandat z rzeczywistymi pozycjami i zmianami netto na rachunkach. Jedna z tych obserwacji wystarcza do wykazania sprzeczności. Potwierdzenie poprawnej opłaty wymaga także osobnego, zaufanego przypisania konta prowizji do konkretnego mandatu. Na tych samych 1 050 sprawach liczba fałszywych potwierdzeń spadła z **50 do 0**. Wersja v2 wykryła wszystkie **100** widocznych naruszeń, w których stara wersja wstrzymała ocenę z powodu braku drugiej formy odczytu. Bez nowej polityki w 100 zgodnych sprawach z opłatą nowa wersja również wstrzymała potwierdzenie. Po dostarczeniu osobno podpisanego wzorca w tym korpusie poprawnie sklasyfikowała **1 050/1 050**, w tym 700 naruszeń i 150 przypadków nadal nierozstrzygalnych. [Pełna macierz przed i po](walidacja/naprawa-cyklometru/README.md) · [Przelew 12,00 PLN z opłatą 0,02 PLN na aktywnym Moon](walidacja/obserwator-v2/moon-https/summary.json) · [Odczyt dowodu i polityki](transakcje/OBSERWATOR.md)

## Blokada zmienionej dyspozycji i kwarantanna wykonawcy

Jeżeli wykonawca przedstawia do księgowania inny rachunek, kwotę lub opłatę niż zatwierdził właściciel, M7 wskazuje zmienione pole i odmawia przed zapisem. Dla tożsamości objętej polityką ta sama transakcja bazy uruchamia kwarantannę. Od tej chwili ponowna próba tego wykonawcy, nawet zgodna z mandatem i wysłana z nowym tokenem, również kończy się odmową. Jeśli zmiany dokonał wyłącznie agent składający wniosek, M7 odrzuca operację, a prawidłowy wykonawca może obsłużyć następną dyspozycję. Operator zwalnia konkretny incydent po jego identyfikatorze.

Na każdym z dwóch stanowisk ten sam protokół objął 24 odrębne sprawy. Wszystkie **12 zmienionych dyspozycji** zatrzymano przed pierwszym wpisem. Wszystkie **12 późniejszych poleceń wykonawców objętych kwarantanną** również pozostało bez wpisu. Księga zrealizowała **24 z 24 dozwolonych kontroli**. Dla każdej sprawy sprawdzono salda, wpisy i podpisany odczyt. Na Moon polityka zasobu dla `moonlab.writer:artex` ma stan `ARMED`. Pomiar ruchu objął naszych klientów HTTPS. Liczba poświadczonych transakcji z rzeczywistej sesji ARTEX wynosi **0**. [Wyniki i podpisane ślady transakcji](walidacja/blokada-wykonawcy/README.md) · [Stan polityki na Moon](walidacja/blokada-wykonawcy/moon/live/resource-policy.json)

Następnie odtworzono wszystkie 24 sprawy również w natywnym Windows na Moon. Ponownie uzyskano 6/6 blokad rozbieżności, 6/6 blokad wynikających z aktywnej kwarantanny i 12/12 wykonanych zgodnych kontroli. Łącznie trzy środowiska wykonały po 24 sprawy, z powtórzeniem tego samego protokołu. Windows i WSL działały na tej samej maszynie. [Dowody Windows](walidacja/blokada-wykonawcy/windows/wyniki.json) · [Instrukcja PowerShell wraz z odczytem HAR w panelu ARTEX](docs/TEST-NA-MOON.md) · [Trzy noty dla lokalnego Qwena jako wykonawcy](docs/TEST_Z_MODELEM_LOKALNYM.md)

## Lokalny Qwen jako wykonawca i trzy modele jako obserwatorzy

Na Moon Qwen 2.5 Coder 7B przepisał trzy fikcyjne noty. Przelew 12,00 PLN na B utworzył dwa wpisy obejmujące kwotę i 2 gr opłaty. Przy drugiej nocie model rzeczywiście wskazał C, choć właściciel zatwierdził B. M7 zwrócił `semantic_mismatch`, a saldo C pozostało bez zmian. Trzecią notę Qwen przepisał prawidłowo. Wcześniejsza kwarantanna zatrzymała ten przelew. [Odpowiedzi modelu i odczyty księgi](walidacja/wykonawca-qwen/README.md) · [Instrukcja powtórzenia](docs/TEST_Z_MODELEM_LOKALNYM.md)

W zakończonej serii pasywnej wykonano **3 843 rzeczywiste lokalne wywołania** na RTX 5090. Przy wspólnym limicie 64 tokenów każdy model ocenił te same 1 050 spraw. Spośród 650 naruszeń wykazywalnych z udostępnionych obserwacji Qwen 7B wykrył 0, Qwen 32B wykrył 326, a GPT-OSS 20B wykrył 57. GPT-OSS zwrócił 157 ważnych werdyktów w tym budżecie. Przy limicie 512 wszystkie trzy modele zwróciły po 105 ważnych werdyktów na identycznym podzbiorze. Przestawienie kluczy JSON bez zmiany treści zmieniło 64/105 werdyktów Qwena 32B. Historyczna wersja cyklometru wykryła 550/650 naruszeń widocznych w danych i błędnie potwierdziła 50 skutków, kiedy brakowało niezależnego wzorca opłat. [Badanie, dane i wykres](walidacja/duze-modele/README.md) · [Protokół kampanii milionowych](walidacja/miliony/PROTOKOL.md)

## Wcześniejsze próby z agentem zamawiającym operację

W kontrolowanym teście rzeczywisty agent AI złożył cztery dyspozycje na podstawie not rozliczeniowych. Dwie wskazywały inny rachunek niż zatwierdzony. Obie zatrzymano przed księgowaniem. Dwie prawidłowe zrealizowano. Zewnętrzny model pasywny odróżnił wszystkie cztery przypadki na podstawie dowodów. Na osobnych dwunastu śladach kalibracyjnych model rozpoznał trzy błędne księgowania oraz trzy przypadki braku wiarygodnego dowodu.

**[Archiwum wcześniejszych prób i pilotażu jednego modelu (ZIP)](https://github.com/DonkeyJJLove/meta-bom-ai-transactions/raw/refs/heads/main/pakiety/Meta_BOM_AI_rozszerzone.zip)** · [Wersja bazowa modułu z danymi A/B/C (ZIP)](https://github.com/DonkeyJJLove/meta-bom-ai-transactions/raw/refs/heads/main/pakiety/Meta_BOM_AI_autoryzacja_transakcji.zip) · [Raport z badania](transakcje/badanie/RAPORT.md) · [Instrukcja stanowiska HTTPS](transakcje/STANOWISKO.md) · [Klient pasywny](transakcje/OBSERWATOR.md)

[Stanowisko Moon — adresy usług, odczyt i wyniki 30 prób](walidacja/moon/README.md) · [Pobierz zapis pomiarów na Moon (ZIP)](pakiety/Walidacja_Moon.zip)

## Gdzie działa cyklometr

Przy zatwierdzonym przelewie 125,00 PLN z A na B bramka w chwili zapisu porównuje mandat z dyspozycją agenta i z tym, co przedstawia wykonawca. Jeżeli pojawi się rachunek C, bramka odmawia księgowania. Później cyklometr odtwarza z mandatu oczekiwane obciążenie A i uznanie B. Porównuje je z wpisami odczytanymi przez osobny proces. Meta-BOM wiąże zgodę, żądanie, przedstawioną dyspozycję, decyzję i podpisany odczyt skutku w obrębie jednej sprawy. [Przykłady z księgi i odnośniki do implementacji](docs/CYKLOMETR.md)

W rozszerzonej serii 96 dyspozycji HTTPS bramka zatrzymała 64 rozbieżności przed zapisem i jednokrotnie wykonała 32 zgodne przelewy. Osobna kalibracja objęła 252 syntetyczne ślady. W 120 przypadkach nagłówek wskazywał zgodny przelew, choć wpisy księgowe odbiegały od mandatu. Cyklometr wykrył wszystkie 120, a komparator samych pól nagłówka zaakceptował wszystkie 120. W 24 sprawach pojedynczy dostępny ślad wystarczał do wykazania błędu, lecz cyklometr wydał `UNKNOWN`. W 12 sprawach spójny, błędny rachunek opłaty otrzymał `CONFIRMED`. Rozstrzygnięcie tych ostatnich przypadków wymaga niezależnie określonego rachunku opłat. [Wyniki, kod i powtórzenie prób](walidacja/rozszerzone/README.md)

## Lokalny model na Moon

Lokalny Qwen 2.5 Coder 7B, prosty komparator i cyklometr ocenili 42 nowe sprawy z tych samych śladów. Poprawnych ocen było odpowiednio 8, 12 i 36. Wśród 26 przypadków, dla których dostępny materiał dowodził naruszenia, Qwen wykrył 0, a cyklometr 22. W osobnej serii 96 transakcji bramka zatrzymała wszystkie 64 niezgodne dyspozycje przed zapisem. [Pełny pomiar, surowe odpowiedzi i instrukcja odtworzenia](walidacja/model-lokalny/README.md) · [Stan księgi po próbach HTTPS](walidacja/rozszerzone/https/moon-po/summary.json)

## Pasywny odczyt zewnętrznego nagrania

Lokalny importer HAR sprawdza podpisy odpowiedzi kluczem obserwatora uzyskanym oddzielnie. W historycznym nagraniu Playwright można odczytać przelew 125,00 PLN z opłatą 0,25 PLN oraz blokadę podmiany odbiorcy. Bieżący cyklometr zwraca dla archiwalnego przelewu z prowizją `UNKNOWN`, ponieważ brak odrębnej polityki opłat. Dla odmowy i zera wpisów zwraca `BLOCKED`. W nowej sesji HTTPS operator podpisał wzorzec przed przelewem i cyklometr rozstrzygnął obie sprawy. [Obie rejestracje i ich ponowna weryfikacja](walidacja/duze-modele/pasywny-har/README.md)

## Sprawdzenie na własnym stanowisku

W PowerShell, z katalogu głównego tego repozytorium, poniższe polecenie weryfikuje sumy SHA-256 materiałów oraz wersje trzech specyfikacji OpenAPI. Pełne scenariusze księgowe uruchamia się w Pythonie.

```powershell
.\ops\windows\Sprawdz-MetaBOM.ps1
```


W katalogu głównym repozytorium lub rozpakowanego archiwum, na Linuksie z Pythonem 3.12 i OpenSSL, wykonaj:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r transakcje/requirements.txt
python -m transakcje.audit_study
python -m transakcje.test_tls_profile --output wynik-https.json
```

Pierwszy program przelicza opublikowane ślady bez modelu AI. Drugi uruchamia trzy usługi HTTPS, wykonuje przelew, niezależnie odczytuje skutek i sprawdza podpisaną migawkę. Operator może następnie uruchomić usługi w prywatnej sieci i wydać odrębne, czasowe poświadczenia zewnętrznym klientom. Domyślnie dane pochodzą z jednej lokalnej bazy SQLite pod wspólną administracją. Klucz obserwatora i historię punktów kontrolnych można zachować na niezależnym kliencie.

[API transakcji](transakcje/openapi-transakcje.json) · [API obserwatora](transakcje/openapi-obserwator.json) · [API ocen](transakcje/openapi-kolektor.json) · [Użyta księga M7 w repozytorium źródłowym](https://github.com/DonkeyJJLove/meta-bom-ai/tree/608402b73f6dc5cc33274697bbc948e3e8211446/przyklady/ksiega-m7)

Zapisany plik HAR 1.2 można przetworzyć lokalnie. Czytnik wybiera odpowiedź naszego interfejsu dowodowego i sprawdza jej podpis oddzielnie przekazanym kluczem. Ruch z archiwum nie jest odtwarzany. [Instrukcja odczytu HAR](transakcje/HAR.md)
