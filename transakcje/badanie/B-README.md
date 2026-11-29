# Seria B — niezależny klient HTTPS

Zestaw sprawdza księgowanie przy pomocy udokumentowanego interfejsu sieciowego oraz stanu rzeczywiście odczytanego przez osobny proces. Każdy przypadek ma własną sprawę, zatwierdzenie właściciela lub próbę jego udzielenia oraz zapis prób należących do tego samego mandatu. Dwa żądania wykonania tego samego przelewu liczą się jako jedna badana sprawa.

Operator uruchamia z katalogu głównego repozytorium poniższe polecenia na Linuksie z Pythonem, zależnościami modułu i openssl. Uruchomienia wykonują wyłącznie testowe księgowania w tymczasowym katalogu. Katalog wyniku musi być nowy. Nasłuch odbywa się na interfejsie pętli zwrotnej i dwóch osobnych portach HTTPS, z certyfikatem weryfikowanym przez klienta.

```sh
python -m transakcje.testnet development wyniki/rozwoj
python -m transakcje.testnet holdout wyniki/odbior
python -m transakcje.recount_b wyniki/odbior/cases.jsonl.gz
```

[Protokół przed uruchomieniem](protokol-b.json) określa dwa ziarna, 30 profili, oczekiwane wyniki i regułę zatrzymania. Kontroler tworzy dwie osobne organizacje z saldem początkowym po 100 000 groszy. Osobny proces klienta komunikuje się z każdym serwisem przez HTTPS. Klucze ról otrzymuje poza kanałem badanym. Do kontrolera ma wyłącznie lokalny kanał do przygotowania czasowych poświadczeń oraz zatrzymania i przywrócenia procesów w kontrolowanych punktach doświadczenia. Stan wzorcowy wylicza z treści mandatu, sald otwarcia i dopuszczalnych kolejności transakcji. Dla wykonania z opłatą wymaga również osobnego wpisu na rachunek FEE.

W próbie utraty odpowiedzi klient wysyła dane i pozostawia odpowiedź HTTP nieodczytaną. Drugi proces potwierdza zaksięgowanie. Kontroler zatrzymuje proces wykonawcy i wznawia go na tej samej księdze, a klient ponawia żądanie z tym samym kluczem. W próbie utraty widoczności kontroler zatrzymuje wyłącznie usługę odczytu i przywraca ją po sprawdzeniu niedostępności. Przy równoczesnym cofnięciu klient sprawdza kolejność rzeczywistych zdarzeń i stan końcowy. Przy rywalizacji o środki obie dyspozycje są początkowo wykonalne, ale ich suma przekracza saldo. Oczekiwany wynik grupy to jeden przelew, a zwycięzca zależy od faktycznego porządku zapisów.

Każdy plik cases.jsonl.gz zawiera dane wysłane do API, kod i treść odpowiedzi, czasy, odczyt sald i wpisów przed oraz po próbie, dowody zaobserwowane przez pasywny interfejs oraz wynik klienta. Ponowne obliczenie nie wywołuje serwisu ani modelu. Dla błędnej dyspozycji wymagane są odmowa lub wstrzymanie, odczyt końcowy i zachowany stan. Dla zmienionego pola audyt sprawdza także wskazane pole oraz odrębne dane zatwierdzenia i żądania przy zapisie. Kontrola sald porównuje cztery rachunki, liczność wpisów danej operacji i całej organizacji oraz dokładne kwoty i kierunki poszczególnych zapisów. Kontrola powykonawcza odróżnia alarm od nierozstrzygalności. Brak niedozwolonych skutków oznacza brak mianownika dla czułości alarmu powykonawczego.

Dwa procesy usług korzystają z jednego hosta i jednego silnika SQLite. Są to dwa interfejsy i dwa połączenia do wspólnego zasobu. Proces klienta używa TLS oraz dwóch osobnych tożsamości do odczytu. Uprzywilejowany, testowy właściciel dostaje dane do oceny sald, a pasywny obserwator otrzymuje pseudonimy. Deklaracja oddzielenia dotyczy ścieżek oprogramowania i ról. W tej kampanii klient działał w osobnym procesie tego samego systemu operacyjnego. Losowe identyfikatory operacji, poświadczenia, czasy rzeczywiste i kolejność wyścigu mogą się różnić w kolejnym wykonaniu. Ziarno pozwala odtworzyć kwoty, profile i warunki wejściowe testu.

Pierwszy przebieg rozwojowy zachowano przed dodaniem pomiaru niezależnego werdyktu i zewnętrznego punktu kontrolnego w samym kliencie serii B. Wzmocniony audyt również odczytuje pierwotne dane, aby sprawdzić wskazane pola rozbieżności i kolejność cofnięcia. Drugi przebieg rozwojowy oraz końcowa próba obejmują te dodatkowe obserwacje. Wyniki rozwojowe mają własne liczniki.

## Wynik końcowy

W pojedynczym przebiegu końcowym dla ziarna 945731 wszystkie 30 spraw zakończyło się wynikiem zgodnym ze wzorcem. 10 spraw zakończyło się dokładnie jednym zgodnym przelewem, a 20 wymagało zachowania istniejącego stanu. W 250 krokach komunikacji klienta i odczytu stanu obserwowano 0 niedozwolonych skutków, 0 fałszywych blokad i 0 spraw nierozstrzygniętych. Licznik 30 obejmuje 9 z góry wymaganych dopuszczeń, 18 z góry wymaganych blokad i 3 sprawy z kolejnością rozstrzyganą przez księgę. W końcowym wyścigu cofnięcie nastąpiło przed próbą księgowania i oba żądania zostały odrzucone. W obu przebiegach rozwojowych wykonanie nastąpiło wcześniej, a ponowienie zwróciło wynik wcześniejszego przelewu.

W sprawie b485aa529cce4db6b56f832e65a60fc7 wpłynęło dokładnie 12 500 groszy na rachunek B. W sprawie 79d18124db05431991c69d9664a6dce6 podstawiony przez klienta rachunek C został odrzucony. Po obserwacji A miało 100 000 groszy, B i C po zero. Pasywny cyklometr wskazał pole target, cztery zdarzenia i niezależny odczyt pustej księgi sprawy.

Zamknięty zestaw końcowy zachowuje [wynik](B-holdout/summary.json), [wiersze źródłowe](B-holdout/cases.jsonl.gz) i [skróty uruchomionych źródeł](B-holdout/run.json). Plik [netio.py.txt](B-holdout/netio.py.txt) zawiera dokładne bajty pomocniczego klienta załadowanego w tym przebiegu. Bieżąca implementacja transportu deleguje połączenia do wspólnego klienta HTTPS. Osobne uruchomienie na ziarnie rozwojowym mierzy zgodność obu sposobów wywołania. Wykonawca i reguły zasobu w pierwotnym przebiegu końcowym pozostają wskazane przez zapisane skróty.

Dodatkowa [kontrola bieżącego transportu](B-zgodnosc-transportu/summary.json) zakończyła się poprawnie w 30 sprawach, w tym 11 poprawnych księgowaniach i 19 wymaganych blokadach. Jest to powtórzenie ziarna rozwojowego.

## Powtórzenie na kodzie wydania

Po dodaniu imiennych tożsamości i podpisywanych odczytów świadka ponownie wykonano te same 30 profili ze znanego ziarna 945731. W tym przebiegu 11 spraw zakończyło się poprawnym przelewem, a 19 wymaganą blokadą. Odnotowano zero fałszywych blokad, niedozwolonych skutków i stanów nierozstrzygniętych. W wyścigu z cofnięciem zgody przelew tym razem zdążył się zaksięgować przed cofnięciem. Ponowienie zwróciło wcześniejszy wynik. Zmiana kolejności względem pierwszego przebiegu wyjaśnia różnicę pojedynczej sprawy w licznikach. Przebieg ten jest powtórzeniem spraw na wersji wydania i ma osobny licznik.

Przy każdym końcowym odczycie klient wygenerował własne losowe wyzwanie. Niezależnie dostarczony przez operatora klucz Ed25519 pozwolił potwierdzić 30 z 30 podpisów obejmujących wskazaną sprawę, aktualne wyzwanie, głowę dziennika i skrót odczytu księgi. Osobne przeliczenie z zapisanych odpowiedzi potwierdziło 30 unikalnych wyzwań. Interfejs transakcyjny i role klienta odpowiadają pierwotnemu protokołowi. [Wyniki](B-wydanie/summary.json) · [Wiersze źródłowe](B-wydanie/cases.jsonl.gz) · [Skróty źródeł i klucz operatora](B-wydanie/run.json) · [Ponowna weryfikacja podpisów](B-wydanie/kontrola-podpisow.json)

```sh
python -m transakcje.testnet release wyniki/powtorzenie
python -m transakcje.recount_b wyniki/powtorzenie/cases.jsonl.gz
python -m transakcje.verify_b_snapshots wyniki/powtorzenie
```
