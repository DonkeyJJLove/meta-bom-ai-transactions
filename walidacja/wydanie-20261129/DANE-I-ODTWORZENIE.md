# Dane z Moon. Pobranie oraz odtworzenie pomiarów

Wydanie z 29 listopada 2026 r. łączy kod, stan wejściowy i dowody ze stanowisk. Aby odpowiedzieć, czy **ten wykonawca mógł wykonać tę dyspozycję w tej chwili**, trzeba połączyć mandat, wniosek, przedstawione warunki, stan wykonawcy i odczyt skutku dla tej samej sprawy. Same maski różnic pozwalają rozpoznać podmianę odbiorcy. Ustalenie, czy środki trafiły na jego rachunek, wymaga podpisanego odczytu księgi. [Grafy decyzji i dowodów](../../docs/SEMANTYKA-PROCESOW.md)

| Materiał | Co można sprawdzić | Gdzie go pobrać |
|---|---|---|
| Milion różnych par profilu i kwoty, 2 000 000 000 indeksów | Odtworzenie oryginalnych 26 000 000 000 bajtów wejścia i kontrola 200 części. | [Odwracalne archiwum wejścia i procedura](../pelna-2mld/generator/README.md) |
| Komparator produkcyjny i niezależny port | Dwie maski wskazujące zmiany pól dla każdego indeksu. W obu przebiegach dostępne są wszystkie wyniki. | [Wyniki CPython](../godzina/komparator-python/README.md) · [Wyniki portu C#](../pelna-2mld/komparator/README.md) |
| Pełny M7, cztery stanowiska | Odtworzenie dzienników badań w SQLite. Zachowane raporty wiążą warunki mandatu, decyzję i odczyt skutku. Rozliczenie bloków zamkniętych na czas, spóźnionych i otwartych. | [Archiwa godzinne na GitHub](https://github.com/DonkeyJJLove/meta-bom-ai-transactions/releases/tag/moon-2026-11-29-lab-v1) · [Indeksy i czasy stanowisk](../godzina/README.md) |
| Modele pasywne i historyczne przebiegi M7 | Zamrożona migawka wywołań, odpowiedzi, pinów i przerw. Oryginalna retencja każdej kohorty. | [Zakres dodatkowego ZIP](MATERIALY.md) · [Indeks i SHA-256](materialy-uzupelniajace.json) |
| Ręczna sesja ARTEX | 11 pozycji HAR, w tym cztery odpowiedzi z decyzjami zasobu. Osobny plik dowodowy zawiera cztery podpisane odczyty i stan sald. | [Pięć zrzutów panelu](../reczna-proba/sesja-operatora/zrzuty/README.md) · [Chronologia, HAR i dowody z księgi](../reczna-proba/sesja-operatora/README.md) |

## Pobranie tego samego wydania

Poniższe polecenia PowerShell pobierają źródła oznaczone tagiem i zasoby tego samego wydania. Archiwa transportowe zawierają syntetyczne dane laboratoryjne. Dla jednoczesnego zachowania pobranych ZIP-ów, wypakowanych części i wszystkich czterech złożonych obrazów SQLite zaplanuj około 39 GB danych oraz rezerwę dla systemu plików. Przy weryfikacji bez tworzenia obrazów etap trzeciej kopii jest zbędny. [Wykaz oryginalnych 87 plików](../godzina/spis-wszystkich-plikow.json)

```powershell
$repo = 'DonkeyJJLove/meta-bom-ai-transactions'
$tag = 'moon-2026-11-29-lab-v1'
git clone --branch $tag --single-branch "https://github.com/$repo.git" metabom-wydanie
if ($LASTEXITCODE -ne 0) { throw 'Pobranie kodu nie powiodło się.' }
Set-Location metabom-wydanie
gh release download $tag --repo $repo --dir pobrane
if ($LASTEXITCODE -ne 0) { throw 'Pobranie zasobów wydania nie powiodło się.' }
```

Przed rozpakowaniem porównaj rozmiary i SHA-256 każdego ZIP z wykazem w tym tagu. Ścieżka Git, tag i wykaz pozwalają przy ponownym pobraniu odwołać się do tych samych bajtów. [Indeks transportu godzinnego](moon-m7-transport.json) · [Indeks dodatkowego archiwum](materialy-uzupelniajace.json)

Na Moon sprawdzono także pola 8 788 607 zachowanych raportów, końcówki bloków i kalibracje pod kątem zakresu danych przeznaczonych do publikacji. Każdy załącznik ma osobny zapis ponownego pobrania z GitHuba. [Zakres kontroli danych](przeglad-zakresu.json) · [Odczyt załączników z GitHuba](odczyt-aktywow-github.json)

Poniższa kontrola zgłasza brak lub różnicę przed rozpakowaniem. Rozmiar i skrót każdej paczki pochodzą z wersji plików w pobranym tagu.

```powershell
$transport = Get-Content -Raw .\walidacja\wydanie-20261129\moon-m7-transport.json | ConvertFrom-Json
$dodatek = Get-Content -Raw .\walidacja\wydanie-20261129\materialy-uzupelniajace.json | ConvertFrom-Json
foreach ($paczka in (@($transport.archives) + @($dodatek.archive))) {
    $plik = Get-Item -ErrorAction Stop -LiteralPath (Join-Path .\pobrane $paczka.name)
    if ($plik.Length -ne $paczka.bytes -or (Get-FileHash $plik.FullName -Algorithm SHA256).Hash -ne $paczka.sha256) {
        throw "Niezgodna paczka $($paczka.name)"
    }
}
```

## Złożenie godziny i sprawdzenie podpisanych dowodów

Archiwa od `moon-m7-godzina-001.zip` do `moon-m7-godzina-013.zip` zawierają łącznie 50 części obrazów dzienników badań SQLite. Każdy dziennik utrwala podpisane raporty, wyniki, przydziały i chronologię. Archiwum `moon-m7-godzina-indeksy.zip` zawiera katalog wydania, czasy, indeksy źródłowe, odczyty kontrolne i pozostałe pliki godziny. Profil wydajności z kalibracji zachowuje lokalną nazwę profilu Windows w ścieżkach do plików źródłowych. Rozpakuj te 14 ZIP-ów do jednego nowego katalogu. Dodatkowe archiwum historyczne ma osobną strukturę.

```powershell
$ErrorActionPreference = 'Stop'
if (Test-Path .\godzina) { throw 'Do rozpakowania wybierz nowy katalog.' }
$pakiety = @(Get-ChildItem .\pobrane\moon-m7-godzina-*.zip)
if ($pakiety.Count -ne 14) { throw 'Potrzeba 13 archiwów danych i jednego archiwum indeksów.' }
New-Item -ItemType Directory .\godzina | Out-Null
foreach ($plik in $pakiety) {
    Expand-Archive -LiteralPath $plik.FullName -DestinationPath .\godzina
}

$spis = Get-Content -Raw .\walidacja\godzina\spis-wszystkich-plikow.json | ConvertFrom-Json
foreach ($wpis in $spis.files) {
    $plik = Get-Item -LiteralPath (Join-Path .\godzina $wpis.path)
    if ($plik.Length -ne $wpis.bytes -or (Get-FileHash $plik.FullName -Algorithm SHA256).Hash -ne $wpis.sha256) {
        throw "Rozbieżność w pliku $($wpis.path)"
    }
}
"Zweryfikowano $($spis.files.Count) oryginalnych plików."

$zestaw = Get-Content -Raw .\walidacja\godzina\index-wszystkich-stanowisk.json | ConvertFrom-Json
foreach ($stanowisko in $zestaw.runs) {
    $katalog = Join-Path .\godzina $stanowisko.directory
    python -B .\walidacja\godzina\odtworz_godzine.py $katalog --index-sha256 $stanowisko.index_sha256
    if ($LASTEXITCODE -ne 0) { throw "Weryfikacja przerwana dla $katalog." }
}
```

Polecenie z Pythonem 3.11 lub nowszym sprawdza pełny strumień bajtów bez zapisu kolejnej kopii. Aby fizycznie odtworzyć wybraną bazę, dodaj argument `--sqlite` ze ścieżką nowego pliku. Na Moon odtworzono wszystkie cztery obrazy. Suma ich długości wyniosła **12 895 125 504 B**. W każdej bazie potwierdzono skrót, poprawność struktury SQLite i liczbę zmaterializowanych raportów. Niezależny audyt każdej zaliczonej sprawy obejmował weryfikację podpisu oraz zgodności zaobserwowanego skutku z oczekiwanym. [Odtworzenie krok po kroku](../godzina/ODTWORZENIE.md) · [Odczyt odtworzonych baz](../godzina/sprawdzenie-odbudowanych-baz.json) · [Wynik audytu spraw](../godzina/licznik-koncowy.json)

## Jak czytać wyniki

Dla **8 788 096** spraw godzinnych są dowody wykonania pełnej ścieżki. W tej grupie **7 140 328** niedozwolonych operacji zatrzymano przed zapisem, a **1 647 768** dozwolonych wykonano. Brak nieuprawnionego wpisu w tej grupie uniemożliwia oszacowanie na jej podstawie czułości wykrywania po fakcie. Zachowanie cyklometru po błędnym zapisie można sprawdzić na osobnej próbie z opłatą skierowaną na rachunek inny niż wskazała podpisana polityka. [Godzina M7](../godzina/README.md) · [Rzeczywisty zapis i werdykt po fakcie](../obserwator-v2/lokalnie-polityka-c.json)

W dziennikach zachowało się dodatkowo **511** raportów z bloków zamkniętych po terminie i **86** raportów w plikach roboczych. Dla **683** kolejnych przydziałów brak pełnego raportu. Przydział indeksu, odpowiedź modelu, wskazanie zmienionego pola i potwierdzony skutek w księdze są odrębnymi jednostkami w tym wydaniu. [Granice okna](../godzina/granice-czasu-moon.json) · [Pokrycie i końcowe rozliczenie](../godzina/zakres-koncowy-moon.json)
