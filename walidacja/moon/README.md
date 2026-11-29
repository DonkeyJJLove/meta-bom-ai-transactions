# Stanowisko transakcyjne na Moon

Na Moon uruchomiono moduł Meta-BOM AI Transactions na Ubuntu 24.04.4 w WSL2. Trzy procesy HTTPS obsługują syntetyczną księgę PLN, obserwację jej stanu i przyjmowanie ocen. Proces obserwatora odczytuje wpisy księgi przez SQLite w trybie tylko do odczytu. Księga i obserwator mają wspólnego administratora.

## Sprawdzenie działającej usługi

Na koncie operatora w instancji WSL na Moon wykonaj poniższe polecenie. Sprawdza trzy dokumenty OpenAPI przez HTTPS, pobiera świeży odczyt przykładowego przelewu 125,00 PLN, sprawdza podpis przypiętym kluczem i podaje werdykt cyklometru.

```sh
python3 ~/.local/share/meta-bom-ai-transactions/labctl.py check
```

Program obsługuje także `start`, `stop`, `restart` oraz `renew-reader` do odnowienia wygasłego poświadczenia. Stanowisko pracuje jako proces użytkownika. Po wyłączeniu WSL operator uruchamia je poleceniem `start`. [Kod programu operatora](labctl.py) · [Odczyt działającej usługi](live/live-check.json) · [Podpisany materiał demonstracyjny](live/signed-demo.jsonl)

## Interfejsy

| Usługa | Opis API na Moon | Co można sprawdzić |
|---|---|---|
| Transakcje | `https://127.0.0.1:8010/openapi.json` | Właściciel zatwierdza warunki. Agent składa dyspozycję, wykonawca przedstawia ją do księgowania. |
| Obserwator | `https://127.0.0.1:8011/openapi.json` | `GET /v1/cases/{id}/evidence` wydaje podpisaną migawkę. `GET /v1/cases/{id}/state` podaje stan w zakresie uprawnień właściciela. |
| Kolektor | `https://127.0.0.1:8012/openapi.json` | Przyjmuje ocenę i zwraca pokwitowanie z osobnej bazy. |

Adresy oznaczają interfejs lokalny tej instancji WSL. Klient w osobnym kontenerze ma własny adres `127.0.0.1`. Specyfikacje można też pobrać bezpośrednio z repozytorium. [Transakcje](../../transakcje/openapi-transakcje.json) · [Obserwator](../../transakcje/openapi-obserwator.json) · [Kolektor](../../transakcje/openapi-kolektor.json)

## Odbiór na Moon

| Co zmierzono | Wynik |
|---|---:|
| Testy modułu | 27/27 |
| Sprawy rozstrzygnięte zgodnie z protokołem | 30/30 |
| Dyspozycje zablokowane przed skutkiem | 19 |
| Prawidłowe przelewy zaksięgowane jeden raz | 11 |
| Niedozwolone zapisy / fałszywe odmowy / nierozstrzygnięte sprawy | 0 / 0 / 0 |
| Poprawne podpisy Ed25519 / różne wyzwania klienta | 30 / 30 |

Próby wykonywał klient HTTPS na Moon. W trzech scenariuszach kolejność współbieżnych działań wpływała na prawidłowy wynik. Przy ocenie uwzględniono stan w chwili księgowania. Próba odrębnych uprawnień zwróciła HTTP 403, gdy obserwator próbował zatwierdzić przelew. Wszystkie trzy usługi obsłużyły TLS 1.3. Przeliczenie serii na innej maszynie polega na sprawdzeniu wpisów, końcowych sald i podpisów zapisanych w materiale z Moon.

W katalogu głównym repozytorium, w środowisku Pythona z zależnościami modułu, wykonaj:

```sh
python -m transakcje.recount_b walidacja/moon/B/cases.jsonl.gz
python -m transakcje.verify_b_snapshots walidacja/moon/B
```

Wdrożona paczka ma SHA-256 `7e8b45ef5af3af94d1c8d649a73b6bfa3f7f9e4115f7cc9b539b9c24a2e9e5b4`. [Dokładna wersja ZIP](https://github.com/DonkeyJJLove/meta-bom-ai-transactions/raw/d60bf79310462b7a68567e2e47a53f6fb9ead4df/pakiety/Meta_BOM_AI_autoryzacja_transakcji.zip) · [Zbiorczy wynik z hosta](moon-evidence.json) · [Wyniki 30 spraw](B/summary.json) · [Instrukcja operatora](../../transakcje/STANOWISKO.md)
