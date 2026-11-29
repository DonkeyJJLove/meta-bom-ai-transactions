# Eksport i odtworzenie wyników po pełnym audycie

Końcowy przebieg używa schematu `full-m7-lab/3-full`. Audytor weryfikuje tożsamość dekodera przypisanego do manifestu, oryginalne bajty JSONL każdego raportu i wszystkie podpisy. Eksport przenosi cały publiczny dziennik SQLite, oryginalny manifest przebiegu i pełny raport niezależnego audytu. Dziennik zawiera wszystkie rekordy przypadków, komplet podpisanych raportów, zdarzenia prób blokowych i stan wszystkich procesów. Klucze oraz bazy poświadczeń znajdują się w oddzielnych plikach. Do paczki trafiają dane z publicznego dziennika, manifest i zewnętrznie przypięty wynik audytu. Pakowacz sprawdza dozwolone tabele i kolumny dziennika.

## Eksport na Moon

Użyj katalogu zamkniętej kampanii i pinu nadanego przed pomiarem. Audyt wymaga dwóch miliardów podpisów i rozlicza brakujące lub nadmiarowe raporty. W PowerShell 5 poniższy zapis zachowuje wynik w UTF-8. Wprowadź rzeczywiste przypięte wartości do zmiennych środowiskowych i wskaż istniejący katalog docelowy na nośniku ze zmierzoną rezerwą.

```powershell
$py = Join-Path $env:LOCALAPPDATA 'MetaBOM-AI-Transactions\venv\Scripts\python.exe'
$run = $env:METABOM_CLOSED_RUN
$pin = $env:METABOM_FROZEN_MANIFEST_SHA256
$exportRoot = $env:METABOM_EXPORT_ROOT
$auditPath = Join-Path $exportRoot 'audyt-koncowy.json'
$bundle = Join-Path $exportRoot 'metabom-wyniki'
$verify = '.\walidacja\pelna-2mld\audyt_moon.py'
$pack = '.\walidacja\pelna-2mld\pakuj_wyniki.py'
$result = & $py -B $verify $run --manifest-file-sha256 $pin --all-reports --require-complete
if ($LASTEXITCODE -ne 0) { throw 'Błąd końcowego audytu' }
if (Test-Path -LiteralPath $auditPath) { throw 'Istnieje już plik audytu' }
[IO.File]::WriteAllText($auditPath, ($result -join [Environment]::NewLine), [Text.UTF8Encoding]::new($false))
$auditPin = (Get-FileHash -Algorithm SHA256 -LiteralPath $auditPath).Hash.ToLowerInvariant()
& $py -B $pack pack $run --audit $auditPath --manifest-sha256 $pin --audit-sha256 $auditPin --part-kib 1835008 --index-only --out $bundle
if ($LASTEXITCODE -ne 0) { throw 'Eksport przerwany' }
```

Ekspozycja wyniku następuje po zweryfikowaniu wszystkich części i atomowej zmianie nazwy katalogu. Do odtworzenia potrzebne są `index.json`, `manifest.json`, `audit.json` oraz wszystkie pliki `journal-*.sqlite.gz`. Zachowaj SHA-256 indeksu w końcowym, podpisanym wydaniu lub innym oddzielnie uwierzytelnionym miejscu. Tryb końcowy wymaga kohorty z pełną retencją, rozliczenia każdego podpisu, zakończenia wszystkich bloków i spójności dziennika z przypiętym raportem audytora. Tryb `--mode private-pilot` obsługuje odrębne piloty do 10 000 spraw. Odbiorca może odczytać oznaczenie trybu w indeksie.

Domyślna część obejmuje 512 MiB surowego obrazu. W powyższym poleceniu `--part-kib 1835008` wybiera 1792 MiB. Każda zapisana część ma rozmiar poniżej 2 GiB oraz oddzielne SHA-256 dla bajtów przed i po kompresji. Cała migawka ma dodatkowy SHA-256. Obraz zamkniętej bazy z pustym dziennikiem WAL jest czytany w transakcji tylko do odczytu. W zwykłym eksporcie bez `--index-only` przy niepustym WAL narzędzie najpierw tworzy spójny obraz przy użyciu SQLite Backup API i usuwa kopię roboczą po zakończeniu pakowania. Pakowacz sprawdza zapas 12 GiB. Przy dużej bazie użyj osobnego wolumenu na archiwum. Wariant z aktywnym WAL potrzebuje również miejsca na roboczą migawkę.

## Części po jednej na dysku roboczym

Opcja `--index-only` z poprzedniego kroku najpierw tworzy i sprawdza każdą część, odczytuje z niej oryginalne bajty, po czym zwalnia jej miejsce. W katalogu pakietu zostają `index.json`, `manifest.json` i `audit.json`. Ten tryb wymaga zamkniętej bazy z pustym WAL i miejsca na jedną część ponad próg. Przechowaj skrót indeksu niezależnie. Gotowy plik danej części można następnie wytworzyć na żądanie po jej numerze ze źródłowej, zamrożonej bazy. Narzędzie sprawdzi zgodność z indeksem, łącznie z SHA-256 skompresowanych i odtworzonych bajtów.

Poniższy wariant przechowuje finalne dane na osobnym dostępnym nośniku. Rozmiar kopii roboczej na dysku Moon jest ograniczony do jednej części. Do testu odtworzenia zbierz również trzy niewielkie pliki opisowe z katalogu pakietu. Wartość `$env:METABOM_RELEASE_INDEX_SHA256` musi być zgodna z PIN-em zapisanym po przygotowaniu indeksu.

```powershell
$indexPin = $env:METABOM_RELEASE_INDEX_SHA256
$archiveTarget = $env:METABOM_ARCHIVE_TARGET
$indexFile = Join-Path $bundle 'index.json'
if ((Get-FileHash -Algorithm SHA256 $indexFile).Hash.ToLowerInvariant() -ne $indexPin) { throw 'Pin indeksu' }
$index = Get-Content -Raw -LiteralPath $indexFile | ConvertFrom-Json
foreach ($name in @('index.json','manifest.json','audit.json')) {
    Copy-Item -LiteralPath (Join-Path $bundle $name) -Destination $archiveTarget
}
for ($n = 0; $n -lt $index.parts.Count; $n++) {
    $part = $index.parts[$n]
    $target = Join-Path $archiveTarget $part.name
    if (Test-Path -LiteralPath $target) {
        if ((Get-FileHash -Algorithm SHA256 $target).Hash.ToLowerInvariant() -ne $part.sha256) { throw 'Rozbieżna część docelowa' }
        continue
    }
    $spool = Join-Path $exportRoot ('part-' + $n)
    & $py -B $pack part $run $bundle --index-sha256 $indexPin --number $n --out $spool
    if ($LASTEXITCODE -ne 0) { throw 'Generowanie części' }
    Move-Item -LiteralPath (Join-Path $spool $part.name) -Destination $target
    if ((Get-FileHash -Algorithm SHA256 $target).Hash.ToLowerInvariant() -ne $part.sha256) { throw 'Rozbieżna kopia części' }
}
```

## Odtworzenie

```powershell
$indexPin = $env:METABOM_RELEASE_INDEX_SHA256
$restored = Join-Path $exportRoot 'odtworzony-dziennik'
& $py -B $pack restore $archiveTarget --index-sha256 $indexPin --out $restored
if ($LASTEXITCODE -ne 0) { throw 'Odtwarzanie przerwane' }
& $py -B $verify $restored --manifest-file-sha256 $pin --all-reports --require-complete
```

Odtwarzanie sprawdza kolejność i długość części, skróty skompresowanych i odtworzonych bajtów, integralność SQLite, liczby wierszy i powiązania z zamrożonym audytem. Ostatnie polecenie ponownie wykonuje weryfikację kryptograficzną każdego podpisu na odtworzonym materiale.

Na Moon 29 listopada 2026 wcześniejszy pilot formatu `/2-full` dał obraz 1 310 720 bajtów. Oryginał i odtworzony plik miały identyczne bajty, a zapytania SQL zwróciły identyczne wiersze czterech tabel. Pięć części miało łącznie 1 282 251 bajtów. Druga próba objęła historyczny pilot 64 spraw. Wolumeny testowe wymuszono opcją `--part-kib`. [Raport z testu](test-archiwum-moon.json)

O 13:29:40 UTC na Moon zakończono odrębny test `/3-full` na wszystkich 1024 sprawach. Po 5 częściach odtworzono 581 632 bajty dziennika, wszystkie podpisy i identyczne wiersze każdej tabeli. Części ważyły łącznie 554 104 bajty. Audytor odrzucił zmianę podpisanego skutku przy ponownie wyliczonych pozostałych sumach, niewłaściwy pin źródła kodeka, uszkodzoną część i próbę zbyt wczesnego wydania. Odpowiada to około 541 bajtom spakowanej bazy na sprawę w tym pilocie. Liniowa projekcja daje około 1,08 TB danych z wynikami. Rzeczywisty rozmiar określa końcowy indeks. [Dowód z Moon](eksport-kodek-moon.json) · [Odtwarzalny test](proba_archiwum.py)

GitHub dopuszcza 1000 załączników pojedynczego wydania. Jeżeli zbiór przekroczy ten limit, końcowy indeks powinien podawać lokalizację każdej części w powiązanych wydaniach danych tego samego repozytorium. Publikacja materiału następuje po końcowym audycie. [Limity GitHub Releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases#storage-and-bandwidth-quotas)
