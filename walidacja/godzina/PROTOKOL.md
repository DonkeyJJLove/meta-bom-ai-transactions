# Co mierzy jedna fizyczna godzina na Moon

Okno pomiarowe stacji ma początek **29 listopada 2026 o 13:43:04.6900384 UTC** i koniec **o 14:43:04.6900384 UTC**. Wszystkie warstwy korzystają z tego samego przedziału. Każda ma własną jednostkę pomiaru. Licznik zaakceptowanych pełnych spraw odpowiada na pytanie, ile transakcji zmaterializował badany algorytm, odczytał świadek i zdążył zapisać koordynator. Oddzielny licznik komparatora odpowiada na pytanie, dla ilu danych faktycznie wyznaczono różnice semantyczne.

| Warstwa | Co powstaje dla indeksu | Podstawa porównania |
|---|---|---|
| Wcześniej wygenerowane wejście | Numer, profil i kwota w 13 bajtach | Zamrożony plik wejść i jego SHA-256. Wygenerowanie tych wejść miało miejsce przed godziną pomiaru. |
| Szybka implementacja komparatora | Dwie maski zmienionych pól dyspozycji | Zgodność masek z wyrocznią oraz z rzeczywistym komparatorem Pythona na tych samych indeksach |
| Produkcyjna funkcja porównująca pola, wywołana przez Pythona | Dwie rzeczywiście obliczone maski | Przecięcie zakresów i liczba niezgodności per indeks |
| Pełne M7 ze ścieżką SQLite/WAL | Mandat, decyzja zasobu, fizyczne księgowania, odczyt FastAPI, oryginalny podpis obserwatora | Profil, dyspozycja, rachunki, salda, powód blokady, świadectwo oraz trwały dziennik wyników |
| Pełne M7 ze źródłową księgą w RAM | Te same reguły, role i skutki bazodanowe, bezpośredni odczyt funkcji obserwatora oraz oryginalny podpis | Pełny audyt na tych samych zasadach, z odrębną ewidencją stacji. Wyniki i podpisy utrwala koordynator w SQLite na dysku. |

Cztery współbieżne przebiegi mają własne manifesty i rozłączne początkowe przydziały od 1 mln, 550 mln, 900 mln i 1,2 mld. Ostatni wariant utrzymuje uchwyt wykonawcy dyskowej bazy WAL. Na Moon sprawdzono piny wszystkich źródeł dla każdego z czterech wariantów i wspólny skrót pliku godziny. [Piny czterech stacji](wersje-cztery-stacje-moon.json)

W pełnym korpusie dwóch miliardów wejść występuje szesnaście profili. Para profil–kwota wraca co milion indeksów. Daje to milion różnych par, po 62 500 kwot dla każdego profilu i dwa tysiące wystąpień pary. Właściwy beneficjent zawiera numer indeksu, a rzeczywiste operacje otrzymują odrębne UUID. Liczbę różnych indeksów, liczbę par profil–kwota i liczbę wykonanych operacji rozlicza się oddzielnie. [Specyfikacja korpusu](../pelna-2mld/PROTOKOL.md)

Warianty wykonań korzystają z ośmiopolowego mandatu. Cyklometr ocenia relację między podpisanym zatwierdzeniem, żądaniem agenta, dyspozycją wykonawcy i stanem po operacji. Zgodność masek jest wystarczająca do porównania samej funkcji wykrywającej podmianę pola. Na decyzję wykonawczą wpływają ponadto zgoda na prowizję, cofnięcie mandatu i kwarantanna wykonawcy. Pomiar pełnej ochrony obejmuje te warunki, odczyt księgi i podpis jego wyniku. W profilach 14 i 15 przygotowawcza dyspozycja z podmienionym celem wprowadza wykonawcę w kwarantannę. Mianownik zawiera po jednej badanej operacji na indeks. Działający wykonawca sprawdza uzyskanie kwarantanny przed badaną operacją. Publiczny dowód obejmuje zdarzenia badanej operacji oraz odczyt pozycji całej jej organizacji. Przygotowanie warunku początkowego i kolejne wpisy tej samej operacji pozostają częścią tej jednej próby. Korpus systematycznie powtarza skończony zestaw warunków. Odsetki opisują obserwowane wykonania tych warunków. Oszacowanie częstości błędów w innym środowisku wymaga określenia częstości rzeczywistych wariantów i osobnej próby z tego środowiska.

## Rozliczenie czasu i zakresu

1. Pin oryginalnego pliku wyznaczającego godzinę i manifest danego przebiegu utrwala się oddzielnie. Koordynator wiąże początek i koniec okna UTC z systemowym zegarem monotonicznym Windows. Obie granice dzieli 3600 s. Raport podaje szerokość przedziału kalibracji. Praca rozpoczęta później korzysta tylko z pozostałej części godziny.
2. W zakresie `full-m7-hour/1` każdy numer w `dispatch` należy do jednego przydziału danego przebiegu. Do podstawowego licznika wchodzi jedynie indeks trwałego bloku z poprawnym pełnym raportem. Pierwsza praca bloku, ostatni skutek, ostatnie sprawdzenie i powrót z SQLite `COMMIT` muszą zachować kolejność. Koniec jest wyłączny. Koordynator pobiera czas **po** fizycznym powrocie z zatwierdzenia rekordu i całego archiwum dowodów. Informacja czasowa zostaje zapisana w osobnej transakcji. Dokładność granicy zależy także od kalibracji zegarów.
3. Liczymy długość faktycznie domkniętego przedziału `done.stop - done.start`. Pełny przydział, pusty blok, niewykorzystana końcówka, zatrzymanie, próba zakończona po terminie i błąd dostają osobne wiersze. Dla każdego statusu czytnik liczy osobno liczbę bloków, liczbę przydzielonych indeksów i liczbę istniejących podpisów. Przypadek, którego skutek wystąpił przed końcem, lecz raport zbiorczy trafił na dysk po terminie, dostaje kategorię `late`.
4. Liczby wykonanych transakcji, różnych numerów korpusu i sparowanych powtórzeń mają różne znaczenia. Zakresy seryjnych wykonań porównujemy jako przedziały indeksów i wykazujemy przecięcia. Kontrole porównawcze powtarzające te same 64 pozycje mają własny mianownik. Wcześniejsze piloty i zatrzymana kohorta sprzed tej godziny mają osobne manifesty. [Rozliczenie zatrzymanej kohorty](../pelna-2mld/kohorta-v3-po-stop.json)
5. Parę „bramka prawidłowo zablokowała” rozpoznajemy po oczekiwanym zakazie, rzeczywistej przyczynie odmowy lub wstrzymania oraz zerowych pozycjach księgowych. Dla dopuszczeń sprawdzamy rachunki, liczbę pozycji, kwoty, prowizję i salda. Osobno raportujemy niedozwolone skutki wykryte po wykonaniu, skutki przeoczone, błędne blokady i niespójne dowody. Przy zerowej liczbie niedozwolonych skutków test nie ma mianownika do oszacowania czułości wykrycia po fakcie.

## Niezależność od nazwy wyniku

Czytnik sprawdza łańcuch zdarzeń, oryginalny podpis obserwatora i wyzwanie, zgodność identyfikatora operacji, podpis polityki prowizji w odpowiednich profilach, maski pól, materiał z księgi i saldo kont. Weryfikację podpisu właściciela wykonuje obserwator przy odczycie z księgi. Publiczna koperta zawiera poświadczony wynik tej weryfikacji i skrót mandatu. Pozwala to odróżnić podpisy przeliczane samodzielnie przez audytora od kontroli wykonanych przez obserwatora. W stacji z pamięcią RAM ponowny audyt korzysta z trwale zachowanych oryginalnych odczytów pozycji i sald. Źródłową księgę tej stacji zwalnia się po ukończeniu bloku. Czytnik weryfikuje SHA-256 strumienia raportów, każdego oryginalnego dokumentu i przypisanych mu 66 bajtów zapisu zwięzłego. Odtwarza też dokładne bajty oczekiwanych wejść. Niepowodzenie przerywa audyt i zostawia niedokończoną klasyfikację do wyjaśnienia.

Podczas pracy stanowiska cztery procesy audytora o priorytecie poniżej normalnego odczytują każdy domknięty blok krótkim zapytaniem. Podpisy i księgowania sprawdzają po zamknięciu połączenia z produkcyjnym dziennikiem. Wynik, oryginalne skróty i wyliczone niezależnie skróty semantyki dla każdego indeksu trafiają do odrębnej bazy audytora. Po zamknięciu okna kontrola końcowa porównuje bajty dowodów z poprzednią weryfikacją, pokrycie, decyzje czasowe i sumy z niezależnego rozliczenia. Datę zaakceptowania zapisu w oknie i datę zakończenia odrębnego audytu raportujemy osobno. Między 14:08:22 i 14:08:27 UTC procesy niezależnego czytnika zużyły średnio równowartość 1,21 z 32 logicznych rdzeni stacji. [Pomiar obciążenia czytnika](cpu-audytora-moon.json) [Czytnik](audyt_godziny.py) · [Przyrostowa weryfikacja](nadzor_audytu.py)

Na Moon porównano końcowe warianty referencyjny i bezpośredni na 64 identycznych indeksach. W każdym wykonaniu zweryfikowano 64 pełne oryginalne podpisy. SHA-256 strumienia wyników semantycznych był taki sam dla obu stacji i wyniósł `2e348c07cd739e35d5dc618e07a8be95bebe4e186b2631bcb3f284117980c32a`. Do tego porównania wchodzą pełna dyspozycja, przyczyna i pola decyzji, werdykt świadka, faktyczne księgowania i salda. Dynamiczne identyfikatory są sprawdzane wewnątrz poszczególnych spraw. [Referencja](kontrola-final-reference.json) · [Księga w RAM](kontrola-final-pooled.json)

Osobny audyt obejmuje wszystkie dziesięć kalibracji wykonanych w tej godzinie. Utrwalono i zweryfikowano 1920 podpisanych odczytów o odrębnych UUID. Ze względu na powtarzanie warunków kalibracyjnych użyto 512 różnych indeksów. Bramka zablokowała 1560 operacji i dopuściła 360 poprawnych przelewów z 480 wpisami. Odrębną monotoniczną metrykę zatwierdzenia bloku miało 320 kolejnych spraw formatu godzinnego. Przy wcześniejszych 1600 zachowano czasy początku i zamknięcia całych przebiegów. Wszystkie 1920 podpisanych czasów pokwitowań mieści się w godzinie. [Pełne rozliczenie kalibracji](osobne-wszystkie-kalibracje-moon.json)

O 13:59:13 UTC na pamięciowych i roboczych kopiach pilota zweryfikowano również reguły samego pomiaru. Zapis dokładnie na końcowej granicy został odrzucony jako `accepted` i zaakceptowany jako `late`. Po tej zmianie odrębne liczniki wykazały 32 sprawy w czasie i 32 po terminie. Podstawienie nowej treści wyniku oraz ponowne wyliczenie zewnętrznych skrótów zakończyło się błędem podpisu. Kontrola 64 wyjątkowych identyfikatorów księgowych przeszła, a próba zaliczenia dwóch serii tego samego zakresu została odrzucona. [Kontrole na Moon](kontrole-granicy-moon.json)

## Ile kosztuje samo podpisanie i sprawdzenie

Osiągnięcie dwóch miliardów pełnych operacji w ciągu jednej fizycznej godziny wymaga średnio **555 555,56 kompletnych operacji/s**. Na Moon zmierzono wyizolowaną parę Ed25519 obejmującą nowy podpis i sprawdzenie tego podpisu. Każda wiadomość była inna i miała 376 bajtów. To mediana długości podpisywanej części 16 rzeczywistych kopert pilota. Użyto natywnego Pythona 3.12.10, cryptography 50.0.0 i OpenSSL 4.0.1. Priorytet każdego procesu sprawdzono przez API Windows. Współbieżny mikrobenchmark trwał od 13:45:36 do 13:45:52 UTC.

| Procesy | Czas okna | Ukończone pary | Pary/s |
|---:|---:|---:|---:|
| 1 | 5 s | 45 465 | 9093 |
| 2 | 5 s | 89 970 | 17 994 |
| 4 | 5 s | 185 592 | 37 118,4 |

Cel godzinny wymagałby około 15 razy większej przepustowości niż powyższy pomiar jednej pary na czterech procesach. Przy pełnej sprawie dochodzą podpis mandatu, operacje bramki i świadka oraz zapis materiału. Wynik mikrobenchmarku zależy od wybranej biblioteki, liczby procesów, priorytetu i współobciążenia. Liczba zakończonych pełnych operacji w godzinie wynika bezpośrednio z dowodów i czasu ich zatwierdzenia. [Natywny wynik z Moon](przepustowosc-podpisow.json) · [Kod](podpisy_moon.py)

## Jak niezależnie powtórzyć kontrolę zapisanych transakcji

Po odtworzeniu opublikowanych części do `wyniki` umieść w tym katalogu `okno.json` oraz katalogi stacji zawierające `manifest.json`, `finish.json` i `journal.sqlite`. Poniższe polecenie odczytuje pełną stację dyskową z czterema wykonawcami. Wymaga Pythona oraz biblioteki `cryptography`. Raport trafia na standardowe wyjście.

```powershell
python walidacja/godzina/audyt_godziny.py wyniki/run-m7-wal-4 --clock wyniki/okno.json --manifest-sha256 bc6488fc3dea763b602bbdf4add8a01cab2b7c4d2b3edfaf42b77b7453f11c91 --require-finish
```

Dla pozostałych stacji podaj odpowiadające im ścieżki i piny z tabeli wersji. Odczyt bez parametru `--cache` ponownie oblicza wszystkie podpisy z publicznego materiału. Pole `before_execution` liczy pojedyncze sprawy z zakazem i zerowym księgowaniem. `authorized_commits` liczy poprawne transakcje, a `entries` oznacza pozycje księgi, łącznie z odrębnymi pozycjami prowizji. Status `accepted` odpowiada wspólnemu limitowi czasu. `late` opisuje osobne, autentycznie podpisane operacje. [Piny i wersje stacji](wersje-cztery-stacje-moon.json)
