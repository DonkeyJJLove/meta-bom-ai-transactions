# Pełne raporty Meta-BOM w archiwum bezstratnym

Na Moon 29 listopada 2026 r. o 13:26 UTC odtworzono oryginalne, kanoniczne raporty wszystkich 1 024 spraw osobnego pilota pełnego toru M7. W czterech blokach po 256 spraw zapisano każdy podpis, wyzwanie świadka, zdarzenie, decyzję, wpis księgi i saldo zawarte w oryginalnym raporcie.

| Pomiar na Moon | Wynik |
| --- | ---: |
| Oryginalny JSONL z końcami linii | 5 345 143 B |
| Dotychczasowe bloki JSONL skompresowane zlib | 1 197 669 B |
| Nowe cztery bloki wraz z nagłówkami i słownikami | 462 901 B |
| Średnia na sprawę | 452,05 B |
| Odtworzone bloki zgodne bajt w bajt | 4/4 |
| Odtworzone rekordy zgodne z odrębnymi zobowiązaniami SHA-256 dla spraw | 1 024/1 024 |

Identyfikator manifestu pilota to `f4a02b9d4a2a31f6ea179e16413933bb92d77dba3d86505e890ebf9d161f39fc`. SHA-256 wszystkich oryginalnych linii JSONL w kolejności indeksu wynosi `ad4d54646d6e543d5b028a0bc2480d078b230921b3dedbd434dc2448b321f4d4`. Każdy blok ma również oddzielny SHA oryginalnych bajtów oraz SHA archiwum. [Wynik pomiaru](wynik-moon.json)

## Co zapisuje kodek

Pole z hashem można pomieścić w archiwum jako instrukcję odtworzenia, gdy jego oryginalna wartość zgadza się z SHA-256 odpowiedniego zdarzenia. Dotyczy to publicznego łańcucha świadka, części zobowiązań zdarzeń źródłowych i zależności w polityce opłat. Dla każdego raportu koder sprawdza próbne odtworzenie przed wyborem tej reprezentacji. Rozbieżna wartość pozostaje dosłowna. W razie niezgodności całej rekonstrukcji koder zachowuje pierwotną linię. Podpisy, wyzwania i pseudonimy są zapisane binarnie z odsyłaczami do powtórzeń. Odczyt korzysta wyłącznie z dostarczonego pliku i publicznego kodu. [Kodek](kodek.py)

Pomiar obejmuje nagłówek każdego bloku, skrót oryginału, część strukturalną ze słownikiem i część binarną. Pilotaż zawiera 16 zdefiniowanych profili powtórzonych dla kolejnych indeksów. Przy takiej samej średniej 2 miliardy raportów zajęłyby ok. 904,10 GB (jednostki dziesiętne). Oddzielnego miejsca potrzebują baza SQLite, rekordy zbiorcze, dzienniki zapisu, wejścia oraz rezerwa dyskowa. Ekstrapolacja rozmiaru dotyczy archiwizacji, a liczniki skuteczności bramki pochodzą z wykonywanej kampanii.

## Sprawdzenie plików pilota

Paczka zawiera cztery rzeczywiste bloki `*.rpc` i manifest pomiarowy `result.json`. SHA-256 całej paczki to `84a6454bb344f4b92ad5250391b6359d41096fac70c298865857ef9ff82081e6`. [Dane pilota](pilot-1024.zip)

Poniższe polecenia PowerShell porównują każdy odtworzony dokument JSONL ze skrótem oryginalnego bloku. Uruchom je w katalogu z tym plikiem README. Polecenie rozpakowania zapisuje nowy plik, dlatego katalog wyjściowy powinien być pusty. Kodek używa biblioteki standardowej Pythona.

```powershell
if ((Get-FileHash .\pilot-1024.zip -Algorithm SHA256).Hash -ne '84a6454bb344f4b92ad5250391b6359d41096fac70c298865857ef9ff82081e6') {
    throw 'Niezgodna paczka pilota'
}
Expand-Archive .\pilot-1024.zip -DestinationPath .\odczyt-pilota
$pomiar = Get-Content -Raw .\odczyt-pilota\result.json | ConvertFrom-Json
foreach ($blok in $pomiar.blocks) {
    $prefiks = '{0:D10}' -f [int]$blok.first
    $archiwum = ".\odczyt-pilota\$prefiks-archive.rpc"
    $wyjscie = ".\odczyt-pilota\$prefiks.jsonl"
    if ((Get-FileHash $archiwum -Algorithm SHA256).Hash -ne $blok.archive_sha256) { throw "Niezgodne archiwum $prefiks" }
    python .\kodek.py unpack $archiwum $wyjscie
    if ($LASTEXITCODE -ne 0) { throw "Błąd dekodera $prefiks" }
    if ((Get-FileHash $wyjscie -Algorithm SHA256).Hash -ne $blok.canonical_sha256) { throw "Niezgodny oryginał $prefiks" }
    Write-Output "$prefiks OK"
}
```

Pełny pomiar otwiera istniejącą bazę w trybie tylko do odczytu. Rozdziela procesy kodowania i dekodowania oraz porównuje każdy z odtworzonych rekordów z odrębną kolumną wyniku skróconego. Ścieżkę do nowego katalogu wyjściowego należy wskazać na własnej stacji. [Skrypt pomiaru](zmierz.py)

```powershell
python .\zmierz.py 'E:\MetaBOM\pelna-2mld-pelne-dowody-20261129\pilot\journal.sqlite' 'E:\MetaBOM\nowy-pomiar-kodeka'
```

W osobnej regresji na Moon zmodyfikowano 11 raportów, m.in. hashe, czas, decyzję świadka i podpis. Kodek zachował każdą zmienioną wartość, również pole puste i ciąg przypominający jego własne oznaczenia. Dekoder odrzucił archiwum z celowo zmienionym SHA. [Kod regresji](regresja.py) · [Wynik regresji](regresja-moon.json)

Warunkiem publicznego wydania materiałów jest wykonanie na Moon i niezależny audyt pełnych 2 000 000 000 spraw. Pomiar archiwizacji raportów opisany tutaj obejmuje osobny pilot 1 024 spraw.
