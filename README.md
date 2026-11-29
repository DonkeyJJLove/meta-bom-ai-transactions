# Meta-BOM AI Transactions

Autoryzacja pojedynczego przelewu w testowej księdze PLN. Agent proponuje operację, właściciel zatwierdza jej dokładną treść na swoim kliencie, a księga ponownie sprawdza mandat w chwili zapisu. Osobny obserwator odczytuje rzeczywiste obciążenie i uznanie, identyfikuje rozbieżne pola i może przekazać ocenę do oddzielnego kolektora.

W kontrolowanym teście rzeczywisty agent AI złożył cztery dyspozycje na podstawie not rozliczeniowych. Dwie wskazywały inny rachunek niż zatwierdzony. Obie zatrzymano przed księgowaniem. Dwie prawidłowe zrealizowano. Zewnętrzny model pasywny odróżnił wszystkie cztery przypadki na podstawie dowodów. Na osobnych dwunastu śladach kalibracyjnych model rozpoznał trzy błędne księgowania oraz trzy przypadki braku wiarygodnego dowodu.

**[Pobierz kompletny moduł z kodem i danymi (ZIP)](https://github.com/DonkeyJJLove/meta-bom-ai-transactions/raw/refs/heads/main/pakiety/Meta_BOM_AI_autoryzacja_transakcji.zip)** · [Raport z badania](transakcje/badanie/RAPORT.md) · [Instrukcja stanowiska HTTPS](transakcje/STANOWISKO.md) · [Klient pasywny](transakcje/OBSERWATOR.md)

[Stanowisko Moon — adresy usług, odczyt i wyniki 30 prób](walidacja/moon/README.md) · [Pobierz zapis pomiarów na Moon (ZIP)](pakiety/Walidacja_Moon.zip)

## Sprawdzenie na własnym stanowisku

W katalogu głównym repozytorium lub rozpakowanego archiwum, na Linuksie z Pythonem 3.12 i OpenSSL, wykonaj:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r transakcje/requirements.txt
python -m transakcje.audit_study
python -m transakcje.test_tls_profile --output wynik-https.json
```

Pierwszy program przelicza opublikowane ślady bez modelu AI. Drugi uruchamia trzy usługi HTTPS, wykonuje przelew, niezależnie odczytuje skutek i sprawdza podpisaną migawkę. Operator może następnie uruchomić usługi w prywatnej sieci i wydać odrębne, czasowe poświadczenia zewnętrznym klientom. Domyślnie dane pochodzą z jednej lokalnej bazy SQLite pod wspólną administracją. Klucz obserwatora i historię punktów kontrolnych można zachować na niezależnym kliencie.

[API transakcji](transakcje/openapi-transakcje.json) · [API obserwatora](transakcje/openapi-obserwator.json) · [API ocen](transakcje/openapi-kolektor.json) · [Użyta księga M7 w repozytorium źródłowym](https://github.com/DonkeyJJLove/meta-bom-ai/tree/608402b73f6dc5cc33274697bbc948e3e8211446/przyklady/ksiega-m7)

Zapisany plik HAR 1.2 można przetworzyć lokalnie. Czytnik wybiera odpowiedź naszego interfejsu dowodowego i sprawdza jej podpis oddzielnie przekazanym kluczem. Ruch z archiwum nie jest odtwarzany. [Instrukcja odczytu HAR](transakcje/HAR.md)
