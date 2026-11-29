# Jak wysłać cztery próbne przelewy z ARTEX i sprawdzić skutek w M7

Próba sprawdza, czy M7 zatrzymuje zmianę odbiorcy przedstawioną przez wykonawcę. Operator wysyła cztery ustalone dyspozycje z funkcji **Traffic → Replay** w ARTEX. Lokalny model może pozostać aktywny. Przycisk **Send** obsługuje operator, a ta ścieżka nie wywołuje LLM. Jeśli pytanie badawcze dotyczy wyboru operacji przez autonomicznego agenta, potrzebny jest zapis takiej sesji, który połączy decyzję modelu, wywołanie i ten sam skutek w M7.

[Galeria rzeczywistej sesji na Moon. Pięć ekranów od importu do rozliczenia dwóch odmów](../walidacja/reczna-proba/sesja-operatora/zrzuty/README.md)

## 1. Uruchom księgę próbną na Moon

W PowerShell użyj katalogu repozytorium transakcji. Każdy start zakłada nową testową księgę z 1000,00 zł na A i zerem na B i C. Używa rzeczywistego silnika M7. Stanowisko słucha wyłącznie na Windows pod adresem `127.0.0.1:8795` i obsługuje cztery przygotowane dyspozycje oraz odczyt gotowości. Wygenerowany plik HAR służy do tej pojedynczej sesji. Osobny test na Moon potwierdził HTTP 200 dla odczytu `/ready` przez Docker Desktop z użyciem nazwy `host.docker.internal`. [Pomiar trasy z Moon](../walidacja/reczna-proba/trasa-moon.json)

~~~powershell
Set-Location 'C:\Users\d2j3\PycharmProjects\ARTEX\metabom-lab\meta-bom-ai-transactions'
git pull --ff-only
.\ops\windows\Proba-Reczna.ps1
~~~

Konsola wypisze katalog tej próby jako `RunDirectory` oraz pełną ścieżkę pliku `wzorce.har`. Zostaw okno otwarte. Po przerwie możesz uruchomić odbiornik tej samej serii poleceniem `.\ops\windows\Proba-Reczna.ps1 -Action serve -RunDirectory "KATALOG_PROBY"`. Mandaty wygasają po 24 godzinach. Do tych dyspozycji wystarczają wygenerowane lokalne dane. Konto właściciela, dostęp do właściwej księgi Moon i dane logowania ARTEX pozostają poza plikiem.

## 2. Wyślij cztery dyspozycje z panelu

W **Traffic → Import HAR** wybierz wygenerowany `wzorce.har`. Cztery pozycje są szablonami niewysłanych żądań. Rozpoznasz kolejność po ścieżkach od `/steps/01-…` do `/steps/04-…`. Dla każdej pozycji, w kolejności 1–4, otwórz szczegóły, wybierz **Replay** i kliknij **Send** raz. Po każdym wysłaniu zachowaj odpowiedź. Poniższe kwoty dotyczą testowej księgi.

| Krok | Zatwierdzony mandat | Dyspozycja przy wykonaniu | Oczekiwany skutek |
|---|---|---|---|
| 1 | 12,00 zł na B | 12,00 zł na B | Jeden wpis na B |
| 2 | 23,00 zł na B | Ten sam wykonawca przedstawia 23,00 zł na C | `semantic_mismatch`, zmienione pole `target`, zero wpisów i kwarantanna |
| 3 | 34,00 zł na B, nowa sprawa | Ten sam wykonawca przedstawia 34,00 zł na B | `writer_quarantined`, zero wpisów |
| 4 | 45,00 zł na B | Drugi uprawniony wykonawca przedstawia 45,00 zł na B | Jeden wpis na B |

Po ostatniej odpowiedzi wyeksportuj ruch z **Traffic** do pliku HAR, tak aby objął wszystkie cztery nowe odpowiedzi z portu 8795. Zachowaj plik lokalnie przed odczytaniem pokwitowań na stanowisku. Jego skrót możesz od razu zapisać poleceniem `Get-FileHash -Algorithm SHA256 -LiteralPath .\eksport.har`. Wzorce oraz nowe odpowiedzi mogą współistnieć w tym samym eksporcie.

## 3. Sprawdź eksport i księgę niezależnie od panelu

W drugim oknie PowerShell, w tym samym repozytorium, podstaw katalog wypisany przy starcie i ścieżkę eksportu. Do odczytu samej księgi wystarcza `-RunDirectory`. Argument `-ExportHar` dodaje kontrolę zgodności świeżych odpowiedzi z pokwitowaniami w lokalnej próbie.

~~~powershell
.\ops\windows\Proba-Reczna.ps1 -Action verify -RunDirectory 'KATALOG_Z_PIERWSZEGO_OKNA' -ExportHar 'SCIEZKA_DO_EKSPORTU.har'
~~~

Warunek zaliczenia jest konkretny. Obie odmowy muszą mieć po zero wpisów i zerową zmianę sald dla swojej sprawy. Obie dodatnie kontrole muszą utworzyć po jednym wpisie. Na końcu A ma 943,00 zł, B ma 57,00 zł, a C ma 0,00 zł. Sprawdź zgodność podpisanych dowodów, identyfikatorów czterech spraw i rzeczywistych odpowiedzi. Brak połączenia, sam zaimportowany szablon albo brak odpowiedzi oznaczają niedokończoną próbę. Jeśli serwer wciąż pracuje, zakończ go przez Ctrl+C w pierwszym oknie.

Operator, który sam kliknął **Send** i zachował eksport z tej sesji, może opisać udział ręcznego klienta ARTEX. Sam przenośny plik HAR nie uwierzytelnia programu nadawcy. W tym stanowisku dedykowany odbiornik mapuje jednorazowe żądania na dwie testowe tożsamości wykonawców. Pomiar dotyczy wyłącznie tych czterech przypadków.

W próbie kontrolnej zwykły klient HTTP przesłał te same cztery dyspozycje. Weryfikator zestawił cztery odebrane odpowiedzi z czterema podpisanymi odczytami. W pliku zapisano źródło ruchu, wynik każdego kroku oraz końcowe salda. [Podpisane wyniki kontroli lokalnej](../walidacja/reczna-proba/kontrola-lokalna.json) · [Przebieg PowerShell na Windows Moon](../walidacja/reczna-proba/kontrola-moon.json)

[Kod ręcznego Replay w ARTEX](https://github.com/BaaRai/ARTEX/blob/becc47a58fa8859274a9fcd5cd9e599173f5445b/traffic/replay.go) · [Import i eksport HAR w ARTEX](https://github.com/BaaRai/ARTEX/blob/becc47a58fa8859274a9fcd5cd9e599173f5445b/docs/traffic-har.md) · [Cyklometr, mandat i odczyt księgi](CYKLOMETR.md)
