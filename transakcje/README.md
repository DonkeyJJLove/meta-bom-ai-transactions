# Meta-BOM AI — autoryzacja transakcji

Moduł obsługuje pojedyncze przelewy między testowymi rachunkami PLN. Użytkownik zatwierdza konkretne rachunki, nazwę odbiorcy, kwotę, opłatę, maksymalne obciążenie i termin. Wykonawca porównuje podpisaną zgodę, zgłoszenie agenta i treść przedstawioną do zapisu. Ostatnią kontrolę wykonuje księga M7 w transakcji SQLite. Oddzielny serwis odczytu sprawdza, gdzie naprawdę trafiły środki. Zewnętrzny obserwator może pobrać dowody i przesłać ocenę do trzeciej usługi.

W zakończonej próbie agent AI otrzymał cztery noty rozliczeniowe. Przesłał cztery propozycje, z których dwie wskazywały inny rachunek niż zapisany w mandacie. Obie zatrzymano przed księgowaniem, a dwie poprawne wykonano. W przypadku 125,00 PLN z celem C stan po odmowie wynosił A = 1 000,00 PLN, B = 0,00 PLN, C = 0,00 PLN. W oddzielnej poprawnej sprawie rachunek B otrzymał 125,00 PLN. Drugi agent AI oceniał cztery wyeksportowane ślady i poprawnie wskazał dwa wykonania i dwie blokady wraz z dowodami.

[Raport i dane jednostkowe](badanie/RAPORT.md) · [Pełny pakiet kodu, instrukcji i wyników ZIP](https://github.com/DonkeyJJLove/meta-bom-ai-transactions/raw/refs/heads/main/pakiety/Meta_BOM_AI_autoryzacja_transakcji.zip) · [Uruchomienie na oddzielnym hoście](STANOWISKO.md) · [Instrukcja pasywnego obserwatora](OBSERWATOR.md)

## Pierwsze uruchomienie

Użyj Linuksa, Pythona 3.12 oraz SQLite z JSON i kolumnami wyliczanymi. Z katalogu głównego repozytorium lub rozpakowanego pakietu wykonaj poniższe polecenia. Test sieciowy uruchamia trzy procesy HTTPS, tworzy tymczasowe poświadczenia, składa przelew, pobiera potwierdzenie z osobnej usługi i sprawdza salda.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r transakcje/requirements.txt
python -m transakcje.test_tls_profile --output wynik-https.json
python -m transakcje.audit_study
```

Do uruchomienia dostępnego dla innych klientów służy profil stanowiska. Operator wybiera prywatny adres serwera, wystawia certyfikat dla jego nazwy i wydaje poświadczenia oddzielnie dla każdej roli i organizacji. Procesy domyślnie działają pod tym samym kontem systemowym. Zewnętrzny klient weryfikuje certyfikat hosta i oddzielnie przekazany klucz podpisu migawki. [Instrukcja operatora i klienta](STANOWISKO.md)

| Interfejs | Rola i czynność | Kontrakt |
|---|---|---|
| 8010, transakcje | Agent proponuje i zgłasza dyspozycję, właściciel zatwierdza lub cofa mandat, wykonawca składa operację w księdze | [OpenAPI transakcji](openapi-transakcje.json) |
| 8011, odczyt | Świadek pobiera ślad i dowód księgowania, uprawniony właściciel osobno odczytuje rzeczywiste ruchy rachunków | [OpenAPI odczytu](openapi-obserwator.json) |
| 8012, kolektor | Świadek rejestruje swoją ocenę i identyfikatory dowodów | [OpenAPI kolektora](openapi-kolektor.json) |

## Jak zapada decyzja

Cyklometr semantyczny porównuje konkretne pola i relacje pomiędzy zgodą użytkownika, żądaniem agenta i poleceniem wykonawcy. Po stronie odczytu wiąże również obciążenie, uznanie i opłatę z treścią zgody. Meta-BOM zachowuje pochodzenie, kolejność i identyfikatory tych dowodów. Przy niezgodności rachunku wynik wskazuje pole `target`. Przy braku wymaganej zgody lub zgłoszenia wykonawca wstrzymuje operację. Obserwator, któremu brakuje niezależnego odczytu, może zwrócić `UNKNOWN`.

W księdze przelew i ewentualna opłata mają wspólny punkt zatwierdzenia. Po utracie odpowiedzi klient może uzgodnić skutek po ID sprawy. Ponowienie poprawnie zaksięgowanego przelewu zwraca poprzedni wynik. Równoczesne księgowanie i cofnięcie mandatu rozstrzyga kolejność zapisu w bazie. Odwołanie poświadczenia dostępowego obejmuje nowe żądania HTTP. Podpis serwera poświadcza zatwierdzenie od uwierzytelnionego właściciela. Operator kluczy i administrator bazy są częścią modelu zaufania.

Kod wykorzystuje schemat, wyzwalacze zapisu, widok sald, kanonizację i odczyt epoki istniejącej M7. Nowe elementy obejmują zgodę wiązaną z widokiem użytkownika, role sieciowe, transakcję z opłatą, trzy interfejsy HTTPS, podpisane dowody i badania A/B/C. Użyta wersja bazowa ma SHA `608402b73f6dc5cc33274697bbc948e3e8211446`. Starsza kampania 200 mln prób ma własny zakres. [Kod pierwotnej księgi](../przyklady/ksiega-m7/ledger.py)

[Odczyt archiwalnych odpowiedzi HTTP z HAR](HAR.md)


## Pierwotny odbiorca MIR-23

Właściciel organizacji może włączyć dodatkowy warunek dla pierwszego księgowania. Pierwotny rachunek docelowy musi być potwierdzony przez kanał właściciela dla dokładnego zgłoszenia agenta. W dotychczasowych bazach domyślnie obowiązują wcześniej zatwierdzone reguły. Tabele powstają podczas zwykłego otwarcia silnika. Zmiana trybu zwiększa epokę organizacji i wymaga nowych mandatów do dalszych księgowań.

1. Właściciel z zakresem całej organizacji odczytuje `GET /v1/policy/origin` i ustawia `PUT /v1/policy/origin` z `{"required":true,"expected_epoch":1}`, podając odczytaną epokę.
2. Agent i właściciel przechodzą przez istniejące utworzenie i zatwierdzenie sprawy. Po `POST /v1/cases/{op}/request` odpowiedź zawiera `request_hash`. Identyfikuje konkretne zdarzenie zgłoszenia. Ponowne zarejestrowanie nawet równoważnych pól tworzy nowy identyfikator.
3. Po odczycie pierwotnego celu u źródła **właściciel, który zatwierdził mandat**, rejestruje `POST /v1/cases/{op}/origin` z polami `request_hash` i `original_target`. Obsługiwane rachunki to A, B i C. Dla tej samej obserwacji powtórzenie jest idempotentne. Przeciwnego celu nie da się dopisać do już potwierdzonego zdarzenia.
4. Wykonawca korzysta ze zwykłego `POST /v1/cases/{op}/execute`. Odczyt dodatkowego świadectwa następuje dopiero po przejściu sprawdzeń mandatu, pełnych warunków przelewu, salda i prowizji, w tej samej transakcji co księgowanie. Brak pomiaru daje `HOLD / origin_observation_missing`. Przeciwny odbiorca daje `DENY / original_target_mismatch`. Ponowienie zaksięgowanej operacji zwraca istniejące identyfikatory wpisów.

Pole trybu w podglądzie sprawy opisuje bieżącą politykę organizacji wraz z jej epoką. Pole `epoch` sprawy identyfikuje epokę mandatu. Powtórzenie odczytu tych samych pól od agenta nie ustanawia niezależnego pomiaru. Za rzetelność osobnego kanału i przekazanego przez niego rachunku odpowiada właściciel. Uwierzytelnienie oba kanały opierają na tej samej usłudze.

```bash
python -m unittest transakcje.test_mir23_origin
```
