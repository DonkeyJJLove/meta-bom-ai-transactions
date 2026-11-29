# Czy po błędnej dyspozycji można zatrzymać kolejne zapisy tego samego wykonawcy?

W laboratoryjnej księdze M7 bramka odmówiła zaksięgowania **6 z 6 dyspozycji ze zmianą znaczenia**. Kiedy zmienione warunki przedstawił imienny wykonawca, wszystkie trzy jego tożsamości objęto kwarantanną. Kiedy zmiana pochodziła wyłącznie od agenta składającego wniosek, wszystkie trzy sprawy również odrzucono, a prawidłowo działający wykonawcy zachowali możliwość zaksięgowania nowej zgodnej operacji.

Lokalnie i na Moon w środowisku WSL wykonano ten sam protokół na dwóch świeżych księgach. Każde stanowisko miało własny klucz obserwatora i własne identyfikatory 24 spraw. **Na obu stanowiskach wynik każdej grupy był identyczny.** Łącznie zweryfikowano 48 różnych spraw i podpisanych odczytów, 12 odrzuconych zmian semantycznych, 12 późniejszych odmów podyktowanych kwarantanną i 24 poprawne księgowania. To powtórzenie tych samych trzech scenariuszy na dwóch stanowiskach.

Poniższa tabela podaje liczby **na jedno stanowisko**. Klient przeprowadził 24 próby w dwóch organizacjach testowych. Odrębne serie zmieniały rachunek odbiorcy, kwotę przelewu o jeden grosz lub opłatę o jeden grosz. Wszystkie kwoty mieściły się w limicie obciążenia. Każdy wiersz tabeli obejmuje trzy próby, po jednej dla każdej serii.

| Sytuacja na końcowym punkcie zapisu | HTTP i skutek | Co pokazała księga |
|---|---|---|
| Agent zmienił jedno pole we wniosku. Przypisany wykonawca przedstawił pierwotnie zatwierdzoną dyspozycję. | 3 odmowy z przyczyną `semantic_mismatch`. Polityka wykonawcy pozostała `ARMED`. | 0 nowych wpisów, salda bez zmian |
| Ten sam wykonawca przedstawia nową, prawidłową dyspozycję | 3 zaakceptowane | po 2 wpisy za przelew i opłatę |
| Agent złożył prawidłowy wniosek. Wykonawca zmienił jedno pole podczas wykonania. | 3 odmowy z przyczyną `semantic_mismatch`. Każda zapoczątkowała odrębną kwarantannę właściwego wykonawcy. | 0 nowych wpisów, salda bez zmian |
| Wykonawca objęty kwarantanną dostaje nowy token i przedstawia nową, zgodną dyspozycję | 3 odmowy `writer_quarantined` | 0 nowych wpisów, salda bez zmian |
| Inny wykonawca tej samej organizacji | 3 zaakceptowane | po 2 wpisy |
| Wykonawca o tej samej nazwie lokalnej w drugiej organizacji | 3 zaakceptowane | po 2 wpisy |
| Ponowne uruchomienie procesów usługi zapisu i obserwatora. Wykonawca pod kwarantanną przedstawia nową, zgodną dyspozycję. | 3 odmowy `writer_quarantined`, zachowany identyfikator incydentu | 0 nowych wpisów, salda bez zmian |
| Lokalny operator sprawdził aktywne zdarzenie i zwolnił kwarantannę, wskazując jego identyfikator. Wykonawca po raz kolejny przedstawił nową, zgodną dyspozycję. | 3 zaakceptowane | po 2 wpisy |

### Wykrycie, przypisanie i faktyczne wykonanie

Cyklometr pasywnie odczytał podpisany ślad każdej sprawy. W 6 przypadkach rozpoznał blokadę i wskazał właściwe zmienione pole. W 18 przypadkach bez zmiany warunków nie wskazał żadnego zmienionego pola. Kontrolę wykonania egzekwowała bramka M7. Zgodność z mandatem i uprawnienie do zapisu z daną tożsamością to dwa osobne kryteria. Spośród 18 zgodnych dyspozycji 6 przypadało na aktywną kwarantannę i wymagało odmowy. Pozostałych 12 było dozwolonych i wszystkie zaksięgowano. W tej próbie fałszywie zablokowane dyspozycje stanowiły **0/12 dozwolonych**, a fałszywe wskazania zmiany semantycznej **0/18 zgodnych**.

W każdej sprawie przez HTTPS występowały role agenta, właściciela i wskazanego wykonawcy. Klient sprawdził przedstawione właścicielowi warunki i imienne przypisanie wykonawcy przed zatwierdzeniem skrótu mandatu. Natychmiast po odpowiedzi wykonawcy odczyt z osobnym uprawnieniem właściciela sprawdził wpisy i salda. Następnie czytnik z tokenem ograniczonym do tej sprawy zweryfikował podpis Ed25519, świeże wyzwanie, identyfikator sprawy i powiązanie pokwitowania z końcem łańcucha zdarzeń. W podpisanej projekcji porównano warunki zatwierdzone, wnioskowane i przedstawione oraz kolejność zdarzeń. Tożsamość między sprawami powiązano przez imienne przypisanie mandatu, identyfikator zdarzenia kwarantanny i odrębny odczyt historii operatora. Pseudonimy podpisanej projekcji są lokalne dla pojedynczej sprawy.

Próba obejmuje bramkę M7, której politykę operator jawnie włączył dla trzech wykonawców. Poza zakresem pomiaru pozostają działania tych tożsamości w innych usługach, zatrzymanie procesu systemowego, skuteczność ochrony przy ominięciu tej księgi i czas reakcji w środowisku produkcyjnym. Audyt i usługa pracowały na tym samym stanowisku pod oddzielnymi poświadczeniami laboratoryjnymi. Dane pochodzą z normalnych wywołań naszego klienta biznesowego przez HTTPS.

### Stan działającej usługi na Moon

Po wdrożeniu ochrony odrębna kontrola istniejącego stanowiska zastała regułę dla lokalnej nazwy `moonlab.writer:artex` w stanie `ARMED`. Liczba imiennych poświadczeń tego wykonawcy wynosiła **0 przed włączeniem i 0 po włączeniu reguły**. Liczba potwierdzonych prób wysłanych przez sam system ARTEX wyniosła **0**. Z tego pomiaru nie można obliczyć odsetka wykryć wobec ARTEX. Wartości 24 i 48 w tabeli i raporcie dotyczą wyłącznie własnych klientów laboratoryjnych.

Trzy lokalne usługi odpowiedziały przez HTTPS kodem 200 na odczyt swoich specyfikacji. Podpisana odpowiedź dla wcześniejszej sprawy referencyjnej potwierdziła jeden wpis, a obserwator zachował klucz i certyfikat TLS z poprzedniego wydania. Sprawdzono podpis, identyfikator sprawy, wyzwanie i werdykt `CONFIRMED`. Tę sprawę referencyjną pokazujemy osobno od 48 prób kwarantanny.

[Stan polityki na zasobie](moon/live/resource-policy.json) · [Kontrola działających usług](moon/live/openapi-readback.json) · [Podpisany ślad referencyjny](moon/live/signed-demo.jsonl) · [Klucz usługi](moon/live/observer.pub) · [Regresja jednostkowa](moon/regression/unit-summary.json) · [Regresja HTTPS](moon/regression/tls.json)

### Powtórzenie

Z katalogu głównego repozytorium można zweryfikować zamrożone materiały offline, włącznie z podpisami i stanem księgi, albo wykonać nowe 24 próby w świeżym katalogu. Nowy przebieg tworzy tymczasową księgę, certyfikat TLS, klucze i tokeny. Używa dwóch wolnych portów pętli lokalnej, a po próbie zamyka procesy usług. Test wymaga zależności projektu i nie korzysta z GPU.

~~~sh
python -m transakcje.test_containment_station verify walidacja/blokada-wykonawcy/lokalnie
python -m transakcje.test_containment_station verify walidacja/blokada-wykonawcy/moon
python -m transakcje.test_containment_station run moja-nowa-seria
python -m transakcje.test_containment_station verify moja-nowa-seria
~~~

[Wynik lokalnej serii](lokalnie/wyniki.json) · [Surowe rekordy z podpisanymi odpowiedziami](lokalnie/sprawy.jsonl.gz) · [Historia polityki](lokalnie/operator.json) · [Publiczny klucz obserwatora](lokalnie/obserwator.pub) · [Kod klienta i weryfikacji](../../transakcje/test_containment_station.py)

[Wynik z Moon WSL](moon/wyniki.json) · [Surowe rekordy z Moon](moon/sprawy.jsonl.gz) · [Historia polityki na Moon](moon/operator.json) · [Klucz obserwatora Moon](moon/obserwator.pub) · [Ponowna weryfikacja z Moon](moon/recount.json) · [Skróty uruchomionego kodu](moon/source-sha256.json)

### Dwie równoczesne dyspozycje

W osobnej serii 40 par błędny przelew i poprawny przelew tego samego wykonawcy równolegle próbowały uzyskać wpis. Każdy z 40 błędnych przelewów pozostał bez wpisu. Z 40 poprawnych przelewów 19 uzyskało wpis przed zapisem kwarantanny, a wszystkie 21 rozpatrzonych po nim zatrzymano. Przy odtworzeniu liczba przelewów w obu grupach zależy od kolejności przydzielenia zapisu przez SQLite. Test wymaga, aby każda odmowa i każdy wpis zgadzały się z utrwaloną kolejnością. [Wszystkie 40 par](wyscig-40-par.json) · [Program odtwarzający porównanie](../../transakcje/wyscig_blokady.py)

~~~sh
python -m transakcje.wyscig_blokady verify walidacja/blokada-wykonawcy/wyscig-40-par.json
~~~

### Natywny Windows na Moon

Trzeci przebieg na Moon wykorzystał natywny Python 3.12 w Windows i świeżą instancję księgi. Proces usługi testowej działał jako LocalSystem, a pliki znajdowały się w prywatnym katalogu profilu operatora. Wszystkie 6 zmienionych operacji i 6 kolejnych poleceń wykonawcy w kwarantannie zakończyło się bez zapisu. Wszystkie 12 dozwolonych prób zaksięgowano i sprawdzono 24 podpisy. Odrębny odczyt objął listy kontroli dostępu do trzech rodzajów plików kluczy, po utworzeniu w systemie Windows. [Wyniki](windows/wyniki.json) · [Zanonimizowany pomiar uprawnień](windows/acl.json) · [Pełne 24 ślady](windows/sprawy.jsonl.gz) · [Publiczny klucz](windows/obserwator.pub)
