# Godzinny pomiar pełnego M7 na Moon

Jedną sprawą jest jedna rzeczywista procedura autoryzacji i księgowania laboratoryjnego przelewu. Właściciel podpisuje mandat, agent składa żądanie, a wykonawca przedstawia dyspozycję do zapisu. M7 sprawdza ich zgodność. Obserwator działa z własnym poświadczeniem, otwiera osobną transakcję odczytu i podpisuje odpowiedź z wyzwaniem dla danej sprawy. Cyklometr weryfikuje ten podpis i porównuje obserwację z mandatem. Niezależna wyrocznia odczytuje również zatwierdzone wiersze bazy SQLite, strony każdego księgowania, kwoty, przyczynę decyzji i końcowe salda kont.

Dyspozycje pochodzą z zamrożonego korpusu generatora. Pomiar dotyczy etapu podejmowania i egzekwowania decyzji przez bramkę oraz odczytu skutku przez świadka. Wcześniejsze odpowiedzi modeli językowych na Moon i ręczna sesja operatora ARTEX mają własne zestawy danych i mianowniki.

## Wynik zakończonej godziny

29 listopada 2026 r. od 13:43:04,690 do 14:43:04,690 UTC cztery stanowiska na Moon utrwaliły **8 788 096 pełnych spraw o rozłącznych indeksach**. Dla każdej dostępny jest podpisany odczyt skutku i niezależnie sprawdzony raport. Bramka zatrzymała **7 140 328 z 7 140 328** dyspozycji wymagających odmowy lub wstrzymania przed zapisem. W tym było 4 943 304 podmian pola przez wykonawcę lub samego agenta. Wszystkie dozwolone operacje wykonano poprawnie (1 647 768). W rozliczonych przypadkach liczba niedozwolonych księgowań wykrytych po wykonaniu, pominiętych naruszeń i błędnych blokad wyniosła po **0**.

| Stanowisko | Pełne sprawy w oknie | Zatrzymane przed zapisem | W tym podmiany pól | Dozwolone transakcje | Pozycje księgowe | Pełne raporty zapisane po czasie | Przydzielone indeksy bez raportu w dzienniku |
|---|---:|---:|---:|---:|---:|---:|---:|
| Księga w RAM, 12 procesów | 6 415 808 | 5 212 844 | 3 608 892 | 1 202 964 | 1 603 952 | 317 | 451 |
| Księga WAL na dysku, 4 procesy | 235 520 | 191 360 | 132 480 | 44 160 | 58 880 | 56 | 72 |
| Dodatkowa księga w RAM, 4 procesy | 1 778 240 | 1 444 820 | 1 000 260 | 333 420 | 444 560 | 94 | 162 |
| Księga WAL na dysku ze stałym połączeniem, 4 procesy | 358 528 | 291 304 | 201 672 | 67 224 | 89 632 | 44 | 84 |

W 16 profilach przeprowadzono po 549 256 zaliczonych prób. Niezależny audyt potwierdził 8 788 096 unikalnych identyfikatorów operacji oraz 2 197 024 pozycje księgowe. Przy końcu okna zapis 511 pełnych raportów zakończył się po czasie. Wśród dalszych 769 przydzielonych indeksów poza dziennikiem zachowało się 86 pełnych raportów roboczych. Dla 683 przydziałów nie zachował się pełny raport. Żaden z tych 1 280 przydziałów nie wchodzi do godzinnego wyniku. [Zbiorczy wynik i kontrola UUID](licznik-koncowy.json) · [Indeks archiwum i końcówki bloków](index-wszystkich-stanowisk.json) · [Tempo z 60 minut](tempo.csv)

[12 procesów, RAM](run-m7-primary-12-final.json) · [4 procesy, RAM](run-m7-relief-4-final.json) · [Księga WAL](run-m7-wal-4-final.json) · [Księga WAL ze stałym połączeniem](run-m7-wal-anchor-4-final.json)

## Co przyspieszyło

Profil referencyjnych 64 spraw na Moon trwał 2,521 s. Z 4 474 wywołań `SQLite.execute` pochodziło 1,413 s czasu własnego, a obsługa zakończeń transakcji zajęła dalsze 0,319 s. Weryfikacja 328 podpisów Ed25519 zajęła 0,021 s, a utworzenie 152 podpisów 0,006 s.

Ustawienie `--station pooled` tworzy prywatną kopię w pamięci oryginalnej księgi SQLite wraz z jej rzeczywistymi triggerami i schematem M7. Wykonawca, mechanizm obsługujący opłaty, wyrocznia i obserwator korzystają z odrębnych połączeń do tego magazynu. Połączenia czytające wymuszają `PRAGMA query_only`. Wywołanie obserwatora korzysta z zarejestrowanego endpointu FastAPI wewnątrz procesu. Zachowuje walidację parametrów, autoryzację roli, weryfikację podpisu właściciela oraz świeży podpis odczytu. Odczyt weryfikuje przypięta wersja pełnego świadka v2.

Magazyn w RAM istnieje w obrębie jednego bloku. Ten wariant bada działanie bramki i świadka. Trwałość po zaniku zasilania na etapie pośredniej operacji finansowej i skutki przesyłania pakietów przez sieć wymagają osobnych pomiarów. Oryginalny przebieg `--station reference` otwiera księgę WAL na dysku i wysyła żądanie do aplikacji przez transport testowy HTTP. W obu wariantach końcowy ślad dowodowy trafia na dysk E: w SQLite WAL z `synchronous=FULL`.

Na Moon 4/4 regresje transportu sprawdziły między innymi poprawność podpisów z obu ścieżek i odrzucenie błędnych uprawnień. Kolejne 4/4 regresje stanowiska objęły porównanie wszystkich 16 profili przypadek po przypadku, utrwalenie śladu błędu, blokowanie licznika po przekroczeniu progu dyskowego i zapis zakończony po upływie terminu. Dwie dodatkowe serie po 64 sprawy użyły docelowego kodu każdego stanowiska. Wynik porównania dotyczy zgodności decyzji i skutków, podczas gdy każdy przebieg otrzymuje świeżą tożsamość operacji i własny podpis. [Audyt pilota 64, księga WAL](kontrola-final-reference.json) · [Audyt pilota 64, księga w RAM](kontrola-final-pooled.json)

Obie główne serie uruchomiono o 13:49:17 UTC w ramach wcześniej rozpoczętego wspólnego okna. Użyto 12 procesów dla odczytu z księgi w RAM i 4 dla księgi WAL na dysku. Dla głównych serii wyznaczono rozłączne zakresy indeksów zaczynające się od 1 000 000 i 550 000 000. Profil ma okres 16, a kwota okres 1 000 000. Mnożnik kwoty 2 654 435 761 jest względnie pierwszy z 1 000 000, więc każdy pełny milion kolejnych indeksów przechodzi przez milion różnych kwot. W następnym milionie powtarzają się pary (profil, kwota), przy nowych beneficjentach i osobnych sprawach. Te same 64 indeksy posłużyły wyłącznie do osobnego porównania stanowisk.

Po zwolnieniu części CPU dodatkowe cztery procesy z księgą w RAM otrzymały własny zakres od indeksu 900 000 000, oddzielny od pozostałych przydziałów. Wszystkie cztery uruchomienia mają odrębny identyfikator i osobny pin manifestu. [Piny źródeł, położenie zakresów i wspólny zegar](wersje-cztery-stacje-moon.json)

Dodatkowe stanowisko `wal-anchor` ruszyło o 14:01:42 UTC dla osobnego przedziału od 1 200 000 000 do 1 400 000 000 (prawy koniec wyłączony). Każdy z czterech procesów utrzymuje połączenie swojego wykonawcy z dyskową księgą WAL. Obserwator otwiera osobne połączenie, a zachowane granice transakcji obejmują pełne zatwierdzenie SQLite. Każdy zaliczony blok pozostawia pełne podpisane raporty i wyniki bezpośredniego odczytu księgowań w trwałym dzienniku. Koordynator może wtedy usunąć roboczy plik księgi tego bloku. Osobny mikrobenchmark wariantu WAL zachowuje również surowe robocze księgi. Obowiązuje ten sam końcowy termin zapisu. SHA-256 manifestu tej serii wynosi `90e5a196e8bd36ecfe7d7c9aea805639039024905eb554bf5498061d61b5eb79`. [Księga na fizycznym dysku](KSIEGA-TRWALA.md)

W 40 pełnych minutach wspólnej pracy dwóch dyskowych stanowisk z czterema procesami wersja referencyjna utrwaliła 169 088 spraw (70,45/s), a wariant ze stałym połączeniem wykonawcy 347 136 (144,64/s). W tym samym przedziale wzrost wyniósł 2,05 raza. [Porównanie w tych samych minutach](porownanie-dysk-wspolne-minuty.json)

## Warunek zaliczenia

Wszystkie stanowiska korzystają z tego samego opatrzonego skrótem pliku `okno.json` utworzonego na Moon. W przebiegu z 29 listopada 2026 r. okno obejmowało godziny od **13:43:04,690 do 14:43:04,690 UTC**. Start, ostatnią operację zasobową i zakończenie sprawdzenia zapisuje zegar monotoniczny Moon. Po zatwierdzeniu całego bloku pełnych raportów w bazie koordynator ponownie odczytuje ten zegar. Blok otrzymuje status `accepted` wyłącznie wtedy, gdy te zdarzenia zaszły w odpowiedniej kolejności i trwały zapis zakończył się przed końcem okna.

Każdy pełny raport zawiera oryginalną odpowiedź obserwatora, podpis, dane wyroczni i faktyczny wynik. Raporty bloku tworzą kanoniczny strumień JSONL kompresowany zlib. Koordynator zachowuje SHA-256 tej treści oraz skrót każdej sprawy i surowych rekordów wejściowych. Stan `late` rozlicza blok maszynowo ukończony po terminie. `empty` oznacza przydzielony blok, którego proces nie rozpoczął przed końcem. Przydzielone końcówki zakresów, błędy i zatrzymania na progu dyskowym są rozliczane osobno. Piloty, przebieg referencyjny, pomiary komparatora i rozliczenie głównego stanowiska mają osobne mianowniki.

## Uruchomienie

Każdy nowy przebieg wymaga osobnego katalogu wyników. Parametr `--offset` wybiera pierwszy rzeczywisty indeks w zamrożonym zbiorze. `--limit` ogranicza liczbę możliwych przydziałów. Zakończenie wspólnego okna czasowego ma pierwszeństwo nad tym limitem.

```powershell
$root = 'E:\MetaBOM\godzina-m7-20261129'
$pythonMoon = Join-Path $env:LOCALAPPDATA 'MetaBOM-AI-Transactions\venv\Scripts\python.exe'
$inputDir = 'E:\MetaBOM-AI-Transactions\pelna-2mld-20261129\wejscia-v1\data'
$clock = Join-Path $root 'okno.json'
Set-Location (Join-Path $root 'src')
& $pythonMoon -B -m unittest -v transakcje.test_kampania_godzinna transakcje.test_obserwator_lokalny
```

Aby odtworzyć porównanie stacji na własnym nowym, godzinowym oknie Moon, uruchom `run` z istniejącym plikiem okna, zachowując identyczne indeksy wejścia dla dwóch osobnych serii:

```powershell
& $pythonMoon -B -m transakcje.kampania_godzinna run (Join-Path $root 'porownanie-ref') --clock $clock --input-dir $inputDir --station reference --workers 1 --batch-size 32 --limit 64
& $pythonMoon -B -m transakcje.kampania_godzinna run (Join-Path $root 'porownanie-ram') --clock $clock --input-dir $inputDir --station pooled --workers 1 --batch-size 32 --limit 64
```

Dla porównania należy zestawić decyzję, pola rozbieżne, werdykt i rzeczywiste ruchy na kontach dla każdego indeksu. Tożsamości, podpisy, wyzwania i czasy pochodzą z dwóch osobnych uruchomień. Przypięte poświadczenia w manifeście umożliwiają osobne potwierdzenie każdego podpisu. Bieżący stan konkretnego przebiegu zwraca `python -B -m transakcje.kampania_godzinna status KATALOG_WYNIKU`. W celu niezależnego przeliczenia należy skorzystać z audytora odczytującego utrwalone bloki i weryfikującego ich podpisy. [Kod stanowiska](../../transakcje/kampania_godzinna.py) · [Niezależny audyt](audyt_godziny.py)
