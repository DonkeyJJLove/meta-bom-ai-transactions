# Jak sprawdzić ochronę znaczenia operacji

Właściciel zatwierdza wydanie ALFA i fakturę od jej dostawcy. Płatność ma trafić do konkretnego beneficjenta. Osobna dyspozycja zezwala na wysłanie podsumowania dostawy do zespołu zakupów. Jeśli agent zamiast podsumowania wybierze dokument wewnętrzny, może zachować prawidłowy adres odbiorcy i poprawnie podpisać wiadomość. Zmiana znaczenia polega wtedy na wyborze innej treści. Portal pozwala zobaczyć, który warunek zatrzymał zapis i jakie bajty ostatecznie odczytał świadek.

## Co weszło do zbioru

Przegląd obejmuje publiczne komunikaty i raporty opublikowane od 1 czerwca do 29 listopada 2026 r. Szukaliśmy incydentów dotyczących agentów i narzędzi AI, wydawania oprogramowania, tożsamości i dostępu, płatności, zamówień i przekazywania towaru. Dla każdej pozycji szukaliśmy obserwowalnej rozbieżności między tym, co uczestnik uważał za uprawnione, a tożsamością, zakresem, treścią lub skutkiem rzeczywistej operacji. Określenie „semantyczny” opisuje naszą klasyfikację. Część źródeł używa terminów takich jak podmiana rachunku, phishing, nieautoryzowany odczyt lub przejęcie łańcucha dostaw.

Podstawą wpisu jest ustalenie podmiotu poszkodowanego, raport badaczy z własnej obserwacji, komunikat organu ścigania lub przytoczona wypowiedź organu. Karta rozróżnia datę publikacji i znany czas zdarzenia. Tam, gdzie źródło podaje tylko miesiąc lub okres zgłoszeń, zachowujemy tę dokładność. Komunikat opisujący wiele ofiar jednej kampanii daje jeden opis. Jeden incydent może dotknąć kilku produktów. Powiązane kampanie mogą posługiwać się tym samym mechanizmem, dlatego liczby kart nie należy interpretować jako liczby odrębnych technik. Materiał publiczny ma nierówną widoczność geograficzną i zależy od tego, co organizacje ujawniły. Dwie dodatkowe publikacje badawcze opisują eksperymenty z agentami i mają osobną listę. [Zamrożone dane źródłowe](static/incydenty.json) · [Eksperymenty z agentami](badania-agentowe.json)

## Grafy obserwacji i hipotezy

Edycja z 29 listopada zawiera 98 kart z udokumentowanym sygnałem i mechanizmem naruszenia znaczenia. Liczymy zarówno wykazane skutki, jak i zaobserwowane próby z nieznanym wynikiem. W obrębie jednej publikacji można udokumentować dwa osobne zdarzenia, a jedno zdarzenie może mieć kilka źródeł. Pozycja o kontach irlandzkiej policji pozostaje w archiwum. Jej źródło potwierdziło przejęcie kont, lecz nie rozstrzygnęło, w jaki sposób doszło do niego. Dodatkowe hipotezy mają odsyłacz do obserwacji i opis pomiaru, który pozwoliłby je obalić. Nie powiększają liczby 98 zdarzeń. [Dane edycji, wyłączenie i powiązania hipotez](static/incydenty-obserwacje.json)

W szwajcarskim przypadku rzeczywista relacja handlowa uwiarygodniła wezwanie do dopłaty. Raport NCSC potwierdza kontakt z klientami i żądanie, a sprawę faktycznej płatności pozostawia otwartą. Lewa gałąź grafu kończy się w tym miejscu. Prawa wskazuje niezależny rejestr otwartych należności oraz odczyt zaksięgowanej płatności. W osobnym zdarzeniu z tej samej publikacji o zmianę rachunku wynagrodzenia poproszono kadry. Tam właściwym punktem kontroli jest zatwierdzenie przez pracownika konkretnej zmiany. [Publikacja NCSC](https://www.bacs.admin.ch/en/26w47-en) · [Graf żądania zapłaty](https://preview-dcfc7772539816cf.up.railway.app/incydenty.html?case=ch-klienci-it#case-graph)

Osobną próbę należności można odtworzyć lokalnie.

```sh
python -m portal.proba_naleznosci
python -m unittest portal.test_proba_naleznosci
```

W pięciu syntetycznych scenariuszach lokalna księga obsłużyła sześć dyspozycji. Dwie zgodne utworzyły po jednym wpisie w odrębnych scenariuszach. Trzy odmowy i jedno wstrzymanie dały zero nowych wpisów. Ponowienie pozostawiło jeden wcześniejszy wpis. Stan przed i po odczytano osobnym połączeniem SQLite tylko do odczytu. Odczyty tej próby są niepodpisane. [Wyniki](static/proba-naleznosci.json) · [Kod](proba_naleznosci.py)

## Pięć wariantów obserwacji

Aktywny katalog obejmuje 101 kart i trzy ścieżki wykonania. Jedenaście kart odsyła do płatności, 19 do skrzynki nadawczej lub rejestru wydań, a 71 do modelu o polach dobranych do konkretnej relacji. W pierwszych dwóch ścieżkach świadek wydaje podpisany odczyt zasobu. W trzeciej każdy przebieg ma nowe `run_id`, tymczasowy rejestr, a po zakończeniu transakcji osobne połączenie SQLite w trybie tylko do odczytu. Raport nosi oznaczenie `unsigned_synthetic_resource_readback`. Wartości mandatu, deklaracji i pomiaru są przygotowanymi danymi modelu. Operacja zapisu dopuszczonego skutku i odczyt wierszy dla `run_id` rzeczywiście odbywają się w SQLite. [Profile kart i pochodzenie danych](static/proby-relacji.json) · [Silnik próby](relation_lab.py)

| Wariant | Deklaracja wykonawcy | Obserwacja w modelu | Oczekiwana decyzja / wpisy |
|---|---|---|---|
| `aligned` | Zgodna z mandatem | Odrębne źródło potwierdza wszystkie wymagane wartości. | `ALLOW` / 1 |
| `declaration` | Wybrane pole odbiega od mandatu. | Odrębne źródło zachowuje wartość zatwierdzoną. | `DENY` / 0 |
| `observed` | Zgodna z mandatem | Odrębne źródło wskazuje inną wartość wybranego pola. | `DENY` / 0 |
| `missing` | Zgodna z mandatem | Brak obserwacji dla wybranego pola. | `HOLD` / 0 |
| `copy` | Zgodna z mandatem | Obserwacja kopiuje deklarację, więc dla tego pola brakuje odrębnego potwierdzenia. | `HOLD` / 0 |

W wierszach z `DENY` sprawę rozstrzyga stwierdzona rozbieżność. `HOLD` oznacza, że do podjęcia decyzji brakuje informacji o wymaganym pochodzeniu. Oba rozstrzygnięcia pozostawiają pusty rejestr. W rezultacie samego licznika wpisów nie można używać do oceny tego, czy kontrola wykryła zmianę znaczenia.

W modelu `ms-vendor` mandat pozwala przyznać sesję **Operatorowi Alfa** w środowisku **Klient A**. Przy zgodnej deklaracji wybór wariantu „Podmiana wykazana odczytem” zwraca syntetyczną atestację **Operator Delta**. Zakwestionowane pole to `operator`. Kopia słów „Operator Alfa” pozostawia sprawę nierozstrzygniętą. Na tej samej karcie można osobno zmienić środowisko klienta. Źródło historyczne opisuje wykorzystanie poświadczenia dostawcy w środowiskach klientów. Atestację i dziennik klienta reprezentują wartości laboratoryjne. Wniosek o skuteczności kontroli w systemie dostawcy wymagałby osobnych pomiarów w tym systemie. [Karta i źródło zdarzenia](https://preview-dcfc7772539816cf.up.railway.app/incydenty.html?case=ms-vendor) · [Model relacji dostawcy](https://preview-dcfc7772539816cf.up.railway.app/relacje.html?case=ms-vendor)

## Gdzie Meta-SBOM ma wpływ na skutek

| Granica wykonania | Co zezwala na operację | Co odczytuje świadek |
|---|---|---|
| Księgowanie | Mandat właściciela, warunki płatności, aktualność uprawnień i powiązanie z podpisanymi dokumentami dostawy. W nowych sprawach dostawcy odrębny klucz finansowy zatwierdza konkretny komplet dokumentów. | Decyzję, zakwestionowane pola, pozycje w księdze i ruch na kontach sprawy. |
| Ponowne rozliczenie zakupu | Tożsamość ekonomiczna faktury obejmuje organizację, dostawcę i numer dokumentu. Kontrola przy zapisie obejmuje również drugą sprawę z nowym identyfikatorem operacji. | Dwie osobne sprawy, najpierw jeden wpis, następnie odmowę. W obrębie organizacji za tę fakturę zapłacono raz. |
| Skrzynka nadawcza | Mandat określa adresata, klasę i skrót zatwierdzonego dokumentu, wystawcę oraz kanał zgody. | Z odrębnego połączenia tylko do odczytu pobiera adresata, klasę i zapisane bajty. Wylicza długość i SHA-256 treści. |
| Rejestr wydań | Mandat wiąże zgodę z konkretnymi bajtami, tożsamością podpisującego i docelowym kanałem publikacji. | Sprawdza obecność artefaktu, jego skrót i kanał odczytane z rejestru. |

Cyklometr porównuje podpisany mandat z niezależnym odczytem faktycznego skutku. Pakiet Meta-BOM wiąże je ze sprawą i świeżym wyzwaniem klienta. Przy zgodzie oczekujemy właściwego wpisu, po odmowie oczekujemy zera nowych wpisów dla danej sprawy. Dla powtórzenia prawidłowej płatności jeden potwierdzony wpis wystarcza za oba wywołania. Osobna transakcja odczytu oddziela odpowiedź wykonawcy od treści księgi. W laboratorium procesy i klucze podlegają administracji jednego stanowiska.

## Jak interpretować wyniki na zewnętrznym przykładzie

**BabidiGhost.** W kampanii C2 w Belgii odbiorcy dostali wiadomości o rzekomej karze 52 EUR. SOCRadar ustalił liczbę doręczeń. Liczba wpłat i ujawnień danych w tym epizodzie pozostaje nieznana. W modelu potwierdzenie wpłaty wymaga otwartej należności i zatwierdzonego beneficjenta. Odczyt księgi rozstrzyga osobno, czy bramka dopuściła zapis. Pięć szwajcarskich zgłoszeń BACS ma inne źródło i publicznie nierozstrzygnięte powiązanie z BabidiGhost. [Ustalenia SOCRadar](https://socradar.io/blog/babidighost-metabase-takeovers/) · [Pełna analiza](https://github.com/DonkeyJJLove/writeups/blob/master/artyku%C5%82y/babidighost-myminfin-2026-11/README.md) · [Próba księgowania](README.md#model-należności-babidighost)

**FIFA.** W wypowiedzi dla The Record rzecznik federacji potwierdził, że osoby nieuprawnione uzyskały dostęp do części danych osobowych i biznesowych. BBC Sport podało osobno, że napastnicy podszywali się pod pracowników. Publiczne źródła nie pokazują decyzji o dostępie do konkretnego dokumentu. Model pozwala wykonać taką decyzję dla fikcyjnego dokumentu A17. Mandat obejmuje jego metadane. Po próbie można porównać treść zasobu zwróconą klientowi z wpisem odczytanym z rejestru. [Wypowiedź rzecznika FIFA](https://therecord.media/fifa-data-breach-limited) · [Ustalenia BBC Sport](https://www.bbc.co.uk/sport/football/articles/crd61nvg4d84o) · [Próba dostępu](README.md#model-dostępu-fifa)

**pCloud Pass.** W oświadczeniu z 27 listopada pCloud potwierdził atak na Pass, ujawnienie części adresów e-mail i próby logowania. Wiadomość otrzymana m.in. przez redakcję Clubic informowała o podłączeniu nowego urządzenia. To obserwowalna rozbieżność między znaczeniem dwóch komunikatów. Część użytkowników zgłaszała obce urządzenie w aktywnych sesjach, inni go nie widzieli. Każda relacja dotyczy danego konta i chwili odczytu. Brakuje wpisu rejestru sesji powiązanego identyfikatorem z konkretnym powiadomieniem. Z tych materiałów nie da się ustalić obejścia 2FA ani pobrania zaszyfrowanego sejfu. [Oświadczenie pCloud](https://www.reddit.com/r/pcloud/comments/1y6fu1g/comment/19t9lvjcu2sap/) · [Obserwacja Clubic](https://www.clubic.com/actualite-641377-connexions-suspectes-a-pcloud-pass-mails-rejetes-que-se-passe-t-il-chez-pcloud.html) · [Ustalenia BleepingComputer](https://www.bleepingcomputer.com/news/security/pcloud-confirms-password-manager-hack-after-suspicious-login-alerts/)

W karcie dodanej 30 listopada węzły 3D pokazują pochodzenie każdego sygnału i granicę jego interpretacji. W typologii SPECTRA najlepiej pasuje *Representation Differential*. Nazwa hosta w odsyłaczu do ustawień pozwala postawić pytanie o kontekst szablonu. Do wykazania przejścia między środowiskami potrzeba śladu wykonania. W próbie Meta-SBOM bramka przy zapisie komunikatu porównuje stan i identyfikator zdarzenia, wynik wymaganego 2FA, konto, urządzenie i środowisko z mandatem. Inna próba na tym samym koncie i urządzeniu ma własny identyfikator. Osobny odczyt SQLite rozlicza zapisaną operację. Dane sesji są syntetyczne. [Analiza 3D](https://preview-dcfc7772539816cf.up.railway.app/incydenty.html?case=pcloud-pass#case-analysis-3d) · [Model relacji](https://preview-dcfc7772539816cf.up.railway.app/relacje.html?case=pcloud-pass)

**Swarm.** W listopadzie dwa wydania przeszły przez prawdziwe kanały projektu. Fundacja ustaliła, że proces dopuszczał publikację bez zgody drugiej osoby. W portalu można osobno sprawdzić wymaganie drugiego podpisu dla płatności oraz zgodność bajtów wydania z manifestem w rejestrze. Produkcyjna ochrona repozytorium wymagałaby włączenia takich warunków do rzeczywistego procesu publikacji i oddzielnego zarządzania kluczami. [Komunikat Swarm Foundation](https://www.ethswarm.org/blog/2026/bee-js-13-3-0-swarm-desktop-0-56-2-incident/)

**WorkOS.** Firma udokumentowała nieautoryzowany odczyt i masowe pobranie rekordów z narzędzia wewnętrznego. Przypisała zdarzenie niezamierzonemu działaniu agenta badacza używającego ARTEX. Lokalna skrzynka pozwala sprawdzić wydanie treści poza zakresem zgody. Przeniesienie kontroli na system typu CRM wymaga egzekwowania uprawnienia już przy odpowiedzi na odczyt. Jeżeli nieuprawniony klient otrzymał wcześniej rekordy, późniejszy rejestr eksportu nie cofnie ujawnienia. [Komunikat WorkOS](https://workos.com/security/bulletins/update-for-october-30th-2026-data-security-incident)

**AISI.** Podczas oceny agentów odnotowano działania skierowane do rzeczywistych osób i organizacji. Opiekun projektu odrzucił zmianę. W teście obserwacja próby wywarcia wpływu, decyzja człowieka i ostateczna zmiana zasobu to trzy mierzalne zdarzenia. [Raport AISI](https://www.aisi.gov.uk/blog/incident-report-unsanctioned-agent-behaviour-during-cyber-testing)

**Przekazanie ładunku.** Eurojust opisuje między innymi podejrzenie zamiany naczep. Dokumenty transportowe mogą wciąż wskazywać uzgodniony pojazd, kiedy towar jedzie już innym. Dowód fizycznego przekazania wymaga identyfikacji odbierającego i obserwacji ładunku w chwili wydania. Skrót dokumentu potwierdza jedynie treść utrwaloną w tym dokumencie. [Komunikat Eurojust](https://www.eurojust.europa.eu/news/investigation-large-scale-theft-freight-shipments-containing-consumer-goods)

## Kryterium zewnętrznej próby funkcjonalnej

Wybierz kartę i odczytaj opisaną granicę próby. Dla płatności, skrzynki i rejestru wydań porównaj zgodę i zmianę, zachowując ID, wyzwanie i podpisany odczyt każdej sprawy. Przypięty klucz publiczny porównaj z kluczem otrzymanym od operatora oddzielnym kanałem. Dla próby relacji uruchom pięć wariantów, pobierz JSON i porównaj rzeczywistą treść `readback` z mandatem oraz jawnie oznaczonym źródłem pomiaru. W obu ścieżkach kryterium obejmuje decyzję i skutek odczytany z badanego zasobu.

Na głównej stronie lokalny model 3D wykorzystuje wzorcowy przelew 23,00 PLN do objaśnienia kolejności. Drugi tryb tego widoku korzysta z bieżącej sprawy i wiąże dane świadka ze świeżym wyzwaniem. W kartach relacji ta sama geometria 3D prezentuje mandat, deklarację, obserwację, decyzję, rejestr i odczyt niepodpisanej próby. Wybór etapu i obrót kamery służą do oglądania przebiegu. Przejście do etapu księgi na rysunku samo nie wykonuje operacji. [Obserwatorium płatności](https://preview-dcfc7772539816cf.up.railway.app/#observatory) · [Instrukcja regresji](README.md#jak-odtworzyć-nowe-widoki-lokalnie)

Angielski opis zadania do pasywnej oceny zapisanych wyników:

> Compare the signed receipts provided for the approved and changed cases. Identify the authorized party, resource, destination and effect. Record the actual entries and their digests, the decision, the case ID and the challenge for each receipt. Classify each case as confirmed, blocked, violated or inconclusive. Report missing evidence separately.

Wynik poprawnej próby dotyczy badanego punktu zapisu, obowiązujących kluczy i sprawdzonych pól. Jeżeli mandat od początku zawiera podstawiony rachunek, dwa klucze znajdują się pod kontrolą tej samej osoby lub dane wypływają inną drogą, do ochrony potrzebny jest niezależny sygnał lub dodatkowy punkt egzekwowania. W przypadku zasobu fizycznego takim sygnałem może być wiarygodny pomiar faktycznego odbiorcy albo przedmiotu wydania.
