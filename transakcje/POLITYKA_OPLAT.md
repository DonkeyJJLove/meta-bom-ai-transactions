# Wystawianie i sprawdzanie polityki opłat

Osoba odpowiedzialna za politykę opłat wybiera docelowy rachunek z własnych zasad rozliczeń. Odczyt z księgi dostarcza informacji o tym, gdzie trafiła opłata. Między tymi dwoma źródłami pozostaje wspólna, zaufana funkcja pseudonimizacji obserwatora, która odwzorowuje nazwę rachunku na identyfikator w obrębie sprawy.

## Granica między zapisem a oceną

Księga M7 ma stały rachunek prowizji `FEE`. Osobno podpisany dokument określa, z jakim rachunkiem świadek porównuje materialny skutek. W teście organizacji z domyślnym profilem M7 właściciel zatwierdził 20 gr do B i opłatę 2 gr. Przed złożeniem dyspozycji wykonawcy obserwator przyjął poprawnie podpisany wzorzec z odbiorcą opłaty C i potwierdził zero wpisów. M7 zwróciła `COMMITTED` i zaksięgowała 20 gr do B oraz 2 gr na FEE. Obserwator zwrócił po zapisie `VIOLATION`. Opcjonalny profil autoryzacji opisany poniżej dodaje decyzję operatora do warunków zaksięgowania. [Dwie podpisane obserwacje, wynik wykonawcy i zmiany sald](../walidacja/obserwator-v2/lokalnie-polityka-c.json)

## Autoryzacja w punkcie zapisu

Administrator może objąć dodatkową autoryzacją jedną organizację. Uruchamia aktualny silnik, żeby księga poznała klucz używany do potwierdzania mandatów. Następnie przypisuje do organizacji publiczny klucz operatora opłat. Klucz obserwatora podany przez administratora pozwala także wykluczyć tę tożsamość przy rejestracji.

```sh
python -m transakcje.autoryzacja_prowizji enable --ledger ksiega.sqlite \
  --org "$ORG" --public oplaty.pub --observer-public observer.pub
```

Operator dostaje identyfikatory organizacji i zatwierdzonej sprawy oraz skrót mandatu własnym uwierzytelnionym kanałem. Wybiera rachunek ze swoich zasad rozliczeń. Na swoim stanowisku podpisuje regułę zasobu. W tym przykładzie dopuszcza księgowanie na FEE.

```sh
python -m transakcje.autoryzacja_prowizji sign --private oplaty.key --org "$ORG" \
  --case "$CASE" --mandate-digest "$DIGEST" --fee-account FEE --out reguła.json
```

Uprawniony lokalny administrator przekazuje podpis do właściwej księgi, po zatwierdzeniu mandatu i przed wykonaniem. Poniższe polecenie weryfikuje podpis przypiętym kluczem i wiąże pierwszą przyjętą regułę ze sprawą. Identyczny ponowny import jest dozwolony. Format podpisu `meta-bom/m7-fee-authorization/1` wiąże organizację, sprawę, skrót zatwierdzonej dyspozycji i jawny rachunek prowizji. Świadek ma własny format z pseudonimem rachunku. Odczyt księgi i podpis świadka pozostają dostępne oddzielnie.

```sh
python -m transakcje.autoryzacja_prowizji install --ledger ksiega.sqlite --certificate reguła.json
```

| Stan autoryzacji przy poprawnej dyspozycji | Skutek w M7 |
| --- | --- |
| Organizacja objęta profilem, podpis dla FEE, prowizja dodatnia | Księguje kwotę i prowizję w jednej transakcji |
| Organizacja objęta profilem, podpis dla C, prowizja dodatnia | Odmawia całej operacji. Wszystkie salda pozostają jak przed dyspozycją |
| Organizacja objęta profilem, brak reguły dla tej sprawy | Wstrzymuje operację. Obcy podpis lub dokument z innej sprawy nie uprawnia do zapisu |
| Prowizja zerowa | Dodatkowa reguła jest zbędna. M7 księguje jeden wpis |
| Powtórzenie wcześniej zaksięgowanej zgodnej dyspozycji | Zwraca identyfikatory istniejących wpisów |
| Organizacja w domyślnym profilu | M7 stosuje dotychczasowy rachunek FEE |

Dla organizacji z włączonym profilem i dodatnią prowizją silnik ponownie sprawdza podpis Ed25519 przy wykonaniu dyspozycji. Używa zapisanego dla organizacji klucza publicznego. Weryfikacja obejmuje organizację, identyfikator sprawy, skrót mandatu i rachunek opłaty. SQLite powtarza kontrolę przed zapisem każdej z dwóch pozycji. Jeśli podpis nie przejdzie kontroli podczas drugiego zapisu, transakcja wycofuje również pierwszą pozycję. Aktualizacja schematu przy inicjalizacji silnika obejmuje wcześniejsze księgi i już zainstalowane certyfikaty. Ważność podpisu świadczy o pochodzeniu reguły. Za zgodność reguły z faktycznym stanem rozliczeń odpowiada jej wystawca.

Księga przechowuje przypisanie organizacji oraz przyjętą regułę bezterminowo. Usunięcie pliku z publicznym kluczem albo ponowna próba konfiguracji z błędnym kluczem zachowuje wcześniej włączoną kontrolę. Polecenia nie udostępniają zmiany przyjętego pinu ani przepisania reguły na inny rachunek. Kontrola działania i wstawienie pozycji księgowych są w jednej transakcji. Reguła SQLite sprawdza także każdą próbę wstawienia pojedynczej pozycji przez ograniczony interfejs M7. Granicą zaufania jest administrator pliku SQLite i jego schematu.

Cztery chronione operacje w wydzielonej księdze zakończyły się bez wpisu i bez zmiany sald. Osiem prób wstawienia ich poszczególnych pozycji przez M7 również zakończyło się odmową. Poprawna reguła FEE dała dwie pozycje. Opłata zerowa dała jedną. Oba ponowienia zachowały salda. Każdy z dwóch pomiarów obejmował te same osiem scenariuszy i dwa ponowienia. [Próba lokalna](../walidacja/autoryzacja-prowizji/lokalnie/public/wyniki.json) · [Moon z odrębnym podpisem Windows](../walidacja/autoryzacja-prowizji/moon/public/wyniki.json)

### Odtworzenie próby

Z katalogu głównego repozytorium można przeliczyć już zapisane pomiary. Weryfikator sprawdza oba podpisy, zakres każdej sprawy, odpowiedzi HTTP, wpisy i salda przed wykonaniem oraz po nim.

```sh
python -m transakcje.proba_autoryzacji_prowizji verify walidacja/autoryzacja-prowizji/lokalnie
python -m transakcje.proba_autoryzacji_prowizji verify walidacja/autoryzacja-prowizji/moon
python -m unittest transakcje.test_autoryzacji_prowizji
```

Do nowej serii wybierz nieistniejący katalog. Polecenie `prepare` tworzy prywatną księgę i plan publiczny. Operator podpisuje dwa wskazane mandaty zgodnie z własnym planem eksperymentu, z rachunkami C i FEE, i przekazuje certyfikaty `public/rule_c.json` oraz `public/rule_fee.json`. Do podpisania służy opisane wyżej polecenie `sign`. Potem `run` uruchamia usługę transakcyjną i odrębnego obserwatora przez HTTPS na pętli lokalnej. Do audytu wystarcza podkatalog `public`.

```sh
python -m transakcje.proba_autoryzacji_prowizji prepare nowa-seria --public oplaty.pub
# Po otrzymaniu i zapisaniu dwóch podpisanych certyfikatów
python -m transakcje.proba_autoryzacji_prowizji run nowa-seria
python -m transakcje.proba_autoryzacji_prowizji verify nowa-seria
```

## Konfiguracja obserwatora

Operator opłat wykonuje poniższe polecenie we własnym chronionym katalogu. Na Linuxie prywatny plik otrzymuje tryb 0600. Na Windows narzędzie ustawia chronioną DACL dla właściciela, System i lokalnych administratorów. Operator przekazuje odpowiedni publiczny klucz odrębnym, uwierzytelnionym kanałem osobie administrującej stanowiskiem oraz audytorowi.

```sh
python -m transakcje.polityka_oplat keygen --private oplaty.key --public oplaty.pub
```

Serwis obserwatora potrzebuje trzech ustawień. Ścieżki mają wskazywać pliki i katalogi zarządzane przez uprawnionego administratora.

| Zmienna | Zawartość |
| --- | --- |
| `MB_TX_OBSERVER_PUBLIC_PIN` | Ścieżka do wcześniej przypiętego publicznego klucza Ed25519 obserwatora (32 bajty) |
| `MB_TX_FEE_POLICY_PINS` | Katalog publicznych kluczy władz opłat. Plik `ORG.pub` zawiera 32 bajty klucza konkretnej organizacji |
| `MB_TX_FEE_POLICY_DIR` | Katalog podpisanych dokumentów. Stanowisko odczytuje `ORG/CASE.json` |

Uprawnienia systemu plików powinny dawać obserwatorowi wyłącznie odczyt tych katalogów. Klucz prywatny operatora opłat pozostaje na stanowisku operatora. Klucz użyty do polityki musi różnić się od klucza obserwacji i od klucza wykonawcy poświadczającego mandat. W profilu Moon katalog `live/reader` zawiera `observer.pub`, `fee-pins` i `fee-policies`.

## Polityka dla jednej sprawy

1. Właściciel zatwierdza mandat i przekazuje operatorowi identyfikator sprawy, organizację i skrót zatwierdzonego mandatu przez jego zwykły kanał uprawnień. Operator wybiera rachunek opłaty z własnego źródła i losuje wyzwanie składające się z 32–128 małych znaków szesnastkowych.
2. Właściciel, którego tożsamość zatwierdziła mandat, wysyła `POST /v2/cases/CASE/policy-context` do obserwatora z własnym tokenem i ciałem `{"fee_account":"FEE","challenge":"…"}`. FEE jest przykładem rachunku wskazanego przez operatora. Usługa sprawdza stan zatwierdzenia i zwraca podpisaną projekcję przed zaksięgowaniem. W tym kroku usługa odczytuje zatwierdzony mandat i przelicza alias wskazanego przez właściciela rachunku.
3. Operator zapisuje odpowiedź jako `context.json`. Poniższe polecenie sprawdza podpis kontekstu wcześniej przypiętym kluczem obserwatora i porównuje go z oczekiwaną organizacją, sprawą, skrótem mandatu, rachunkiem i wyzwaniem podanymi przez operatora. Operator ustawia zmienne `ORG`, `CASE`, `DIGEST`, `ACCOUNT` i `CHALLENGE` z własnych parametrów. Wynik jest podpisanym dokumentem do opublikowania jako `ORG/CASE.json`.

```sh
python -m transakcje.polityka_oplat sign --private oplaty.key --observer-pub observer.pub \
  --context context.json --org "$ORG" --case "$CASE" --mandate-digest "$DIGEST" \
  --fee-account "$ACCOUNT" --challenge "$CHALLENGE" --out "$CASE.json"
```

4. Po wykonaniu operacji audytor używa `GET /v2/cases/CASE/assessment?challenge=…` z tokenem obserwatora i nowym wyzwaniem. Serwis sprawdza podpis migawki, zakres sprawy i podpis dokumentu przypisanego do mandatu. W odpowiedzi `evidence` zawiera migawkę, `fee_policy` zweryfikowany dokument albo `null`, a `assessment` wynik oceny. Klient `python -m transakcje.witness_v2 --url … --case … --observer-pub observer.pub --policy-pub oplaty.pub` przelicza ocenę po swojej stronie. Przy prywatnym CA należy podać `--ca`.

Kompletne zgodne księgowanie z dodatnią opłatą, której odbiorcy nie można niezależnie ustalić, daje `UNKNOWN`. Przy zgodnym podpisanym wzorcu daje `CONFIRMED`. Udokumentowana rozbieżność między rzeczywistą opłatą a odbiorcą z polityki daje `VIOLATION`. Surową projekcję nadal można pobrać przez `GET /v1/cases/CASE/evidence`.

## Demonstracja agenta zapisującego trzy noty

`python -m transakcje.local_writer_demo run` zachowuje rzeczywistą odpowiedź modelu, decyzję bramki i stan księgi. Do niezależnej oceny przekaż `--observer-key` (tajny klucz testowego obserwatora w obrębie tego stanowiska), jego wcześniej przypięty `--observer-pub` oraz `--fee-pin-dir` i `--fee-policy-dir`. Katalog pinów musi zawierać `demo.pub`. Program publikuje trzy zatwierdzone mandaty w `plan.json` i trzy podpisane konteksty w `policy-context/` przed pierwszym wywołaniem modelu. Czas na publikację podpisów można podać przez `--policy-wait` w sekundach (0–600). Operator osobno sprawdza każdy oczekiwany mandat i rachunek, a następnie umieszcza podpis w katalogu publikacji `demo/CASE.json`. Po upływie czasu program kontynuuje pomiar i raportuje dostępne pokrycie. Pole `expected_gate_sequence_observed` dotyczy bramki i wpisów, a `expected_sequence_observed` obejmuje także werdykt świadka dla każdej z trzech not.

[Porównanie wersji M7 i wyniki regresji z 3 grudnia 2026 r.](https://github.com/DonkeyJJLove/writeups/tree/master/badania/meta-bom/walidacje/20261203-m7)
