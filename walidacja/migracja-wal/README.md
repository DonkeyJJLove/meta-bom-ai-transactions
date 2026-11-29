# Równoległe otwieranie starszej księgi SQLite

29 listopada 2026 r. sprawdziliśmy, czy oba procesy inicjalizacji zakończą się pomyślnie, gdy dwa konstruktory jednocześnie otwierają istniejącą księgę w trybie dziennika wycofań. W pomiarze pracowały dwa wątki z osobnymi połączeniami SQLite, synchronizowane barierą przed otwarciem każdej ze 160 baz. Każda baza zawierała dawny schemat i organizację z zachowaną epoką 17. Środowiskiem był Linux z Pythonem 3.12.14 i SQLite 3.53.1.

| Pomiar | Udane inicjalizacje | Błędy SQLITE_BUSY podczas włączania WAL | Poprawne bazy po obu próbach |
|---|---:|---:|---:|
| Przed poprawką | 304/320 | 16 | 160/160 |
| Po poprawce | 320/320 | 0 | 160/160 |

Każdy z 16 błędów pochodził z `PRAGMA journal_mode=WAL`. Drugi konstruktor zdołał wykonać migrację w każdej dotkniętej bazie. Po każdej parze sprawdziliśmy `integrity_check`, tryb WAL, zachowaną epokę organizacji oraz wyzwalacz kwarantanny. Liczba naturalnych kolizji w ponowieniu zależy od planowania wątków.

Konstruktor ponawia zmianę dziennika po otrzymaniu podstawowego kodu SQLite `SQLITE_BUSY`, z limitem czasu wynikającym z ustawienia połączenia (domyślnie 15 s). Po uzyskaniu WAL przywraca ustawienie oczekiwania sprzed przełączenia. Dalej wykonuje tę samą atomową migrację w `BEGIN IMMEDIATE`. Baza tylko do odczytu zwraca pierwotny błąd po jednej próbie. Utrzymująca się blokada kończy oczekiwanie bez modyfikowania schematu.

Test deterministyczny utrzymuje rzeczywistą transakcję piszącą do chwili zaobserwowania błędu przy przełączaniu dziennika, a następnie zwalnia blokadę. Pierwotny konstruktor zgłosił błąd, po poprawce konstruktor zakończył migrację i przywrócił pierwotny czas oczekiwania. Zestaw regresji dodatkowo sprawdza trwale zajętą i tylko do odczytu bazę oraz 64 kolejne pary równoległych startów.

```bash
python -m unittest transakcje.test_engine_wal -v
PYTHONPATH=. python walidacja/migracja-wal/pomiar.py --databases 160 --workers 2
```

Pomiar sprzed zmiany pochodzi z commitu `b5c61adefd81e91347cf0139b0265e58d407cca1`. Dokładne skróty źródła są zapisane osobno w obu wynikach. Archiwalne dane kampanii Moon zachowują własne skróty i pozostają podstawą ich niezależnego przeliczenia. Ponowne uruchomienie na zmienionym silniku jest nowym pomiarem.

[Surowy wynik przed poprawką](przed.json) · [Surowy wynik po poprawce](po.json) · [Kod pomiaru](pomiar.py)
