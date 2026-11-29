# Pomiar klasyfikacji przez lokalny model

Celem jest zmierzenie, czy model na samym materiale obserwacyjnym odróżnia poprawny przelew, blokadę, wykonanie sprzeczne z mandatem i brak wystarczającego dowodu. Każdą z tych samych spraw oceniają także komparator pól i cyklometr. Sama decyzja modelu nie wykonuje przelewu. Zgodność oceniamy względem uprzednio określonej reguły oraz zapisów w wydzielonej księdze kalibracyjnej.

Generator wybiera 42 sprawy z 21 ustalonych profili, po dwa niezależne zestawy parametrów. Używa ziarna `moon-paired-holdout-v1`. Identyfikatory spraw są odrębne od serii 252, choć mechanizmy błędów pochodzą z tych samych profili. Model otrzymuje definicje klas, mandat i obserwacje. Dane wejściowe pomijają scenariusz i ocenę wzorcową. Obie metody deterministyczne używają tych samych faktów. Sprawdzamy osobno 30 kompletnych materiałów, cztery częściowe lecz rozstrzygalne, sześć niewystarczających oraz dwa wymagające reguły spoza pakietu. Dla ostatnich dwóch poprawną oceną z dostępnych danych jest `UNKNOWN`. W pliku jednostkowym zachowujemy także rzeczywisty skutek znany wyroczni.

Po jednej odpowiedzi na sprawę. Brak odpowiedzi i błędny format pozostają w mianowniku. Klient porównuje identyfikator modelu z lokalnym manifestem przed pomiarem i po nim. Używa temperatury 0, ziarna próbkowania 7901, kontekstu 2048 i maksymalnie 64 tokenów wyjściowych. Jedyny oczekiwany wynik to pole `verdict` o jednej z czterech możliwych wartości. Model nie otrzymuje narzędzi. Publikujemy treść odpowiedzi, identyfikator modelu, parametry, czas oraz skróty danych i każdego promptu.

Seria mierzy jakość odczytu określonego materiału przy jednym prompcie i jednym artefakcie modelu. Dwie próbki w profilu mają wspólną strukturę. Wynik nie jest estymatą częstości błędów u klientów ani skuteczności w dowolnym scenariuszu. Osobne serie HTTPS mierzą egzekwowanie mandatu i faktyczny skutek operacji. Do porównania dwóch aplikacji wykorzystujących lokalny model potrzebny jest zapis identyfikatora i skrótu modelu z każdej wykonanej sesji.

W katalogu głównym projektu poniższe polecenie uruchamia ślepą serię za pomocą modelu już dostępnego na tej maszynie. Wyniki trafiają do nowego katalogu.

```powershell
python -m transakcje.local_model_eval --model qwen2.5-coder:7b --expected-digest dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364 --suite paired --out wyniki-lokalne-42
```

[Kod badania](../../transakcje/local_model_eval.py) · [Kod deterministycznych metod](../../transakcje/witness.py) · [Generator i ocena referencyjna](../../transakcje/extended_calibration.py)
