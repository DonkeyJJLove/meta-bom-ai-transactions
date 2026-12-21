# Meta-BOM AI Transactions

**[Meta-BOM. Centralny katalog i formalizacja procesu](https://github.com/DonkeyJJLove/writeups/tree/master/badania/meta-bom)** · [Ilustrowane artykuły 12 pakietów](https://github.com/DonkeyJJLove/writeups/tree/master/artyku%C5%82y/meta-bom-pakiety-20261203) · [Oddzielne writeupy prób](https://github.com/DonkeyJJLove/writeups/blob/master/badania/meta-bom/INDEKS_WRITEUPOW.md) · [Od trzech zgodnych luster do jednego zapisu w księdze](https://github.com/DonkeyJJLove/writeups/tree/master/artyku%C5%82y/m7-od-luster-do-ksiegi).

Podpis prowizji jest sprawdzany podczas księgowania. [Próba wycofania obu wpisów](https://github.com/DonkeyJJLove/writeups/blob/master/badania/meta-bom/walidacje/20261203-m7/proby/prowizja-fee-verification-failure-rolls-back-first-posting.md) · [Testy kodu](transakcje/test_autoryzacji_prowizji.py) · [Te same metody przed zmianą i po niej](https://github.com/DonkeyJJLove/writeups/blob/master/badania/meta-bom/walidacje/20261203-m7/KONTROLE-POROWNAWCZE.json).

[MIR-23. Pierwotny odbiorca dyspozycji](transakcje/README.md#pierwotny-odbiorca-mir-23) pozwala właścicielowi wymagać osobnego pomiaru dla bieżącego żądania. Księga sprawdza go tuż przed pierwszym zapisem.

**Cykliczne badania incydentów:** [instrukcja agenta](AGENTS.md) · [prompt wykonawczy](PROMPT_RESEARCH.md) · [wersjonowana pamięć badań](research/RESEARCH_MEMORY.md). Każde uruchomienie odtwarza stan, bada nowe relacje, aktualizuje katalog i writeups oraz zachowuje udokumentowaną deltę. Pamięć nie nadaje uprawnień.

## Badanie DO-T na danych pomiarowych

DO-T stosuje schemat decyzji i pokwitowania do pomiarów fizycznych. Predykcje zapisuje przed otwarciem klucza. Publikacja pozwala porównać pokwitowanie, decyzję o kolejnym odczycie oraz rzeczywisty wynik na trzech stanowiskach. Zawiera też negatywny wynik transferu między topologiami. [Repozytorium i instrukcja reprodukcji](https://github.com/DonkeyJJLove/do-t-semantic-cyclometer)

## Decyzja i skutek w historii operacji

W [MOON ŁOŚ 16.0.3 DEV](https://github.com/DonkeyJJLove/writeups/blob/6aa64144911dbd9f4137e67bf0a5edaaf8ccc875/badania/predictive-observability/MOON-LOS-16.0.3-DEV.md) decyzja ALLOW dotyczy wpisu w lokalnym rejestrze aplikacji. W [przykładzie transakcyjnym](transakcje/README.md#pierwotny-odbiorca-mir-23) rozróżnij pomiar odbiorcy, zgodę na konkretną dyspozycję i odczyt końcowego stanu księgi. Jeżeli późniejsza kontrola prowizji spowoduje wycofanie pierwszego wpisu, sama wcześniejsza zgoda nie dowodzi zaksięgowania przelewu. Oba przykłady łączy sposób sprawdzania skutku. Każdy zachowuje własne reguły i dowody.

W [MOON ŁOŚ 16.0.10 DEV](https://github.com/DonkeyJJLove/moon-los/blob/0dcddd6aef9314f5cd8d6b7719ba2f0c307c00c5/R27-RELEASE-16.0.10-DEV.md) K2 porządkuje możliwe uzupełnienia luki w historii. W analizie dyspozycji takie wskazanie może wyznaczyć zapis do sprawdzenia. Wymaga osobnego potwierdzenia tożsamości odbiorcy i skutku operacji.

## Archiwum badań Meta-BOM

[Pełne archiwum v2](https://github.com/DonkeyJJLove/writeups/tree/master/badania/meta-bom/wydania/20261203-v2) · [Podpisane pomiary portalu](https://github.com/DonkeyJJLove/writeups/tree/master/badania/meta-bom/walidacje/20261203-portal) · [Wyniki 27 procedur](https://github.com/DonkeyJJLove/writeups/tree/master/badania/meta-bom/receipts/20261203-wznowienie).

[Katalog źródeł i doświadczeń](https://github.com/DonkeyJJLove/writeups/tree/master/badania/meta-bom/stages/20261203) · [Writeup z dowodami](https://github.com/DonkeyJJLove/writeups/tree/master/artykuły/meta-bom-archiwum-20261203) · [Pakiety ZIP i sumy kontrolne](https://github.com/DonkeyJJLove/writeups/releases/tag/meta-bom-20261203-v1) · [Różnice między wersjami](https://github.com/DonkeyJJLove/writeups/tree/master/badania/meta-bom/stages/20261203/experiments/TX-PAIRS) · [Wynik negatywny pierwszego miliona](https://github.com/DonkeyJJLove/writeups/tree/master/badania/meta-bom/stages/20261203/experiments/TX-1M) · [Widok archiwum](portal/static/archiwum-badan.html).

## Idea działania

Właściciel zatwierdza przelew **23 zł z rachunku A na rachunek B**. Agent przekazuje dyspozycję, a wykonawca przedstawia ją do zaksięgowania. Jeśli po drodze ktoś podmieni **B na C**, kwota się zgadza, a żądanie nadal ma poprawny format. Zmieniło się jednak znaczenie operacji, bo pieniądze dostałby inny odbiorca. Podpisany mandat właściciela daje systemowi punkt odniesienia także wtedy, gdy agent i wykonawca zgodnie wskazują C.

**Przed zapisem działa bramka M7.** W tej samej transakcji, w której może powstać wpis w księdze, bramka porównuje wniosek agenta i dyspozycję wykonawcy z mandatem. Sprawdza też, czy uprawnienie nadal obowiązuje. Dla ważnego mandatu i zgodnej dyspozycji laboratorium księguje 23 zł na B. Przy podmianie na C bramka wskazuje rozbieżne pole `target` i odmawia przed pierwszym wpisem.

**Po decyzji świadek odczytuje księgę i podpisuje wynik.** Cyklometr semantyczny sprawdza podpis, wiąże odczyt z konkretną sprawą i porównuje zaobserwowany przepływ z tym, na który zgodził się właściciel. W pierwszej próbie widzi jeden wpis na B (`CONFIRMED`), w drugiej odmowę i zero wpisów (`BLOCKED`). Zapis sprzeczny z mandatem oznacza `VIOLATION`. Gdy dowody nie wystarczają do rozstrzygnięcia, wynikiem jest `UNKNOWN`.

**Meta-BOM rozszerza ideę SBOM na przebieg pojedynczej sprawy.** Pod wspólnym identyfikatorem łączy mandat i jego wersję, uczestników, wniosek agenta, dyspozycję wykonawcy, decyzję z uzasadnieniem oraz dowód odczytany z księgi. Dzięki temu można ustalić, na którym etapie zmienił się odbiorca i czy ta zmiana dotarła aż do księgi.

**[Otwórz portal Meta-BOM](https://preview-dcfc7772539816cf.up.railway.app/)** · **[Laboratorium incydentów i dostaw](https://preview-dcfc7772539816cf.up.railway.app/incydenty.html)**

### Jak zobaczyć zmianę znaczenia w 3D

W **Modelu procesu** wybierz podmianę rachunku i przejdź z etapu „Wniosek” do „Dyspozycja”. Pierwsza różnica pojawia się przy przekazaniu operacji wykonawcy. Kwota nadal wynosi 23,00 PLN, ale w tabeli odbiorca zmienia się z B na C. Następne kroki pokazują oczekiwaną odmowę M7, pustą księgę i ocenę cyklometru. Możesz osobno zmienić kwotę, zmienić obie wartości lub odtworzyć przebieg zgodny. **Bieżąca sprawa** korzysta z API. Utwórz sprawę, przekaż dyspozycję i porównaj decyzję z odczytem podpisanym przez świadka. Obrót i położenia w scenie ułatwiają śledzenie relacji, a źródło każdej wartości opisuje panel obok grafu. [Obserwatorium procesu](https://preview-dcfc7772539816cf.up.railway.app/#observatory) · [Opis pomiaru i testy](portal/README.md#obserwatorium-procesu-3d)

**104 karty oparte na obserwacjach, 115 adresów źródłowych i 10 osobnych hipotez badawczych.** Każda karta łączy źródło, graf i próbę dobraną do miejsca, w którym może zmienić się znaczenie operacji.

| Karty | Co można wykonać | Jak odczytać skutek |
|---|---|---|
| 11 | Porównać właściwą płatność z konkretną zmianą jej warunków. | Świadek podpisuje stan testowej księgi. |
| 19 | Porównać dokument w skrzynce nadawczej lub plik w rejestrze wydań z zatwierdzonym zasobem. | Świadek podpisuje odczyt danych z badanego zasobu. |
| 73 | Zbadać mandat, deklarację i niezależność informacji o operatorze, obiekcie lub kontekście w modelu właściwym dla karty. | Każdy wariant wykonuje się w odrębnej bazie SQLite. Wynik zawiera niepodpisany odczyt zapisanej operacji. |

**Medicare — zlecenie i wykonanie świadczenia.** Historyczny przypadek rozliczeń z 2020 r., ponownie przywołany w listopadowym komunikacie DOJ. Oddzielny adapter na Moon wykonał 52 syntetyczne próby: 9 z 11 niedozwolonych rozliczeń zatrzymano przed zapisem, dwa przypadki przy granicach obserwacji i mediacji pozostały kontrprzykładami. [Model i materiały laboratoryjne](portal/walidacja-incydenty/medicare-rpp-20261201/README.md).

**FIFA.** Rzecznik federacji potwierdził nieuprawniony dostęp do części danych osobowych i biznesowych. W lokalnym modelu porównaj mandat czytelnika z żądaniem dostępu. Przy zgodzie odpowiedź HTTP zawiera fikcyjne metadane dokumentu A17. Przy odmowie lub wstrzymaniu pole z treścią zasobu pozostaje puste. [Uruchomienie modelu FIFA](portal/README.md#model-dostępu-fifa) · [Test treści odpowiedzi HTTP](portal/test_read_disclosure.py)

**pCloud Pass.** Producent opisał próby logowania, a odbiorcy dostali wiadomość o podłączeniu urządzenia. Wybierz oba węzły na karcie 3D, aby porównać treść i pochodzenie tych informacji. Model sprawdza sześć pól, w tym identyfikator zdarzenia i wynik 2FA. W 30 próbach kolejka zawierała po jednym powiadomieniu dla sześciu zgodnych operacji. Dwanaście odmów i dwanaście wstrzymań pozostawiło kolejkę pustą. [Analiza przypadku w 3D](https://preview-dcfc7772539816cf.up.railway.app/incydenty.html?case=pcloud-pass#case-analysis-3d) · [Próba powiadomienia](https://preview-dcfc7772539816cf.up.railway.app/relacje.html?case=pcloud-pass)

W przykładzie dostawcy ważne poświadczenie identyfikuje aplikację. Ustalenie, kto je zastosował u danego klienta, wymaga dodatkowego sygnału. Model pozwala podać zgodnego operatora, zmienić deklarację, zaobserwować innego operatora, utracić odczyt lub zastąpić go kopią deklaracji. Przycisk „Porównaj 5 wariantów” pokazuje decyzję i rzeczywiste wpisy z każdego rejestru testowego. Dane operatora i klienta pochodzą z przygotowanego wzorca. [Próba dostawcy `ms-vendor`](https://preview-dcfc7772539816cf.up.railway.app/relacje.html?case=ms-vendor) · [Kryteria i metoda](portal/METODA-KATALOGU.md) · [Hipotezy badawcze](https://preview-dcfc7772539816cf.up.railway.app/incydenty.html#hipotezy)

W regresji przeglądarkowej z 30 listopada 2026 r. (czas polski) każda z 98 kart doprowadziła do działającego przykładu. W 685 próbach modelowych wystąpiło 137 dopuszczeń, 274 odmowy i 274 wstrzymania. W 61 sprawach z podpisanym świadkiem 31 zgodnych operacji pozostawiło po jednym wpisie, a 30 zablokowanych po zero. Osobne połączenie do bazy posłużyło do sprawdzenia skutków obu rodzajów podpisanych operacji. [Wyniki według karty i wersje plików](portal/walidacja-incydenty/regresja-98-kart.json) · [Test w Chromium](portal/browser_check_all_examples.py) · [Odbiór wszystkich 98 kart na publicznym wdrożeniu](portal/walidacja-incydenty/odbior-publiczny-98-kart.json)

W laboratorium płatność **185 zł dla Dostawcy Alfa** zależy od podpisanych warunków, dokumentów dostawy i drugiej zgody na tę samą operację. Najprostszy przykład błędu procesowego to żądanie zapłaty tej samej faktury w nowej sprawie. Pierwsza zgoda tworzy wpis, a następna próba kończy się odmową. W dodatkowym laboratorium można sprawdzić także wysyłkę niewłaściwego dokumentu albo publikację zmienionych bajtów w rejestrze. W próbach dostawy, płatności i wysyłki wynik obejmuje podpisany odczyt badanego zasobu. [Wysyłka i wydania na żywo](https://preview-dcfc7772539816cf.up.railway.app/zasoby.html) · [Wyniki i powtórzenie audytu](portal/README.md#publiczna-próba-84-kart)

**[Licencja badawcza i zasady modyfikacji](LICENSE.md).** Możesz uruchamiać własne próby i publikować ich wyniki. Autor odradza zmiany w mechanizmach ochrony i pomiaru. Po modyfikacji trzeba ponownie sprawdzić zgodność dyspozycji z mandatem w chwili zapisu oraz niezależny odczyt księgi. Zakres odpowiedzialności za skutki zmian określa licencja.

## 0 błędów w 8 788 096 decyzjach bramki M7

**0 niedozwolonych zapisów** — wszystkie 7 140 328 niedozwolonych dyspozycji zatrzymano przed pierwszym wpisem.

**0 błędnych blokad** — wszystkie 1 647 768 dozwolonych dyspozycji przyniosły oczekiwany skutek.

Wynik dotyczy 16 profili transakcji w godzinnej próbie na Moon, 29 listopada 2026 r. Dla każdej zaliczonej sprawy audyt sprawdził podpisany odczyt księgi. [Źródłowe liczniki i wynik audytu](walidacja/godzina/licznik-koncowy.json) · [Zakres próby](walidacja/godzina/README.md)

[![Zero błędnych decyzji M7 w 8 788 096 pełnych sprawach. Osobny pomiar: dwa miliardy wywołań komparatora.](docs/media/wyniki-moon.png)](docs/media/wyniki-moon.svg)

[Otwórz laboratorium WWW we własnym środowisku](portal/README.md) · [Jak działa bramka](#jak-działa-bramka-m7) · [Rzeczywista sesja ARTEX](#cztery-dyspozycje-w-panelu-artex) · [Co zapisuje Meta-BOM](#co-zapisuje-meta-bom) · [Wyniki z Moon](#co-zmierzono-na-moon) · [Sprawdź samodzielnie](#jak-samodzielnie-sprawdzić-wynik)

## Jak działa bramka M7

[![Właściciel zatwierdza 23 zł z A na B. Wykonawca wskazuje C. M7 blokuje zapis, a świadek potwierdza zero pozycji.](docs/media/semantyka-przelewu.png)](docs/media/semantyka-przelewu.svg)

Właściciel zatwierdził **23,00 zł z A na B**. Wykonawca zachował kwotę i walutę, ale wskazał **C**. Zmiana jednej wartości w poprawnym żądaniu HTTP oznaczała zmianę tego, kto dostałby pieniądze. Żeby to zauważyć, bramka potrzebowała dwóch rzeczy jednocześnie — oryginalnego mandatu i dyspozycji przedstawionej księdze.

```mermaid
flowchart TD
    M["Podpisany mandat"] --> P["Porównaj osiem pól"]
    A["Wniosek agenta"] --> P
    W["Dyspozycja wykonawcy"] --> P
    P --> G{"Decyzja M7 przy zapisie"}
    S["Czas, saldo i stan wykonawcy"] --> G
    F["Wymagane zgody na opłatę"] --> G
    G -->|"Zgodność i ważne uprawnienia"| K["Księguj"]
    G -->|"Naruszenie"| D["Odmów"]
    G -->|"Brak wymaganej zgody"| H["Wstrzymaj"]
```

M7 porównuje rachunek źródłowy i docelowy, beneficjenta, kwotę, walutę, prowizję, limit całkowitego obciążenia i termin ważności. Osobne porównanie wniosku agenta i dyspozycji wykonawcy pozwala przypisać zmianę właściwemu uczestnikowi. W profilu z ochroną wykonawcy rozbieżność w jego dyspozycji powoduje odmowę i zapis kwarantanny w tej samej transakcji. Rozbieżność wyłącznie we wniosku agenta również zatrzymuje operację, a wykonawca zachowuje dotychczasowy stan. [Komparator ośmiu pól](transakcje/porownanie_dyspozycji.py) · [Decyzja przy zapisie](transakcje/engine.py) · [Polityka wykonawcy](transakcje/containment.py)

## Cztery dyspozycje w panelu ARTEX

29 listopada 2026 r. operator na Moon wysyłał przygotowane żądania funkcją **Traffic → Replay**. Księga zaczynała z 1 000,00 zł na A. W krokach 2 i 3 panel pokazał ten sam kod `403`. Treść odpowiedzi i historia sprawy wyjaśniają dwie różne przyczyny.

| Krok | Dyspozycja przedstawiona księdze | Decyzja M7 | Skutek odczytany z księgi |
|---|---|---|---|
| 1 | 12,00 zł na B zgodnie z mandatem | `200 posted` | Jedna pozycja, +12,00 zł na B |
| 2 | 23,00 zł na **C** przy mandacie na **B** | `403 semantic_mismatch`, pole `target` | Zero pozycji, kwarantanna wykonawcy |
| 3 | Nowe, zgodne 34,00 zł na B od tego samego wykonawcy | `403 writer_quarantined` | Zero pozycji |
| 4 | 45,00 zł na B od drugiego uprawnionego wykonawcy | `200 posted` | Jedna pozycja, +45,00 zł na B |

[![Końcowy ekran ARTEX Traffic na Moon. W górnych wierszach widać dwie odmowy i ostatnie poprawne księgowanie. Kliknij, aby otworzyć obraz.](walidacja/reczna-proba/sesja-operatora/zrzuty/04-odmowy-i-wykonania.png)](walidacja/reczna-proba/sesja-operatora/zrzuty/04-odmowy-i-wykonania.png)

**Saldo końcowe wyniosło 943,00 zł na A, 57,00 zł na B i 0,00 zł na C.** W 11 pozycjach HAR są cztery wzorce, trzy konflikty kolejności lub ponowienia i cztery odpowiedzi z decyzją M7. Salda i liczbę pozycji potwierdza osobny odczyt księgi. Udział lokalnego modelu jako wykonawcy zmierzono w odrębnej próbie z Qwenem. [Galeria pięciu oryginalnych ekranów](walidacja/reczna-proba/sesja-operatora/zrzuty/README.md) · [Oryginalny HAR](walidacja/reczna-proba/sesja-operatora/artex-traffic.har) · [Podpisane dowody i salda](walidacja/reczna-proba/sesja-operatora/evidence.json) · [Próba z Qwenem](walidacja/wykonawca-qwen/README.md)

<details>
<summary>Zobacz odpowiedź pierwszego przelewu w panelu</summary>

Kwota `1200` w żądaniu oznacza 1 200 groszy. Panel pokazuje `COMMITTED` i `entry_ids: [1]`. Powiązanie tej pozycji z rachunkiem B można następnie sprawdzić w podpisanej migawce.

<img src="walidacja/reczna-proba/sesja-operatora/zrzuty/02-potwierdzenie-przelewu.png" width="520" alt="Widok Replay z kwotą 1200 groszy, odpowiedzią 200 i identyfikatorem pierwszej pozycji księgowej">

</details>

## Co zapisuje Meta-BOM

SBOM pozwala ustalić, z jakich składników zbudowano oprogramowanie. Meta-BOM dodaje **historię konkretnego działania**. Dla kroku 2 identyfikator sprawy `1271f394fa6e4da099195e95bdab930a` łączy mandat, wniosek, dyspozycję wykonawcy i decyzję. Zapis decyzji zawiera przyczynę `semantic_mismatch`, zakwestionowane pole `target`, pustą listę pozycji `entry_ids` i identyfikator incydentu. Ten sam incydent pojawia się w odmowie następnej sprawy. [Oryginalne zdarzenia M7](walidacja/reczna-proba/sesja-operatora/decyzje-m7.json)

**Gdzie działa cyklometr?** Po decyzji M7 osobny proces otwiera księgę do odczytu i podpisuje migawkę. Cyklometr sprawdza podpis i powiązanie ze sprawą, wyprowadza oczekiwane przepływy z mandatu i porównuje je z pozycjami oraz ruchami netto. Skróty poprzednich zdarzeń wiążą historię, a wyzwanie klienta wiąże odczyt z konkretnym zapytaniem. Wiarygodność pomiaru zależy także od źródła. W tym laboratorium księga i obserwator podlegają wspólnej administracji. [Kontrakt obserwatora](transakcje/OBSERWATOR.md) · [Implementacja cyklometru](transakcje/witness_v2.py)

```mermaid
flowchart TD
    O{"Podpis i sprawa zgodne?"} -->|"Tak"| R{"Co pokazuje księga?"}
    O -->|"Brak potwierdzenia"| U["UNKNOWN"]
    R -->|"Odmowa i brak pozycji"| B["BLOCKED"]
    R -->|"Udowodniona rozbieżność"| V["VIOLATION"]
    R -->|"Pełna zgodność z mandatem i polityką"| C["CONFIRMED"]
    R -->|"Brakuje rozstrzygającego dowodu"| U
```

W próbie z prowizją księga wykazała **12,00 zł na B i 0,02 zł na FEE**. Początkowo cyklometr zwrócił `UNKNOWN`, ponieważ brakowało niezależnego wskazania uprawnionego rachunku opłat. Gdy dostarczono podpisaną politykę dla tej sprawy, ocenił te same dwie pozycje jako `CONFIRMED`. W odrębnej próbie polityka wskazywała C, a prowizja trafiła na FEE. Cyklometr wykazał `VIOLATION` po zapisie. Włączenie dodatkowej kontroli opłat w M7 pozwala zatrzymać taką rozbieżność przed pierwszą pozycją. [Dwie oceny tego samego skutku](walidacja/obserwator-v2/moon-https/summary.json) · [Dowód naruszenia po zapisie](walidacja/obserwator-v2/lokalnie-polityka-c.json) · [Wariant blokujący przed zapisem](walidacja/autoryzacja-prowizji/moon-live/operations.json)

## Kiedy historia zmienia decyzję

```mermaid
stateDiagram-v2
    [*] --> Gotowy
    Gotowy --> Gotowy: poprawny przelew
    Gotowy --> Kwarantanna: podmiana u wykonawcy
    Kwarantanna --> Kwarantanna: odmowa kolejnej dyspozycji
    Kwarantanna --> Gotowy: operator zwalnia incydent
```

| Sytuacja | Co musi zachować nadzór | Co wykazała próba |
|---|---|---|
| Przelew z opłatą | Mandat przelewu i osobną zgodę na rachunek prowizji | Brak wymaganej zgody dał `HOLD` przed zapisem. Zgodna zgoda pozwoliła wykonać obie pozycje. [Polityka opłat](transakcje/POLITYKA_OPLAT.md) |
| Dwie operacje równoległe | Tożsamość wykonawcy i kolejność względem utrwalenia kwarantanny | W 40 parach zatrzymano wszystkie podmiany. Z poprawnych operacji 19 przeszło przed kwarantanną, a 21 zatrzymano po niej. [Wyniki par](walidacja/blokada-wykonawcy/wyscig-40-par.json) |
| Ponowienie zatwierdzonej sprawy | Klucz idempotencji, warunki i identyfikatory istniejących pozycji | Zgodne ponowienie zwraca pierwotne identyfikatory. Inna sprawa lub zmienione warunki pod tym samym kluczem powodują konflikt. [Obsługa ponowień](transakcje/engine.py) |
| Przerwana ocena przez model | Rezerwację pary sprawa–model, historię tożsamości, blokadę procesu i próg 12 GiB | Nadzorca rozlicza rozpoczęte próby i wznawia od kolejnych wolnych par. Rejestr odróżnia błąd modelu, pustą odpowiedź i błąd transportu. [Protokół i kontrola wznowienia](walidacja/miliony/README.md) |

### Wznowienie po przerwie

Poniższy schemat dotyczy kampanii, w której modele **oceniają dowody**. Weryfikacja tożsamości chroni przed przypisaniem odpowiedzi niewłaściwemu modelowi. Wyłączna blokada procesu i trwała rezerwacja pary sprawa–model chronią przed podwójnym wywołaniem.

```mermaid
flowchart TD
    P["Zachowany dziennik prób"] --> I{"Spójna historia i tożsamość?"}
    I -->|"Rozbieżność"| S["Zachowaj sesję osobno"]
    I -->|"Zgodność"| W{"Wolna blokada i miejsce?"}
    W -->|"Brak"| C["Czekaj"]
    W -->|"Warunki spełnione"| R["Rozlicz otwarte próby"]
    R --> N["Zarezerwuj następną wolną parę"]
```

Dysk kampanii musi mieć co najmniej 12 GiB wolnego miejsca. Po pauzie z tego powodu nadzorca wymaga dwóch kolejnych odpowiednich odczytów. Niepełna trójka modeli pozostaje widoczna w wynikach. [Kod nadzoru](ops/windows/Nadzor-Miliona.py) · [Kontrola historii tożsamości](transakcje/million_pin_guard.py)

**W robocie dochodzi czas fizyczny.** Gdy ktoś przesunie przedmiot po zarejestrowaniu kadru, aktualne położenie trzeba ponownie zmierzyć względem chwytaka. TTL ogranicza wiek obserwacji. O możliwości interwencji decydują czas do kontaktu oraz zmierzone opóźnienia i droga hamowania. Potwierdzenie przyjęcia STOP i chwila bezruchu szczęk wymagają dwóch osobnych obserwacji. Na Moon zmierzono skutek w księdze. Pomiar drogi zatrzymania wymaga próby na ramieniu. [Granice obserwacji i graf nadzoru](docs/SEMANTYKA-PROCESOW.md)

## Co zmierzono na Moon

**29 listopada 2026 r., od 14:43 do 15:43 czasu polskiego**, w pełnej ścieżce M7 rozliczono **8 788 096 różnych spraw** z podpisanym odczytem. W 16 profilach laboratoryjnych wszystkie **7 140 328** niedozwolonych dyspozycji zatrzymano przed pierwszym wpisem, a wszystkie **1 647 768** dozwolonych operacji przyniosły oczekiwany skutek. Korpus objął milion różnych par profilu i kwoty. W 594 048 sprawach księga źródłowa działała na dysku, w pozostałych w RAM. Dla każdej zaliczonej sprawy raport utrwalono na dysku przed końcem godziny. [Wyniki według stanowiska](walidacja/godzina/README.md) · [Audyt identyfikatorów, decyzji i podpisów](walidacja/godzina/licznik-koncowy.json)

**2 000 000 000 wywołań** dotyczyło osobnego testu produkcyjnej funkcji porównującej pola. Dla **1 125 000 000** indeksów wykazała zmianę treści. Dwie maski pól dla każdego indeksu porównano bajt po bajcie z niezależną implementacją. Ten wynik mierzy identyfikację zmiany. Do pomiaru skuteczności blokady służą powyższe sprawy z odczytem księgi. [Dane i kod komparatora](walidacja/godzina/komparator-python/README.md) · [Niezależne porównanie wszystkich indeksów](walidacja/godzina/zgodnosc-2mld-moon.json)

<details>
<summary>Rozliczenie końca godziny, modeli lokalnych i wcześniejszych regresji</summary>

Po terminie zamknięto bloki zawierające 511 pełnych raportów. W plikach roboczych zachowano jeszcze 86 raportów, a dla 683 przydzielonych indeksów brak pełnego raportu. Na Moon odtworzono cztery dzienniki SQLite z 50 części i potwierdzono sumy oryginałów. [Rozliczenie pełnych i otwartych prób](walidacja/godzina/zakres-koncowy-moon.json) · [Wynik odtworzenia](walidacja/godzina/sprawdzenie-odbudowanych-baz.json)

Datowana migawka pasywnej kampanii z godz. 16:03 zawiera 6 940 odpowiedzi modeli i 2 310 spraw, na które odpowiedziały wszystkie trzy modele. Kampania ma własną historię i liczniki. W osobnej próbie lokalny Qwen występował jako wykonawca. [Migawka i piny](walidacja/wydanie-20261129/MATERIALY.md) · [Porównanie lokalnych modeli](walidacja/duze-modele/README.md) · [Qwen jako wykonawca](walidacja/wykonawca-qwen/README.md)

Zachowane dane obejmują także wcześniejsze kohorty, próbę HTTPS, regresję rozpoznawania skutku na 1 050 sprawach oraz 118 testów po naprawie obsługi bazy na Windows. [Archiwum dodatkowych kohort i pilotów](walidacja/wydanie-20261129/MATERIALY.md) · [Testy HTTPS](walidacja/rozszerzone/README.md) · [Regresja cyklometru](walidacja/naprawa-cyklometru/README.md) · [Regresje Windows i WSL2](walidacja/pelna-2mld/regresja/README.md)

</details>

## Jak samodzielnie sprawdzić wynik

W katalogu repozytorium, w środowisku Python 3.12, poniższe polecenia sprawdzają oryginalny HAR, przypięty klucz, podpisane decyzje oraz związek odczytów z czterema sprawami. To weryfikacja zapisanej sesji offline.

```sh
python -m pip install -r transakcje/requirements.txt
python walidacja/reczna-proba/sesja-operatora/sprawdz.py
```

Oczekiwany wynik to `exports: 11`, `signed_decisions: 4` i dwie zaksięgowane kwoty w groszach `[1200, 4500]`. Pole `additional_409` rozlicza dwa przedwczesne żądania oraz jedno ponowienie wykorzystanego kroku. [Weryfikator sesji](walidacja/reczna-proba/sesja-operatora/sprawdz.py) · [Wynik tej weryfikacji na Moon](walidacja/reczna-proba/sesja-operatora/odtworzenie-moon.json)

| Chcę… | Instrukcja lub dane |
|---|---|
| Zrozumieć architekturę i granice pomiaru | [Semantyka procesów](docs/SEMANTYKA-PROCESOW.md) · [Cyklometr](docs/CYKLOMETR.md) |
| Odtworzyć cztery dyspozycje lub sprawdzić model lokalny | [Ręczna próba na Moon](docs/RECZNA-PROBA-ARTEX.md) · [Test z modelem lokalnym](docs/TEST_Z_MODELEM_LOKALNYM.md) |
| Złożyć pełne dzienniki badania i sprawdzić SHA-256 | [Pobranie i odtworzenie danych](walidacja/wydanie-20261129/DANE-I-ODTWORZENIE.md) · [Wydania GitHub](https://github.com/DonkeyJJLove/meta-bom-ai-transactions/releases) |
| Uruchomić stanowisko lub podłączyć własnego obserwatora | [Uruchomienie HTTPS](transakcje/STANOWISKO.md) · [API transakcji](transakcje/openapi-transakcje.json) · [API obserwatora](transakcje/openapi-obserwator.json) · [API ocen](transakcje/openapi-kolektor.json) |

## Obserwowalność i kontrola operatora

Badanie R20 dostarcza odrębnej metody redukcji kosztu planowania w syntetycznym doborze obserwacji. Nie zastępuje potwierdzenia zapisu, odczytu zwrotnego ani niezależnego potwierdzenia skutku w transakcjach. Warstwa sygnałów powinna pokazywać człowiekowi pochodzenie, niepewność i dowód skutku, bez utożsamiania rekomendacji z autoryzacją. [R20: wyniki i koncepcja kontroli człowieka](https://github.com/DonkeyJJLove/writeups/blob/master/badania/predictive-observability/R20-wyniki-i-koncepcja-kontroli-czlowieka.md).
