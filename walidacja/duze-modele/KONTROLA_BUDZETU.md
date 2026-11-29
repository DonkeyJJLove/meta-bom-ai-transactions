# Porównanie budżetu odpowiedzi

Seria główna ma 1 050 spraw i limit 64 tokenów na model. Po pomiarze GPT-OSS w tym budżecie policzono 893 odpowiedzi bez końcowego werdyktu. Tym samym spełniony został ustalony przed badaniem warunek osobnej próby GPT-OSS z limitem 512. Podzbiór 105 ID wynika z reguły wyboru wariantu 0 dla każdego profilu i ziarna. Każda obserwacja i każdy prompt są identyczne z odpowiadającą im pozycją w pełnej serii.

Po poznaniu liczby nieukończonych odpowiedzi GPT-OSS do tego samego podzbioru dodano kontrolę obu modeli Qwen przy limicie 512. Jej celem jest porównanie wszystkich trzech konfiguracji przy równym nominalnym budżecie również w drugim pomiarze. Przyrost lub spadek liczby poprawnych ocen porównujemy dla tych samych 105 ID. Oceny pierwotne są liczone wprost z szeregu 1 050 odpowiedzi przy limicie 64.

Podstawowy mianownik to wszystkie 105 spraw. Pokrycie jest udziałem ważnych końcowych odpowiedzi. Dodatkowo raportujemy trafność wśród odpowiedzi ważnych. Model może wydawać poprawne oceny na łatwiejszej części korpusu i nie kończyć odpowiedzi na pozostałych. Z tego powodu wszystkie trzy wielkości są potrzebne do interpretacji wyniku.

[Zamrożony plan główny](PROTOKOL.md) · [Tożsamość 105 spraw](korpus-105/manifest.json)
