# Odtworzenie godzinnego pomiaru z Moon

Każde stanowisko zapisuje osobny manifest i osobną bazę SQLite. W bazie znajdują się kompaktowe wyniki, oryginalne podpisane dokumenty, przydziały bloków oraz czasy wykonywania i zapisu. Stanowiska mają osobne przedziały numerów wejściowych. Pełny wynik obejmuje przypadki z bloków oznaczonych `accepted`. Dla takiego bloku od początku pierwszej operacji do trwałego zatwierdzenia ostatniego raportu nie minął termin wskazany w `clock.json`.

## Pakowanie na Moon

Pakowacz pracuje na zakończonym przebiegu z plikiem `finish.json`. Wymaga SHA-256 manifestu pobranego w chwili uruchomienia i bajtów oryginalnego pliku zegara. Zachowuje schemat, strony SQLite i wszystkie skompresowane raporty. Domyślnie zapisuje części po 256 MiB. Każda część ma przypisane położenie, długość i SHA-256 w `index.json`. Jeśli istnieje niepusty WAL, pakowacz wykonuje spójną kopię przez API SQLite. Przy braku oczekującego WAL czyta bezpośrednio zamknięty plik bazy. Pełny obraz otrzymuje osobną sumę SHA-256.

```powershell
$root = 'E:\MetaBOM\godzina-m7-20261129'
$py = Join-Path $env:LOCALAPPDATA 'MetaBOM-AI-Transactions\venv\Scripts\python.exe'
Set-Location (Join-Path $root 'src')
$run = 'run-m7-primary-12'
$pin = '84b1036cff680751c4b4eb2b78ae99e3d6531dd4c930736e76f8fe765de635a0'
& $py -B .\walidacja\godzina\pakuj_godzine.py (Join-Path $root $run) (Join-Path $root "wydanie\$run") --clock (Join-Path $root 'okno.json') --pin $pin
```

Wartość `index_sha256` z udanego eksportu określa tożsamość wydanej paczki. Wczytując inną kohortę, wpisz nazwę tej kohorty i jej własny pin.

Niedokończone przydziały pozostają w tabeli `dispatch`. Jeżeli w katalogu roboczym zachował się pełny lub częściowy blok spisanych dowodów, pakowacz weryfikuje podpis, tożsamość sprawy, salda i związek z decyzją. Następnie dołącza jego oryginalny plik i oba skróty, dla danych skompresowanych i rozpakowanych. Gdy identyczne bajty ma już wpis w `raw_reports`, indeks wskazuje tę kopię. Otwarty przydział bez zapisanego dowodu pozostaje widoczny w rozliczeniu. Pliki danych uwierzytelniających i prywatne klucze są przechowywane na Moon.

## Weryfikacja i odtworzenie

Pobierz wszystkie części jednego stanowiska i pliki wskazane w jego indeksie do wspólnego katalogu. Podaj zaufany SHA-256 indeksu z wykazu wydania. Odczyt bez `--sqlite` weryfikuje długości i skróty złożonego obrazu, poszczególnych części, zegara, manifestu i pozostałego materiału. Z opcją `--sqlite` powstaje nowy plik po prawidłowym sprawdzeniu całego strumienia.

```powershell
$katalog = 'D:\wyniki\run-m7-primary-12'
$pinIndeksu = Read-Host 'SHA-256 index.json z wykazu wydania'
& $py -B .\walidacja\godzina\odtworz_godzine.py $katalog --index-sha256 $pinIndeksu --sqlite (Join-Path $katalog 'odzyskany.sqlite')
```

W pilocie na Moon odtworzono publiczny dziennik o długości 122 880 B. Jego SHA-256 wynosił `fd3a508e8caf0797222cec022c5d316e2e7f85e067bf57c9f537db75b097df6c`. Po odtworzeniu niezależna ścieżka sprawdziła 64 z 64 podpisanych obserwacji. Zmiana pojedynczego bajtu w oddzielnej kopii pliku danych zatrzymała odtwarzanie przed utworzeniem pliku docelowego.

Sprawdzono też podział na granicy 1 MiB, korzystając z zamkniętego dziennika wcześniejszego pilota na tym samym stanowisku. Części miały 1 048 576 B i 262 144 B. Ponowne złożenie odtworzyło pierwotny SHA-256 `9555a6cc458511b338b36f9075a10142e2148902dfc5577d02c4266f3ef834aa`. Przy powtórzonym eksporcie pakowacz zweryfikował i wykorzystał te same pliki.

## Komplet czterech stanowisk

Plik `index-wszystkich-stanowisk.json` wiąże cztery indywidualne indeksy z przypiętym wspólnym zegarem. Dla każdego stanowiska zawiera długość i SHA-256 obrazu bazy, liczbę części, wyniki według statusów i wykaz zachowanych dowodów z otwartych przydziałów. Odtworzone pliki bazy przeznaczone do kontroli powstają obok oryginalnych przebiegów. Polecenie odtwarzające weryfikuje SHA-256 pełnych obrazów, uruchamia w SQLite `PRAGMA quick_check` i zestawia rozliczenie przydziałów z liczbą zmaterializowanych raportów. Zapisuje wynik w `wydanie\sprawdzenie-odbudowanych-baz.json`.

```powershell
& $py -B .\walidacja\godzina\zamknij_wydanie.py $root
& $py -B .\walidacja\godzina\sprawdz_odbudowane.py $root
```

Po zakończeniu niezależnego audytu i próbkowania zasobów `spis_wydania.py` łączy raporty audytora i minutowe odczyty zasobów z plikami wydania. Dla każdego pliku wylicza ścieżkę względną, długość oraz SHA-256. Wykaz `spis-wszystkich-plikow.json` obejmuje części danych, indeksy, archiwum wersji kodu uruchomionych na Moon, osobną kalibrację i pomiar odtworzeń.

## Wynik odtworzenia 29 listopada 2026 r.

O 15:45:59 czasu polskiego Moon zakończył fizyczną odbudowę czterech baz SQLite z **50 części o łącznej długości 12 895 125 504 bajtów**. Każda nowa baza miała dokładnie tę samą długość i SHA-256 co obraz źródłowy. We wszystkich czterech SQLite zwrócił `ok` w `PRAGMA quick_check`. Odczyt z tabel przydziałów i pełnych raportów w każdej bazie potwierdził liczniki źródła. [Indeks zestawu](index-wszystkich-stanowisk.json) · [Pomiar fizycznej odbudowy](sprawdzenie-odbudowanych-baz.json)

| Stanowisko | Części | Bajty odtworzonej bazy | Raporty w dzienniku, łącznie ze spóźnionymi |
|---|---:|---:|---:|
| [RAM, 12 procesów](indeksy-stanowisk/run-m7-primary-12.json) | 35 | 9 372 962 816 | 6 416 125 |
| [RAM, 4 dodatkowe procesy](indeksy-stanowisk/run-m7-relief-4.json) | 10 | 2 603 724 800 | 1 778 334 |
| [Dyskowa księga WAL](indeksy-stanowisk/run-m7-wal-4.json) | 2 | 365 944 832 | 235 576 |
| [Dyskowa księga WAL ze stałym połączeniem piszącym](indeksy-stanowisk/run-m7-wal-anchor-4.json) | 3 | 552 493 056 | 358 572 |

Odtworzone bazy zawierają **8 788 607** podpisanych raportów. Do statystyki godziny weszło 8 788 096. Zapis bloku pozostałych 511 raportów zakończył się po terminie. W trzech oddzielnych plikach roboczych zachowano dodatkowo **86** podpisanych raportów z przydziałów zatrzymanych przy końcu godziny. Z pozostałych 683 przydzielonych indeksów nie zachował się pełny raport. [Końcowy audyt spraw i podpisów](licznik-koncowy.json)

SHA-256 zbiorczego indeksu wynosi `82e7f380d867dc5c3fe1161b6ed07146804c4f697ac70bcb1b0013b68a4ab7ae`. Raport odbudowy ma SHA-256 `b9243bd8c5ae0daa04e9e1786024feeb084c8faa5e6e9c3f11050a327c6c447c`. Prywatny katalog materiałów badania na Moon zawiera wykaz 87 plików o łącznej długości 12 897 784 212 bajtów. Wykaz podaje rozmiar i skrót każdego pliku. Jego SHA-256 to `717343eae9b22cb9441c184a9267705e50ebea6348b1fb0aa880c759b3399248`. [Spis 87 plików](spis-wszystkich-plikow.json)
