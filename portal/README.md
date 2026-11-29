# Meta-SBOM · Laboratorium przelewów

Właściciel zatwierdza przelew **23,00 PLN z A na B**. W panelu można zachować kwotę i wskazać C. Obie dyspozycje mają poprawną składnię, lecz pieniądze otrzymałby inny odbiorca. Bramka M7 porównuje je z mandatem przed pierwszym wpisem w księdze SQLite. Świadek odczytuje zdarzenia i księgę w jednej transakcji tylko do odczytu, podpisuje wynik, a cyklometr klasyfikuje zaobserwowany skutek.

W tym projekcie **Meta-SBOM** oznacza opis procesu zapisany w formacie Meta-BOM. Dla konkretnej sprawy łączy mandat, wersję, uczestników, żądanie wykonania, decyzję i faktyczne zapisy. Podpis obejmuje identyfikator sprawy i wyzwanie klienta. Każda sprawa otrzymuje odrębną organizację laboratoryjną, początkowe salda i losowy token. Mandat wystawia serwer według stałego scenariusza. Środki są syntetyczne.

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
