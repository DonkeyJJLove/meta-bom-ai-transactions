# Rozruch istniejącego portalu na Railway VM

Po wybudzeniu maszyny ruch może najpierw trafić do wbudowanego serwera podglądu na porcie 8079. Konfiguracja w tym katalogu pozwala mu od razu pokazać pliki aktywnego wydania z `/opt/metabom-releases/live/portal/static`. Odsyłacze do katalogu i przykładów prowadzą do odpowiadających im stron. Wywołania API przechodzą do procesu Meta-SBOM na porcie 8080. Podczas oczekiwania na ten proces odczyt gotowości i wywołania API mogą zwrócić HTTP 503. Dopiero odpowiedź API i odczyt świadka pozwalają rozliczyć konkretną sprawę.

Skrypt rozruchowy podglądu uruchamia w tle `wake-api`. Pomocnik wysyła żądanie `/_ping` przez lokalne gniazdo Dockera, co umożliwia aktywację demona. O wznowieniu istniejącego kontenera decyduje jego polityka `unless-stopped`. Ręczne zatrzymanie usługi przez operatora pozostaje skuteczne. Docker ma dotychczasowe montowania katalogu wydań i stanu.

## Instalacja

Poniższa procedura dotyczy maszyny z wdrożonym kontenerem `metabom-preview`, skonfigurowanym portem 8080 i natywnym serwerem podglądu Railway. Skopiuj ten katalog z zaufanej wersji repozytorium na tę samą maszynę. W jej sesji administracyjnej uruchom polecenie z katalogu głównego kopii repozytorium.

```sh
python3 portal/railway/install.py install
```

Instalator wymaga Pythona 3.11 lub nowszego na Linuksie z obsługą `pidfd`, działającego Dockera, poleceń systemowych używanych przez oryginalny launcher i plików aktywnego wydania. Sprawdza zastany skrypt, Caddyfile, stronę powitalną i politykę kontenera. Przy pierwszej instalacji zapisuje oryginały wraz z ich trybem i właścicielem w `/opt/metabom-boot/pre-availability-20261130/`. Każda operacja zakłada wyłączną blokadę. Kolejne uruchomienia korzystają z tej samej kopii.

| Plik na VM | Zmiana |
|---|---|
| `/usr/local/bin/railway-preview-server` | Po pierwszym wierszu oryginału pojawia się asynchroniczne wywołanie pomocnika. |
| `/opt/metabom-boot/wake-api` | Uruchamialna kopia [wake-api.sh](wake-api.sh). |
| `/etc/railway/preview-server/Caddyfile` | Serwowanie publicznych plików i przekazywanie wywołań do API zgodnie z [preview.Caddyfile](preview.Caddyfile). |
| `/app/index.html` | [Strona oczekiwania](pending.html). Sprawdza gotowość metodą GET i po jej uzyskaniu wraca pod wybrany adres. |

Instalator zleca zakończenie wyłącznie instancji Caddy uruchomionej z plikiem konfiguracji Railway. Sprawdza ścieżkę binarną, argumenty i deskryptor procesu. Następnie czeka, aż natywny nadzorca uruchomi nową instancję, i porównuje bajty strony głównej z aktywnym wydaniem. Błąd kontroli uruchamia przywracanie poprzedniej konfiguracji. Procedura dotyczy warstwy dostępu HTTP. Sygnatury, klucze i księga znajdują się w istniejącym stanie aplikacji.

## Kontrola po instalacji

Na VM oba odczyty gotowości powinny zwrócić JSON z `ok` równym `true`. Sumy SHA-256 obliczone dla pliku na dysku i strony podglądu powinny być identyczne.

```sh
curl -fsS http://127.0.0.1:8080/healthz
curl -fsS http://127.0.0.1:8079/healthz
sha256sum /opt/metabom-releases/live/portal/static/index.html
curl -fsS http://127.0.0.1:8079/ | sha256sum
```

Próbę po uśpieniu wykonuje się z zewnątrz. Zakończ sesję SSH i pozwól maszynie przejść w stan uśpienia według zasad platformy. Pierwsze żądanie skieruj na publiczną stronę główną lub bezpośrednio na kartę katalogu. Zapisz godzinę, bajty pierwszej odpowiedzi, początkowy stan API i moment gotowości. Otwarcie SSH przed tym pomiarem samo może wybudzić maszynę. Bezpłatny podgląd podlega cyklowi życia usługi hostingowej.

Z komputera poza Railway możesz porównać odpowiedzi publicznego adresu z pięcioma plikami tej wersji portalu i sprawdzić typ oraz treść odpowiedzi API. Polecenie wykonuje wyłącznie odczyty.

```sh
python -m portal.railway.check_public
```

W odbiorze z 30 listopada 2026 r. pierwsze wejście po 6 min 36 s bez żądań testera zwróciło plik aktywnego wydania. Przeglądarka na Moon przeszła z katalogu do próby dostawcy i wyświetliła wyniki pięciu wariantów. W osobnej próbie wyłączonego backendu kopia konfiguracji podglądu na tej samej VM poprawnie podała stronę oraz odpowiedź gotowości HTTP 503. Znacznik startu kontenera w przedziale bezczynności był ten sam. Pełne uśpienie maszyny w tym przedziale pozostaje nieustalone. [Odczyty i parametry odbioru](odbior-2026-11-30.json)

## Przywracanie konfiguracji Railway

Na tej samej VM, korzystając z tej samej wersji plików, uruchom polecenie.

```sh
python3 portal/railway/install.py rollback
```

Polecenie odtwarza trzy oryginalne pliki i ich uprawnienia, usuwa rozpoznaną kopię pomocnika i sprawdza stronę źródłową na porcie 8079. Archiwum oryginałów pozostaje dostępne do późniejszej weryfikacji. Jeżeli operator lub dostawca zmienił którykolwiek z tych plików, instalator zgłosi rozbieżność przed zastąpieniem.
