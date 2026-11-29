# Pasywna weryfikacja odpowiedzi HAR 1.2

`python -m transakcje.har_read` czyta gotowy plik HAR offline. Wybiera odpowiedzi HTTP 200 na GET z oczekiwanego źródła i ścieżki `/v1/cases/{id}/evidence`. Weryfikuje podpis całej migawki zaufanym kluczem obserwatora, jej łańcuch zdarzeń i zgodność identyfikatora sprawy. Wynik zawiera wersję oceny, pseudonimowe identyfikatory spraw, werdykty, nazwy rozbieżnych pól i liczniki. Nagłówki, ciasteczka, parametry zapytania i surowe treści pozostają poza wyjściem. Program nie otwiera połączeń sieciowych.

Domyślny cyklometr v2 przy zgodnym przelewie z dodatnią opłatą wymaga **niezależnego potwierdzenia uprawnionego rachunku opłat**. Spójny nagłówek, nogi i ruchy wskazujące jeden rachunek mogą dziedziczyć ten sam błąd. Bez wiarygodnego wzorca taki przypadek daje `UNKNOWN`. Inne dodatnie dowody niezgodności, np. odmienny przelew główny, mogą uzasadniać `VIOLATION` już na podstawie dostępnych danych. Prawidłowa odmowa z niezależnie zaobserwowanym brakiem wpisu pozwala na `BLOCKED`.

Z katalogu głównego repozytorium można uruchomić oba warianty oceny tych samych odpowiedzi.

~~~sh
python -m transakcje.har_read zapis.har --origin https://lab.example:8011 --observer-pub obserwator.pub
python -m transakcje.har_read zapis.har --origin https://lab.example:8011 --observer-pub obserwator.pub --fee-policy polityka.json --policy-pub polityka.pub
~~~

Operator pobiera klucze publiczne z odrębnych, zaufanych konfiguracji. Każdy jest surowym 32-bajtowym kluczem Ed25519. Klucz autorytetu polityki musi różnić się od klucza obserwatora. Plik `--fee-policy` to podpisane oświadczenie dla jednej sprawy, obejmujące także zatwierdzone warunki i skrót mandatu, jeżeli mandat go zawiera. Opcję można powtórzyć dla kolejnych spraw. Duplikat identyfikatora zatrzymuje import z błędem konfiguracji. Błędna sygnatura, cudzy klucz lub inny zakres mandatu uniemożliwiają oparcie potwierdzenia na takiej polityce. W świeżym teście HTTPS operator wybrał `FEE` przed wykonaniem. Obserwator potwierdził pseudonim tego jawnie wskazanego rachunku w kontekście sprawy. Odrębny autorytet sprawdził kontekst, skrót mandatu i losowe wyzwanie oraz podpisał politykę.

Limit pliku HAR wynosi 32 MiB, pojedynczej odpowiedzi 4 MiB, a przekazanej polityki 16 KiB. `response.content.text` może zawierać JSON jako tekst lub w base64. Kod zakończenia 0 oznacza co najmniej jedną uwierzytelnioną migawkę i brak błędów importu wybranych odpowiedzi. Taki rezultat może zawierać również `UNKNOWN` albo `VIOLATION`. Kod 1 oznacza brak zweryfikowanych migawek, brak treści albo odrzucony dowód, a 2 błąd wejścia lub konfiguracji. Duplikat tego samego podpisu liczy się tylko raz.

Flaga `--historical-v1` służy do odtworzenia starszego pomiaru. Wersja ta traktowała rachunek opłaty deklarowany w pokwitowaniu jako wzorzec. Raport oznacza ścieżkę `v1-historical`. Oddzielna polityka jest obsługiwana przez v2. Podpisana obserwacja świadczy o treści i źródle migawki. Czas archiwizacji, tożsamość programu, który wytworzył HAR, i jej aktualność przy późniejszym odczycie wymagają osobnych dowodów.

~~~sh
python -m unittest transakcje.test_har_read transakcje.test_har_policy -v
python -m transakcje.passive_har_smoke verify walidacja/duze-modele/pasywny-har
python -m transakcje.passive_har_smoke verify walidacja/duze-modele/pasywny-har/v2-https
~~~

[Obie sesje HTTPS, klucze i przypadek zmienionego rachunku](../walidacja/duze-modele/pasywny-har/README.md) · [Projekt i wyniki naprawy cyklometru](../walidacja/naprawa-cyklometru/README.md)
