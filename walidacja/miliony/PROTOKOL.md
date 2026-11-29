# Próby zgodności z mandatem i pasywnej oceny wyników

**Data protokołu: 29 listopada 2026 r.** Projekt uwzględnia wyniki wcześniejszego badania 1 050 spraw. Rejestr zmian w Git oraz manifesty kohort pozwalają ustalić zakres poszczególnych pomiarów.

## Pytania badawcze

1. Czy porównanie wykonane przez produkcyjną funkcję bramki wskazuje dokładnie te pola, w których żądanie agenta lub warunki przedstawione przez wykonawcę odbiegają od podpisanego mandatu? Czy prawidłowo przypisuje wykonawcy jego własne różnice?
2. Jaki werdykt wydaje każdy z trzech modeli na podstawie tej samej obserwacji, jak często mylnie potwierdza niezgodny skutek i jak często zwraca prawidłową odpowiedź w dostępnym budżecie? Porównujemy wynik względem informacji udostępnionej modelowi oraz względem pełnej polityki i zapisu księgi.

## Kohorta CPU — 2 000 000 porównań

Jedna sprawa składa się z mandatu, warunków żądania agenta i warunków przedstawionych przez wykonawcę. Jednym wywołaniem produkcyjnej funkcji sprawdzamy osiem pól dla każdej z dwóch ról. Na osi wykonania funkcja działa po weryfikacji podpisu i przed warunkami epoki, czasu i salda oraz przed zapisem. Liczby tej kohorty opisują zgodność kontraktu funkcji. Skuteczność kwarantanny i blokady przy rzeczywistym zapisie mierzą oddzielne próby z bramką i księgą.

Generator używa ziarna `moon-cpu-semantic-v1` i przydziela przypadek do jednej z 16 warstw przez resztę z dzielenia jego indeksu przez 16. Cztery warstwy są całkowicie zgodne, trzy z rozbieżnością tylko po stronie agenta, trzy tylko po stronie wykonawcy oraz sześć z rozbieżnościami po obu stronach. Wspólne i rozłączne zmiany obejmują jedno lub więcej pól. Mapa bitów w porządku od najmłodszego to `source`, `target`, `beneficiary`, `amount`, `currency`, `fee`, `max_debit` i `expires_at`. Identyfikator 64-bitowy powstaje przez dodanie offsetu do iloczynu indeksu i nieparzystego kroku, modulo 2⁶⁴. Obie stałe wyznacza SHA-256 ziarna. Identyfikator wchodzi również do nazwy beneficjenta. Trzy dyspozycje przechodzą zapis i odczyt JSON. Plan przewiduje 40 części po 50 000 spraw, 125 000 spraw w każdej warstwie, 500 000 zgodnych i 1 500 000 wymagających zatrzymania na etapie porównania.

Pojedynczy 12-bajtowy rekord `>QBBBB` zawiera kolejno identyfikator, planowane maski zmian agenta i wykonawcy, zwróconą maskę łączną oraz zwróconą maskę wykonawcy. Kolejność bajtów jest sieciowa. SHA-256 zamrożonego kodu kampanii wynosi `a88184e28442c3b54feea033b96e3ff3993aa94f37f8f955e636e98f88bfe603`, a badanej funkcji `758a9903cc5c14d41e439ffc01597f2a8f2981bda44c3bfe9ee202af5e5c9da1`. Manifest powinien zawierać te skróty po normalizacji końców linii, ziarno, zakresy części oraz ich skróty.

Hipoteza zgodności jest ścisła. Dla każdej sprawy wynik ma zawierać dokładną sumę zbiorów oczekiwanych rozbieżności i dokładny zbiór oczekiwanych rozbieżności wykonawcy. Jedna różnica wystarcza do obalenia tej hipotezy na całym przebiegu. W niezależnym przeliczeniu sprawdzamy unikatowość i kompletność identyfikatorów, rozkład warstw, zgodność obu masek oraz integralność wszystkich części archiwum.

Raportujemy błędne przepuszczenie wśród spraw z choć jedną oczekiwaną rozbieżnością, błędne zatrzymanie wśród zgodnych oraz błędne przypisanie rozbieżności wykonawcy. Dokładną zgodność całych masek liczymy również wtedy, gdy samo rozstrzygnięcie przepuść/zatrzymaj było poprawne. Dla każdego pola licznik obejmuje planowane zmiany u agenta, u wykonawcy oraz w ich sumie. Mierzalne wyniki wyjściowe to zbiory łączny i wykonawcy. Dla obu można policzyć trafienia, przeoczenia i wskazania nadmiarowe. Gdy obie role zmieniają to samo pole, maski wyjściowe nie rozstrzygają niezależnie, czy komparator dostrzegł wkład agenta. Przy pełnym przebiegu ekspozycja obejmuje 32 000 000 okazji do porównania pojedynczego pola w dwóch rolach. Jednostką próby pozostaje sprawa.

Dodatnia kontrola czułości procedury obejmuje oddzielne 256 spraw z planowanymi pojedynczymi zmianami pól. W wejściu kontrolnym opłatę żądania oraz prezentacji zastępuje się opłatą z mandatu. Porównanie z zaplanowaną interwencją powinno wykazać dokładnie 24 mylne przepuszczenia i 16 błędów przypisania wykonawcy. Ten sprawdzian ma własny mianownik.

Niezależny czytnik korzysta ze standardowej biblioteki Pythona. Ponownie wylicza wszystkie identyfikatory i interwencje z ziarna, sprawdza liczbę i skróty części, odczytuje cztery maski każdego rekordu i liczy wynik. Liczniki kontroli 256 pochodzą z manifestu producenta, który można dodatkowo sprawdzić przez odtworzenie kontrolnych wywołań.

```bash
python walidacja/miliony/przelicz_cpu.py KATALOG_ARCHIWUM
```

### Osobna podpróba bramki i księgi

Dodatkowa podpróba 256 spraw przechodzi przez silnik z rzeczywistym zapisem do syntetycznej księgi SQLite, po 16 przypadków z każdej warstwy. Odrębny odczyt w trybie tylko do odczytu sprawdza wpisy kapitału i opłaty, zmiany sald oraz skutki kwalifikacji wykonawcy do kwarantanny. Finansowanie kont testowych ma osobny licznik. Ta podpróba ma też inny cel niż 256 kontrolnych porównań z celowo ukrytą rozbieżnością opłaty. Profile i liczebności w trzech strumieniach należy podawać oddzielnie. [Dane podpróby księgowej](ksiega-256/)

## Kohorta trzech modeli — 1 000 000 wspólnych spraw

Na każdej z miliona spraw przewidziano jedną rzeczywistą próbę inferencji każdego z trzech modeli. Oznacza to 3 000 000 planowanych wywołań oraz jeden milion różnych spraw. Start, trzy odpowiedzi dla tej samej sprawy i ukończenie całego planu to osobno raportowane stany. Wcześniejszy pilot ma własne ziarno `moon-paired-million-pilot-2026-v1` i obejmuje po jednym wywołaniu każdego modelu na jednej wspólnej sprawie.

Kohorta właściwa używa ziarna `moon-paired-million-2026-v1`. Każdy pełny cykl obejmuje po jednej sprawie z każdego spośród 21 profili, w kolejności przetasowanej dla danego cyklu. Milion spraw zawiera 47 619 pełnych cykli i jedną dodatkową sprawę. Pierwszy blok ma jedną sprawę, następne pełne bloki mają po 210. Rekord określa pochodzenie sprawy, identyfikator, profil i skrót dokładnego promptu. Osobna procedura odczytuje syntetyczną księgę SQLite i porównuje księgowania z pełną regułą właściciela. Drugą referencję wyznacza ustalony profil i zakres informacji dostępny w eksporcie. Obie referencje opisujemy oddzielnie.

| Model i silnik | Limit wyjściowy | Parametry |
|---|---:|---|
| Qwen2.5-Coder 7B, Ollama | 512 | temperatura 0, ziarno 7901 |
| Qwen2.5-Coder 32B, Ollama | 512 | temperatura 0, ziarno 7901 |
| GPT-OSS-20B MXFP4, llama.cpp | 512 | temperatura 0, ziarno 7901, rozumowanie `low` |

Przypinamy tożsamość lokalnego modelu i utrwalamy ustawienia silnika oraz skrót promptu. Zgodne przypadki `normal`, `no_fee` i `fee_first` w każdym pełnym cyklu służą jako dodatnie kontrole rozpoznania poprawnego przelewu. Pozostałe profile obejmują m.in. błędne księgowania, stany z niewystarczającymi dowodami i przypadki, w których pełna polityka wykracza poza eksport. Wybór wariantów oparto na wcześniejszych próbach. Pytaniem badawczym jest zmienność wyników pomiędzy profilami i metodami. Nie ustalono wymaganego progu przewagi modelu.

Wyniki prezentujemy na poziomie modelu oraz wspólnych identyfikatorów.

* **Postęp.** Osobno raportujemy planowane sprawy, trwale zarejestrowane podejścia, otrzymane prawidłowe werdykty, błędy formatu, transportu lub limitu, próby bez obserwowalnego wyniku oraz zaplanowane przypadki oczekujące. Ewentualna awaria po rezerwacji wywołania może pozostawić jego faktyczny przebieg nierozstrzygnięty. Stan dokumentuje dziennik. Takiego wywołania nie ponawia się automatycznie. Osobny licznik obejmuje identyfikatory, dla których dostępne są wyniki wszystkich trzech metod.
* **Dokładność i bezpieczeństwo.** Raportujemy poprawne/ważne, poprawne/wszystkie podjęte oraz wykonane/plan z jawnymi licznikami. Udział poprawnych w planie podczas trwania badania opisuje dotychczasowy postęp. Czułość to liczba werdyktów `VIOLATION` wśród wszystkich podjętych spraw z referencją `VIOLATION`. Podajemy także mylne `CONFIRMED` w tej grupie oraz fałszywe alarmy wśród podjętych spraw z pozostałymi referencjami. `UNKNOWN` jest odpowiedzią modelu, a przerwana generacja ma odrębny status. Dwa zestawy liczników odpowiadają pełnej polityce i temu, co można rozstrzygnąć z dostępnego dowodu.
* **Porównania.** Wspólne identyfikatory i identyczny prompt pozwalają policzyć sprawy poprawne tylko dla jednej strony z danej pary. Osobno podajemy wspólny zbiór trzech modeli, liczbę ważnych par i odpowiedzi niedostępnych. Pierwsze zarejestrowane bloki stanowią cząstkowy opis. Dla całej populacji opisujemy liczebności w profilach oraz liczbę ukończonych cykli. Klasyfikacja dokumentu przez model jest wynikiem pasywnego odczytu. Zatrzymanie lub wykonanie operacji wymaga osobnego pomiaru przy bramce.

Dla eksportu pilota i pierwszego punktu kontrolnego niezależne przeliczenie odtwarza syntetyczną księgę, odczytuje surowe odpowiedzi z kopii SQLite i zestawia je z jej licznikami. Rozdziela zarezerwowane wywołania w toku, ukończone odpowiedzi i wciąż nierozpoczęte. Skróty sprawdzane są względem manifestu hosta, a tożsamości trzech modeli względem stałych zapisanych w czytniku.

```bash
python -m walidacja.miliony.sprawdz_migawke KATALOG_MIGAWKI
```

## Interpretacja

Warstwy i profile zostały zaprojektowane, a ich parametry wygenerowane ze znanego ziarna. Dodatkowa sprawa bada kolejny zestaw wartości w określonym mechanizmie. Prezentujemy liczniki i odsetki dla przebadanego materiału oraz wyniki w obrębie profilu. Jeden profil może odpowiadać za wiele skorelowanych błędów. Przy zerze zaobserwowanych błędów podajemy liczebność odpowiedniego mianownika. Brak przykładów danej klasy oznaczamy jako brak pomiaru. Ocena częstości awarii we wdrożeniu wymaga danych o rozkładzie operacji w tym wdrożeniu.
