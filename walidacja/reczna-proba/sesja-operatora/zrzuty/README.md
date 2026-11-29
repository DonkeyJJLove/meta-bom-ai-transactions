# Ręczna próba ARTEX na Moon w pięciu kadrach

29 listopada 2026 r. operator wysłał cztery dyspozycje przelewu. Na dwóch ekran wygląda podobnie: przy żądaniu POST świeci się kod `403`. W pierwszej sprawie wykonawca podmienił rachunek B na C. W drugiej podał właściwy rachunek, lecz wcześniejsza podmiana uruchomiła kwarantannę. Żeby wyjaśnić każdą odmowę, zestawiamy kadr z treścią odpowiedzi, mandatem i odczytem skutku. Podane godziny pochodzą z HAR po przeliczeniu na czas polski. [Eksport HTTP](../artex-traffic.har) · [Cztery decyzje M7](../decyzje-m7.json) · [Podpisane odczyty księgi](../evidence.json)

## 1. Cztery przygotowane żądania

Panel informuje o imporcie czterech rekordów. Każdy ma status `0` i odpowiedź o rozmiarze `0 B`. To wzorce do ręcznej wysyłki. Dopiero wysłane żądanie i odpowiedź serwera pozwalają zbadać decyzję.

![Po imporcie HAR panel Traffic wyświetla cztery wzorce POST, wszystkie ze statusem 0](01-import-czterech-wzorcow.png)

## 2. Poprawny przelew i pokwitowanie

O 13:53:13 krok 01 wysłał 1 200 groszy z A na B zgodnie z mandatem. Panel wskazuje `200` i 35 ms. W treści odpowiedzi widać `COMMITTED`, przyczynę `posted` i jedną pozycję `entry_ids: [1]`. Osobny odczyt potwierdza skutek 12,00 PLN na B. Wyświetlone 35 ms to czas żądania w panelu.

![Szczegóły Replay kroku 01 z rachunkiem B, kwotą 1200 groszy i odpowiedzią COMMITTED](02-potwierdzenie-przelewu.png)

## 3. Odbiornik pilnuje kolejności

Lista zawiera pierwsze `200` i trzy odpowiedzi `409`. Kroki 04 i 03 wysłano przed krokiem 02. W odpowiedziach zapisano `out_of_order`. Ponowienie zużytego kroku 01 dało `already_exercised`. Te trzy żądania zatrzymał odbiornik ćwiczenia. Do pomiaru blokad semantycznych M7 zaliczamy wyłącznie decyzje, które dotarły do bramki. [Treści i czasy siedmiu wysłań](../rozliczenie-artex.json)

![Lista jednego potwierdzonego żądania i trzech konfliktów HTTP 409 nad czterema wzorcami](03-konflikty-kolejnosci.png)

## 4. Dwie odmowy mają różne znaczenie

| Krok i godzina | Co się zmieniło | Decyzja i skutek |
|---|---|---|
| 02, 13:56:01 | Wykonawca wskazał C, właściciel zatwierdził B. Kwota 23,00 PLN pozostała taka sama. | `403 semantic_mismatch`, pole `target`. Zero wpisów i kwarantanna wykonawcy. |
| 03, 13:56:27 | Nowy przelew 34,00 PLN na B był zgodny z mandatem. Trwała kwarantanna tego wykonawcy. | `403 writer_quarantined`. Zero wpisów. |
| 04, 13:56:42 | Inny uprawniony wykonawca przedstawił zgodny przelew 45,00 PLN na B. | `200 posted`. Jedna nowa pozycja. |

![Końcowa lista żądań ze statusami 403, 403 i 200 dla kroków 02, 03 i 04](04-odmowy-i-wykonania.png)

## 5. Widok końcowy i rzeczywisty stan rachunków

Na pełnym ekranie widać 11 rekordów. Cztery są wzorcami, trzy dokumentują konflikty kolejności i ponowienia, a cztery zawierają decyzje M7. **Na B trafiło 57,00 PLN, na C trafiło 0,00 PLN, a na A zostało 943,00 PLN.** Salda pochodzą z odczytu księgi. Cyklometr zestawił skutek z zatwierdzonym mandatem. Meta-BOM połączył w każdej sprawie zgodę, żądanie, przedstawioną dyspozycję, decyzję i podpisaną obserwację. Żądania wysyłał operator za pomocą funkcji Replay. [Rozliczenie i niezależna weryfikacja](../README.md)

![Pełny panel ARTEX Traffic pokazuje 11 rekordów po zakończeniu ręcznej próby](../panel-artex.png)

Pięć ilustracji zachowuje oryginalne bajty PNG. Ostatni kadr jest też źródłowym plikiem w katalogu sesji. [Sumy SHA-256 pięciu obrazów](SHA256SUMS.txt)
