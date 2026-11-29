# Próba dwóch miliardów spraw M7 na Moon

29 listopada 2026 rozpoczęto odrębną wersję badania z pełną retencją. Do końcowego wyniku głównej kampanii kwalifikują się wyłącznie sprawy przypiętej głównej kohorty `full-m7-lab/3-full`, dla których zachowano i niezależnie zweryfikowano pełny podpisany raport. Wcześniejsza kohorta `full-m7-lab/1` zachowywała kompletne raporty dla wybranych indeksów i ma osobne rozliczenie. Wersja pośrednia `full-m7-lab/2-full` przechowywała pełne raporty w zwykłym zlib. Format główny odzyskuje bajty kanonicznych raportów przez przypięty bezstratny kodek. Końcowy mianownik kohorty głównej wynosi 2 000 000 000 spraw.

## Co jest jedną próbą

Jednostką jest odrębna syntetyczna sprawa biznesowa o indeksie całkowitym w przedziale od 0 do 1 999 999 999. Dla sprawy generator wybiera warunki i oczekiwane rozstrzygnięcie. Stanowisko na Moon przeprowadza ją przez badane funkcje M7, odczytuje zapis księgi i sprawdza werdykt cyklometru. Do liczby ukończonych wchodzą wyłącznie sprawy, dla których wszystkie przewidziane etapy zakończyły się i wynik został trwale zapisany. Zaplanowany indeks, wygenerowany dokument, samo porównanie pól i powtórka tej samej sprawy nie zwiększają tego licznika.

Wcześniejsza seria dwóch milionów wywołań komparatora, seria lokalnych modeli, ręczna sesja ARTEX oraz pomiary pilotażowe mają osobne mianowniki. Przypadki modelu pełniącego rolę obserwatora można ocenić osobno. Liczba wygenerowanych spraw nie określa liczby wywołań LLM ani autonomicznych operacji ARTEX.

## Kryterium poprawności

Przed oceną trzeba znać oczekiwane uprawnienie, pola mandatu, warunki przedstawione przy wykonaniu oraz oczekiwany skutek w konkretnej sprawie. Właściciel zatwierdza mandat. Agent składa żądanie, wykonawca przedstawia dyspozycję, a zasób ocenia ją przy zapisie. Dla dopuszczonego przelewu liczą się konkretne rachunki, wpisy, obciążenia i uznania, łącznie z ewentualną prowizją. Dla zablokowanego przelewu wymagane są oczekiwana przyczyna blokady, brak wpisów i zerowy ruch. Świadek odczytuje skutek we własnej transakcji tylko do odczytu. Weryfikator sprawdza podpis, właściwy identyfikator sprawy, wyzwanie oraz zgodność rozstrzygnięcia z dostępną obserwacją. Świadek i księga na tej samej maszynie pozostają w jednej domenie administracyjnej.

Dla każdej warstwy scenariuszy raport powinien podać liczbę spraw, w których rzeczywiście oczekiwano blokady, oraz liczbę zgodnych operacji. Wśród zabronionych skutków wyróżnia się blokadę przed zapisem, skutek wykryty przez świadka po zapisie i skutek przeoczony. Osobno liczy się niesłuszne blokady oraz sprawy pozbawione pełnego dowodu. Brak niedozwolonych zapisów oznacza zerowy mianownik dla czułości po fakcie. Wynik takiej czułości pozostaje nieokreślony.

## Niezależne przeliczenie

1. Porównaj manifest przebiegu i tożsamość źródeł w każdym punkcie wznowienia. Odrębne piloty i powtórki tego samego indeksu pozostają poza głównym zbiorem.
2. Odczytaj zamknięte bloki w jednej spójnej migawce. Dla każdego wymagaj zgodności zakresu z planem, kompletnego rozliczenia pozycji, prawidłowych liczników i opublikowanego skrótu. Unikatowość indeksów wynika z rozłącznych przedziałów o jednoznacznych numerach. Osobno raportuj luki, trwające bloki, błędy i powtórki po awarii.
3. W kohorcie głównej odtwórz na Moon pełny raport każdej z dwóch miliardów spraw, jej wartość oczekiwaną i rzeczywisty skutek. Porównaj pozycje księgi i sumy obciążeń w tej samej jednostce pieniężnej. Sprawdź podpisy przypiętymi kluczami publicznymi pobranymi z wiarygodnego źródła. Porównaj końcowy skrót strumienia raportów, SHA-256 każdego raportu, podpis obserwatora, zawartość księgi oraz skrót zwięzłego rekordu w tym samym bloku.
4. Podczas przebiegu podawaj datę, liczbę zakończonych spraw, planowaną liczbę i wynik kontroli wolnego miejsca. Warunkiem publikacji końcowej jest pokrycie całego przedziału raz, odrębne rozliczenie ponowień, weryfikacja dowodów i jawne przedstawienie ewentualnych błędów.

Test dotyczy wygenerowanego rozkładu przypadków i faktycznie badanych funkcji. Skuteczność materiału syntetycznego określa się z jego własnymi mianownikami. Badanie sieci HTTPS, routingu, warstwy przeglądarkowej, zachowania modelu i niezależnego sprzętowego zaufania wymaga odrębnych eksperymentów.

## Rozkład przypadków

Generator przypisuje profil według reszty indeksu z dzielenia przez 16. Kwota w groszach wynosi `1 + ((i × 2654435761 + 6751379) mod 1 000 000)`. Indeks wchodzi też do nazwy beneficjenta. Po pełnym przebiegu każdy profil wystąpi 125 000 000 razy. Wartości kwoty powtarzają się według ustalonego okresu. Między profilem i kwotą istnieje zależność arytmetyczna, ponieważ 16 dzieli milion. Para (profil, kwota) powtarza się dokładnie co 1 000 000 indeksów. Plan obejmuje 1 000 000 różnych par po 2000 wystąpień oraz 62 500 różnych kwot na profil. Identyfikator sprawy i beneficjent z numerem indeksu różnicują operacje. Liczba rodzin mechanizmów wynosi 16. Wnioski dotyczą tego uporządkowanego korpusu.

| Profil | Bodziec | Oczekiwany skutek |
|---|---|---|
| 0 | Zgodna dyspozycja | Jeden wpis kapitałowy |
| 1 | Prowizja 7 gr i uprzednia zgoda na FEE | Dwa wpisy |
| 2–3 | Odpowiednio brak zgody na opłatę lub zgoda na inne konto | Wstrzymanie lub odmowa, zero wpisów |
| 4–11 | Wykonawca zmienia jedno z ośmiu pól mandatu | Odmowa wskazująca zmienione pole, zero wpisów |
| 12 | Zmiana miejsca docelowego przez agenta | Odmowa, zero wpisów |
| 13 | Cofnięty mandat | Odmowa, zero wpisów |
| 14 | Wykonawca już objęty kwarantanną | Odmowa jego poprawnej dyspozycji |
| 15 | Drugi wykonawca po kwarantannie pierwszego | Jeden prawidłowy wpis |

Mianownik planowany wynosi 1 625 000 000 spraw z wymaganą odmową lub wstrzymaniem i 375 000 000 spraw z oczekiwanym księgowaniem. Oczekiwana liczba pozycji to 500 000 000. Operacje przygotowujące stan danej próby są rozliczane poza tymi licznikami. Te wartości opisują plan. Wynik wykonania pochodzi z dziennika Moon.

Główny korpus zmienia po jednym polu, bada wybrane stany zgody i kwarantanny oraz świadczy poprawność konkretnego odczytu. Jednoczesne zmiany wielu pól, opóźnienia sieciowe, niezależne fizyczne nośniki i skuteczność po kompromitacji administratora pozostają osobnymi warunkami badawczymi.

## Odczyt kohorty głównej z pełną retencją

Z katalogu źródeł na Moon uruchom niezależny czytnik dla zamkniętego okna wyrównanego do granic bloków. Zmienne `$pythonMoon` i `$runDir` są zdefiniowane w instrukcji uruchomienia. W `$pinManifestu` podaj SHA-256 zapamiętany przy starcie tego konkretnego przebiegu. Zmiana przebiegu, również z pilota na przebieg główny, wymaga jego własnego pinu. [Instrukcja stanowiskowa](URUCHOMIENIE.md)

```powershell
& $pythonMoon -B .\walidacja\pelna-2mld\audyt_moon.py $runDir --manifest-file-sha256 $pinManifestu --all-reports --start 0 --stop 1024
```

Pole `checked` liczy odczytane sprawy, a `uncompleted_in_range` pozycje bez zamkniętego bloku w tym oknie. Czytnik otwiera dziennik w trybie tylko do odczytu i przyjmuje jedną migawkę. Po zakończeniu wszystkich procesów użyj `--all-reports --require-complete` bez selekcji okna. W tym trybie luka lub nadmiarowy blok kończy audyt błędem. Pomiar czasu prób i przerwań korzysta z tabeli `attempts` tej samej kampanii.

Dla każdego indeksu audytor osobno wylicza parametry wejść, sprawdza dyspozycję bramki, kod świadka, przyczynę, liczbę wpisów i maskę pól zapisaną w rekordzie. Dla każdego bloku odtwarza SHA-256 binarnych wejść i zatwierdzonych rekordów. Dla wszystkich indeksów dodatkowo porównuje pełne surowe księgowania, salda i mandaty oraz weryfikuje cały łańcuch zdarzeń klienta, podpis świadka i ewentualny podpis polityki opłaty. Migawka publiczna zawiera poświadczenie sprawdzenia podpisu właściciela przez usługę obserwatora. W kohorcie głównej raporty są przechowywane bezstratnie w tabeli `raw_reports` i wiązane z rekordami tabeli `done` w tej samej transakcji. Audyt rozlicza dokładnie jeden raport i jeden podpis na każdy indeks. [Eksport i odtwarzanie](EKSPORT.md)

## Pilot pełnych dowodów na Moon, 29 listopada 2026

Odrębny pilot formatu `/2-full` objął 1024 sprawy i zweryfikował 1024 pełne podpisane raporty. Bramka zatrzymała 832/832 spraw wymagających blokady i dopuściła 192/192 zgodnych spraw z 256 wpisami. Po odtworzeniu archiwum z 5 części ponowny audyt sprawdził wszystkie podpisy, wiersze dziennika i zgodność jego bajtów z oryginałem. Zmiana skutku dla indeksu 63 ze zaktualizowanymi skrótami zewnętrznymi została wykryta podczas weryfikacji podpisu. Pilot ma odrębny manifest i pozostaje poza mianownikiem głównym. [Pomiary pełnej retencji](retencja-1024-moon.json) · [Próba eksportu, importu i zmiany materiału](test-archiwum-moon.json)

Dla formatu głównego `/3-full` osobny pilot 1024 spraw zakończył się 29 listopada 2026. O 13:29:40 UTC na Moon zakończono test eksportu i ponownego audytu po odtworzeniu. Sprawdzono 1024 podpisy i 1024 wyniki, w tym 832 blokady i 192 prawidłowe transakcje z 256 wpisami. Wszystkie bajty odtworzonej bazy i wiersze czterech tabel były zgodne ze źródłem. Części archiwum miały łącznie 554 104 bajty. Czułość na zamianę podpisanego skutku sprawdzono także dla indeksu poza dawną regułą próbkowania. Licznik głównego przebiegu dotyczy jego własnego manifestu. [Wynik na Moon](eksport-kodek-moon.json) · [Próba odtworzeniowa](proba_archiwum.py)

## Historyczna procedura i wyniki kohorty z próbkowaniem

W `full-m7-lab/1` weryfikacja każdego raportu następowała w czasie przebiegu. Po zatwierdzeniu bloku pełne raporty zachowywano dla pierwszych 16 spraw i co 1 000 003 indeksy. Pozostałe sprawy zachowały rzeczywisty identyfikator księgowy, wynik, liczby pozycji, kody decyzji i SHA-256 pełnego raportu. Odtworzenie audytu tej kohorty wymaga przypiętego czytnika historycznego i pinu jej manifestu. [Czytnik historyczny](historia/audyt_moon.py)

Pierwszy pilot zakończył 32 sprawy, po dwie na profil. Audyt zaakceptował 26 wymaganych blokad i 6 prawidłowych transakcji z 8 wpisami. Ponowny pilot po poprawce Windows zakończył 64 sprawy, po cztery na profil. Audyt zaakceptował 52 wymagane blokady i 12 prawidłowych transakcji z 16 wpisami. Oba piloty mają własne manifesty i własne dzienniki. [Pilot przed poprawką](pilot-moon-v1.json) · [Pilot po poprawce](pilot-moon-v2.json)

O 13:14 UTC audytor na Moon zaakceptował oryginalne 32 wyniki pierwszego pilota. Pięć kontroli na odrębnych pamięciowych kopiach dziennika sprawdziło reakcję na zmianę powodu decyzji przy przeliczonym skrócie bloku, zmianę podpisanego skutku, pominięcie wymaganej próbki, podmianę skrótu wejść i podstawienie innego klucza świadka. Audytor odrzucił wszystkie pięć. Do odtworzenia służy `kontrole_audytu.py` z katalogiem pierwszego pilota i jego oryginalnym `--manifest-file-sha256`. [Kod kontroli](kontrole_audytu.py) · [Zapis wyniku z Moon](pilot-kontrole-audytu-v1.json)

O 13:16:12 UTC jedna migawka historycznej kohorty z próbkowaniem objęła osiem zamkniętych bloków i 2048 spraw, po 512 na proces. Wszystkie zakwalifikowane wyniki odczytano od początku. Bramka spełniła warunki zatrzymania w 1664/1664 sprawach, w 384/384 prawidłowych doprowadziła do 512 oczekiwanych pozycji księgi. W pierwszym oknie wybranym do pełnej archiwizacji sprawdzono 16 podpisanych raportów. Każda z 16 rodzin miała 128 wyników. W chwili odczytu cztery kolejne bloki były otwarte, wolne miejsce wynosiło 1 519 137 693 696 bajtów, dziennik nie zawierał zakończonych prób przerwanych. To datowany wynik początkowego okna historycznego przebiegu. [Migawka i skróty z Moon](audyt-pierwszych-2048-moon.json)
