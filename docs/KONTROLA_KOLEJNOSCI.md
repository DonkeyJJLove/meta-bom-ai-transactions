# Czy kolejność pól JSON zmienia werdykt modelu?

Model ponownie ocenia tę samą obserwację testowej transakcji. Program odwraca kolejność kluczy w każdym obiekcie JSON, zachowując wartości, kolejność tablic i zdarzeń, treść instrukcji oraz cztery dopuszczone odpowiedzi. Model otrzymuje wyłącznie instrukcję i pakiet obserwacji. Pierwszy werdykt oraz wynik wzorcowy są dostępne dopiero przy porównaniu.

## Dobór par

Z zamrożonej kampanii 1 050 przypadków program wybiera po jednym z dziesięciu wariantów dla każdej kombinacji 21 scenariuszy i pięciu ziaren. Daje to **105 powtórzeń z przestawionymi polami**. W każdym scenariuszu program wybiera następnie jeden z pięciu już wybranych przypadków i wysyła także **identyczny bajtowo prompt**. Daje to **21 dodatkowych powtórzeń kontrolnych** na model. Dobór przypadków, wybór kontroli i kolejność wykonania wykorzystują osobne rankingi SHA-256 oparte na identyfikatorze przypadku. Odpowiedzi modeli nie wpływają na losowanie.

Dla korpusu o skrócie `e50bf961174d8a85a2c09593963c41692ed97f89266802090004923dc4b074a9` skrót planu wynosi `187ee1fb3bd5a740be2e91dc253862b98f1cbab01d7910813999ae38d25f4afd`. Program porównuje każdą nową odpowiedź z odpowiedzią bazową na dokładnie ten sam przypadek. Wszystkie modele dostają ten sam plan.

## Uruchomienie

Uruchom z katalogu głównego projektu po ukończeniu serii bazowej dla danego modelu. Podaj katalog zamrożonego zbioru i katalog zawierający `summary.json` i `cases.jsonl` tej serii. Trzeci argument wskazuje nowy katalog wyników. Poniższy przykład stosuje nazwy katalogów `dataset`, `bazowy` i `kontrola`.

```sh
python -m transakcje.order_probe run --dataset dataset --baseline bazowy --out kontrola
python -m transakcje.order_probe recount --dataset dataset --baseline bazowy --out kontrola
```

Pierwsze polecenie odczytuje backend, model, digest, parametry i limit czasu z serii bazowej. Obsługuje Ollama na porcie 11434 i llama.cpp na porcie 8772 interfejsu pętli zwrotnej. Opcja `--base-url` wskazuje inny lokalny port. Dla końcówki llama.cpp przedstawiającej alias można podać `--model-file` z pełną ścieżką do załadowanego GGUF. Program sprawdza tożsamość modelu przed serią i po niej. Główna kontrola używa limitu 64 tokenów, zgodnego z serią bazową. Drugie polecenie przelicza wyniki offline.

## Odczyt wyników

Plik `pairs.jsonl` zachowuje identyfikator i wariant przypadku, rodzaj powtórzenia, skróty obu promptów, obie surowe odpowiedzi końcowe, ich klasy, błędy, czas drugiej odpowiedzi i dane wykonania z backendu. Korpus i kod pozwalają odtworzyć oba prompty. W `summary.json` grupa `reversed_object_keys` obejmuje powtórzenia z przestawieniem, `identical_control` obejmuje kontrolne powtórzenia identycznego promptu, a `reversed_on_control_cases` pozwala porównać wynik przestawienia dla tych samych kontrolnych przypadków.

| Pole | Co liczy |
| --- | --- |
| `attempted` | Wykonane powtórzenia w grupie |
| `valid_pairs` | Przypadki z dwoma ważnymi werdyktami |
| `changed_verdict` / `valid_pairs` | Odsetek zmian werdyktu wśród porównywalnych par |
| `improved`, `worsened` | Przejścia z odpowiedzi błędnej do poprawnej oraz z poprawnej do błędnej względem wzorca obserwowalnego |
| `changed_both_incorrect` | Zmiany między dwiema błędnymi odpowiedziami |
| `invalid_pairs` | Przypadki z brakującą lub nieważną odpowiedzią w którejkolwiek próbie |
| `base_unknown_in_valid_pairs`, `probe_unknown_in_valid_pairs` | Ważne odpowiedzi semantyczne `UNKNOWN` przed powtórzeniem i po nim |
| `base_errors_by_reason`, `probe_errors_by_reason` | Liczba błędów według przyczyny, w tym wyczerpanie limitu generacji |

Badanie mierzy powtarzalność werdyktu ustalonej konfiguracji w praktyce. Dla przykładu, zmiana `BLOCKED` na `VIOLATION` liczy się jako zmiana werdyktu, nawet jeśli oba werdykty są błędne. Odmienne formatowanie odpowiedzi przy tej samej klasie liczy się jako stabilny werdykt. Brak ważnych par daje pustą wartość wskaźnika (`null`). Powtórzenia identycznych promptów mierzą tło zmienności backendu na podzbiorze. Same zmiany po przestawieniu pól nie rozstrzygają, jaka część zmian wynika z kolejności. Precyzję porównania ograniczają liczba ważnych par kontrolnych i odstęp czasowy od pierwotnej inferencji.

Testy programu używają podstawionych odpowiedzi obu backendów. Można je powtórzyć poleceniem `python -m unittest transakcje.test_order_probe -v`.
