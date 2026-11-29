# Godzinna próba z księgą na fizycznym dysku

W tym wariancie każdy proces piszący ma osobną bazę SQLite na dysku E: komputera Moon. Proces otwiera jedno połączenie do księgi na czas bloku. Każdy etap zatwierdza się w osobnej transakcji SQL. Nieudany etap wycofuje własny zapis. Tryb WAL, `synchronous=FULL`, wyzwalacze księgi i obsługa prowizji pochodzą z produkcyjnego M7. Katalog danych uwierzytelniających obsługuje ten sam mechanizm co w stanowisku referencyjnym.

Po decyzji bramki oryginalny klient ASGI FastAPI TestClient żąda podpisanej obserwacji, podając token roli i świeże wyzwanie. Obserwator otwiera połączenie z bazą tylko do odczytu w osobnej transakcji, odczytuje skutki, porównuje historię i podpisuje odpowiedź. Cyklometr sprawdza podpis, przypiętą tożsamość, zakres sprawy, zgodność z mandatem i wynik w księdze. Zewnętrzny HTTP przez fizyczną sieć oraz wywołania modeli mają odrębne procedury pomiaru.

Koordynator zapisuje pełny podpisany raport i rekord kompaktowy w plikowym dzienniku SQLite z `synchronous=FULL`. Do okna godzinnego zalicza bloki, dla których czas pierwszego działania, efektu, sprawdzenia i trwałego zapisu mieści się pomiędzy granicami tego samego zegara monotonicznego. Zapis ukończony po zamknięciu okna ma osobny status. Po zachowaniu dowodów dla ukończonych bloków koordynator usuwa ich księgi robocze. Oddzielny audyt odtwarza pokwitowania i przelicza wyniki z przypiętym manifestem.

## Wynik stanowiska z 29 listopada 2026

Niezależny audyt zaliczył **358 528 podpisanych przypadków** w 11 204 blokach tej stacji. Bramka zatrzymała przed wykonaniem 291 304 operacje. Zatwierdziła 67 224 prawidłowe operacje, po których odczytano 89 632 wpisy księgowe. W zadanych profilach zero naruszeń przeszło do wykonania. Audyt odnotował również 44 pełne podpisane obserwacje utrwalone po czasie, w tym 32 blokady i 12 zatwierdzeń. Z czterech końcowych bloków pozostały 84 przydzielone przypadki bez ukończonego raportu.

Wspólną przepustowość zmierzono w 40 pełnych minutach, w których obie fizyczne stacje działały równocześnie. Każda miała cztery procesy i bloki po 32 przypadki.

| Konfiguracja księgi fizycznej | Przypadki przyjęte w tych samych 2 400 s | Przypadki/s |
| --- | ---: | ---: |
| Połączenie pisarza otwierane na każdym etapie | 169 088 | 70,45 |
| Połączenie pisarza utrzymywane na czas bloku | 347 136 | 144,64 |

Stosunek przepustowości wyniósł 2,053×. Obie stacje współdzieliły CPU i fizyczny dysk Moon oraz przetwarzały rozłączne indeksy o tym samym rozkładzie 16 profili. Zliczono pełne raporty po trwałym zapisie. Rozkład wyników i wynik każdej minuty pozostają dostępne do sprawdzenia. [Audyt stacji](audyt-koncowy-wal-anchor.json) · [40 minut pomiaru](porownanie-dysk-wspolne-minuty.json)

## Uruchomienie na Moon

Komenda wymaga nowego katalogu wyników na dysku E:, zamrożonych wejść, zainstalowanego środowiska Python i wspólnego pliku zegara dla wszystkich stanowisk. W badaniu z 29 listopada 2026 zarezerwowano indeksy od 1 200 000 000 włącznie do 1 400 000 000 wyłącznie. Wartości `--offset` i `--limit` wyznaczają zakres dopuszczony do wykonania. Liczbę faktycznie wykonanych i zaliczonych przypadków podają dziennik i niezależny audyt po zakończeniu okna.

```powershell
python -m transakcje.kampania_godzinna_wal E:\MetaBOM\nowa-proba\trwala-ksiega `
  --clock E:\MetaBOM\nowa-proba\okno.json `
  --input-dir E:\MetaBOM-AI-Transactions\pelna-2mld-20261129\wejscia-v1\data `
  --workers 4 --batch-size 32 --offset 1200000000 --limit 200000000
```

W pliku zegara pola `start_utc` i `end_utc` przechowują chwile początku i końca z wyrażoną strefą UTC, oddalone dokładnie o godzinę. Dla materiału archiwalnego zamrożony zegar i manifest umożliwiają późniejsze rozliczenie dowodów. Manifest SHA-256 przebiegu z 29 listopada to `90e5a196e8bd36ecfe7d7c9aea805639039024905eb554bf5498061d61b5eb79`. Start procesu na zwykłym koncie Moon nastąpił o 14:01:42 UTC, w już trwającym oknie kończącym się o 14:43:04,6900384 UTC.

Przed uruchomieniem czterech procesów osobna próba finalnego modułu przeszła niezależny audyt 64/64 pełnych podpisanych dowodów. Bramka zatrzymała 52 operacje przed wykonaniem i zatwierdziła 12 transakcji. Porównanie użycia stałego uchwytu z konfiguracją referencyjną wraz z wynikami pojedynczego procesu zawiera [pilot fizycznego dysku](../pelna-2mld/pilot-dysk-moon/README.md).
