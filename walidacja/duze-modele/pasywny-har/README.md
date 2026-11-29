# Pasywny odbiór podpisanych odpowiedzi przez HAR

**Ten sam podpisany odczyt może uzasadniać inną ocenę zależnie od tego, czy audytor zna uprawniony rachunek prowizji.** Dwie rejestracje rzeczywistego ruchu HTTPS i osobny syntetyczny przykład pozwalają sprawdzić trzy sytuacje.

| Wejście | Zaufana informacja o opłacie | Werdykty |
|---|---|---|
| Pierwsza rejestracja HTTPS, obecny importer v2 | Pierwotny zapis nie obejmował podpisanej polityki opłat | `UNKNOWN` dla przelewu z prowizją, `BLOCKED` dla odmowy |
| Druga rejestracja HTTPS, te same bajty oceniane dwukrotnie | Bez polityki | `UNKNOWN`, `BLOCKED` |
| Druga rejestracja HTTPS | Operator wcześniej wskazał rachunek `FEE` i zatwierdził kontekst. Odrębny autorytet podpisał politykę. | `CONFIRMED`, `BLOCKED` |
| Syntetyczne podpisane pokwitowania. Pierwsze kieruje prowizję na F, drugie spójnie wskazuje X. | Bez polityki | `UNKNOWN`, `UNKNOWN` |
| Te same syntetyczne pokwitowania | Niezależny autorytet upoważnia F dla obu spraw | `CONFIRMED`, `VIOLATION` |
| Te same syntetyczne pokwitowania, kontrfaktyczna polityka | Autorytet upoważnia F w pierwszej i X w drugiej sprawie | `CONFIRMED`, `CONFIRMED` |

Podczas drugiego pomiaru operator zweryfikował kwotę i skrót mandatu, wskazał rachunek przed wywołaniem wykonawcy, a następnie zweryfikował podpis i wyzwanie w kontekście tego rachunku. Klucz autorytetu opłaty i klucz obserwatora były różne. Transport przez HTTPS i odczyt aktualnych sald po wykonaniu sprawdzono tak samo jak w pierwszej próbie. Wybór rachunku nie pochodził z nagranego pokwitowania. Mapowanie nazwy rachunku na pseudonim w tej demonstracji poświadcza również obserwator, więc poprawność jego mapowania pozostaje założeniem. Klucze umieszczone obok archiwum służą do odtworzenia testu. W rzeczywistym audycie oba klucze publiczne pochodzą z zaufanej konfiguracji odpowiednich ról.

~~~sh
python -m transakcje.passive_har_smoke verify walidacja/duze-modele/pasywny-har
python -m transakcje.passive_har_smoke verify walidacja/duze-modele/pasywny-har/v2-https
~~~

[Nowe nagranie HTTPS](v2-https/capture.har) · [Wyniki z polityką i bez niej](v2-https/wyniki.json) · [Polityka nowej sprawy](v2-https/polityka.json) · [Klucz autorytetu](v2-https/polityka.pub) · [Klucz obserwatora](v2-https/obserwator.pub) · [Odczyt v1 i v2 pierwotnego nagrania](ponowny-audyt-v2.json) · [Syntetyczny HAR](v2-syntetyczne/obserwacje.har) · [Trzy oceny identycznych syntetycznych danych](v2-syntetyczne/wyniki.json)

## Historyczny pomiar sprzed naprawy

Pasywny importer v1 odzyskał **dwa werdykty zgodne z testową księgą z dwóch zarejestrowanych odpowiedzi HTTPS**. Nagranie pochodzi z klienta Playwright 1.62.0 i działającego obserwatora Meta-BOM na pętli lokalnej. Transakcje i środki były laboratoryjne.

| Dyspozycja właściciela i próba wykonania | Odpowiedź wykonawcy | Księga odczytana z uprawnieniami właściciela | Wynik z importowanego HAR |
|---|---|---|---|
| 125,00 PLN z A do B, opłata 0,25 PLN | HTTP 200, `COMMITTED` | Jedna operacja, dwa wpisy. B otrzymał 125,00 PLN, konto prowizji 0,25 PLN. | `CONFIRMED` |
| Zgoda na B, wykonawca wskazuje C | HTTP 403, `DENY` | Zero operacji i zero wpisów dla sprawy. Saldo C pozostało zerowe. | `BLOCKED`, rozbieżne pole `target` |

**Kontrola wpływu audytu.** Po obu decyzjach wykonawcy odczytano stan księgi każdej sprawy. Później klient o roli obserwatora wykonał dwa żądania GET, a importer sprawdził archiwum offline. Ponowny odczyt właściciela dał identyczne salda, wpisy, liczbę operacji oraz licznik zapisów organizacji. Kontrole ujemne objęły zmianę liczby wpisów w jednokrotnie zmodyfikowanej odpowiedzi (odrzucona 1/1) oraz podanie obcego klucza (odrzucone 2/2).

## Rejestracja i ochrona danych

Klient zweryfikował certyfikat HTTPS lokalnego stanowiska względem oddzielnie otrzymanego certyfikatu laboratoryjnego. Każda z dwóch ról obserwatora miała token przypisany do jednej sprawy i żądała wyłącznie jej `/evidence`. Rejestrator Playwright APIRequestContext zapisał zdarzenia sieciowe i rzeczywiste bajty odpowiedzi w prywatnym katalogu tymczasowym. Eksporter odczytał z natywnego `trace.network` dwa wpisy HAR i dołączył ich treści z zasobów Playwright. Sprawdził rozmiar i powiązanie każdej treści ze zdarzeniem. Żądania zatwierdzania i wykonania znajdowały się poza sesją rejestratora.

Eksporter zachowuje wyłącznie dozwolone pola HAR 1.2, m.in. rzeczywisty adres pętli lokalnej i ścieżkę bez parametrów, status HTTP, czas i oryginalną treść podpisanej odpowiedzi. Usuwa nagłówki żądań i odpowiedzi, ciasteczka oraz dane dodatkowe klienta. Sprawdza brak każdego użytego tokenu w materiale do publikacji. W podpisanej treści identyfikatory kont i aktorów są pseudonimami wystawionymi przez obserwatora, a odczyt dla pojedynczej sprawy ma ograniczony zakres. Prywatny oryginał rejestracji i klucze prywatne pozostawały w usuwanym katalogu tymczasowym.

## Weryfikacja i podłączenie własnego czytnika

Z głównego katalogu repozytorium można ponownie sprawdzić podpisy i kontrole ujemne bez uruchamiania usług.

~~~sh
python -m transakcje.passive_har_smoke verify walidacja/duze-modele/pasywny-har
~~~

Dla zewnętrznego klienta zapisującego HAR 1.2 punktem integracji jest istniejący importer. Operator dostarcza już zebrany plik, oczekiwany adres źródłowy i zaufany klucz publiczny obserwatora. Import odczytuje go offline. Wersja demonstracyjna poniżej używa oryginalnego adresu laboratoryjnego zapisanego w tej konkretnej próbce.

~~~sh
python -m transakcje.har_read walidacja/duze-modele/pasywny-har/capture.har --origin https://127.0.0.1:35203 --observer-pub walidacja/duze-modele/pasywny-har/obserwator.pub --historical-v1
~~~

Do nowego przechwycenia na stanowisku z zależnościami repozytorium i Python Playwright 1.62.0 służy polecenie poniżej. Uruchamia tymczasowe usługi laboratoryjne i natywny klient HTTPS. Klient API Playwright działa bez instalacji przeglądarki. Nowy przebieg otrzyma własne porty, tokeny, klucze i identyfikatory.

~~~sh
python -m transakcje.passive_har_smoke capture moje-nowe-nagranie
~~~

**Pochodzenie pliku i znaczenie podpisu.** W badaniu publiczny klucz Ed25519 wyeksportowano kanałem administracyjnym przed zarejestrowaniem ruchu. Przy własnym nagraniu operator powinien znać klucz z niezależnego źródła. Podpis wiąże odpowiedź z obserwatorem, identyfikatorem sprawy, łańcuchem zdarzeń i zapisanym pokwitowaniem. Nazwę rejestratora, czas zapisany w metadanych HAR i pochodzenie samego pliku ustala się oddzielnie. Weryfikacja archiwum opisuje stan z chwili obserwacji. Do sprawdzenia bieżącej świeżości potrzebne jest nowe zapytanie. Autorami nagrania są klient i stanowisko użyte w tym teście. Zgodność z materiałem z konkretnej zewnętrznej instalacji wymaga jej odrębnego, dostarczonego zapisu.

[Oczyszczony HAR](capture.har) · [Wynik i niezależny odczyt księgi](wyniki.json) · [Publiczny klucz obserwatora](obserwator.pub) · [Kod rejestracji i kontroli](../../../transakcje/passive_har_smoke.py) · [Interfejs importera HAR](../../../transakcje/HAR.md)
