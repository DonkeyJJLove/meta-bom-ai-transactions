# Trwały zapis na dysku Moon

Pilot porównuje koszt połączeń SQLite przy rzeczywistym księgowaniu transakcji na woluminie E: komputera Moon. Każda operacja używa oryginalnej bramki M7, trasy obserwatora wywołanej za pośrednictwem FastAPI TestClient, poświadczeń roli i podpisu Ed25519. Cyklometr sprawdza wynik z przypiętymi kluczami obserwatora i polityki opłat. Osobny odczyt księgi sprawdza nogi transakcji i salda. Po zamknięciu połączeń pilot weryfikuje integralność obu baz, ponownie ocenia podpisane raporty i odtwarza rekordy binarne.

| Wariant | Połączenia pisarza księgi | Baza poświadczeń |
| --- | --- | --- |
| `baseline` | Otwieranie i zamykanie przez produkcyjny Engine na każdym etapie | Domyślny dziennik DELETE |
| `writer` | Jedno połączenie na pisarza. Każdy etap wykonuje własne BEGIN IMMEDIATE oraz COMMIT albo ROLLBACK | Domyślny dziennik DELETE |
| `auth_wal` | Oryginalny Engine | WAL i otwarte bezczynne połączenie w trybie query_only |
| `both` | Jedno połączenie na pisarza | WAL i otwarte bezczynne połączenie w trybie query_only |

Wszystkie warianty korzystają z księgi w trybie WAL z synchronous FULL i świeżego połączenia obserwatora tylko do odczytu. Pilot zapisuje cały raport i rekord kompaktowy dla każdego przypadku, następnie wywołuje fsync dla obu plików. Kontrole rozróżniają stan niezatwierdzony, wycofany i zatwierdzony. Sprawdzają także odmowę zapisu przez czytelnika, identyczność wyzwalaczy SQL oraz trwały stan po ponownym otwarciu plików.

Cztery rundy obejmują po 32 plany wejściowe, po dwa dla każdego z 16 profili bezpieczeństwa. Każdy plan jest wykonywany raz w każdym z czterech wariantów. Kolejność wariantów zmienia się między rundami. Każda seria ma osobne bazy i pliki wynikowe. Czas obejmuje rzeczywiste operacje, odczyty, kontrolę wyniku oraz trwały zapis raportów. Inicjalizacja i końcowa weryfikacja archiwów są rozliczane osobno. Pomiar jednego procesu o obniżonym priorytecie przy równoległej pracy innych kampanii określa przepustowość w tych warunkach.

Plik `pilot.py` zapisuje zestawienia w katalogu nowego przebiegu. `pilot-manifest.json` wiąże dane z wersją źródeł, kluczami publicznymi i konfiguracją. `pilot-result.json` zawiera czasy i skróty wszystkich archiwów. Każdy podkatalog rundy zawiera pełne podpisane dowody w `reports.jsonl`, rekordy w `records.bin` oraz fizyczne bazy. Katalog `keys` pozostaje prywatny na stanowisku. Test obejmuje księgę transakcji i lokalne ASGI. Liczba przypadków unikalnych mierzy się osobno od liczby wykonań tych samych przypadków.

## Wynik z 29 listopada 2026

W powtórzeniu na zwykłym koncie użytkownika Moon każda z czterech konfiguracji wykonała 128 operacji. Każda uzyskała 24 prawidłowe księgowania, 96 odmów i 8 wstrzymań. Ponowna weryfikacja objęła 512/512 pełnych raportów. Mierzoną wielkością była liczba zakończonych przypadków na sekundę na jednym procesie.

| Profil | Konto użytkownika Moon | Usługa pomiarowa Moon |
| --- | ---: | ---: |
| Produkcyjna konfiguracja połączeń | 19,69 | 18,81 |
| Trwały uchwyt pisarza księgi | 38,64 | 38,67 |
| Kotwica WAL bazy poświadczeń | 19,33 | 18,52 |
| Oba mechanizmy | 39,17 | 35,24 |

Dla pojedynczej zmiany dotyczącej pisarza mediana czterech sparowanych współczynników wyniosła **1,96×** na koncie użytkownika. W próbie usługi wyniosła 2,04×. Godzinny przebieg otrzymał tę jedną zmianę, zachowując oryginalny sposób składowania poświadczeń. Rozszerzenie odpina połączenie pisarza po zakończeniu bloku. Oryginalny koordynator przypisuje indeksy, sprawdza monotoniczny czas skutku i kontroli oraz potwierdza trwały zapis raportu w dzienniku. W osobnej kalibracji ostatecznego programu audytor rozliczył 64 podpisane dowody, w tym 52 przypadki zatrzymane przed wykonaniem i 12 zatwierdzonych transakcji z 16 wpisami księgowymi.

Czas powtórzenia na koncie użytkownika wyniósł od 13:59:39 do 14:00:00 UTC. Każda runda wewnątrz danego uruchomienia dotyczyła tych samych danych w czterech wariantach. Mikrobenchmark i kalibracja mają osobne liczniki względem głównego przebiegu godzinnego. Pełna metoda, piny i wyniki każdej rundy są zapisane w [rozliczeniu](wyniki-moon.json).
