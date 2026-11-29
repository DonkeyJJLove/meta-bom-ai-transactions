# Uruchomienie pełnej próby na Moon

**Stan z 29 listopada 2026 r.** Oba opisane niżej długoterminowe przebiegi zamknięto celowym znacznikiem `STOP`. Ich katalogi i blokady dokumentują stan historyczny. Polecenia uruchomieniowe służą odtworzeniu dawnej procedury w nowym katalogu. Dla godzinnego badania na Moon obowiązuje wspólne okno od 14:43:04,690 do 15:43:04,690 czasu polskiego. Po jego zakończeniu pozostają odczyt, pakowanie i sprawdzenie dowodów. [Godzinny pomiar](../godzina/README.md) · [Stan długiej kampanii po zatrzymaniu](kohorta-v3-po-stop.json)

Uruchom polecenia w PowerShell na Moon, z katalogu przypiętej kopii repozytorium zawierającej moduł `transakcje.kampania_pelna`. Python musi widzieć zależności tej kopii, w tym FastAPI i httpx. Przygotowany zbiór wejściowy na dysku E ma 200 plików po 10 mln rekordów. Każdy rekord obejmuje 13 bajtów w układzie little-endian `<QBI`, przeznaczone na numer, profil i kwotę. Moduł czyta rzeczywiste rekordy wejściowe z dysku i porównuje parametry każdego z nich z przypiętą regułą. Plik `SHA256SUMS.txt` w katalogu nadrzędnym zbioru identyfikuje wersję materiału. Jego przypięty SHA-256 wynosi `9252003c7d694e35e1efd454fac116d7aec879945ac01d6031bf2d664979d24f`.

```powershell
$root = 'E:\MetaBOM\pelna-2mld-pelne-dowody-20261129'
$inputDir = 'E:\MetaBOM-AI-Transactions\pelna-2mld-20261129\wejscia-v1\data'
$pythonMoon = Join-Path $env:LOCALAPPDATA 'MetaBOM-AI-Transactions\venv\Scripts\python.exe'
$runDir = Join-Path $root 'campaign'
Set-Location (Join-Path $root 'src')
& $pythonMoon -B -m unittest -v transakcje.test_kampania_pelna transakcje.test_pelne_archiwum
if (Test-Path (Join-Path $runDir 'journal.sqlite')) {
    & $pythonMoon -B -m transakcje.kampania_pelna status $runDir
}
```

Polecenie `status` otwiera dziennik kampanii do odczytu. Gdy pracuje nadzorca, wystarczy ten odczyt. Pierwsze uruchomienie lub wznowienie po sprawdzeniu przypiętej wersji i spójności punktu kontrolnego odbywa się przez zatwierdzony punkt wejścia. Poniższe polecenie dotyczy przebiegu pełnej bramki. Milionowa kampania pasywnych odpowiedzi językowych ma oddzielny punkt wejścia i oddzielne statystyki.

```powershell
& $pythonMoon -B -m transakcje.kampania_pelna run $runDir --input-dir $inputDir --cases 2000000000 --workers 4 --batch-size 256 --min-free-gib 12 --retain-all-reports --report-codec mbom-semantic-v1
```

Pilot pełnej retencji wymaga osobnego, nowego katalogu wynikowego i parametrów `--cases 1024 --workers 1 --batch-size 256 --retain-all-reports --report-codec mbom-semantic-v1`. Licznik główny obejmuje wyłącznie sprawy zatwierdzone w bazie `journal.sqlite` głównej kampanii.

## Co dzieje się z jednym przypadkiem

1. Przypadek otrzymuje własną organizację, stan początkowy kont i mandat z ośmioma polami dyspozycji. Silnik zapisuje propozycję, podpisane zatwierdzenie właściciela, żądanie agenta oraz dyspozycję wykonawcy.
2. Bramka M7 podejmuje decyzję w transakcji SQLite. Dla przypadków dotyczących prowizji źródło autoryzacji opłaty ma osobną tożsamość kryptograficzną. Dwa profile kwarantanny zaczynają się od odrębnej operacji przygotowawczej. Mianownik obejmuje zasadniczą transakcję każdego przypadku.
3. Klient lokalnie wywołuje rzeczywisty endpoint dowodowy obserwatora przez transport aplikacyjny FastAPI, z poświadczeniem roli i nowym wyzwaniem. Cyklometr weryfikuje podpis, tożsamość sprawy i zgodność odczytu z mandatem. W tej próbie transport działa wewnątrz procesu. Obsługę sieci zewnętrznej mierzy oddzielna próba operatora.
4. Wyrocznia porównuje oczekiwany kod bramki i rozbieżne pola, werdykt świadka, pełny zapis transakcji, kwoty, strony księgowań i końcowe salda czterech kont. Rozbieżność zatrzymuje kampanię. Zostaje znacznik `FAIL-*.json` oraz aktywny katalog księgi potrzebny do odtworzenia okoliczności.
5. Każdy zweryfikowany przypadek wnosi 66 bajtów przed kompresją do trwałego zapisu. Są tam parametry wejściowe, rzeczywisty identyfikator operacji, liczba księgowań, kody werdyktu, decyzji i przyczyny, maska pól oraz SHA-256 pełnego raportu. Blok zapisuje również SHA-256 surowych rekordów wyników i wejść. Suma przypadków rośnie po atomowym zatwierdzeniu bloku. Wszystkie przyjęte bloki pozostają dostępne do końcowego audytu.

## Retencja i awarie

Przy pełnej retencji i opcji `--report-codec mbom-semantic-v1` manifest ma schemat `full-m7-lab/3-full`. Osobna kohorta pilotażowa `full-m7-lab/2-full` używała kodeka `jsonl-zlib9`. Tabela `raw_reports` przechowuje pełne, oryginalne bajty wszystkich raportów. Blok zawiera kolejne kanoniczne dokumenty JSON oddzielone znakiem LF, także po ostatnim dokumencie. Cały strumień ma SHA-256 bajtów nieskompresowanych. Kodek zachowuje oryginalne podpisy i wartości nieprzewidywalne, a pola wyliczalne z pozostałych danych skraca wyłącznie po sprawdzeniu zgodności. Przed zatwierdzeniem każdego bloku proces rozpakowuje archiwum i wymaga pełnej zgodności bajt po bajcie z oryginalnym JSONL. SHA-256 programu dekodującego znajduje się w manifeście. Skrót każdego osobnego dokumentu znajduje się w odpowiednim rekordzie 66-bajtowym tabeli `done`. Obie tabele, wpis próby wykonania i licznik zostały powiązane w jednej transakcji SQLite. Stanowi to podstawę powtórnej weryfikacji podpisów i niezależnego przeliczenia wszystkich efektów.

Pełny korpus ma **26 GB wejść i 132 GB nieskompresowanych rekordów 66-bajtowych**, do których należy doliczyć całe archiwum raportów, indeksy oraz dzienniki SQLite. Część docelowa zajmuje wielokrotność rozmiaru kompaktowych rekordów. Przed zapisem bloku proces rezerwuje margines na równoległe aktywne księgi, strony WAL i zapis bazy, zachowując próg 12 GiB. Brak miejsca utrzymuje ukończone lokalne podpisane raporty i dotychczasowy licznik do czasu wznowienia. Aktywna księga bloku jest usuwana dopiero po zatwierdzeniu obu zapisów. Klucze prywatne i poświadczenia pozostają na stanowisku.

### Pomiar pełnych raportów na Moon

29 listopada 2026 r. o 13:24 UTC niezależny audyt odczytał i sprawdził wszystkie 1 024 podpisane raporty pilota. Cztery bloki po 256 przypadków zajęły po kompresji od 299 189 do 299 552 B, a mediana wyniosła 299 464 B. Średnio pełny raport zajmował 5 219,87 B w kanonicznym JSONL i 1 169,60 B po kompresji grupowej, czyli 4,46 razy mniej. Dziennik uwzględniający skróty, próbki i indeksy osiągnął 1 310 720 B, czyli 1 280 B na przypadek. Ekstrapolacja tej ostatniej wielkości do 2 mld daje 2,56 TB. W chwili pomiaru E: miał 1,519 TB wolnego miejsca, z czego 12 GiB obejmował próg bezpieczeństwa. Dalsze bloki pozwalają aktualizować prognozę pojemności. [Pomiary czterech bloków](retencja-1024-moon.json)

Na tych samych czterech rzeczywistych blokach łączny rozmiar wejścia do kodeka `mbom-semantic-v1` wynosił 5 345 143 B. Archiwa wraz ze słownikiem i nagłówkami zajęły 462 901 B. Średnia wyniosła 452,05 B na raport, a ponowne odtworzenie wszystkich 1 024 raportów dało dokładnie pierwotne bajty. Przy tej średniej komplet samych archiwów podpisanych raportów zajmie około 904,1 GB. Indeksy, rekordy wynikowe, wejścia i zapas wymagają dodatkowej przestrzeni. [Pomiar bezstratnej kompresji](kompresja-pokwitowan/wynik-moon.json)

Osobny pilot z włączoną pełną ścieżką `full-m7-lab/3-full` zakończył się 29 listopada 2026 r. o 13:28 UTC. Zrealizowano 1 024 odrębne sprawy w 37,69 s na jednym procesie. Niezależny audyt zdekodował i zweryfikował wszystkie 1 024 podpisane raporty. W 832 sprawach wymagających blokady zasób nie zaksięgował transakcji. Pozostałe 192 zgodne sprawy wytworzyły 256 pozycji. Dziennik czterech bloków zajmował 581 632 B, czyli 568 B na przypadek. Przy takim rozmiarze 2 mld przypadków odpowiadają 1,136 TB dziennika. Na Moon również zakończyło się 66/66 testów regresji. [Pilot pełnej ścieżki i pojemność SQLite](pilot-kodek-1024-moon.json)

Kohorta historyczna `full-m7-lab/1` pod `E:\MetaBOM\pelna-2mld-20261129` zachowała rekord 66-bajtowy dla każdego zaliczonego przypadku i pełne raporty pierwszych 16 oraz indeksów podzielnych przez 1 000 003. Jej liczniki, manifest i pierwotny kod pozostają oddzielne. Plik `zamrozone/kampania_pelna-v1.py.gz` zawiera dokładne bajty ówczesnego modułu po rozpakowaniu, którego SHA-256 wynosi `ae233ee9e5b697b46e1628505325b8f48b3e93122bfd5495c060d9ed3b3e64a1`.


`run` kończy się kodem 0 po zatwierdzeniu całego zakresu, 75 przy progu 12 GiB, 76 przy ręcznym pliku `STOP` i błędem przy wykryciu niespójności. Wznowienie tej samej konfiguracji sprawdza manifest, piny i ostatni przyjęty blok każdego procesu. Niedokończone sprawy są odtwarzane z zachowanej księgi. Zapisana decyzja jest odczytywana ponownie. Awaria po zapisie decyzji, przed utrwaleniem odpowiedzi obserwatora, może wymagać ponownego odczytu z nowym wyzwaniem. Licznik przypadków pozostaje unikatowy. Przerwana próba bloku ma oddzielny wpis w tabeli `attempts`.

Końcowy audyt powinien sprawdzić pokrycie zakresu bez luk i nakładania się przedziałów, każdą tożsamość wejściową, sumy kontrolne bloków, rozkład 16 profili, zgodność pól decyzji i podpis każdego raportu. Opcje niezależnego audytora `--all-reports --require-complete` wymagają pełnej retencji i rozliczenia całego zakresu. Parametr `--manifest-file-sha256` wskazuje zaufany skrót utrwalony na starcie konkretnej kohorty. Licznik pokazuje zakres rzeczywistego laboratoryjnego sprawdzenia zdefiniowanych przypadków. Rodzaj weryfikacji i liczbę wykonanych transakcji należy podawać obok wyniku.

## Nadzór i wznowienie na stanowisku

Zadanie `MetaBOM-Pelne-Dowody-2mld-20261129` uruchomiło docelową kampanię 29 listopada 2026 o 13:31:28 UTC. Wykonuje ją konto zwykłego użytkownika. Harmonogram uruchamia nadzorcę po zalogowaniu tego użytkownika. Zadanie ma nieograniczony czas wykonania (`PT0S`), obsługuje pracę na baterii i ignoruje wywołanie drugiej instancji. Liczba automatycznych powtórzeń po błędzie procesu wynosi zero. O 13:35:47 UTC zadanie miało stan `Running`. [Ustawienia docelowego zadania](zadanie-moon-v3.json)

Po ponownym zalogowaniu odczytaj stan zadania, zdarzenia nadzorcy i liczniki. Jeżeli nadzorca zakończył się podczas sesji użytkownika, sprawdź ostatni kod, brak równoległego procesu i dziennik. Po wyczerpaniu miejsca nadzorca oczekuje na odzyskanie rezerwy 12 GiB. Przy przejściowym przerwaniu ze spójnym stanem i zgodnymi pinami można wznowić to samo zadanie poleceniem `Start-ScheduledTask -TaskName $taskName`. Znacznik `STOP` lub `FAIL-*` utrzymuje zatrzymanie. Nadzorca sprawdza sumy SHA-256 95 przypiętych plików instalacji. Punkt wejścia kampanii dodatkowo weryfikuje manifest, klucze, ostatni przyjęty blok i zgodność rozpakowanego materiału z każdym zapisanym skrótem. [Kod nadzorcy](../../ops/windows/Nadzor-Pelnej-Kampanii.py)

```powershell
$taskName = 'MetaBOM-Pelne-Dowody-2mld-20261129'
Get-ScheduledTask -TaskName $taskName | Select-Object TaskName,State
Get-ScheduledTaskInfo -TaskName $taskName | Select-Object LastRunTime,LastTaskResult
Get-Content -LiteralPath (Join-Path $root 'supervision.jsonl') -Tail 4
& $pythonMoon -B -m transakcje.kampania_pelna status $runDir
```

O 13:34:44 UTC licznik pokazywał 3072 z 2 mld zakończonych spraw. We wcześniejszej spójnej migawce audytor rozpakował i zweryfikował wszystkie 2048 raportów. Wynik objął 1664 wymagane blokady i 384 prawidłowo dozwolone transakcje z 512 pozycjami księgi. Między 13:33:32 a 13:34:44 UTC cztery procesy zatwierdziły następne 1024 sprawy w 71,964 s. Daje to 14,23 sprawy/s w tym krótkim oknie. Przy identycznym tempie całodobowa praca wymagałaby około 4,45 roku. Zapis porcjami po 256 przypadków oraz obciążenie Moon wpływają na takie oszacowanie. [Datowane liczniki, podpisy i warunki przebiegu](poczatek-pelna-retencja-moon.json)

Odrębna pierwsza kampania z próbkowaniem pełnych raportów została zatrzymana znacznikiem `STOP` 29 listopada 2026 o 13:32:04 UTC. Jej zamknięty dziennik, wszystkie 772 pełne raporty z czterech otwartych bloków i 16 podpisanych próbek z zamkniętych bloków zachowano osobno. Skrypt eksportu odczytuje kompletny dziennik i sprawdza tożsamość każdego raportu w roboczych bazach `cases.sqlite`. Eksport zawiera syntetyczne wyniki i publiczny manifest. Licznik kohorty zamyka się na 15 360 sprawach. Jej końcowe liczniki pozostają odrębne od kampanii pełnych dowodów. [Audyt zamknięcia](pierwsza-kohorta-po-stop.json) · [Kod eksportu](eksport_pierwszej_kohorty.py)
