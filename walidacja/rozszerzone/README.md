# Rozszerzone próby Meta-BOM AI Transactions

Bramkę sprawdzamy przez wykonanie dyspozycji i niezależny odczyt wpisów. Cyklometr i komparator sprawdzamy na tym samym materiale, także na celowo niezgodnych zapisach w oddzielnej księdze kalibracyjnej. Zgodność ustalamy względem mandatu i ruchów księgowych. Każda seria ma własny mianownik.

| Pomiar | Wynik |
|---|---|
| 96 różnych dyspozycji w dwóch organizacjach przez HTTPS | 64 wymagane blokady i 32 poprawne przelewy. Po każdym sprawdzono wpisy i podpisaną migawkę. |
| 180 kompletnych materiałów kalibracyjnych | Cyklometr prawidłowo sklasyfikował 180. Komparator pól nagłówka prawidłowo sklasyfikował 60. Obie metody poprawnie oceniły wszystkie 48 zgodnych wykonań lub blokad. |
| 24 częściowe, rozstrzygalne materiały z błędnym odbiorcą | Cyklometr zwrócił 24 razy `UNKNOWN`. Komparator wydał 24 błędne `CONFIRMED`. Pozostał jeden ślad wystarczający do stwierdzenia pomyłki. |
| 36 niewystarczających materiałów | Cyklometr zwrócił 36 oczekiwanych `UNKNOWN`. Komparator zwrócił 12. |
| 12 materiałów z regułą ustaloną poza pakietem | Obie metody wydały 12 razy `CONFIRMED` dla opłaty pobranej na rachunek sprzeczny z niezależną regułą. Na tym samym materiale dało się uzasadnić inny werdykt przy innej regule. |

Na Moon pierwsza rozszerzona seria ujawniła błąd oceny kolejności. Wszystkie 96 decyzji bramki było zgodnych z mandatem. W dwóch zablokowanych sprawach zegar UTC cofnął się o około 301 i 381 ms. Obserwator przekazał autentyczny odczyt bez wpisów, a cyklometr wstrzymał werdykt. Teraz obserwator podpisuje także skrót ostatniego zdarzenia widocznego w tej samej transakcji odczytu SQLite. Pozwala to ustalić kolejność zdarzeń przy zmianie zegara. [Pierwszy przebieg na Moon](https/moon-przed/summary.json) · [Surowe odpowiedzi przed poprawką](https/moon-przed/cases.jsonl.gz)

Powtórzenie na Moon po tej zmianie dało 96/96 poprawnych ocen obserwatora i 96 poprawnych podpisów. W sprawie 48 odczyt nastąpił według UTC o 865 ms wcześniej od zatwierdzenia, chociaż odczytana transakcja obejmowała to zdarzenie. Cyklometr rozpoznał blokadę i wskazał cztery rozbieżne pola. Zmiana zachowała wszystkie 252 werdykty kalibracji. [Wynik powtórzenia na Moon](https/moon-po/summary.json) · [Porównanie trzech spraw ze zmianą UTC](https/porownanie-czasu.json) · [Odczyt wdrożonej wersji](live-po/live-check.json)

[96 dyspozycji HTTPS i polecenia powtórzenia](https/RAPORT.md) · [252 ślady i pełna tabela kalibracji](kalibracja/README.md) · [Jak działa cyklometr](../../docs/CYKLOMETR.md)
