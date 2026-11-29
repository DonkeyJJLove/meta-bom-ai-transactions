# Pasywna weryfikacja przechwyconych odpowiedzi HAR 1.2

Moduł czyta lokalny plik HAR 1.2 z już zebranego eksperymentu. Wybiera odpowiedzi HTTP 200 na GET konkretnego obserwatora i ścieżki `/v1/cases/{id}/evidence`. Weryfikuje podpis Ed25519 kluczem przekazanym przez operatora odrębnym kanałem. Sprawdza, czy podpisana sprawa odpowiada ścieżce i czy zapisany ślad jest spójny. Wynikiem są pseudonimowe identyfikatory spraw, werdykty, nazwy rozbieżnych pól oraz liczniki braków, odrzuceń i duplikatów. Oryginalny HAR może zawierać dane poufne. Narzędzie działa na miejscu, bez połączeń ani odtwarzania żądań.

Na stanowisku z Pythonem 3.12 i zależnościami repozytorium wykonaj z jego katalogu głównego poniższe polecenia. `observer.pub` to surowy, 32-bajtowy klucz publiczny usługi obserwacyjnej. Do kontroli konkretnego archiwalnego materiału użyj klucza obowiązującego podczas jego rejestracji.

```sh
python -m transakcje.har_read zapis.har --origin https://lab.example:8011 --observer-pub observer.pub
python -m unittest transakcje.test_har_read -v
```

Limit pliku wynosi 32 MiB, pojedynczej odpowiedzi 4 MiB. Obsługiwany jest JSON zapisany w polu `response.content.text` jako tekst lub jako base64. Kod zakończenia 0 oznacza co najmniej jedną zweryfikowaną migawkę i kompletność wybranych odpowiedzi. Kod 1 oznacza brak weryfikowalnej migawki, pominiętą treść odpowiedzi lub błąd w wybranym materiale. Kod 2 oznacza błąd wejścia. `UNKNOWN` jest ważnym werdyktem dla podpisanej migawki z niewystarczającym dowodem. Nagłówki, ciasteczka, parametry zapytania i treści odpowiedzi pozostają poza wynikiem. Kopie tej samej podpisanej migawki liczone są osobno jako duplikaty.

Podpis poświadcza archiwalną odpowiedź i integralność jej treści. Czas i pochodzenie samego pliku HAR zależą od sposobu rejestracji. Badanie bieżącej świeżości wymaga osobnego zapytania do działającego obserwatora. Test importera używa podpisanej odpowiedzi z serii B-wydanie osadzonej w skonstruowanym pliku HAR, również w reprezentacji base64. Eksport z żywej instalacji ARTEX pozostaje osobną integracją. Dokumentacja ARTEX opisuje wymianę ruchu w formacie HAR 1.2. [Opis formatu w ARTEX](https://github.com/BaaRai/ARTEX/blob/becc47a58fa8859274a9fcd5cd9e599173f5445b/docs/traffic-har.md)

W repozytorium dołączono [syntetyczny przykład HAR](przyklad-har/syntetyczny.har) i [publiczny klucz tej próbki](przyklad-har/observer.pub). To zarchiwizowana odpowiedź B w formacie HAR. Polecenie w głównym katalogu projektu:

```sh
python -m transakcje.har_read transakcje/przyklad-har/syntetyczny.har --origin https://capture.invalid:8011 --observer-pub transakcje/przyklad-har/observer.pub
```
