# Wejścia dla dwóch miliardów laboratoryjnych transakcji

29 listopada 2026 r. komputer Moon zapisał **2 000 000 000 rekordów**, a osobny proces na tym komputerze ponownie odczytał i sprawdził wszystkie **26 000 000 000 bajtów**. Seria trwała 29,182 s przy zapisie oraz 29,674 s przy niezależnym odczycie. Pliki powstały na woluminie E: w katalogu `MetaBOM-AI-Transactions\pelna-2mld-20261129\wejscia-v1\data`. Jednostką tego etapu jest zapisany rekord wejściowy. Skutek finansowy i werdykt świadka wymagają następnie obsługi tego rekordu przez M7.

Format rekordu zajmuje 13 bajtów w porządku little endian. Pierwsze 8 bajtów zawiera numer przypadku, następny bajt zawiera profil procesu, ostatnie 4 bajty określają kwotę w groszach. Pliki od `000.bin` do `199.bin` przechowują kolejne przedziały po 10 000 000 rekordów. Pierwszy indeks wynosi 0, ostatni 1 999 999 999.

Dla indeksu `i` profil wynosi `i % 16`, a kwota `1 + (i * 2654435761 + 6751379) % 1000000` groszy. Z każdego indeksu pełny program odtwarza dokładne warunki dyspozycji i jej historię zgodnie z protokołem. W każdym profilu występuje 125 000 000 różnych indeksów. Para profil–kwota powtarza się po 1 000 000 indeksów. Kwota i profil są w tym schemacie zależne. Duża liczebność mierzy powtarzalność mechanizmów przy znanym rozkładzie i nie pozwala samodzielnie wyznaczyć częstości błędów na ruchu z produkcji.

Program `Generate.cs` zapisuje kolejny numer i aktualizuje kwotę przez dodawanie. Program `Verify.cs` dekoduje osobno każdą liczbę z gotowego pliku i oblicza jej oczekiwaną wartość bezpośrednio z indeksu. Weryfikuje również rozmiar i skrót każdej części, jej granice, ciągłość wszystkich indeksów, 16 liczebności i sumę kwot. Dodatkowy czytnik w Pythonie sprawdził pierwszą, środkową oraz ostatnią pozycję w każdej z 200 części. Manifest `SHA256SUMS.txt` ma SHA-256 `9252003c7d694e35e1efd454fac116d7aec879945ac01d6031bf2d664979d24f`.

## Odtworzenie na Windows

Poniższe polecenia wykonuje się w katalogu zawierającym opublikowane źródła. Użyj nowego katalogu roboczego i zapewnij miejsce na 26 GB danych oraz rezerwę 12 GiB. Dla danych już wygenerowanych wystarcza uruchomienie czytnika. Program oczekuje obok każdego pliku BIN odpowiadającego mu pliku z rozszerzeniem `.sha256`, utworzonego przez generator.

~~~powershell
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
& $csc /nologo /optimize+ /platform:x64 /out:Generate.exe Generate.cs
& $csc /nologo /optimize+ /platform:x64 /out:Verify.exe Verify.cs
.\Generate.exe 'E:\MetaBOM-powtorzenie\data'
.\Verify.exe 'E:\MetaBOM-powtorzenie\data'
(Get-FileHash 'E:\MetaBOM-powtorzenie\SHA256SUMS.txt').Hash
~~~

[Wynik i skróty programów na Moon](wynik-moon.json) · [Wszystkie 200 skrótów](SHA256SUMS.txt) · [Dziennik zapisu](generation.log) · [Dziennik odczytu](verification.log)

## Pełne dane w formie odwracalnej

[Archiwum wejść, kodu i pomiarów](wejscia-2mld.zip) przechowuje dane jako procedurę referencyjną i strumień poprawek do poszczególnych bajtów. Podczas pakowania program `Archive.cs` odczytał oryginalne 26 GB z dysku na Moon, obliczył skrót całej sekwencji i porównał każdy bajt z procedurą referencyjną. Liczba potrzebnych poprawek wyniosła zero. W pliku `inputs.delta` pozostało 56 bajtów zawierających sygnaturę formatu, długość, znacznik końcowy i SHA-256 oryginalnego strumienia. Odtworzenie wymaga procedury referencyjnej dołączonej do tego samego archiwum.

Na Moon dekoder ponownie zapisał z tej reprezentacji wszystkie 200 plików i policzył skrót z odtworzonych danych. SHA-256 po połączeniu plików BIN w kolejności 000–199 wynosi `4bf1cf03c06666071b026e56ab13fe8417b87249e2e12b53943a43e09a34edf4`. Odnosi się do samych danych wejściowych. [Pomiary pakowania i odtworzenia](archiwum-moon.json)

Po rozpakowaniu ZIP na Windows otwórz PowerShell w katalogu zawierającym `Archive.cs` i wykonaj:

~~~powershell
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
& $csc /nologo /optimize+ /platform:x64 /out:Archive.exe Archive.cs
.\Archive.exe unpack 'E:\MetaBOM-odtworzone\data' .\inputs.delta
~~~

Katalog wyjściowy ma być nowy. Dekoder tworzy każdą część w trybie `CreateNew` i nie nadpisuje plików z wcześniejszego przebiegu. Końcowy wiersz `raw_sha256` powinien zawierać podany wyżej skrót.
