# Porównanie pól w 2 000 000 000 przypadków na Moon

29 listopada 2026 r. od 13:44:34 do 13:46:40 UTC na Moon uruchomiono skompilowaną wersję komparatora pól transakcji. Proces odczytał wszystkie 26 000 000 000 bajtów zamrożonego zbioru i dla każdego indeksu utworzył trzy dyspozycje: mandat, wniosek agenta i dyspozycję wykonawcy. Porównał osiem pól obu dyspozycji z mandatem i zapisał dwa bajty wyniku na przypadek. Na dwóch wątkach zajęło to 125,921 s czasu rzeczywistego i 247,313 s czasu CPU. Jednocześnie na stacji trwała odrębna kampania pełnych transakcji. [Dziennik pomiaru](pomiar.log)

| Wynik porównania pól | Liczba indeksów |
| --- | ---: |
| Co najmniej jedna różnica wobec mandatu | 1 125 000 000 |
| W tym różnica w dyspozycji wykonawcy | 1 000 000 000 |
| W tym różnica wyłącznie we wniosku agenta | 125 000 000 |
| Komplet zgodnych pól | 875 000 000 |
| Rozbieżności z niezależnym wzorcem na wszystkich wyjściach | 0 |

Port w C# dekoduje fizyczny rekord wejściowy, sprawdza jego indeks, profil i kwotę, po czym tworzy trzy struktury. Dane tekstowe są ciągami znaków, a kwoty i czas mają dokładną reprezentację całkowitoliczbową. Przypisanie nowych wartości do pól zależy od profilu. Komparator otrzymuje wyłącznie trzy zestawy wartości i oblicza dwie maski różnic. Liczniki powstają odczytem tych masek. [Kod portu](Compare.cs) · [Oryginalny komparator Pythona](../../../transakcje/porownanie_dyspozycji.py)

Mianownik obejmuje 2 miliardy kolejnych indeksów i 16 profili po 125 milionów przypadków. Wśród przykładów z identycznymi polami występują również cofnięte mandaty i nieprawidłowa polityka opłat. Ich rozstrzygnięcie wymaga informacji spoza komparatora. Statystyka zatrzymań przed wykonaniem, skutków w księdze, podpisów i odczytów świadka wymaga odrębnego przebiegu pełnej bramki M7.

## Jak sprawdzono wynik

1. Niezależny skrypt na Moon ponownie odczytał 200 fizycznych plików wejściowych, potwierdził przypięty hash zbioru i porównał wszystkie 4 000 000 000 bajtów wyjścia z wzorcem określającym zmienione pola dla każdego profilu. Użycie 16 oczekiwanych par masek dotyczy wyłącznie weryfikacji. Wynik skompilowanego procesu powstał przez porównanie pól dla każdego indeksu. Audyt zakończył się o 13:48:10 UTC. [Kod audytu](Audyt.py) · [Wynik i SHA-256](audyt.json)
2. Produkcyjny komparator CPython i port C# poddano 65 536 porównaniom, po jednym dla każdego zestawienia 256 masek wniosku z 256 maskami wykonawcy. Objęło to nakładające się zmiany, różne pola, znaki Unicode i wartości przekraczające dokładny zakres liczb całkowitych formatu binary64. Obie implementacje zwróciły zgodne pary we wszystkich 65 536 przypadkach. [Skrypt różnicowy](Roznicowy.py) · [Wynik](differential.json)
3. Produkcyjna funkcja budowania dyspozycji i produkcyjny komparator w CPython zostały uruchomione dla 13 200 indeksów ze wszystkich 200 części, w tym na obu brzegach każdej części, losowej próbce i kwotach 1 oraz 1 000 000. Wyniki były zgodne bajt w bajt z odczytem właściwej pozycji w plikach wyjściowych portu. Próby kontrolne są osobnymi sprawdzeniami. [Kod kontroli](ZgodnoscWejsc.py) · [Wynik](zgodnosc.json)

## Jak odczytać wszystkie maski

SHA-256 oryginalnych 4 000 000 000 bajtów wynosi `08e5a358cc1c5a6974bf14763859a81e5edc4fa29b89e63e961b00bb78256866`. Każdy indeks ma dwa bajty. Pierwszy oznacza sumę zbiorów różnic we wniosku i dyspozycji wykonawcy, drugi oznacza wyłącznie różnice wykonawcy. Od najmłodszego bitu pola to kolejno `amount`, `beneficiary`, `currency`, `expires_at`, `fee`, `max_debit`, `source`, `target`.

Przypadki były generowane w ustalonej kolejności 16 profili. W konsekwencji 200 rzeczywiście zapisanych części masek miało identyczną zawartość. ZIP przechowuje ten blok raz oraz mapę zakresu, SHA-256 wejścia i SHA-256 wyjścia dla każdej części. Rozmiar paczki ze wszystkimi wynikami wynosi 11 093 bajty. SHA-256 paczki to `2d03e0d323b2458c30bf60a87aec09e157b75f76f6d4653a6d81045625ba8a56`. Na Moon odtworzono wszystkie 200 części i sprawdzono ich identyczność z oryginalnymi wynikami. [Archiwum wszystkich masek](maski-2mld.zip) · [Manifest procesu](masks.tsv)

Weryfikacja strumieniowa wymaga tylko biblioteki standardowej Pythona. Dodanie opcji `--katalog maski` zapisuje wszystkie pliki do nowego katalogu i zachowuje próg 12 GiB wolnego miejsca. Dla indeksu `i` właściwa część nosi nazwę `(i // 10000000)` z dopełnieniem do trzech cyfr i rozszerzeniem `.bin`. Odczytaj dwa bajty od pozycji `2 * (i % 10000000)` w tym pliku. [Dekoder](Rozpakuj.py) · [Weryfikacja na Moon](weryfikacja-zip.json)

```powershell
python .\Rozpakuj.py .\maski-2mld.zip
```

## Odtworzenie pomiaru portu

W katalogu źródeł komparatora na 64-bitowym Windowsie uruchom poniższe polecenia. Argument `run` wymaga zamrożonych danych wejściowych z manifestem w katalogu nadrzędnym oraz nowego katalogu na wyniki. [Kod generatora i zapisane wejścia](../generator/README.md)

```powershell
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $csc /nologo /optimize+ /platform:x64 /out:Compare.exe Compare.cs
if ($LASTEXITCODE -ne 0) { throw 'Niepowodzenie kompilacji' }
.\Compare.exe run 'E:\MetaBOM-AI-Transactions\pelna-2mld-20261129\wejscia-v1\data' '.\nowe-bloki'
```
