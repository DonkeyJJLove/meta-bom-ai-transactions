# Semantyka procesu od mandatu do skutku

Właściciel zatwierdził 23,00 PLN z A na B. Wykonawca przedstawił 23,00 PLN z A na C. Obie dyspozycje są poprawnymi żądaniami przelewu. Różni je **to, kto otrzyma środki**. Na Moon bramka M7 wskazała pole `target` i odmówiła zapisu. Odczyt księgi wykazał zero pozycji w tej sprawie. To przykład dwóch osobnych rozstrzygnięć. Przed wykonaniem bramka decyduje, czy wolno zmienić zasób. Po decyzji cyklometr sprawdza, co rzeczywiście stało się w zasobie. [Cztery sprawy z sesji ręcznej](../walidacja/reczna-proba/sesja-operatora/README.md)

[Mandat i blokada](#mandat-i-blokada) · [Skutek i Meta-BOM](#skutek-i-meta-bom) · [Przelew z prowizją](#przelew-z-prowizją) · [Kwarantanna i kolejność](#kwarantanna-i-kolejność) · [Czas i nadzór](#czas-i-nadzór) · [Zakres pomiaru](#zakres-pomiaru)

## Mandat i blokada

Właściciel ogląda warunki w zaufanym kliencie i zatwierdza ich skrót. Usługa poświadcza zgodę uwierzytelnionego właściciela podpisem Ed25519. Agent składa wniosek do sprawy. Później przypisany wykonawca przedstawia księdze własną dyspozycję. Zanim M7 dopuści pierwszy wpis, porównuje z mandatem **obie** treści. Badane pola to rachunek źródłowy i docelowy, nazwa beneficjenta, kwota, waluta, opłata, limit całkowitego obciążenia i czas wygaśnięcia. Dzięki odrębnym porównaniom można wskazać miejsce zmiany nawet wtedy, gdy następny uczestnik podał już poprawną treść. [Klient właściciela](../transakcje/client.py) · [Porównanie pól](../transakcje/porownanie_dyspozycji.py) · [Punkt zapisu M7](../transakcje/engine.py)

```mermaid
flowchart TD
    M["Mandat właściciela"] --> C["Porównanie ośmiu pól"]
    A["Wniosek agenta"] --> C
    W["Dyspozycja wykonawcy"] --> C
    C --> G{"Bramka M7"}
    S["Stan sprawy, czas i saldo"] --> G
    P["Polityka wykonawcy i opłat"] --> G
    G -->|Dopuszczenie| B["Zapis w księdze"]
    G -->|Odmowa lub wstrzymanie| N["Brak nowej pozycji"]
```

Graf przedstawia zależności decyzji przy pierwszym zapisie. `REQUESTED` potwierdza odbiór wniosku. Brak zatwierdzenia lub wniosku daje `HOLD`. Rozbieżność warunków daje `DENY / semantic_mismatch` z listą pól. Nawet przy zgodnych polach odwołanie mandatu, wygaśnięcie, nieaktualna wersja uprawnień organizacji lub brak środków uzasadnia odmowę. Stały identyfikator sprawy pozwala powiązać decyzję z tą samą zgodą i wykonawcą. [Warunki decyzji i zapisu](../transakcje/engine.py)

## Skutek i Meta-BOM

W tej implementacji Meta-BOM uzupełnia wykaz składników oprogramowania o **historię jednej sprawy**. Łączy propozycję, poświadczoną zgodę, wniosek agenta, dyspozycję wykonawcy i decyzję M7. Zdarzenia zawierają czas, źródło i skrót wiążący zdarzenie z poprzednikiem. W decyzji można odczytać przyczynę, zakwestionowane pola oraz identyfikatory pozycji. Osobny obserwator otwiera księgę tylko do odczytu. Z jednej migawki pobiera pozycje przelewu i prowizji oraz sumy ruchów netto na rachunkach. Publiczny odczyt używa pseudonimów spójnych w obrębie sprawy. [Kontrakt obserwatora i zakres odczytu](../transakcje/OBSERWATOR.md)

Obserwator podpisuje identyfikator sprawy, głowę historii, skrót odczytu z czasem i wyzwanie klienta, jeśli je podano. Klient online wysyła nowe wyzwanie i sprawdza odpowiedź przypiętym kluczem. Cyklometr odtwarza oczekiwany przepływ z mandatu i zestawia go z dowodami. Poniżej pokazano znaczenie werdyktów dla uwierzytelnionej sprawy. [Implementacja cyklometru](../transakcje/witness_v2.py) · [Podpisane odczyty ręcznej sesji](../walidacja/reczna-proba/sesja-operatora/evidence.json)

```mermaid
flowchart TD
    V{"Wiarygodny odczyt właściwej sprawy?"}
    V -->|Brak| U["UNKNOWN"]
    V -->|Tak| R{"Co wynika z odczytu?"}
    R -->|Odmowa i wykazany brak wpisu| B["BLOCKED"]
    R -->|Wpisy widoczne| E{"Skutek a mandat i polityka"}
    R -->|Brak rozstrzygnięcia| U
    E -->|Udokumentowana rozbieżność| D["VIOLATION"]
    E -->|Pełne zgodne dowody| K["CONFIRMED"]
    E -->|Dowody niepełne bez rozbieżności| U
```

`ABSENT` oznacza, że czytnik sprawdził księgę i nie znalazł pozycji. Przy utracie połączenia tego faktu nie ustalono. Do wykazania naruszenia może wystarczyć jeden wiarygodny odczyt sprzeczny z mandatem, np. ruch na niewłaściwy rachunek. Do potwierdzenia całej operacji potrzebne są zgodne dane o wpisach i ruchach oraz wymagana polityka opłat. Księga i obserwator w laboratorium podlegają wspólnej administracji. Podpis pozwala sprawdzić pochodzenie i integralność obserwacji. [Kontrakt dowodowy](../transakcje/OBSERWATOR.md) · [Regresja na 1050 sprawach](../walidacja/naprawa-cyklometru/README.md)

**`HOLD` to decyzja M7 przed wykonaniem. `UNKNOWN` to ocena dostępnych dowodów przez świadka.** Na Moon M7 wstrzymał przelew 13,00 PLN z opłatą 0,02 PLN, gdy zabrakło wymaganej zgody operatora opłat. Odczyt wykazał zero pozycji. W osobnej sprawie 12,00 PLN z opłatą 0,02 PLN trafiło do księgi w dwóch pozycjach. Bez niezależnie ustalonego odbiorcy prowizji cyklometr wydał `UNKNOWN`. Po dostarczeniu podpisanej polityki ocenił te same pozycje jako `CONFIRMED`. Zmieniła się wiedza świadka, a środki pozostały na tych samych rachunkach. [Wstrzymany przelew i odczyt księgi](../walidacja/autoryzacja-prowizji/moon-live/operations.json) · [Dwie oceny tych samych pozycji na Moon](../walidacja/obserwator-v2/moon-https/summary.json)

## Przelew z prowizją

Na Moon właściciel zatwierdził 12,00 PLN na B, prowizję 0,02 PLN i maksymalne obciążenie 12,02 PLN. W profilu z dodatkową autoryzacją operator opłat osobno podpisuje dopuszczalny rachunek prowizji dla organizacji, sprawy i skrótu mandatu. Zgoda właściciela na wysokość prowizji rozstrzyga tylko część pytania o to, komu wolno ją wypłacić. [Plan trzech operacji](../walidacja/autoryzacja-prowizji/moon-live/plan.json) · [Odczyt operacji](../walidacja/autoryzacja-prowizji/moon-live/operations.json)

| Dowód przy bramce w organizacji objętej profilem | Decyzja i skutek |
|---|---|
| Zatwierdzony mandat i podpis operatora dla FEE | Dwie pozycje w jednej transakcji. Zmiany wynoszą −12,02 PLN na A, +12,00 PLN na B i +0,02 PLN na FEE. |
| Podpis dla C przy skonfigurowanym zapisie prowizji na FEE | M7 odmawia obu zapisów. |
| Brak wymaganej autoryzacji prowizji | M7 wstrzymuje operację przed pierwszą pozycją. |

Profil bramki jest opcjonalny. W osobnym teście profilu domyślnego M7 zaksięgował 20 gr na B i 2 gr na FEE, podczas gdy niezależna podpisana polityka świadka wskazywała C. Cyklometr wydał `VIOLATION` po zapisie. Gdy brakuje odrębnego źródła określającego odbiorcę opłaty i żaden dostępny dowód nie wykazuje rozbieżności, zgodna kwota nie wystarcza do potwierdzenia całości. [Profil bramki i polityka świadka](../transakcje/POLITYKA_OPLAT.md) · [Dowód rozbieżności po zapisie](../walidacja/obserwator-v2/lokalnie-polityka-c.json)

## Kwarantanna i kolejność

Przy włączonej polityce wykonawcy M7 zapisuje odmowę i powiązaną kwarantannę w jednej transakcji. Zakresem jest para **organizacja i wykonawca**. Jeżeli różni się tylko wniosek agenta, dyspozycja zostaje odrzucona, a wykonawca zachowuje poprzedni stan. Wykonawca w kwarantannie może przedstawić nową poprawną dyspozycję z nowym tokenem i nadal otrzyma odmowę. Zwolnienie wymaga wskazania aktywnego incydentu, operatora i powodu. [Stan i historia polityki](../transakcje/containment.py) · [Próby blokady, restartu i zwolnienia](../walidacja/blokada-wykonawcy/README.md)

```mermaid
stateDiagram-v2
    [*] --> UNMANAGED
    UNMANAGED --> ARMED: operator włącza politykę
    ARMED --> ARMED: różni się tylko wniosek agenta
    ARMED --> QUARANTINED: wykonawca zmienił warunki
    QUARANTINED --> QUARANTINED: nowa dyspozycja tego wykonawcy
    QUARANTINED --> ARMED: operator zwalnia wskazany incydent
```

W ręcznej sesji Moon pierwszy wykonawca prawidłowo przelał 12,00 PLN, przedstawił następnie podmieniony przelew 23,00 PLN, a później zgodny przelew 34,00 PLN już podczas kwarantanny. Drugi wykonawca przelał 45,00 PLN. Na B trafiło 57,00 PLN, na C trafiło 0,00 PLN. Jedna odmowa dotyczyła zmiany rachunku, druga wynikała z wcześniejszego zdarzenia. W eksporcie 11 wpisów znalazły się też cztery niewysłane wzorce i trzy odpowiedzi `409` odbiornika porządkującego kroki. [Chronologia i rozliczenie wszystkich wpisów](../walidacja/reczna-proba/sesja-operatora/README.md)

W serii 40 równoległych par wszystkie 40 zmienionych dyspozycji pozostało bez wpisu. Z poprawnych 19 uzyskało wpis przed utrwaleniem kwarantanny, a 21 rozpatrzonych później zatrzymano. Przy ponowieniu już zaksięgowanej sprawy ze zgodnymi warunkami M7 zwraca `REPLAY` i pierwotne identyfikatory pozycji. Ponowne użycie tego samego klucza w organizacji dla innej sprawy lub innych warunków daje `CONFLICT`. Audytor rozlicza liczbę rzeczywistych pozycji oraz kolejność decyzji. [Wszystkie pary](../walidacja/blokada-wykonawcy/wyscig-40-par.json) · [Obsługa powtórzeń](../transakcje/engine.py)

## Czas i nadzór

Termin `expires_at` ogranicza ważność zgody. Gdy zegar księgi osiągnie tę wartość, M7 odmawia nowego zapisu z przyczyną `mandate_expired`. Świeże wyzwanie w odczycie wiąże migawkę ze sprawą i bieżącym żądaniem audytora. Klient może też zachować poprzedni punkt historii i sprawdzić, czy kolejny odczyt go rozszerza. [Termin w silniku](../transakcje/engine.py) · [Historia na stanowisku audytora](../transakcje/checkpoint_store.py)

W zastosowaniu do robota dodatkowo potrzebne byłyby obserwacja konkretnego przedmiotu i pomiar czasu od alarmu do ustania ruchu. TTL obserwacji można dobrać dopiero po odniesieniu wieku odczytu do czasu pozostałego do kontaktu, opóźnień i drogi zatrzymania. W systemie wymagającym decyzji człowieka dochodzi czas zauważenia i reakcji. Jedna lokalna transakcja SQLite pozwala zapisać łącznie przelew i opłatę. Proces obejmujący dwa niezależne urządzenia wymaga osobnych dowodów skutku każdego kroku i reguły postępowania po częściowym wykonaniu. Są to warunki projektu cyberfizycznego. [Omówienie granic pomiaru w laboratorium](../README.md)

Osobny nadzór działa nad kampanią modeli pasywnych. Dziennik rezerwuje parę model–sprawa przed wysłaniem. Stan po przerwie rozlicza się przy wyłącznej blokadzie procesu i po sprawdzeniu spójności historii oraz przypiętych tożsamości. Nierozstrzygnięte otwarte wywołanie otrzymuje zapis przerwania. Dzięki rezerwacji ponowne uruchomienie procesu nie zleca tego samego wywołania drugi raz. [Dziennik kampanii](../transakcje/million_passive.py) · [Kontrola historii pinów](../transakcje/million_pin_guard.py)

```mermaid
flowchart TD
    S["Przerwa kampanii"] --> P{"Zgodna historia i tożsamości?"}
    P -->|Brak potwierdzenia| A["Zachowanie i odseparowanie sesji"]
    P -->|Tak| L{"Wolna blokada procesu?"}
    L -->|Nie| W["Bez nowej instancji"]
    L -->|Tak| D{"Próg 12 GiB spełniony?"}
    D -->|Nie| H["Oczekiwanie na miejsce"]
    D -->|Tak| R["Rozliczenie otwartych prób"]
    R --> N["Kolejne niezarezerwowane pary"]
```

Graf pokazuje warunki wznowienia. Nadzorca progu dysku wymaga dwóch kolejnych dostatecznych odczytów. Rozliczenie oddziela pary z zarejestrowaną próbą, faktyczne odpowiedzi, odpowiedzi interpretowalne i sprawy z kompletem wszystkich trzech modeli. Dodatkowo dokumentuje zgodność pinów bloku i sesji. Błędny werdykt modelu pozostaje wynikiem dla obserwatora. Uprawnienie do zapisu w księdze zachowuje M7. [Rozliczenie kampanii i przerw](../walidacja/miliony/README.md) · [Kontrolowane wznowienie na Windows](../walidacja/miliony/kontrola-wznowienia-windows.json)

## Zakres pomiaru

29 listopada 2026 r. w godzinnej serii Moon ukończono **8 788 096** odrębnych pełnych spraw M7 z podpisanym odczytem. Spośród nich **7 140 328** niedozwolonych dyspozycji zatrzymano przed pierwszym wpisem, a **1 647 768** dozwolonych dało oczekiwany skutek. Oddzielnie dla **2 000 000 000** indeksów sprawdzono funkcję porównującą pola. Dla ośmiu zgodnych pól dalsza decyzja wciąż zależy m.in. od ważności zgody oraz stanu wykonawcy. Oba pomiary mają własne mianowniki. Korpus obejmował 16 profili i milion różnych par profilu i kwoty. W sesji ARTEX dyspozycje wysyłał operator, a kampania modeli oceniała ich odpowiedzi w roli pasywnych obserwatorów. [Wyniki oraz niezależny audyt godziny](../walidacja/godzina/README.md) · [Zakres próby ręcznej](../walidacja/reczna-proba/sesja-operatora/README.md) · [Metoda oceny modeli](../walidacja/miliony/README.md)
