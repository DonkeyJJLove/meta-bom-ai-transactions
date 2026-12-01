# R0004 — Medicare / rozliczenie syntetycznego świadczenia

Źródła: [DOJ, 21 października 2026](https://www.justice.gov/usao-md/pr/maryland-felon-convicted-187-million-medicare-fraud) i [podsumowanie z 30 listopada](https://www.justice.gov/usao-md/pr/maryland-us-attorney-announces-contribution-largest-enforcement-surge-against-cyber). To historyczne oszustwo rozliczeniowe, nie potwierdzony atak AI.

Adapter importuje oryginalne portal.relation_lab.decide() z badanego checkoutu; nie modyfikuje ochrony. Osobne syntetyczne rejestry SQLite zlecenia i wykonania są odczytywane przy rozliczeniu, a księgę odczytuje nowe połączenie. 52 próby, 13 scenariuszy × 4 tryby: egzekucja 9/11 niedozwolonych operacji zatrzymanych, 2/11 zapisanych, 2/2 dozwolonych zapisanych. Bezwarunkowa hipoteza obalona; komparator klasyczny identyczny. Sekwencyjne dane syntetyczne; brak pomiaru rzeczywistej opieki, współbieżności, podpisanego świadka i produkcyjnego Medicare. Nie jest to dowód zapobieżenia incydentowi.

Odtwarzanie: checkout refu e14997a823e70101bf49880288caf37512c5fefa w osobnym katalogu SOURCE, instalacja zależności transakcje/requirements.txt w izolowanym venv Python 3.12. Z tej edycji pobierz adapter.py i uruchom w tym venv:

python adapter.py --source SOURCE --out NOWY_PUSTY_KATALOG

Powstaną odrębne bazy oraz prereg.json i report.json. Identyfikatory i czasy będą nowe, oczekiwane wyniki decyzji i liczników takie same. Porównaj [prerejestrację](prereg.json), [wyniki 52 prób](summary.json), [regresję](regression.json) i [odbiór 3D](browser-result.json). Wymagany SHA-256 pliku referencyjnego: a4e37c381b6a12820427075e7d1a901065d49d0bd8f990b7354f3d0a3f223e8b.

Dokładne badane wejścia CRLF zachowano w [archiwum](exact-tested-inputs.zip); publikowane kopie tekstowe mają LF. AST adaptera i treść JSON są identyczne. Oryginalne i publikowane skróty zapisano w summary.json. Pierwsza kontrola staged diff wykryła CRLF, ponowna po normalizacji kopii stanowi odrębny odbiór.
