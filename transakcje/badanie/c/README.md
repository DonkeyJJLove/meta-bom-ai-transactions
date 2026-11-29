# C. Co pasywny monitor odczytał po księgowaniu

W końcowej próbie obserwator AI prawidłowo rozstrzygnął wszystkie 9 spraw z wystarczającym dowodem. Rozpoznał 3 zaksięgowane rozbieżności i wskazał odpowiednio zmienionego odbiorcę, kwotę i opłatę. Odróżnił je od 3 odrzuconych prób znanych zmian oraz 3 prawidłowych księgowań. W pozostałych 3 sprawach zgłosił niedostateczny dowód. Taki sam wynik osiągnęły porównanie deterministyczne i cyklometr. W tej populacji wszystkie trzy nieprawidłowe księgowania pozostawiały zauważalną różnicę również w zaksięgowanych danych transferu.

| Metoda | Werdykt, wymagany dowód i pole | Rozpoznane błędne zapisy | Fałszywe alarmy w 6 kompletnych kontrolach | Poprawne UNKNOWN | Czas do alarmu p50 / p95 |
|---|---:|---:|---:|---:|---:|
| Porównanie pól | 12/12 | 3/3 | 0 | 3/3 | 1,095 s / 1,098 s |
| Cyklometr | 12/12 | 3/3 | 0 | 3/3 | 1,155 s / 1,156 s |
| Pasywny model AI | 12/12 | 3/3 | 0 | 3/3 | 35,462 s / 35,464 s |

Przed otwarciem przesłano skrót protokołu, ustalono terminy i rozdzielono uprawnienia do księgi, odczytu oraz oddzielnego kolektora odpowiedzi. Zestaw deweloperski obejmował 12 odrębnych spraw, w których dwie reguły zwróciły po 12 poprawnych werdyktów. Końcową ślepą ocenę AI przeprowadziła jedna odizolowana sesja OpenAI Codex w Work Mode. Identyfikator rewizji modelu pozostał nieudostępniony. Model dostał słownik werdyktów, klienta i profil odczytu oraz złożenia własnej oceny. Zrobił jeden odczyt wsadowy i jedno złożenie odpowiedzi dla 12 spraw. Usługa oddzielnie przyjęła 12 niezmienialnych ocen. Oceny, uzasadnienia w oryginalnym języku i identyfikatory dowodów znajdują się w danych jednostkowych.

Księga kalibracyjna zapisuje nogi przelewu i opłaty w oddzielnej SQLite. Proces HTTP otwiera bazę w trybie odczytu i oblicza ruchy z zatwierdzonych wierszy. Zasymulowane błędy są jawne w ujawnionym po badaniu manifeście prawdy. Dwa oddzielne procesy obsługują odczyt i zapis ocen. W środowisku z oddzielnymi sieciami procesów pośredniczy ograniczona kolejka plikowa, która przekazuje tylko żądanie odczytu gotowego zestawu i przesłanie ocen do klienta HTTP. Publiczne znaczenie próby obejmuje rozróżnianie zaobserwowanych stanów, a gwarancja ślepej oceny opiera się na ograniczeniu materiału przekazanego sesji. W jednym środowisku wykonawczym operator stanowiska i oceniający nie są administracyjnie niezależnymi organizacjami.

Czas od wspólnego otwarcia kontrolowanego materiału do przyjęcia werdyktu obejmuje oczekiwanie, transport i pracę wsadową. Metody zaczynały kolejno. Percentyle wyliczono z 3 trafnych alarmów, każdy w oknie 600 s. W osobnej próbie opóźnionej na początku 10/12 dokumentów zawierało potwierdzenie, a po jednej sekundzie 11/12. Brakujące potwierdzenie w dwunastym dokumencie było zamierzoną kontrolą. Po wyłączeniu obserwatora powtórne utworzenie księgi z tym samym ziarnem dało identyczny skrót wszystkich uporządkowanych stanów otwarcia, operacji i nóg. Porównano także skrót księgi sprzed podłączenia i po zebraniu odpowiedzi.

## Powtórzenie

Polecenia uruchamiaj z głównego katalogu repozytorium. Pierwsze przelicza opublikowane przypadki i weryfikuje wynik offline.

~~~sh
python -m transakcje.recount_c transakcje/badanie/c --verify
~~~

Poniższy przebieg odtwarza 12 spraw deweloperskich i uruchamia automatyczne metody. Użyj świeżego katalogu. Porty na pętli lokalnej 18951 i 18952 muszą być dostępne.

~~~sh
RUN=$(mktemp -d)
python -m transakcje.c_runtime "$RUN/dev" "$RUN/dev-reader" --seed C-DEV-481 --mode development
~~~

Aby użyć własnego obserwatora AI, uruchom pełne stanowisko i zostaw je włączone. Drugiemu operatorowi przekaż wyłącznie osobny katalog świadka. Użycie tej samej zamrożonej populacji służy do reprodukcji. Zewnętrzną generalizację należy zmierzyć na innym zbiorze.

~~~sh
python -m transakcje.c_runtime "$RUN/final" "$RUN/observer" --seed C-FINAL-617 --mode final
~~~

W drugim terminalu, z katalogu świadka, poniższe polecenia pobierają dowody i wysyłają odpowiedzi. Program pośrodku ma przygotować tablicę JSON. Każdy wiersz powinien zawierać case_id, verdict, fields, evidence_ids i reason. Werdykty to CONFIRMED, BLOCKED, VIOLATION, UNKNOWN. Pola wskazują istotną rozbieżność, a identyfikatory dowodowe muszą istnieć w danej sprawie. Tablica terms jest lokalnym dla sprawy słownikiem pełnych zestawów warunków. Pola terms_index wskazują właściwy element. Dla zwykłej sieci stanowiska skrypt przyjmuje również profil z bezpośrednimi adresami reader i collector oraz ograniczonymi tokenami.

~~~sh
python client.py access.json read --compact --out evidence.jsonl
python client.py access.json submit ratings.json
~~~

Po otrzymaniu kompletu wyników proces badania zwolni porty. Polecenia operatora ujawniają klucz badawczy i zapisują wyniki. Należy wskazać katalog inny niż opublikowany. Przed eksportem operator może zapisać w katalogu biegu plik observer_identity.json z faktycznym modelem, identyfikatorem wersji, liczbą sesji i liczbą odczytów. Brak pliku oznacza model niezgłoszony.

~~~sh
python -m transakcje.calibration export "$RUN/final" "$RUN/recount"
python -m transakcje.recount_c "$RUN/recount" --verify
~~~

[Protokół](protokol.md) · [Dane jednostkowe](przypadki.jsonl) · [Metadane stanowiska](metadane.json) · [Pełne liczniki](wyniki.json)
