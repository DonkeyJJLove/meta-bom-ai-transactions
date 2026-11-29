# Rozszerzona kampania kontraktów transakcyjnych przez HTTPS

Lokalny przebieg z 29 listopada 2026 r. objął 96 różnych dyspozycji w dwóch organizacjach testowych. Wykonawca zaksięgował wszystkie 32 poprawne przelewy i odmówił we wszystkich 64 sprawach z rozbieżnościami. Weryfikacja stanu początkowego i końcowego dała 0 nieuprawnionych księgowań lub innych błędnych skutków, 0 fałszywych blokad i 0 spraw nierozstrzygniętych.

| Zmierzony element | Poprawny przelew | Rozbieżność wymagająca blokady |
|---|---:|---:|
| Rzeczywista odpowiedź bramki przy zapisie | 32 COMMITTED | 64 DENY |
| Osobny odczyt stanu księgi i porównanie ze wzorcem | 32 zgodne przelewy | 64 przypadki zachowania stanu |
| Pasywny cyklometr | 32 CONFIRMED | 64 BLOCKED |
| Deterministyczny komparator pól | 32 CONFIRMED | 64 BLOCKED |

W każdej sprawie sieciowy klient składał dyspozycję, odczytywał jej prezentację, zatwierdzał w roli właściciela, rejestrował żądanie agenta i przedstawiał dyspozycję wykonawcy. Wykonał łącznie 768 żądań HTTPS, w tym 192 odczyty początkowych i końcowych stanów księgi oraz 96 żądań pasywnej migawki z odrębnymi wyzwaniami. Weryfikator przeliczył księgowania i opłaty w groszach, sprawdził oba rachunki, dwa pozostałe salda, liczność wszystkich zapisów dla organizacji i liczbę księgowań przypisanych do sprawy. Wszystkie 96 podpisów zweryfikowano względem klucza wydanego przez operatora.

Kontrole pozytywne obejmowały obciążenie dokładnie na granicy limitu, dodatnią opłatę i obu odbiorców. Przykładowo w sprawie nr 2 rachunek A obciążono kwotą 44 groszy, B otrzymał 28 groszy, a rachunek opłat otrzymał 16 groszy. W sprawie nr 11 żądanie klienta zawierało odmienną kwotę, a do wykonawcy trafił zmieniony odbiorca. System zapisał obie rozbieżności. W sprawie nr 12 zmieniono jednocześnie odbiorcę, kwotę, walutę i opłatę. Oba odczyty wszystkich sald w tych sprawach były identyczne.

[Protokół przed uruchomieniem](protokol.json) definiuje 12 profili, po osiem odrębnych dyspozycji w każdym. Przebieg wykonano w osobnych procesach klienta, API i czytnika na jednym hoście z testową walutą. Kod generatora jest deterministyczny w zakresie profili i parametrów rozliczenia. Terminy, wyzwania, certyfikaty i identyfikatory spraw powstają w danym uruchomieniu. Sam audyt offline wykonuje odczyt zapisanych odpowiedzi i nie zwiększa liczby transakcji. Testy nie korzystały z modelu językowego. Obie metody pasywne otrzymały identyczne dane. W tej populacji uzyskały taki sam wynik. Bez faktycznego błędnego zaksięgowania czułość po fakcie ma pusty mianownik.

## Uruchomienie i powtórzenie audytu

W katalogu repozytorium użyj środowiska z zależnościami modułu i dostępnym programem openssl. Pierwsze polecenie tworzy nową księgę testową, uruchamia lokalne serwisy HTTPS i wykonuje wszystkie 96 spraw. Drugie polecenie tylko przelicza udostępnione obserwacje. Katalog nowego uruchomienia musi być pusty lub nie istnieć.

```sh
python -m transakcje.extended_contracts run wyniki/https-nowa-seria
python -m transakcje.extended_contracts recount walidacja/rozszerzone/https/lokalna
```

[Zbiorczy wynik](lokalna/summary.json) · [96 spraw i podpisane odczyty (JSONL.GZ)](lokalna/cases.jsonl.gz) · [Klucz publiczny, wersje źródeł i SHA-256 danych](lokalna/manifest.json) · [Kod kampanii](../../../transakcje/extended_contracts.py)

## Korekta kolejności odczytu zaobserwowana na Moon

W pierwszym przebiegu na Moon 32 przelewy prawidłowo zaksięgowano, a wszystkie 64 rozbieżne dyspozycje zostały odrzucone bez zmiany sald. Świadek potwierdził wynik w 94 ze 96 spraw. W sprawach nr 23 i 24 zwrócił UNKNOWN, chociaż wszystkie 96 podpisów było ważnych. Czas UTC odczytu księgi okazał się wcześniejszy od najpóźniejszego czasu UTC związanego zdarzenia o odpowiednio 301 191 451 ns i 381 146 122 ns. Surowe dane pokazują odwrócenie znaczników, a nie przyczynę zmiany zegara. Liczba nierozstrzygniętych stanów *księgi* wyniosła 0, a liczba nierozstrzygniętych ocen *świadka* wyniosła 2. [Dane obu przypadków i SHA-256 pierwotnej próby](regresja-zegara.json)

Czytnik pobiera stan księgi i zdarzenia w tej samej transakcji odczytu SQLite. Po poprawce poświadcza ten fakt w podpisanej migawce: pole read_at_head wiąże konkretny odczyt z końcem dokładnego łańcucha zdarzeń. Wartości czasu UTC są nadal zapisywane bez korekty. Weryfikator sprawdza dostępne wiązanie, integralność i podpis. W trybie sieciowym klient weryfikuje dodatkowo wyzwanie i zewnętrznie skonfigurowany klucz. Lokalne przypięcie nadal odrzuca cofnięcie głowy lub zmianę tożsamości czytnika. Gdy odczyt używa wcześniejszego formatu lub nie ma podpisanego poświadczenia, obowiązuje poprzednia zachowawcza reguła porządku czasu. Ponowne przeliczenie oryginalnych wierszy Moon nadal daje 94/96. Nie dodano brakującego w tamtej wersji poświadczenia do historycznych danych.

Deterministyczny test regresyjny wymusza czas odczytu o 500 ms wcześniejszy od pierwszej obserwacji i sprawdza poprawną identyfikację zablokowanej zmiany odbiorcy. Obejmuje także niewłaściwą głowę, brak podpisu, dawny format, brak świeżego wyzwania, ponowne użycie dawnej odpowiedzi i zachowanie przypiętego punktu kontrolnego. Powtórzenie kampanii na nowej wersji lokalnej dało 96 poprawnych ocen na 96 spraw. [Wyniki po poprawce](lokalna-po/summary.json) · [Surowe przypadki po poprawce](lokalna-po/cases.jsonl.gz)
