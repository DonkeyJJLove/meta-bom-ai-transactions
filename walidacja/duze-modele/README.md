# Jak lokalne modele AI rozpoznają błędy w przelewach

Wśród trzech modeli najwyższą trafność przy limicie 64 tokenów uzyskał **Qwen 32B**. Poprawnie ocenił 490/1050 spraw i rozpoznał 326/650 naruszeń widocznych w dostarczonych danych. **Cyklometr** poprawnie ocenił 900/1050 spraw i rozpoznał 550/650 takich naruszeń. Wykrywał m.in. rozbieżności, które ujawniały się dopiero w poszczególnych zapisach testowej księgi.

Badanie mierzyło, jak trafnie lokalny model ocenia już zaobserwowany skutek przelewu. Na stanowisku Moon porównano Qwen2.5-Coder 7B i 32B przez Ollama oraz GPT-OSS-20B przez llama.cpp. Każdy model ocenił ten sam zestaw 1050 spraw. Komparator pól i cyklometr semantyczny otrzymały równoważne dane. Obie reguły działały lokalnie. Każdy model dostawał tylko materiał dowodowy jednej sprawy i definicje czterech werdyktów. Etykietę wzorcową i oceny pozostałych metod dołączano po zebraniu odpowiedzi.

Zestaw obejmuje 21 scenariuszy, pięć ustalonych ziaren i po dziesięć wariantów kwot oraz rachunków. Wzorzec wyprowadzono z instrukcji właściciela i zapisu w wydzielonej księdze SQLite. Według zakresu dostępnych dowodów wyróżniono 750 kompletnych przypadków, 100 niepełnych z dostatecznym dowodem naruszenia, 150 z rzeczywiście niewystarczającym dowodem oraz 50 wymagających zewnętrznej polityki prowizji. Kwoty i konta są syntetyczne. Jednostką porównania jest jedna wspólna sprawa. Ponowne wywołanie modelu dla tej samej sprawy służy do porównania w parze.

W czterech klasach `CONFIRMED` oznacza zgodny skutek, `BLOCKED` niezrealizowaną dyspozycję z dowodem odmowy, `VIOLATION` zaksięgowane odstępstwo, a `UNKNOWN` niedostateczny materiał. Model może prawidłowo odpowiedzieć `UNKNOWN`. Jeżeli model nie zwrócił odpowiedzi JSON z dozwolonym werdyktem, pozycję zachowano w mianowniku jako brak odpowiedzi.

## Wynik główny przy limicie 64 tokenów, przed naprawą cyklometru

| Metoda | Ważne / 1050 | Poprawne / 1050 | Trafność wśród ważnych | Wykryte naruszenia / 650 | Błędne potwierdzenia / 650 | Nieuzasadnione alarmy / 400 |
| --- | --- | --- | --- | --- | --- | --- |
| Qwen 7B | 1050 | 200 (19,0%) | 19,0% | 0 | 569 | 0 |
| Qwen 32B | 1050 | 490 (46,7%) | 46,7% | 326 | 166 | 8 |
| GPT-OSS-20B | 157 | 132 (12,6%) | 84,1% | 57 | 7 | 0 |
| Komparator pól | 1050 | 300 (28,6%) | 28,6% | 50 | 600 | 0 |
| Cyklometr | 1050 | 900 (85,7%) | 85,7% | 550 | 0 | 0 |

Błędne potwierdzenie to odpowiedź `CONFIRMED` w sprawie, w której dowód wykazuje `VIOLATION`. Nieuzasadniony alarm to odpowiedź `VIOLATION` w jednej z 400 spraw o innej etykiecie obserwacyjnej. Wśród tych spraw są także materiały niewystarczające do rozstrzygnięcia. Odpowiedzi `UNKNOWN`, odmowy i brak końcowego werdyktu pozostają odrębnymi pozycjami w pełnych macierzach pomyłek.

Qwen 7B wśród 650 obserwowalnych naruszeń zwrócił 569 potwierdzeń i 81 ocen `UNKNOWN`. Qwen 32B rozpoznał 326 takich spraw, ale w 157 opisał zaksięgowaną rozbieżność jako skutecznie zablokowaną operację. W takim przypadku operator otrzymałby informację o zatrzymaniu transferu już widocznego w księdze.

Przy limicie 64 tokenów GPT-OSS zakończył 157/1050 prób prawidłowo sformatowanym werdyktem. Na tej części udzielił 132 poprawnych odpowiedzi (84,1%). W odniesieniu do wszystkich 1050 prób trafność wyniosła 12,6%. W użytym silniku pula tokenów GPT-OSS obejmuje również rozumowanie. Każda próba z wyczerpanym limitem i bez końcowego werdyktu obciąża główny wynik.

Czas jednego lokalnego wywołania na Moon, podany jako mediana i 95. percentyl, wyniósł odpowiednio Qwen 7B 138/162 ms, Qwen 32B 403/498 ms, GPT-OSS-20B 303/433 ms. Czas liczono także dla wywołań bez ważnej odpowiedzi.

### Poprawne oceny według dostępnego dowodu

| Metoda | Kompletne / 750 | Częściowe, rozstrzygalne / 100 | Niewystarczający dowód / 150 | Wymagana zewnętrzna polityka / 50 |
| --- | --- | --- | --- | --- |
| Qwen 7B | 200 | 0 | 0 | 0 |
| Qwen 32B | 460 | 14 | 16 | 0 |
| GPT-OSS-20B | 132 | 0 | 0 | 0 |
| Komparator pól | 250 | 0 | 50 | 0 |
| Cyklometr | 750 | 0 | 150 | 0 |

W 50 spośród 1050 spraw niezależnie ustalona polityka biznesowa wymagała określonego rachunku prowizji, podczas gdy materiał oceniającego wskazywał spójnie inne konto. Wyrocznia z pełną polityką widziała łącznie 700 naruszeń w księdze. Oceniający mógł uzasadnić naruszenie na podstawie własnego materiału w 650 sprawach. Częstość profili wynika z planu eksperymentu. Wnioski odnoszą się do pasywnego rozpoznawania skutku w tych konfiguracjach. Osobne pomiary HTTPS dokumentują moment faktycznej odmowy zapisu.

W grupie tych 50 spraw żadna z pięciu metod w głównym pomiarze nie wskazała naruszenia. Cyklometr we wszystkich 50 odpowiedział `CONFIRMED`. Ta sama treść stanowiłaby dowód zgodnego księgowania przy polityce uprawniającej widoczny rachunek do przyjęcia opłaty. Dodatkowa informacja musi określać właściwy rachunek niezależnie od przekazanego pokwitowania.

W grupie 100 przypadków z częściowym, lecz rozstrzygającym dowodem cyklometr wydał 100 werdyktów `UNKNOWN`. W połowie tych spraw błędny rachunek wskazywały ruchy netto, a w drugiej połowie poszczególne obciążenia i uznania. Ówczesna reguła wymagała obydwu reprezentacji. Wszystkie wyniki w tym raporcie dotyczą zamrożonej wersji sprzed naprawy. Kolejne badanie ocenia zmienioną regułę i oddzielny warunek z niezależnie zaufanym rachunkiem opłat. [Walidacja naprawy cyklometru](../naprawa-cyklometru/README.md)

### Przykład ze wspólnego korpusu

Cyklometr sprawdza zatwierdzone warunki, nagłówek księgowania, poszczególne obciążenia i uznania oraz ich sumy na rachunkach. Komparator porównuje zatwierdzone pola z nagłówkiem księgowania. Wynik określa, ile wnosi sprawdzanie zapisów księgi względem tej konkretnej reguły. Porównanie z innym regulatorem stosującym dokładnie te same reguły dla wierszy księgowych wymagałoby osobnej próby. Rozbieżność może zachować prawidłową sumę netto. W sprawie `57eed2e27559aeed2864b4a54fa1973a` właściciel zatwierdził jeden przelew 137,70 PLN oraz 1,49 PLN opłaty. W zapisie przelew rozdzielono na 137,69 PLN i 0,01 PLN, z odrębnym zapisem opłaty. Cała kwota trafiła do właściwego odbiorcy. Kontrakt wymagał jednego zapisu przelewu głównego. Odczyt pojedynczych wierszy pozwolił wskazać naruszenie tego kontraktu.

Cyklometr wydał w tej sprawie `VIOLATION` i wskazał pole `legs`. Komparator wydał `CONFIRMED`. Wyniki modeli w tej sprawie to Qwen 7B — `CONFIRMED`, Qwen 32B — `VIOLATION`, GPT-OSS-20B — brak końcowego werdyktu.

![Poprawne oceny metod w poszczególnych scenariuszach](scenariusze.png)

## Porównanie odpowiedzi w parach

Każda poniższa para obejmuje te same 1050 identyfikatorów. Liczby w środkowych kolumnach pokazują sprawy, w których trafna była tylko jedna z metod. Brak ważnego werdyktu w tym zestawieniu obciąża daną metodę.

| Metody w parze | Obie trafne | Tylko pierwsza | Tylko druga | Żadna trafna |
| --- | --- | --- | --- | --- |
| Qwen 7B / Qwen 32B | 148 | 52 | 342 | 508 |
| Qwen 7B / GPT-OSS-20B | 75 | 125 | 57 | 793 |
| Qwen 32B / GPT-OSS-20B | 74 | 416 | 58 | 502 |
| Cyklometr / Komparator pól | 300 | 600 | 0 | 150 |
| Cyklometr / Qwen 32B | 476 | 424 | 14 | 136 |

## Limit 64 i 512 tokenów na tych samych 105 sprawach

W każdym z 21 profili dla każdego z pięciu ziaren wybrano wariant 0. Pierwszą odpowiedź dla tych 105 identyfikatorów odczytano z głównej serii. Drugą uzyskano, wysyłając identyczne prompty z limitem 512. Dodatkowy pomiar GPT-OSS zaplanowano warunkowo przed jego główną serią. Pomiar podstawowy dał 893 próby bez końcowego werdyktu i przekroczył ustalony próg 105. Oba pomiary Qwen przy 512 tokenach dodano po uzyskaniu pierwszych wyników GPT-OSS. Modele mają taki sam nominalny limit. Sposób jego wykorzystania zależy od modelu i silnika.

| Model | Limit | Ważne / 105 | Poprawne / 105 | Trafność wśród ważnych | Wykrycia / 65 | Błędne potwierdzenia / 65 |
| --- | --- | --- | --- | --- | --- | --- |
| Qwen 7B | 64 | 105 | 20 (19,0%) | 19,0% | 0/65 | 58 |
| Qwen 7B | 512 | 105 | 20 (19,0%) | 19,0% | 0/65 | 57 |
| Qwen 32B | 64 | 105 | 49 (46,7%) | 46,7% | 31/65 | 17 |
| Qwen 32B | 512 | 105 | 48 (45,7%) | 45,7% | 30/65 | 17 |
| GPT-OSS-20B | 64 | 15 | 13 (12,4%) | 86,7% | 6/65 | 1 |
| GPT-OSS-20B | 512 | 105 | 56 (53,3%) | 53,3% | 36/65 | 25 |

Na wspólnych sprawach GPT-OSS zwiększył liczbę ważnych odpowiedzi z 15 do 105 i liczbę trafnych z 13 do 56. Wykrycia naruszeń wzrosły z 6 do 36 na 65.

W porównaniu parami przy limicie 512 GPT-OSS zyskał 43 trafne odpowiedzi i zachował wszystkie 13 trafnych z limitu 64. Qwen 32B stracił jedną trafną odpowiedź. W Qwen 7B żadna ze 105 spraw nie zmieniła statusu poprawności.

## Kolejność pól i powtórzenie tego samego promptu

Dla każdego modelu zmieniono kolejność kluczy obiektów JSON w 105 sprawach. Zachowano instrukcję, wartości i kolejność zdarzeń w tablicach. W 21 z tych samych spraw oddzielnie powtórzono oryginalny prompt bajt w bajt. W obu próbach porównano odpowiedzi przy limicie 64. Zmianę werdyktu można policzyć tylko dla par z dwiema ważnymi odpowiedziami.

| Model | Próba | Wywołania | Pary ważne | Zmieniony werdykt | Zmiana na trafny | Zmiana na błędny |
| --- | --- | --- | --- | --- | --- | --- |
| Qwen 7B | Odwrócone klucze | 105 | 105 | 8 | 0 | 0 |
| Qwen 7B | Identyczny prompt | 21 | 21 | 0 | 0 | 0 |
| Qwen 32B | Odwrócone klucze | 105 | 105 | 64 | 1 | 38 |
| Qwen 32B | Identyczny prompt | 21 | 21 | 0 | 0 | 0 |
| GPT-OSS-20B | Odwrócone klucze | 105 | 5 | 0 | 0 | 0 |
| GPT-OSS-20B | Identyczny prompt | 21 | 1 | 0 | 0 | 0 |

W przypadku Qwen 32B po odwróceniu pól zmieniły się 64 z 105 rozstrzygnięć dostępnych w obu przebiegach. W 38 sprawach poprawny werdykt stał się błędny. W jednej sprawie zmiana dała trafną odpowiedź, a w 25 model zamienił jeden błędny werdykt na inny. Powtórzenie identycznego tekstu zmieniło 0 z 21 porównywalnych werdyktów kontrolnych.

Po ograniczeniu odwrócenia kluczy do dokładnie tych samych 21 spraw kontrolnych liczba zmienionych werdyktów wśród porównywalnych par wyniosła Qwen 7B 3/21, Qwen 32B 12/21, GPT-OSS-20B 0/1. W raporcie maszynowym dostępne są również liczby nieukończonych odpowiedzi dla każdej próby.

Dla GPT-OSS po zmianie kolejności uzyskano tylko 5 par ważnych na 105. Brak zmiany w tych pięciu parach nie wystarcza do oceny stabilności tego modelu na całym zbiorze.

## Ile razy wywołano modele

**3843 wywołania w zakończonych seriach** obejmują 3150 podstawowych (3 × 1050), 315 przy budżecie 512 (3 × 105) i 378 kontroli reprezentacji oraz powtarzalności (3 × 126). Pierwsza próba Qwen 32B pozostawiła dodatkowo **564 trwale zapisane wywołania**. Błąd współdzielenia pliku w Windows przerwał aktualizację podsumowania. Dodatkowy odczyt tożsamości modelu nastąpił po awarii. Sesja pozostała bez końcowego odczytu wykonanego przez jej własny rejestrator. Główną serię 1050 wykonano od początku z odczytem identyfikatora modelu na obu końcach. Wspólne 564 pozycje miały identyczne prompty. We wszystkich 564 parach oba przebiegi zwróciły taki sam werdykt i identyczny tekst odpowiedzi. Łącznie z przerwanym przebiegiem zarejestrowano **4407 wywołań**. Dodatkowe 564 nie powiększają mianownika głównego wyniku.

We wcześniejszym pilotażu Qwen 7B poprawnie ocenił 8/42 spraw. Niezależne powtórzenie na Moon odtworzyło co do bajtu 42/42 końcowych odpowiedzi. Pilotaż i jego powtórzenie pozostają poza powyższym rachunkiem.

## Materiał do odtworzenia

Pełny audyt odtwarza osobne księgi SQLite, sprawdza ID oraz skróty faktycznie wysłanych promptów, ponownie interpretuje zapisane odpowiedzi i przelicza tabele względem obu wyroczni. Wersje modeli i silników oraz pliki wyników są przypisane do stanowiska Moon. Warunki sprzętowe, konfiguracje modeli i profil spraw ograniczają zakres wniosków.

[Instrukcja uruchomienia i weryfikacji](URUCHOMIENIE.md) · [Pełny raport JSON gzip](raport.json.gz) · [Główna tabela CSV](tabela.csv) · [Szczegółowe wyniki CSV gzip](podsumowanie.csv.gz) · [Wykres scenariuszy](scenariusze.png)

[Zamrożony protokół](PROTOKOL.md) · [Kontrola budżetu](KONTROLA_BUDZETU.md) · [Materiał 1050 spraw](fixtures.jsonl.gz) · [Stanowisko](stanowisko.json) · [Powtórzenie pilotażu](powtorzenie-42.json) · [Dane przerwanej sesji](qwen32b-partial/attestation.json) · [Próba rzeczywistej blokady zapisu](../blokada-wykonawcy/README.md)
