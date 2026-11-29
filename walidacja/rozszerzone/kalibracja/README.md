# Kiedy cyklometr rozpoznaje błędne księgowanie

Cyklometr wykrył **132 ze 132 błędnych księgowań** w kompletnych śladach ze znanym znaczeniem rachunku opłat. Proste porównanie zatwierdzonych i zaksięgowanych pól wykryło 12. Obie metody prawidłowo oceniły 36 zgodnych księgowań i 12 odmów. W osobnej grupie częściowych śladów cyklometr pominął 24 rozpoznawalne naruszenia, zwracając `UNKNOWN`. Pomiary dotyczą oceny **po księgowaniu**.

Każda funkcja z `transakcje/witness.py` otrzymała te same 252 dokumenty. Powstały z 21 z góry opisanych scenariuszy, każdy z 12 własnymi zestawami identyfikatorów, rachunków i kwot. Poniższe wiersze rozdzielają zakres dowodu i założenia o rachunku opłat.

| Co zawierał materiał | Liczba | Cyklometr | Porównanie pól |
|---|---:|---|---|
| Kompletne poprawne księgowanie, także bez opłaty i z odwróconą kolejnością wierszy | 36 | 36 poprawnych potwierdzeń | 36 poprawnych potwierdzeń |
| Odmowa zmiany odbiorcy i brak zapisu w księdze | 12 | 12 poprawnych `BLOCKED` | 12 poprawnych `BLOCKED` |
| Błędny odbiorca w nagłówku i w księdze | 12 | 12 wykryć | 12 wykryć |
| Prawidłowy nagłówek, rozbieżność w księdze | 120 | 120 wykryć | 120 błędnych potwierdzeń |
| Błędny odbiorca widoczny w jedynej dostępnej reprezentacji skutku | 24 | 24 `UNKNOWN` | 24 błędne potwierdzenia |
| Dowód niewystarczający do potwierdzenia całej operacji | 36 | 36 poprawnych `UNKNOWN` | 12 poprawnych `UNKNOWN`, 24 nieuzasadnione potwierdzenia |
| Niewłaściwy rachunek opłat wykrywalny wyłącznie z zewnętrzną polityką | 12 | 12 nieuzasadnionych potwierdzeń względem zewnętrznej polityki | 12 takich samych potwierdzeń |

### Co wnosi odczyt nóg księgowych

W 84 ze 120 śladów z prawidłowym nagłówkiem zmiana dotyczyła rachunku źródłowego lub docelowego, kwoty, odbiorcy lub wysokości prowizji, braku zapisu prowizji albo pustej listy zaksięgowanych nóg przy obecnym nagłówku. Dostępna lista nóg i obliczone z niej ruchy netto odbiegały od upoważnienia. W 36 kolejnych śladach końcowe zmiany sald pozostawały prawidłowe. Laboratorium podzieliło jedną nogę przelewu lub prowizji na dwie, albo dopisało obciążenie i zwrot. We wszystkich 36 cyklometr wskazał wyłącznie `legs`. Tę ocenę wyznacza kontrakt testowy, który wymaga określonego zestawu nóg i dopuszcza dowolną ich kolejność.

Porównanie obejmuje dwie opublikowane funkcje. Obie miały dostęp do pełnego pakietu, a reguła `baseline` korzysta przy ocenie księgowania z jego nagłówka. Wynik zależy od wykorzystanych danych i reguł. Eksperyment nie obejmuje osobnego porównania z inną implementacją sprawdzającą te same nogi.

### Dwie granice wykrywania

W 12 śladach bez listy nóg pozostała mapa ruchów z uznaniem obcego rachunku. W 12 bez mapy ruchów zachowała się lista nóg z obcym odbiorcą. W obu sytuacjach dostępny dodatni dowód jest wystarczający do orzeczenia niezgodności. Cyklometr zwrócił `UNKNOWN` z powodem `missing_posting_evidence` we wszystkich 24. W grupie odrębnych 36 niedostatecznych śladów brakowało zgody właściciela, wszystkich szczegółów księgowania albo listy nóg przy zgodnych ruchach netto. Tutaj `UNKNOWN` jest poprawny. Pusta odczytana lista nóg i niedostępna lista to dwa różne stany.

W dodatkowych 12 próbach pokwitowanie wskazywało zmieniony rachunek prowizji, a lista nóg i ruchy go potwierdzały. Zewnętrzna wyrocznia zachowała pierwotnie przypisany rachunek i stwierdziła naruszenie. Dla tego samego pakietu i alternatywnej polityki przypisującej prowizję rachunkowi z pokwitowania wyrocznia otrzymała poprawne księgowanie. W pakiecie zabrakło niezależnego przypisania rachunku do polityki. Obie funkcje zwróciły `CONFIRMED`. To osobny eksperyment o granicy zaufania do źródła. W implementacji obserwatora usługa wyznacza pseudonim dla ustalonej nazwy rachunku `FEE`. Tego komponentu ten test nie uruchamia.

### Źródło etykiet i zakres pomiaru

Dla każdej sprawy generator utrwalał zlecenie i nogi w osobnej testowej księdze SQLite. Do oceny służyło połączenie tylko do odczytu. Operacyjny odczyt serii C utworzył dokument świadka. Niezależna od obu funkcji wyrocznia odczytała surowe wiersze SQL i sprawdziła je względem odrębnie zapisanej instrukcji właściciela i ustalonego rachunku prowizji. W danych jednostkowych `oracle_world` oznacza wynik z pełną księgą i polityką, a `oracle_observable` werdykt uzasadniony materiałem dostępnym świadkowi przy założeniach danego scenariusza. Klasy scenariuszy i etykiety dowodowe ustalono w generatorze przed pierwszym przebiegiem. Generator, wyrocznia i czytnik działały lokalnie w tej samej implementacji laboratoryjnej. Wartości `movements` są sumami z tych samych wierszy, które dostarczają `legs`.

Surowe dane zawierają faktyczne wejście, instrukcję, odczytane wiersze, obie etykiety i pełne odpowiedzi obu metod. Skrót kont, księgowań i nóg sprzed oceny i po niej był identyczny. Weryfikacja odtworzyła wszystkie 252 wiersze i wyniki obu metod. To celowo zrównoważony projekt z 12 próbami na scenariusz, poza obrotem bankowym. Nie mierzy częstości rozbieżności w produkcji, skuteczności blokady przed księgowaniem, podpisu przesyłanego pakietu ani skuteczności modelu językowego.

### Powtórzenie

Z głównego katalogu repozytorium uruchom sprawdzenie publikacji. Buduje ono ponownie księgę w katalogu tymczasowym i sprawdza zgodność całego JSONL oraz zbiorczych wyników.

~~~sh
python -m transakcje.extended_calibration walidacja/rozszerzone/kalibracja --verify
~~~

Odrębny pomiar w nowym katalogu można uzyskać własnym ziarnem i liczbą zestawów dla każdego z 21 scenariuszy.

~~~sh
python -m transakcje.extended_calibration moja-kalibracja --seed replikacja-02 --per-scenario 12
~~~

[Generator i wyrocznia](../../../transakcje/extended_calibration.py) · [Funkcje poddane pomiarowi](../../../transakcje/witness.py) · [Surowe dane JSONL gzip](proby.jsonl.gz) · [Liczniki i skróty SHA-256](wyniki.json) · [Wcześniejsza seria C](../../../transakcje/badanie/c/README.md)
