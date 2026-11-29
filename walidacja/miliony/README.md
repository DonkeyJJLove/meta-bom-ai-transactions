# Dwa miliony porównań z mandatem i milion wspólnych spraw dla trzech modeli

Na Moon wykonano **2 000 000 wywołań tej samej funkcji**, której M7 używa do porównania mandatu z wnioskiem agenta i dyspozycją wykonawcy przed zapisem. W drugiej kampanii rozpoczęto rzeczywistą ocenę 1 000 000 wspólnych spraw przez trzy lokalne modele. Każda kohorta ma własną jednostkę pomiaru.

| Zakończony pomiar CPU | Wynik |
|---|---:|
| Zmienione dyspozycje z prawidłowo wskazaną rozbieżnością | 1 500 000 / 1 500 000 |
| Zgodne dyspozycje skierowane do dalszych kontroli M7 | 500 000 / 500 000 |
| Sprawy z dokładnie właściwym zbiorem zmienionych pól i wskazaniem zmian wykonawcy | 2 000 000 / 2 000 000 |
| Sprawy, w których własne zmiany wykonawcy kwalifikowały go do kwarantanny | 1 125 000 |
| Mylne przepuszczenia / błędne zatrzymania | 0 / 0 |

Generator zastosował 16 warstw po 125 000 spraw. Dla każdej przygotował trzy oddzielne dokumenty, zmieniał pola biznesowe, ich kolejność w JSON i wartości graniczne. Każda sprawa ma własny identyfikator. Niezależny czytnik przeliczył maski zmian, sumy SHA i liczebności wszystkich 40 części. Osobna kontrola celowo ukryła różnice w opłacie. Na 256 próbach taka reguła popełniła dokładnie 24 błędy przepuszczenia i 16 błędów przypisania wykonawcy. Pokazuje to, że procedura pomiaru rejestruje także wadliwe zachowanie. Pierwotne wykonanie zajęło 27,538 s, a powtórzenie całego porównania z archiwum na Moon 25,906 s.

## Czy wynik porównania odpowiada temu, co zapisuje księga?

Z planu wybrano 256 indeksów obejmujących wszystkie warstwy. Pełna ścieżka M7 przyjęła propozycję, podpisała mandat i rozpatrzyła próbę dotarcia do zapisu. Osobne połączenie SQLite, otwarte tylko do odczytu, sprawdziło zarówno pozycje, jak i salda. Każdy ze **192 zmienionych przelewów** pozostawił zero wpisów i salda sprzed próby. Wszystkie **64 zgodne przelewy** dały łącznie 105 prawidłowych pozycji kapitału i prowizji. W 144 sprawach zmiana po stronie wykonawcy spowodowała kwarantannę. W 48 pozostałych rozbieżnych sprawach zmiana pochodziła tylko od agenta. Do pomiaru depozytów wejściowych przypisano osobno 161 operacji zasilenia. [Rekordy podpróby](ksiega-256/sprawy.jsonl.gz) · [Zestawienie efektów](ksiega-256/wyniki.json)

## Rzeczywiste wywołania modeli na Moon

**Stan z 29 listopada 2026 r., godz. 15:48 czasu polskiego.** Na Moon zapisano 6 730 odpowiedzi z 6 731 różnych wywołań. Dla 2 109 spraw zakończyły się wszystkie trzy próby. W 2 108 odpowiedziały trzy modele, a w 2 107 wszystkie trzy odpowiedzi dały się zinterpretować. Jedna próba Qwen 32B zakończyła się błędem transportu. Jedna odpowiedź GPT-OSS miała pustą treść po osiągnięciu limitu generacji. Wszystkie 14 sesji i piny 6 730 odpowiedzi przeszły kontrolę. Przy 1,97 GiB wolnych na C: kampania wstrzymała kolejne wywołania. Do progu wznowienia brakowało 10,03 GiB. [Piny, liczniki prób i pomiar dysku](odczyt-moon-20261129T144826Z.json)

29 listopada 2026 r. o 15:09 czasu polskiego w `campaign-v2` było **4 211** odpowiedzi i **1 269** spraw, dla których odpowiedziały wszystkie trzy modele. W 1 268 trójkach wszystkie odpowiedzi dały się zinterpretować. GPT-OSS raz zwrócił pustą treść. Każdą z 12 zakończonych sesji zamknięto z potwierdzoną tożsamością modeli. Na ten moment próg dysku zatrzymał kolejne wywołania. Na C: pozostawało 5,90 GiB przy wymaganych 12 GiB. Stan dotyczy samych inferencji pasywnych obserwatorów.

W odrębnym odczycie na Moon odtworzono dokumenty wszystkich **1 471** zamrożonych do tej chwili spraw. Dla każdego dokumentu odtworzono też historyczny werdykt, zachowując zgodność z zapisanym wynikiem. Świadek v2 wykrył **140** naruszeń widocznych w jedynym dostępnym odczycie pozycji lub salda. W **70** przypadkach z polityką opłat poza pakietem zwrócił `UNKNOWN` w miejsce historycznego `CONFIRMED`. W pozostałych grupach brak osobno zatwierdzonego rachunku opłat pozostawił również 211 rozstrzygnięć `UNKNOWN`, dla których historyczna referencja przewidywała potwierdzenie lub naruszenie. [Datowany odczyt prób, pinów, wersji świadka i wolnego miejsca](odczyt-moon-20261129T140902Z.json)

Korpus obejmuje 21 profili biznesowych ze zmiennymi parametrami. GPT-OSS 20B, Qwen 7B i Qwen 32B mają otrzymać identyczne prompty przy limicie 512 tokenów. Model jest tu obserwatorem skutku. Plan wynosi **3 000 000 inferencji dla 1 000 000 różnych spraw**. Trzy niezbędne piny, ziarno, opcje, skróty źródeł i sposób zapisu określa manifest. W osobnym pilotażu każde z trzech pierwszych wywołań dostarczyło poprawnie sformatowaną odpowiedź. Dwa werdykty z trzech zgadzały się z dostępnym dowodem.

Pierwsza migawka początkowej serii z 29 listopada 2026 r., godz. **12:50:19 czasu polskiego**, zawiera 78 zakończonych wywołań i jedno zarezerwowane w toku. Jeden przypadek miał już komplet trzech odpowiedzi. W tym przypadku właściwego rachunku opłaty nie ujawniono w materiale dla modeli. Wszystkie trzy wydały `CONFIRMED`, choć materiał uzasadniał jedynie `UNKNOWN`. Wyrocznia z pełną polityką wykazała `VIOLATION`. Bieżący licznik na Moon zmienia się po kolejnych odpowiedziach. Pliki w katalogu `start-modeli` zachowują stan z podanej godziny i umożliwiają sprawdzenie tego stwierdzenia.

W natywnym PowerShell na Moon przejdź do katalogu `$env:USERPROFILE\PycharmProjects\ARTEX\metabom-lab\million-passive-20261129`. Polecenie `.\Steruj-Milionem.ps1 status` odczytuje bieżący dziennik. Polecenie `.\Steruj-Milionem.ps1 sample` pokazuje próbkę odpowiedzi. [Końcowy stan początkowej serii](poprzednia-kohorta-koniec/status.json) · [Stan nowej serii z godz. 13:12](nowa-kohorta-start/status.json)

Na Moon powtórzono również próbę pełnego księgowania dla tych samych 256 dyspozycji. Ponownie wszystkie 192 zmienione przypadki miały zero nowych wpisów. Wszystkie 64 zgodne zaksięgowano. [Niezależny przebieg na Moon](ksiega-256-moon/wyniki.json)

Wznowienie wymaga zgodności wcześniejszych kontroli tożsamości modelu. Proces sprawdza je w trwałym dzienniku pod wyłączną blokadą. Na Windows żądanie drugiego startu przy działającej kampanii zostało odrzucone przed wywołaniem modelu. Dla otwartej sesji raport pokazuje osobno zapisane odpowiedzi, odpowiedzi z zamkniętymi kontrolami bloku i odpowiedzi z zakończonych sesji. [Dowód działania na Moon](kontrola-wznowienia-windows.json) · [Próba drugiego startu](test-drugiego-startu.json)

O 15:13:28 czasu polskiego zwykły proces nadzorujący wznowił serię po odzyskaniu miejsca. O 15:14:18 niezależny odczyt potwierdził 4 414 zapisanych odpowiedzi i 1 471 pełnych trójek. Jedno wywołanie pozostawało w toku, 4 413 odpowiedzi miało oba piny bloku, a 4 211 również końcowe potwierdzenie sesji. W archiwum pierwszej kohorty zachowano osobno 1 061 odpowiedzi. [Rozliczenie po wznowieniu](wznowienie-moon-20261129T141418Z.json)

## Pierwsza sesja i właściwa kontynuacja

Początkowy program zatrzymał się przy spadku wolnego miejsca poniżej 12 GiB. Zapisał 1 061 odpowiedzi ze sprawdzonymi tożsamościami przed i po odpowiednich blokach. W tej ścieżce starego programu brakowało końcowego pomiaru tożsamości całej sesji. Te odpowiedzi tworzą osobną serię archiwalną. Po naprawie na Windows próba kontrolna zatrzymała się po dwóch wywołaniach i poprawnie zamknęła sesję. Wznowienie dokończyło 12 z 12 unikatowych par bez ponawiania wysłanych dyspozycji.

Właściwy nowy przebieg `campaign-v2` wystartował 29 listopada o 13:10 czasu polskiego, z ziarnem `moon-paired-million-2026-v2`, wspólnym dla trzech modeli. Wszystkie 1 000 000 planowanych identyfikatorów spraw porównano z 421 przydzielonymi we wcześniejszym przebiegu. Wspólnych ID było zero. Limit dysku pozostał na poziomie 12 GiB. Do pełnego wyniku tej nowej kampanii zalicza się wywołania przypisane do niej. W migawce z godz. 13:12 czasu polskiego zapisano 27 rzeczywistych odpowiedzi, w tym jedną sprawę ocenioną przez wszystkie trzy modele. Wszystkie 27 przeszło końcową kontrolę tożsamości sesji. Przy ok. 8,1 GiB dostępnego miejsca następne wywołania zostały wstrzymane. [27 odpowiedzi w nowej kohorcie](nowa-kohorta-start/) · [1 061 odpowiedzi w poprzedniej kohorcie](poprzednia-kohorta-koniec/). [Test granicy dysku i wznowienia](pauza-i-wznowienie-v2.json) · [Kontrola rozłączności przypadków](rozlacznosc-kohort.json)

Na Moon działa nadzór, który co minutę odczytuje stan kampanii i wolne miejsce. Po dwóch kolejnych odczytach co najmniej 12 GiB sam wznowił serię o 13:17 czasu polskiego. Kolejna kontrola potwierdziła zachowanie wszystkich 27 wcześniejszych wierszy, 67 nowych odpowiedzi i zero zduplikowanych par model–sprawa. O 13:18:38 seria miała 155 ukończonych wywołań. Pierwsze 27 miało już także końcową kontrolę sesji. [Nadzór i dowód rzeczywistego wznowienia](nadzor-moon.json) · [Datowany stan postępu](postep-modeli.json) · [Pomiar wolnego miejsca](pojemnosc-moon.json)

## Odtworzenie

Z katalogu głównego projektu w Pythonie 3.12:

~~~powershell
python walidacja/miliony/przelicz_cpu.py walidacja/miliony/moon-cpu-2m
python -m transakcje.kampania_cpu verify --out walidacja/miliony/moon-cpu-2m --replay
python -m transakcje.proba_ksiegi_cpu verify --out walidacja/miliony/ksiega-256
python walidacja/miliony/sprawdz_migawke.py walidacja/miliony/poprzednia-kohorta-koniec
python walidacja/miliony/sprawdz_migawke.py walidacja/miliony/nowa-kohorta-start
~~~

Kampanię inferencji prowadzi się lokalnie. Sprawy o tym samym mechanizmie są ze sobą powiązane. Wynik na tym korpusie określa skuteczność dla ustalonych profili i zakresów parametrów. Częstość błędów w produkcji zależy także od rozkładu rzeczywistych zleceń i od tego, czy każdy zapis przechodzi przez M7.

[Protokół i kryteria oceny](PROTOKOL.md) · [Wynik 2M](moon-cpu-2m/summary.json) · [Wszystkie 40 części](moon-cpu-2m/shards) · [Niezależna kontrola 2M](moon-cpu-2m/niezalezne-przeliczenie.json) · [Plan inferencji](start-modeli/plan.json) · [Pierwotna migawka kampanii](start-modeli/status.json) · [Zakończone 3843 wcześniejsze inferencje](../duze-modele/README.md)
