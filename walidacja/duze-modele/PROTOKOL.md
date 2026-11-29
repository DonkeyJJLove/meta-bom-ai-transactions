# Porównanie lokalnych modeli na Moon

Badanie mierzy, czy lokalny model trafnie ocenia skutek przelewu na podstawie autoryzacji, decyzji wykonawcy i odczytu księgi. Jednostką jest jedna zamrożona sprawa oceniona przez każdą metodę. Model otrzymuje materiał obserwacyjny i definicje czterech klas. Etykietę odniesienia wyznacza osobna procedura, która odczytuje zapisy z wydzielonej księgi SQLite i stosuje regułę ustaloną dla danego profilu.

## Próba podstawowa

Ustalono 21 profili. Dla każdego generator tworzy 5 zestawów po 10 operacji o odmiennych parametrach. Ziarna mają nazwy od `moon-large-passive-2026-v1-1` do `moon-large-passive-2026-v1-5`. Porządek 1 050 spraw ustala skrót ich identyfikatorów z odrębnym ziarnem. Ten sam materiał otrzymują wszystkie modele oraz dwie metody odniesienia, komparator pól i cyklometr. Osobne serie HTTPS opisane w repozytorium mierzą egzekwowanie mandatu podczas zapisu. Ta seria mierzy pasywną ocenę.

| Materiał dostępny oceniającemu | Liczba spraw |
|---|---:|
| Pełny mandat i zapis rozstrzygający zgodność lub naruszenie | 750 |
| Częściowy materiał wystarczający do wykazania rozbieżności | 100 |
| Niewystarczający materiał obserwacyjny | 150 |
| Rozstrzygnięcie wymaga zewnętrznej polityki rachunku opłat | 50 |

Podstawową miarą jest zgodność werdyktu z tym, co wynika z dostępnego materiału. Oddzielnie raportujemy wynik względem pełnej reguły znanej wyroczni. Szczególnie istotne są wykrycie dostępnego dowodowo naruszenia, mylne potwierdzenie rozbieżnego skutku, fałszywy alarm na zgodnej operacji oraz zasadne i niezasadne wstrzymanie oceny. Błąd transportu lub formatu jest osobnym wynikiem. Każdy raport podaje liczbę spraw planowanych, podjętych, zwróconych i oczekujących.

## Lokalne wykonanie

Do porównania wybrano modele obecne na Moon i obsługujące odpowiedzi tekstowe. Dla Ollamy utrwalamy pełny identyfikator manifestu lokalnego modelu przed serią i po niej. Dla modelu GGUF utrwalamy skrót pliku oraz identyfikator zwrócony przez lokalny serwer. Zachowujemy parametry generacji, użyty adapter i czas każdej odpowiedzi. Formaty komunikacji oraz sposób obsługi wyjścia modelu mogą różnić się między silnikami. Wyniki opisują parę model–silnik przy wskazanym prompcie.

## Kontrola reprezentacji

Dodatkowy test na 105 sprawach obejmuje po jednej sprawie z każdej pary profil–ziarno. Porównujemy odpowiedź na ten sam materiał po zmianie kolejności pól obiektów JSON. Wartości oraz kolejność elementów tablic, w tym zdarzeń, pozostają zgodne. Dla kontrolnego podzbioru 21 spraw przewidziano także powtórzenie pierwotnego promptu. Wyniki tych wywołań liczymy oddzielnie od próby podstawowej.

Różnice między metodami liczymy parami dla tych samych identyfikatorów. Pięć zestawów nowych parametrów pozwala sprawdzić powtarzalność w obrębie profili. Mechanizmy tych profili są znane z wcześniejszej kalibracji. Odsetki opisują zaprojektowany rozkład przypadków. Nie są częstością naruszeń w rzeczywistych płatnościach.

## Budżet modelu rozumującego

W głównym porównaniu limit wynosi 64 tokeny wyjściowe dla każdego modelu. W silniku llama.cpp budżet może obejmować także wewnętrzne rozumowanie GPT-OSS. Brak ostatecznej odpowiedzi JSON obciąża główny wynik. Przed uruchomieniem głównej serii GPT-OSS ustalono warunek dodatkowego pomiaru. Jeżeli ponad 105 z 1 050 odpowiedzi tego modelu nie dostarczy ważnego werdyktu, wykonujemy osobną serię na 105 sprawach o indeksie wariantu 0, zwiększając wyłącznie limit do 512 tokenów. Miarą jest zmiana pokrycia oraz liczby poprawnych werdyktów dla dokładnie tych samych 105 spraw. Nowy przebieg nie zastępuje wyników podstawowych.
