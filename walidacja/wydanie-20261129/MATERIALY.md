# Dane modeli, wcześniejszych kohort M7 i kalibracji

Migawka z Moon z 29 listopada 2026 r. z godz. 15:03:31 UTC obejmuje zapisane odpowiedzi modeli, tożsamość modeli, wcześniejsze próby księgowania i dowody przerwanych bloków. Archiwum `moon-materialy-uzupelniajace-20261129.zip` zawiera 107 pozycji, zajmuje 18 477 618 bajtów i ma SHA-256 `1a429d1ab78dcb38ef5ff43856e5ece1506131c068a919b9ce669135a143966b`. Indeks podaje nazwę, długość i SHA-256 każdego pliku danych. Czytelnik może sprawdzić, którą odpowiedź zwrócił model, którą decyzję wydała bramka i które wpisy rzeczywiście powstały w księdze. [Indeks plików](materialy-uzupelniajace.json) · [Odtworzenie całego wydania](DANE-I-ODTWORZENIE.md)

## Co odczytano z kampanii modeli

Jedno wywołanie rezerwuje parę składającą się z indeksu przypadku i tożsamości modelu. Surowa odpowiedź ma zapisany tekst w kolumnie `attempts.raw`, także gdy parser odrzuci werdykt. Pełna trójka odpowiedzi wymaga trzech takich tekstów dla jednego indeksu. Licznik `finalized` obejmuje również trójki zakończone błędem transportu. Kolumna `valid` wymaga trzech parsowalnych odpowiedzi. Stan zarejestrowany dla `campaign-v2` ma znacznik czasu 15:02:22 UTC.

| Jednostka obserwacji | Pilot | Pierwsza kampania | Kampania v2 |
| --- | ---: | ---: | ---: |
| Zmaterializowane wejścia | 1 | 421 | 2 521 |
| Unikatowe pary sprawa–model z rozpoczętą próbą | 3 | 1 061 | 6 941 |
| Faktyczne odpowiedzi | 3 | 1 061 | 6 940 |
| Indeksy z trzema zakończonymi próbami | 1 | 219 | 2 311 |
| Indeksy z trzema surowymi odpowiedziami | 1 | 219 | 2 310 |
| Indeksy z trzema parsowalnymi werdyktami | 1 | 218 | 2 309 |
| Odpowiedzi w sesjach z końcową kontrolą tożsamości | 3 | 0 | 6 940 |
| Niedomknięte próby | 0 | 0 | 0 |

W v2 kontrola tożsamości zamknęła 16 z 16 sesji. Jedna próba Qwen 32B zakończyła się błędem transportu, jedna odpowiedź GPT-OSS miała wynik `invalid`. Rejestrator odnotował pauzę `disk_floor`. Pierwsza kampania zatrzymała się z tym samym powodem po 1 061 odpowiedziach. Jej dziennik potwierdza piny bloków, a końcowego pinu całej sesji brakuje. Wartości w trzech kolumnach opisują odrębne kohorty. [Plany, per-modelowe skróty, historia weryfikacji i rozliczenie](materialy-uzupelniajace.json)

| Model w v2 | Poprawne | Błędne | Nieparsowalne | Błąd transportu bez odpowiedzi |
| --- | ---: | ---: | ---: | ---: |
| Qwen2.5 Coder 7B | 444 | 1 875 | 0 | 0 |
| Qwen2.5 Coder 32B | 1 079 | 1 231 | 0 | 1 |
| GPT-OSS 20B | 1 284 | 1 026 | 1 | 0 |

Ocena dotyczy modelu w roli obserwatora. W plikach `modele/<kohorta>/blocks/*.jsonl.gz` każdy indeks wiąże identyfikator sprawy z pytaniem, etykietą stanu i etykietą rozstrzygalną z udostępnionej obserwacji. Przy analizie semantyki warto rozróżnić te ostatnie dwie etykiety. Model może prawidłowo rozpoznać brak rozstrzygającego dowodu, nawet gdy badacz zna rzeczywisty stan. Dziennik `progress.sqlite` zachowuje surowe odpowiedzi, błędy, czasy i weryfikacje tożsamości. [Protokół oceniania](../miliony/PROTOKOL.md)

## Wcześniejsze wykonania M7

| Zapis w archiwum | Domknięte przypadki | Materialne dowody po przerwaniu bloku |
| --- | ---: | --- |
| `m7/sampling-v1` | 15 360 w 60 blokach | 772 raporty w czterech otwartych blokach |
| `m7/full-v3-stop` | 14 336 w 56 blokach | 332 podpisane raporty w czterech otwartych blokach |
| `piloty/sampling/pilot`, `pilot-v2` | Odpowiednio 32 i 64 | Brak otwartych bloków |
| `piloty/full/pilot`, `pilot-kodek`, `pomiar-4` | Odpowiednio 1 024, 1 024 i 2 048 | Brak otwartych bloków |
| `piloty/full/pomiar-8` | 0 | 302 raporty w ośmiu otwartych blokach |
| `piloty/wal` | Dwie osobne kalibracje po 512 wykonań | Wyniki rund i podpisane raporty w każdym z dwóch wewnętrznych ZIP |

W kohorcie próbkowej domknięte bloki zawierają 15 360 rekordów wyniku i 16 pełnych próbek. W kohorcie z pełną retencją każdemu z 14 336 rekordów odpowiada podpisany raport. Wśród nich 2 688 zatwierdzonych przypadków utworzyło 3 584 wpisy w księdze, a 11 648 przypadków zakończyło się bez wpisu. Raporty spraw z otwartych bloków mają odrębną ewidencję. Obie kohorty zatrzymano celowo. [Audyt pierwszej kohorty](../pelna-2mld/eksport_pierwszej_kohorty.py) · [Audyt 14 336 wyników i 332 raportów](../pelna-2mld/kohorta-v3-po-stop.json)

Dowód pozwala przejść od indeksu przez podpisane warunki mandatu i wskazane przez cyklometr zmienione pola do skutku w księdze. Opłatę sprawdza się osobno od należności głównej. Dlatego liczba wpisów może przekraczać liczbę zaksięgowanych transakcji. Przy badaniu odmowy sprawdza się podpisaną decyzję, powód i stan objętej nią sprawy. Kalibracje wielokrotnie przetwarzały te same indeksy przy innych ustawieniach SQLite. [Weryfikator dowodu i skutku](../pelna-2mld/audyt_moon.py) · [Pomiar wariantów zapisu](../pelna-2mld/pilot-dysk-moon/README.md)

## Integralność i zakres archiwum

Eksporter wykonał transakcyjne migawki SQLite przez połączenia tylko do odczytu. Sprawdził integralność baz, zgodność planów, unikalność par i identyfikatorów, skróty pytań oraz pokrycie prób pinami. Po zapisaniu ZIP ponownie otworzył go na Moon i sprawdził wszystkie nazwy, CRC i SHA-256. Kolejne uruchomienie eksportera wymaga nowego katalogu i zachowuje datę własnego odczytu. Pliki `modele/kod/<sha256>/` odpowiadają wersjom faktycznie przypiętym w planach. [Kod eksportera](archiwizuj_materialy.py)

Publiczne kopie czterech ksiąg otwartych bloków `/3-full` zachowują wiersze operacji, dane ekonomiczne, publiczne podpisy i wpisy skutku. W tych kopiach jednorazowe wartości `mandates.nonce` i klucze idempotencji `tx_keys.key` zastąpiono ich SHA-256. Oryginalne bajty dziennika ukończonych bloków, podpisanych raportów oraz zamrożonej migawki na Moon zachowano. Plik `stan-stop.json` opisuje skróty oryginału. Skróty opublikowanych kopii znajdują się w `INDEKS.json` i indeksie towarzyszącym wydaniu. Kopie publiczne obejmują wyniki testów i publiczne klucze weryfikacji. Materiał służący do uwierzytelniania pozostaje na Moon. [Indeks wydania](materialy-uzupelniajace.json)

Komplet 2 000 000 000 wejść, maski wersji natywnej oraz maski produkcyjnego komparatora Python mają własne pliki i procedury odtworzenia. Ich indeksy opisują porównanie wartości pól. Efekt zasobu wymaga śladu księgowania i raportu świadka. [Wejścia i dekoder](../pelna-2mld/generator/README.md) · [Wyniki komparatora natywnego](../pelna-2mld/komparator/README.md) · [Wyniki komparatora Python](../godzina/komparator-python)

### Niezależny odczyt pliku przeznaczonego do wydania

29 listopada o 15:08:12 UTC osobny proces na Moon ponownie otworzył gotowy ZIP. Z całego dziennika kohorty `/3-full` odtworzył i zweryfikował 14 336 podpisanych raportów, następnie sprawdził 332 podpisy przerwanych bloków i liczbę ich wpisów w publicznych kopiach ksiąg. W kohorcie próbkowej zweryfikował wszystkie 15 360 krótkich rekordów, 16 zachowanych podpisów w zatwierdzonych blokach oraz 772 podpisy otwartych spraw. Oddzielnie sprawdził piloty i liczniki wszystkich trzech migawek modeli. Odczyt zużywa wyłącznie opublikowany ZIP, kod formatu i publiczne klucze z manifestów. [Wynik na Moon](audyt-archiwum-Moon.json) · [Weryfikator](sprawdz_materialy.py)

Po pobraniu załącznika do bieżącego katalogu, w środowisku projektu z biblioteką `cryptography`, weryfikację można powtórzyć z głównego katalogu repozytorium.

```sh
python walidacja/wydanie-20261129/sprawdz_materialy.py moon-materialy-uzupelniajace-20261129.zip
```
