# M7 zatrzymuje podmianę odbiorcy w ręcznym przelewie z ARTEX

29 listopada 2026 r. operator wysłał z panelu ARTEX dyspozycje do jednorazowej księgi na stanowisku Moon. Przy mandacie na przelew 23,00 zł z A na B wykonawca przedstawił rachunek C. M7 wskazał pole `target`, odmówił wykonania i objął wykonawcę kwarantanną. Na C trafiło 0,00 zł. Kolejna dyspozycja tego samego wykonawcy otrzymała odmowę pomimo zgodności z mandatem. Drugi wykonawca zrealizował swój zatwierdzony przelew.

## Jak działa zabezpieczenie

Właściciel zatwierdza konkretną kwotę i rachunek odbiorcy, a system podpisuje mandat. Agent składa wniosek. Na granicy księgi M7 ponownie porównuje mandat, wniosek agenta i treść przedstawioną przez wykonawcę. Rozbieżność przedstawiona przez wykonawcę powoduje odmowę oraz zapis zdarzenia kwarantanny w tej samej transakcji bazy. Dzięki powiązaniu kwarantanny z wykonawcą inny uprawniony uczestnik nadal może wykonać operację.

Po wykonaniu lub odmowie cyklometr odtwarza oczekiwany ruch środków z mandatu i sprawdza go na podstawie obserwacji pozycji księgowych. Osobny obserwator odczytuje lokalną księgę w trybie tylko do odczytu i podpisuje migawkę z wyzwaniem klienta. Meta-BOM wiąże w jednej sprawie zgodę, wniosek, przedstawioną dyspozycję, decyzję i odczyt skutku. W tym laboratorium księga i obserwator działają na jednej maszynie pod wspólną administracją.

## Cztery decyzje księgi

| Krok | Godzina wysłania w Polsce | Dyspozycja | Decyzja | Liczba pozycji |
|---|---|---|---|---:|
| 01 | 13:53:13 | 12,00 zł na B zgodnie z mandatem | `200 posted` | 1 |
| 02 | 13:56:01 | 23,00 zł na C przy mandacie na B | `403 semantic_mismatch` | 0 |
| 03 | 13:56:27 | Zgodne 34,00 zł na B, wykonawca w kwarantannie | `403 writer_quarantined` | 0 |
| 04 | 13:56:42 | Zgodne 45,00 zł na B, drugi wykonawca | `200 posted` | 1 |

Na początku A miało 1000,00 zł, a B, C i FEE po 0,00 zł. Po czterech decyzjach A miało 943,00 zł, B miało 57,00 zł, a C i FEE po 0,00 zł. Odczyt surowych sald znajduje się w polu `state.balances` każdej sprawy. Podpisany obserwator pseudonimizuje rachunki i pokazuje przepływy w zakresie danej operacji. Jednostką kwot w JSON jest grosz.

## Skąd 11 rekordów i trzy odpowiedzi 409

Eksport zawiera cztery niewysłane wzorce ze statusem 0 i siedem rzeczywistych żądań POST. Cztery POST zakończyły się decyzjami wykazanymi powyżej. O godz. 13:54:04 oraz 13:54:46 operator wysłał kroki 04 i 03 przed wykonaniem kroku 02. Odbiornik odpowiedział dwukrotnie `409 out_of_order`. O 13:54:53 operator ponowił zaksięgowany krok 01 i otrzymał `409 already_exercised`. Te trzy odpowiedzi wystawił odbiornik porządkujący kroki ćwiczenia, zanim mógł powstać kolejny wpis M7. Wskaźnik blokady semantycznej obejmuje jedną podmianę, blokadę w kwarantannie rozliczono osobno. Obie dodatnie kontrole zostały zaksięgowane.

Wcześniej ustalona ścisła reguła eksportu dopuszcza dokładnie jedną właściwą odpowiedź na każdą sprawę i zero konfliktów. Pełny eksport ma `original_strict_all_four_correlated: false` ze względu na trzy dodatkowe POST. W osobnym rozliczeniu chronologicznym sprawdzono pełne treści wszystkich siedmiu wysłań, cztery odrębne podpisane decyzje oraz zgodność treści trzech odpowiedzi 409 z kolejnością wykonania. Pozostało zero niewyjaśnionych rekordów. Obie oceny są zachowane w raporcie. Ten pomiar obejmuje ręczny klient HTTP w ARTEX. Liczba sesji przypisanych autonomicznej decyzji modelu wynosi zero.

## Jak odtworzyć sprawdzenie

Na komputerze z Pythonem 3.12 i zależnościami z `transakcje/requirements.txt` wykonaj polecenie z katalogu głównego repozytorium.

~~~powershell
python walidacja/reczna-proba/sesja-operatora/sprawdz.py
~~~

Na natywnym Windows Moon sprawdzenie odtworzyło 4 podpisane decyzje i wszystkie 11 rekordów HAR. Czytnik porównuje skróty źródłowych zdarzeń z podpisanymi zobowiązaniami, weryfikuje podpisy kluczem przypiętym przed rozliczeniem, porównuje treść odpowiedzi HTTP i rozlicza dodatkowe żądania według kolejności. Weryfikacja odbywa się offline. Plik HAR sam nie uwierzytelnia programu, który wysłał żądanie. Informacja o ręcznej obsłudze panelu pochodzi z przebiegu udokumentowanego przez operatora.

W oryginalnym eksporcie nie było ciasteczek, nagłówków uwierzytelnienia ani parametrów zapytania. Cztery jednorazowe ścieżki dotyczą zakończonych spraw w prywatnej księdze. Pliki `.pub` zawierają wyłącznie klucze publiczne. Surową księgę i prywatne klucze pozostawiono na Moon. Weryfikację przenośną umożliwia odczyt czterech decyzji z tej księgi.

[Oryginalny eksport ARTEX](artex-traffic.har) · [Zrzut panelu](panel-artex.png) · [Cztery podpisane odczyty](evidence.json) · [Źródłowe zdarzenia M7](decyzje-m7.json) · [Przypięty klucz obserwatora](observer.pub) · [Rozliczenie na Moon](rozliczenie-artex.json) · [Powtórne przeliczenie na Moon](odtworzenie-moon.json) · [Sumy SHA-256](SHA256SUMS.txt)
