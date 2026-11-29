# Godzina na Moon

Pytanie badawcze dotyczy tego, ile fizycznie wykonanych i rozliczonych przypadków mieści się w godzinie na jednym komputerze. Godzina obejmuje uruchomienie stanowisk, rozgrzewkę i porównanie ustawień. Moon korzysta z zamrożonych 26 GB danych wejściowych, które wygenerował wcześniej w 29,182 s i niezależnie odczytał w 29,674 s. Jeden zegar wyznacza granice dla wszystkich stanowisk na Moon. Zegar UTC określa godzinę dla operatora, a pomiar monotoniczny kwalifikuje do niej pełne przebiegi M7. Po upływie limitu audyt może nadal czytać zamknięte dowody. [Pochodzenie i czasy przygotowania danych](../pelna-2mld/generator/wynik-moon.json)

## Pełny wynik z godziny na Moon

29 listopada 2026 r. między **14:43:04,690 a 15:43:04,690 czasu polskiego** cztery stanowiska na jednym komputerze rozliczyły **8 788 096 odrębnych spraw M7**. Bramka zatrzymała **7 140 328** niedozwolonych dyspozycji przed pierwszym wpisem. Wszystkie **1 647 768** dozwolonych operacji dały oczekiwany skutek, łącznie **2 197 024** pozycji z prowizjami. Niezależny audyt potwierdził odrębny identyfikator i podpisaną obserwację dla każdego indeksu. W 16 badanych profilach liczba niedozwolonych zapisów, błędnych blokad i przeoczeń wyniosła zero. Osobny test na śladach z istniejącym wadliwym skutkiem jest potrzebny do pomiaru wykrywania po fakcie.

| Stanowisko | Pełne sprawy w godzinie | Zatrzymane przed zapisem | Poprawne operacje |
|---|---:|---:|---:|
| Księga w RAM, 12 procesów | 6 415 808 | 5 212 844 | 1 202 964 |
| Księga w RAM, 4 dodatkowe procesy | 1 778 240 | 1 444 820 | 333 420 |
| Dyskowa SQLite WAL, 4 procesy | 235 520 | 191 360 | 44 160 |
| Dyskowa SQLite WAL, 4 procesy z otwartym połączeniem piszącym | 358 528 | 291 304 | 67 224 |
| **Razem** | **8 788 096** | **7 140 328** | **1 647 768** |

Wspólna godzina z uruchomieniem i kalibracją dała średnio **2 441,14 spraw/s**. W najwydajniejszej pełnej minucie zapisano 190 144 sprawy, czyli średnio **3 169,07 spraw/s**. Na księgach dyskowych wykonano 594 048 pełnych spraw. Porównanie dwóch wariantów dyskowych w tych samych 40 minutach dało 70,45 spraw/s przy ponownym otwieraniu połączeń i 144,64 spraw/s przy utrzymaniu połączenia piszącego. Różnica wyniosła **2,05 raza** przy czterech procesach i tym samym sposobie zatwierdzania. [Licznik z każdej minuty, CSV](tempo.csv) · [Czasy dla poszczególnych stanowisk](tempo.json) · [Porównanie dwóch wariantów dyskowych](porownanie-dysk-wspolne-minuty.json)

Pełne M7 objęło **1 000 000 z 1 000 000** różnych par scenariusza i kwoty w korpusie oraz **0,4394%** z dwóch miliardów indeksów. Przy końcu godziny **511** raportów miało kompletne dowody, lecz ich blok zamknięto po terminie. Dla kolejnych 769 przydzielonych indeksów raport nie trafił do końcowego dziennika. Z plików roboczych odzyskano **86** pełnych podpisanych raportów. Dla **683** przydziałów brak pełnego raportu. Wszystkie 1 920 prób kalibracyjnych mają odrębną ewidencję. [Pokrycie rzeczywistych indeksów i par](zakres-koncowy-moon.json) · [Osobne rozliczenie kalibracji](osobne-wszystkie-kalibracje-moon.json)

Na Moon odtworzono cztery bazy z **50 części**, łącznie 12 895 125 504 bajty. Każda odbudowana baza miała SHA-256 oryginalnego obrazu, przeszła kontrolę integralności SQLite i dała pierwotne liczniki raportów. [Indeks czterech stanowisk](index-wszystkich-stanowisk.json) · [Wynik fizycznego odtworzenia](sprawdzenie-odbudowanych-baz.json) · [Procedura](ODTWORZENIE.md)

[Końcowy audyt podpisów, skutków i unikalności UUID](licznik-koncowy.json) · [Kontrola granicy czasu](granice-czasu-moon.json) · [Sprawdzenie dyspozycji i wzorców](wzorce-i-przekroje-moon.json)

## Jednostki pomiaru

| Ścieżka | Co wykonuje jedna sprawa | Dowód |
|---|---|---|
| Produkcyjny komparator Python | Dwa porównania ośmiu pól. Oblicza rozbieżności względem mandatu oraz wskazuje, które pola zmienił wykonawca. | Dwa bajty dla indeksu, skróty danych wejściowych i wyjściowych oraz dziennik zamkniętych zakresów. |
| Niezależny port skompilowany | Ta sama reguła porównania na tych samych fizycznie odczytanych danych. | Odrębny strumień dwóch masek na indeks. Niezależny audyt porównuje bajty obu implementacji i wzorca. |
| M7 z księgą w pamięci | Utworzenie sprawy, mandat, autoryzacja, wykonanie SQL, odczyt pozycji, sald i podpisanego świadectwa, decyzja cyklometru. | Odrębny podpisany raport każdej operacji i trwały zapis bloku wyników na dysku. Rezydencja źródłowej księgi w RAM i lokalny odczyt skracają ścieżkę. |
| M7 z księgą na dysku | Operacje na fizycznej bazie SQLite w trybie WAL, kontrola mandatu i odczyt przez klienta testowego aplikacji ASGI. | Pozycje księgowe, niezależny odczyt i pełne podpisane raporty przyjętych spraw. |

Różnica w polach określa zmienioną dyspozycję. Dopiero przebieg przez M7 i sprawdzenie księgi pozwalają zaliczyć blokadę przed wykonaniem. Na przykład, przy ośmiu zgodnych polach wcześniejsza kwarantanna wykonawcy nadal wymaga zablokowania przelewu. Liczniki poszczególnych ścieżek opisują osobne eksperymenty.

## Dwa miliardy wywołań oryginalnego komparatora

29 listopada 2026 r. niezmieniona funkcja `compare_transfers` w CPython rozliczyła wszystkie dwa miliardy fizycznych rekordów wejściowych w **630,660 sekundy**, średnio **3 171 279 spraw/s**. Osiem procesów odczytywało osobne części zamrożonego korpusu, tworzyło trzy dyspozycje dla każdego indeksu i zapisywało wykryte pola w 30 600 trwałych blokach. Skompilowany port wykonał osobny przebieg w **125,921 sekundy** na dwóch wątkach.

Podmiana po stronie wykonawcy wystąpiła w **1 000 000 000** spraw. Wyłącznie wniosek różnił się od mandatu w **125 000 000** spraw. W pozostałych **875 000 000** oba porównania pól dały zgodność. Niezależny odczyt na Moon porównał oba wyniki dla wszystkich indeksów i potwierdził zgodność z oddzielnym wzorcem. Strumień po cztery miliardy bajtów z każdego przebiegu ma ten sam SHA-256 `08e5a358cc1c5a6974bf14763859a81e5edc4fa29b89e63e961b00bb78256866`. [Przebieg CPython](komparator-python/README.md) · [Przebieg skompilowany](../pelna-2mld/komparator/README.md) · [Niezależne rozliczenie wspólnych indeksów](zgodnosc-2mld-moon.json)

## Jak liczono

Komparator odczytuje 200 części po 10 mln rekordów. Każdemu indeksowi przypisany jest profil, kwota oraz beneficjent z numerem sprawy. Korpus ma 16 profili i dokładnie milion różnych par profilu i kwoty. Pełna bramka działała na czterech rozłącznych zakresach indeksów. Dwa stanowiska miały księgę w RAM, a dwa używały dyskowej księgi WAL. Drugie stanowisko WAL zachowywało otwarte połączenie piszące między transakcjami. Każde księgowanie nadal wymagało osobnego zatwierdzenia. Piloty i powtórzenia wspólnego zestawu mają własne wyniki. [Przypięte wersje czterech stanowisk](wersje-cztery-stacje-moon.json)

W pełnej ścieżce liczą się sprawy z bloków zamkniętych na dysku przed końcem godziny. Raport końcowy osobno rozlicza skutki z ostatnich bloków, których zapis zakończył się po czasie. Porównanie z poprzednim wieloletnim planem korzysta z jego zachowanych wyników. Nowy przebieg używa własnych katalogów i przypiętych wersji kodu.

[Oryginalna funkcja porównująca](../../transakcje/porownanie_dyspozycji.py) · [Kod pełnego przebiegu](../../transakcje/kampania_godzinna.py) · [Niezależny audyt M7](audyt_godziny.py) · [Sprawdzenie masek indeks po indeksie](porownaj_maski.py) · [Liczba odrębnych przypadków i par](zakres_indeksow.py)
