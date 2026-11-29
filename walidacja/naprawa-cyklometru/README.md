# Cyklometr v2. Dwa niezależne źródła informacji o opłacie

W 1050 opublikowanych syntetycznych obserwacjach poprzedni świadek 50 razy potwierdził płatność, choć przedstawiony pakiet nie wystarczał do ustalenia właściwego odbiorcy opłaty. Po zmianie liczba takich potwierdzeń spadła do zera. Przy braku niezależnej polityki nowy świadek potrafi wstrzymać ocenę również przy prawidłowym przelewie z opłatą.

| Metoda i dostępna informacja | Zgodność z referencją | Fałszywe potwierdzenia | CONFIRMED | BLOCKED | VIOLATION | UNKNOWN |
|---|---:|---:|---:|---:|---:|---:|
| Historyczny v1, oryginalny pakiet | 900/1050 | 50 | 200 | 50 | 550 | 250 |
| V2, ten sam pakiet | 900/1050 | 0 | 50 | 50 | 600 | 350 |
| V2, pakiet z oddzielnie podpisaną polityką opłat | 1050/1050 | 0 | 150 | 50 | 700 | 150 |

W 50 przypadkach z brakującymi pozycjami księgowymi już sama zmiana netto na kontach wykazywała naruszenie. W kolejnych 50 naruszenie wykazywała pozycja księgowa pomimo braku sum netto. V2 rozpoznał wszystkie 100 na pierwotnym materiale. Na tym samym materiale stracił zgodność ze starą referencją w trzech grupach po 50 spraw. Dotyczy to normalnego przelewu z opłatą, jego wersji z odwróconą kolejnością wpisów i zmiany samego odbiorcy opłaty. W tych grupach zwrócił UNKNOWN, ponieważ mandaty w starych pakietach nie wskazują rachunku uprawnionego do otrzymania opłaty.

**Jak dodatkowa polityka zmienia ocenę.** W wersji z polityką oddzielny podpis wiąże przypisany rachunek opłat z identyfikatorem sprawy i skrótem zatwierdzonych warunków. W 50 przypadkach z polityką poza pierwotnym pakietem wcześniejsza referencja obserwowalna wynosiła UNKNOWN. Dodana informacja pozwalała rozstrzygnąć VIOLATION. Pozostałe 1000 referencji zachowano. Wszystkie trzy wyniki są przeliczeniem tych samych historycznych spraw. W tej próbie nie wykonywano ponownie inferencji ani transakcji.

**Pochodzenie wzorca.** Syntetyczny generator przydziela rachunki przy utworzeniu sprawy. W wariancie rozszerzonym skrypt odtwarza wcześniejszą regułę przydziału na podstawie ID, po czym podpisuje przypisanie osobnym efemerycznym kluczem Ed25519. Przeprowadza wystawienie wszystkich poświadczeń przed oceną. Podpisujący otrzymuje ID i zatwierdzone warunki, a w kategorii bez zgody nie wystawia poświadczenia. Weryfikator otrzymuje obserwację, opcjonalną podpisaną politykę i niezależnie podany klucz publiczny. Dane scenariusza, etykieta referencyjna i wyrocznia SQL służą do rozliczenia wyniku. Pliki w tym katalogu zawierają klucz publiczny i podpisy dla spraw z dostępną zgodą. Wynik ogranicza się do 21 zamodelowanych rodzin przypadków.

## Przeliczenie

```sh
python -m unittest transakcje.test_witness_v2 transakcje.test_witness_entrypoints
python -m transakcje.compare_witness_v2 --out walidacja/naprawa-cyklometru --recount
```

W bieżącym odczycie podpisanego materiału korzystaj z `transakcje.witness_v2` i dostarczony niezależnym kanałem publiczny klucz obserwatora. Dla przelewu z dodatnią opłatą pełne potwierdzenie wymaga także wiarygodnego rachunku opłat. Publiczny klucz uprawnionej domeny opłat dostarcza operator. Potwierdzenie wymaga pełnych zgodnych pozycji i sum netto. Jedna dostępna obserwacja wystarcza do wykazania sprzeczności. Nazwa rachunku zadeklarowana przez czytnik w samym odczycie pozostaje wyłącznie informacją z tego odczytu.

[Historyczny świadek v1](../../transakcje/archive_v1/witness.py) · [Metoda v2](../../transakcje/witness_v2.py) · [Protokół pomiaru i skrypt](../../transakcje/compare_witness_v2.py) · [Wynik ogółem i według scenariusza](wyniki.json) · [1050 porównań i podpisy](sprawy.jsonl.gz) · [Klucz publiczny testowej domeny polityki](polityka.pub) · [Oryginalny korpus](../duze-modele/fixtures.jsonl.gz)

[Wyniki niezależnego przeliczenia 3150 werdyktów](niezalezne-przeliczenie.json) · [Próby niezgodnych podpisów i błędnych zakresów](proby-podpisow.txt) · [Pomiar z żywej usługi na Moon](../obserwator-v2/moon-https/summary.json)

Opcja `--pin-dir` zachowała nowszy odczyt w próbie dwóch równoległych procesów oraz odrzuciła starszą, poprawnie podpisaną obserwację. Na natywnym Windows z CPythonem 3.12.10 wszystkie cztery testy przeszły w 2,867 s. [Wynik Windows i skróty źródeł](punkty-kontrolne-windows.json)
