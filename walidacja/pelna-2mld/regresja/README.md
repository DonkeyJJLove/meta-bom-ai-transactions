# Regresja autoryzacji i świadka na Moon

29 listopada 2026 r. pełne wykrywanie testów pakietu `transakcje` zakończyło się wynikiem **118/118 na Windows i 118/118 pod WSL2**. Oba przebiegi wykonano na Moon na tej samej wersji kodu. Obejmują 113 testów bazowych z poprawkami i pięć testów modułu pełnej kampanii. Lista 118 identyfikatorów, czasy, piny kodu i skróty logów są w [pełnym wyniku regresji](pelna-regresja.json).

| Zakres | Środowisko na Moon | Wynik |
| --- | --- | --- |
| Wszystkie testy w początkowej wersji `a74b8a0` | Windows | 107 pozycji zgłoszonych przez unittest, w tym 5 błędów. Błąd importu ukrył sześć rzeczywistych testów HTTPS. |
| Testy bazowe po poprawkach | Windows i WSL2 | 113/113 dwukrotnie na Windows, 113/113 na WSL2 |
| Autoryzacja właściciela w scenariuszu świadka i w demonstracji agenta zlecającego przelew | Windows | 128/128 dla każdego z dwóch scenariuszy |
| Testy bazowe i moduł pełnej kampanii | Windows i WSL2 | 118/118 w 19,523 s na Windows, 118/118 w 33,526 s na WSL2 |

## Dlaczego ważne poświadczenie dostawało HTTP 401

Właściciel miał ważną rolę i prawidłowy skrót poświadczenia. Zapytanie przez indeks SQLite zwracało zero wierszy, a odczyt tabeli znajdował dokładnie jeden. Ustaliliśmy przyczynę na osobnej, zachowanej bazie testowej. Przy wydawaniu kolejnego poświadczenia funkcja przygotowująca plik ponownie otwierała istniejącą bazę. Gdy ostatnim bajtem był `0x1a`, biblioteka wykonawcza Windows traktowała go jako koniec pliku tekstowego. Już samo otwarcie skracało bazę z 16 384 do 16 383 bajtów. `PRAGMA integrity_check` wskazywało uszkodzenie indeksu. [Dowód przed i po zmianie](uprawnienia-przed-po.json)

1. Pierwsza poprawka tworzy nowy plik wyłącznie wtedy, gdy jeszcze nie istnieje. Istniejącą bazę otwiera SQLite. W odtworzeniu na Windows rozmiar i SHA-256 pozostały identyczne, kontrola spójności zwróciła `ok`, a wcześniejszy właściciel zachował dostęp. Ten wariant ma SHA-256 `24e8a807da35afeefe4c7a317c5a1b99753557cae9eb5a1d69fa8877bb81f79d` i należy do przypiętej konfiguracji wielkiej kampanii. [Dokładne źródło tego wariantu](auth-24e8.py.txt)
2. Końcowa poprawka dodatkowo sprawdza skrót poświadczenia w rekordzie tabeli. Indeks wskazuje kandydata po `rowid`. Wcześniejsza pojedyncza kwerenda mogła pobrać wartość do porównania z uszkodzonego indeksu. W osobnej próbie zasymulowano wybór takiego błędnego klucza w zachowanej syntetycznej bazie. Końcowa wersja odmówiła dostępu przez HTTP 401. Skrót oryginalnej bazy sprzed i po odczycie był identyczny. Ta kontrola działa w wersji `7884beb5c5e1b2f6135ed352422642d97af8bd9537419d8ae34ec8677eb636c3`. [Kod autoryzacji](../../../transakcje/auth.py)

Pierwszy przypadek ujawnił odmowę dostępu prawowitemu właścicielowi. Drugi sprawdza obronę na odłożonej, uszkodzonej fiksturze z symulowanym wynikiem wyszukiwania. W istniejącej instalacji na Windows spójność bazy można ocenić przez `PRAGMA integrity_check` na spójnej kopii. Potwierdzone uszkodzenie wymaga zachowania oryginału i osobnego odzyskania magazynu.

## Co objęła regresja

Testy HTTPS uruchamiają prawdziwy serwer testowy i klienta w oddzielnych procesach. Windows używa wejścia i wyjścia standardowego klienta, a WSL2 używa pseudoterminala POSIX. Sprawdzane są m.in. odmowa i zgoda operatora, podpisane warunki, pierwsze wykonanie oraz powtórzenie żądania. Testy zapamiętywania punktu kontrolnego korzystają z bieżącej implementacji zewnętrznego pinu świadka. Oryginalne pliki historycznego klasyfikatora zachowały wcześniejsze skróty.

Usunęliśmy również zależność testu kolejności pinów od rozdzielczości zegara Windows. W 11 z 16 szybkich fikstur początek i koniec odpowiedzi miały ten sam czas, a w 8 próba cofnięcia pinu na początek w ogóle nie zmieniała pola. Teraz fikstura nadaje zdarzeniom różne czasy i sprawdza odrzucenie pinu, który rzeczywiście poprzedza zakończenie. Kontrolny odczyt 2 321 zapisanych odpowiedzi `campaign-v2`, do 13:13:05 UTC, wykazał dodatni odstęp między początkiem a końcem każdej z nich. [Pomiary zegara i wyniki bazowe](regresje-bazowe.json)

## Powtórzenie

W katalogu repozytorium, z zależnościami aplikacji i testów, uruchom pełne wykrywanie oraz wybraną regresję. Pierwsza komenda na kompletnym drzewie obejmuje także testy ręcznej sesji HTTP, integralności świadka i modułu pełnej kampanii. Druga wywołuje sam przypadek końcowego bajtu `0x1a`.

```shell
python -B -m unittest discover -s transakcje -t . -v
python -B -m unittest transakcje.test_http.CredentialStoreTests -v
```

Liczby w tej sekcji opisują wykonane testy regresyjne. Liczbę transakcji przetworzonych przez długą kampanię wyznaczają osobne rekordy przypadków, potwierdzenia księgowania i audyt partii. [Protokół kampanii](../PROTOKOL.md)
