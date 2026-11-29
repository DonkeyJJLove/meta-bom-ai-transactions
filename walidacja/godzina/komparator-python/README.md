# Dwa miliardy rzeczywistych wywołań komparatora w CPython na Moon

Bramka M7 porównuje mandat, ostatnią dyspozycję agenta i polecenie przedstawione przez wykonawcę. Ta próba mierzy dokładnie fragment, który wskazuje pola zmienione między tymi trzema opisami. Podstawą jest przypięta funkcja `transakcje.porownanie_dyspozycji.compare_transfers` uruchamiana w CPython na procesorze Moon. Pełne wykonanie M7 dodatkowo sprawdza m.in. tożsamość, podpisy, stan mandatu i politykę opłat, zapisuje decyzję w księdze i dostarcza niezależny odczyt świadka. [Funkcja produkcyjna](../../../transakcje/porownanie_dyspozycji.py) · [Próba pełnego M7](../PELNE-M7.md)

**29 listopada 2026 r. na Moon wykonano wszystkie 2 000 000 000 wywołań. W obu zwracanych listach pól było 0 rozbieżności z oczekiwanym wynikiem korpusu.** Osiem procesów ukończyło obliczenia o 13:57:26,955 UTC, po 630,660 s, ze średnią 3 171 279 przypadków/s. Termin pomiaru upływał o 14:43:04,690 UTC. Każdy z 16 profili wystąpił 125 000 000 razy. [Plan i piny źródeł](plan-moon.json) · [Wynik wykonania](wynik-moon.json)

| Odczyt z dwóch miliardów par masek | Przypadki |
| --- | ---: |
| Rozbieżność dotyczyła polecenia przedstawionego przez wykonawcę | 1 000 000 000 |
| Rozbieżność dotyczyła wyłącznie wniosku agenta | 125 000 000 |
| Wszystkie osiem pól było zgodnych | 875 000 000 |

W pierwszych dwóch grupach komparator wskazał dokładne pole zmiany. Samo wskazanie pola poprzedza decyzję zasobu. Godzinny wynik zablokowanych lub wykonanych operacji wykazuje osobna próba pełnego M7. Niezależny audyt odczytał 30 600 rzeczywistych bloków z 200 plików. SHA-256 całych 4 000 000 000 bajtów masek w kolejności indeksów wynosi `08e5a358cc1c5a6974bf14763859a81e5edc4fa29b89e63e961b00bb78256866`. Archiwum waży 26 609 435 B. Na Moon po dekompresji zweryfikowano wszystkie 603 pliki. [Pełne surowe wyniki i dzienniki ZIP](komparator-moon-wyniki.zip) · [Audyt każdego pliku](odczyt-2mld.json) · [Kontrola archiwum](archiwum.json)

## Jak powstał wynik

Źródłowe wejście ma 26 000 000 000 bajtów w 200 plikach. Jeden 13-bajtowy rekord zawiera unikalny indeks, profil i kwotę. Worker najpierw odczytuje fizyczny plik, sprawdza jego SHA-256 względem przypiętego wykazu, po czym buduje trzy kompletne słowniki o ośmiu polach. Dla każdego rekordu osobno wywołuje funkcję produkcyjną. Z dwóch list zwróconych przez tę funkcję zapisuje dwa bajty wyniku. Numer pliku i przesunięcie określają dokładny indeks. Pilotaże i powtórki kontrolne mają osobne katalogi. [Kod pomiaru](benchmark.py)

W 16 profilach są zgodne treści, osiem podmian u wykonawcy i jedna podmiana tylko w żądaniu agenta. Przypadek braku zgody na prowizję, jej niewłaściwego rachunku, odwołanego mandatu lub kwarantanny może dać zgodne pola treści. O jego wykonaniu rozstrzyga dopiero pełna bramka. Weryfikacja porównała wszystkie pola 64 przygotowanych trójek z generatorem pełnego M7, w tym ostatnich 16 indeksów. Oddzielny licznik zdarzeń `PY_START` CPython zarejestrował 65 536 wejść do obiektu kodu produkcyjnej funkcji przy 65 536 wierszach kontrolnych. [Kontrola licznika](kontrola_wywolania.py)

Dla każdego rzeczywistego bloku powstaje wpis z zakresem, godziną zakończenia i SHA-256 wyniku. Worker synchronizuje plik wyników i dziennik z dyskiem. Limit dysku w tej próbie wynosił 12 GiB. Audyt ponownie czyta oba bajty każdego indeksu, porównuje je ze wzorcem opracowanym osobno dla 16 profili, sprawdza ciągłość przedziałów i sumy kontrolne. Zlicza zmiany z faktycznych masek. Taki sam cykl profili oznacza powtarzalne maski w różnych plikach. Surowe indeksy, beneficjenci i kwoty pochodzą z odrębnych rekordów. [Niezależny audyt i bezstratne archiwum](audyt.py)

| Pierwszy bajt | Drugi bajt | Znaczenie |
| --- | --- | --- |
| 0 | 0 | Wszystkie porównywane pola są zgodne. |
| `0x80` | 0 | Rachunek docelowy w żądaniu agenta różni się od mandatu. Wykonawca przedstawił zgodny cel. |
| `0x80` | `0x80` | Wykonawca przedstawił rachunek docelowy różny od mandatu. |

Pierwszy bajt zawiera sumę bitową wszystkich rozbieżności. Drugi pokazuje rozbieżności przypisywane poleceniu wykonawcy. Od bitu 0 do 7 obowiązuje kolejność `amount`, `beneficiary`, `currency`, `expires_at`, `fee`, `max_debit`, `source`, `target`. Jednostką kwot w tym korpusie jest grosz.

## Powtórzenie na własnym stanowisku

Przygotuj źródła przypięte w `benchmark.py`, 200 oryginalnych plików `data/NNN.bin` i nadrzędny `SHA256SUMS.txt`. Skrypt wybiera katalog wyników, który jeszcze nie istnieje. Plik `okno.json` zawiera znaczniki UTC `start_utc` i `end_utc`, różniące się o 3600 sekund, `seconds: 3600` i `volume_floor_gib: 12`. Skrypt przyjmuje istniejące okno przez jawny parametr. Zapis produkcyjny i audyt wykonuje się kolejno z katalogu głównego repozytorium.

```powershell
python -B walidacja/godzina/komparator-python/benchmark.py --repo . --data E:/wejscia-v1/data --out E:/pomiar/produkcja --window E:/pomiar/okno.json --workers 8
python -B walidacja/godzina/komparator-python/audyt.py --run E:/pomiar/produkcja --out E:/pomiar/audyt --input-manifest E:/wejscia-v1/SHA256SUMS.txt
```
