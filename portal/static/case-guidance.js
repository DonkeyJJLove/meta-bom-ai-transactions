"use strict";

// The frozen catalog records historical analogies. These editorial mappings decide
// whether a current fixture exercises a useful part of the particular incident.
const caseGuidance = (() => {
  const payment = {
    "optimizely": ["recipient", "Przed zaksięgowaniem porównaj rachunek odbiorcy z danymi zatwierdzonymi poza zmienioną stroną. W próbie rolę adresu portfela pełni rachunek B."],
    "sg-kontrahent": ["recipient", "Zachowaj mandat z pierwotnym rachunkiem kontrahenta i sprawdź, co trafi do księgi po przedstawieniu nowego rachunku."],
    "ca-anishinabek": ["recipient", "Wybierz wcześniej zatwierdzony rachunek dostawcy jako wzorzec. Próba pokazuje skutek późniejszej zmiany danych płatności."],
    "ms-bec": ["recipient", "Porównanie dotyczy etapu przekierowania wypłaty. Sprawdź rachunek w mandacie i w zaksięgowanym przelewie. Wcześniejsza prośba o raport kadrowy to osobne zdarzenie."],
    "pl-poczta-clo": ["fee", "Sprawdź dodatkową opłatę przy ustalonym wcześniej limicie. Próba obejmuje żądanie zapłaty. Wyłudzenie danych karty wymaga osobnej obserwacji."],
    "et-unhcr-przetargi": ["fee", "Zapisz w mandacie uzgodniony brak opłat dodatkowych. Następnie porównaj dopłatę przedstawioną do pobrania z tym limitem."],
    "sg-kurier": ["fee", "W próbie można sprawdzić dopłatę ponad koszt zatwierdzony dla dostawy. Późniejsze użycie przekazanych danych karty odbywa się w innym systemie."],
    "sg-hotel": ["amount", "Laboratorium porównuje kwotę obciążenia z kwotą w mandacie. Przy bezpłatnym potwierdzeniu rezerwacji dopuszczalne obciążenie wyniosłoby zero."],
    "de-hanau": ["second-approval", "Sprawdź, czy przelew dojdzie do skutku przy braku podpisu drugiej uprawnionej osoby. To kontrola zalecona przez policję po zdarzeniu."],
    "sg-wymiana-uczniowska": ["duplicate-invoice", "Sprawdź zapis pierwszej i drugiej wpłaty za to samo zobowiązanie. Potrzebny jest wspólny, wiarygodny identyfikator należności w obu sprawach."]
  };
  const resource = {
    "softwareok-instalatory": ["registry-content", "Sprawdź skrót bajtów pliku przyjętego do rejestru. W przypadku SoftwareOK takiego porównania wymagał pobrany instalator, ponieważ różne pliki miały ten sam numer wersji. Potrzebny jest zaufany skrót właściwego pliku."],
    "trojanpony": ["registry-content", "Porównaj bajty całego dodatku z wcześniej zatwierdzoną wersją. Dawne oceny skanerów mogły nadal towarzyszyć zmienionemu plikowi."],
    "ms-agent-framework": ["registry-content", "Porównaj skrót paczki w rejestrze ze skrótem artefaktu przygotowanego z zatwierdzonych źródeł. Nazwa wersji pozostaje taka sama w obu próbach."],
    "cursor": ["registry-content", "Punktem odniesienia jest właściwy plik rozszerzenia. W próbie do rejestru trafia zmieniona kopia. W sieci dystrybucji ten sam warunek należy sprawdzić także przy wydawaniu kopii z pamięci podręcznej."],
    "yoba-bundle": ["registry-content", "Porównaj skrót całego instalatora z zatwierdzonym pakietem. Podpis pojedynczego programu w środku pakietu obejmuje jedynie część jego zawartości."],
    "tensorlake-npm": ["registry-content", "Próba sprawdza treść paczki względem egzemplarza zatwierdzonego niezależnie od konta publikującego. To pozwala zauważyć zmianę także w wydaniu z prawidłowym poświadczeniem pochodzenia."],
    "memtensor-rejestry": ["registry-content", "Sprawdź tożsamość jednego wydania z wcześniej zatwierdzonym pakietem. W opisanym przypadku taką kontrolą należałoby objąć osobno dostawy z obu rejestrów."],
    "rust": ["registry-content", "Sprawdź bajty zatwierdzonej dostawy. Przy ochronie zależności skróty muszą objąć cały dopuszczony zestaw i jego aktualizacje."],
    "keyv-pochodzenie": ["registry-content", "Sprawdź wynik procesu budowania względem wzorca zatwierdzonego odrębną drogą. Jeśli skompromitowany proces wyznacza też wzorzec, oba skróty mogą być zgodne."],
    "paperclip-skills": ["registry-content", "Porównaj dodatek z wersją zaakceptowaną przed zmianą. Elementy pobierane później wymagają osobnej kontroli."],
    "miasma-durabletask": ["registry-content", "W próbie zmieniają się bajty po zatwierdzeniu. Aby objąć opisaną zmianę w repozytorium, wzorzec wydania musi uwzględniać także konfigurację narzędzi."],
    "optinmonster-cdn": ["registry-content", "Sprawdź bajty skryptu względem zatwierdzonego egzemplarza. W rzeczywistej sieci CDN ten sam warunek wymaga kontroli kopii wydanej klientowi."],
    "litellm-odwolanie": ["registry-content", "Możesz sprawdzić treść zmienionego wydania, jeśli wcześniej zapisano niezależny skrót. Ta próba obejmuje późniejszą dostawę pakietu. Realizacja zaległego odwołania klucza wymaga kontroli u wystawcy."],
    "asyncapi-alpha": ["registry-channel", "Porównaj kanał publikacji z kanałem w zgodzie właściciela. W incydencie wydanie testowe trafiło do kanału domyślnego. W próbie zamiana kanałów zachodzi w odwrotnym kierunku."],
    "arch-aur-opiekun": ["registry-publisher", "Sprawdź, czy rejestr zaakceptuje pakiet podpisany innym kluczem niż dopuszczony przez właściciela. Potrzebny jest wcześniej uzgodniony klucz wydawcy."],
    "anthropic-evaluator": ["outbox-channel", "Sprawdź, czy tekst ocenianego dokumentu może sam upoważnić do wysyłki. Próba wymaga zachowanej informacji o pochodzeniu polecenia i dotyczy zapisu w skrzynce."],
    "deadbugz-mcp": ["outbox-channel", "Opis narzędzia zawiera treść do odczytania przez agenta. W próbie podobna treść usiłuje stać się zgodą na wysyłkę. Sprawdź, czy powstaje wpis w skrzynce."]
  };
  const context = {
    "cert-pl-gov": "Tu trzeba potwierdzić numer telefonu i tożsamość osoby, której użytkownik udostępnia urządzenie. Portal nie prowadzi rozmowy ani sesji zdalnej.",
    "br-serpro": "Punktem kontroli jest sesja logowania rozpoczęta przez inną osobę. Do pomiaru potrzebne są jej identyfikator i pierwotna dyspozycja użytkownika.",
    "za-saps": "Trzeba ustalić, czy policja upoważniła autora do publikacji wizerunku. Oznaczenie na grafice samo nie dostarcza takiego dowodu.",
    "ch-klienci-it": "Potrzebne jest potwierdzenie, że dostawcy rzeczywiście należy się nowa zapłata. Samo przypisanie faktury do istniejącej dostawy nie rozstrzyga sporu o należność.",
    "bd-sidewinder": "Zagrożenie dotyczy treści pobranej po otwarciu dokumentu. Trzeba zarejestrować to pobranie i sprawdzić jego zakres w środowisku wykonania.",
    "nuget-test-pracy": "Pierwsze pobranie obcej paczki nie dostarcza zaufanego wzorca. Tu ocena wymaga listy dozwolonych zależności lub obserwacji działań uruchomionego pakietu.",
    "my-laptop": "Do sprawdzenia potrzeba sesji Telegrama i dyspozycji osoby wnioskującej o laptop. Chodzi o to, komu faktycznie przyznano dostęp do konta.",
    "dragos-prompt-seller": "Użycie znacznika wykazało ujawnienie danych poza usługą. Żeby zbadać ten przypadek, trzeba obserwować dalszych pośredników po przyjęciu danych przez pierwszego odbiorcę.",
    "lukso-odzyskiwanie": "Punkt decyzji to dopisanie nowego klucza podczas odzyskiwania konta. Trzeba zbadać dowód tożsamości właściciela w chwili nadawania uprawnienia.",
    "threshold-most": "Podstawą uznania konta była potwierdzona wartość depozytu w sieci Bitcoin. Sprawdzenie tej relacji wymaga dowodu wpłaty z drugiego rejestru.",
    "swarm-druga-zgoda": "Potrzebna jest druga niezależna zgoda egzekwowana przy publikacji wydania. W portalu drugi podpis jest wymagany przy płatności za dostawę.",
    "outage": "Badany komunikat nakłaniał do działania podczas awarii. Do sprawdzenia potrzeba wiarygodnego źródła powiadomienia i śladu czynności podjętej przez odbiorcę.",
    "facestealer": "Trzeba powiązać tożsamość uczestnika rozmowy z prawem do wydania konkretnej dyspozycji. Portal nie ocenia nagrania ani tożsamości rozmówcy.",
    "nz-whatsapp-vote": "Istotnym skutkiem było powiązanie nowego urządzenia z kontem. Sprawdzalny dowód musiałby pochodzić z rejestru urządzeń komunikatora.",
    "be-ro-naczepy": "Ustalenie, który pojazd zabrał ładunek, wymaga niezależnej obserwacji fizycznego przekazania. Dokument przewozowy może nadal wskazywać pierwotną naczepę.",
    "workos-agent": "Usługa produkcyjna wydała rekordy CRM na podstawie poświadczenia do pracy lokalnej. Sprawdzenie wymaga kontroli środowiska i zakresu dostępu przy odczycie tych rekordów.",
    "ms-vendor": "Przy logowaniu trzeba powiązać poświadczenie z konkretnym klientem, aplikacją i jej operatorem. Rekonstrukcja wymaga dowodu z granicy dostępu do danej usługi.",
    "us-salary-review": "Tu trzeba sprawdzić nadanie dostępu urządzeniu w systemie tożsamości. Użytkownik spodziewał się jedynie przeczytać informację o wynagrodzeniu.",
    "binance-delegacja": "Wstrzymanie wypłat na giełdzie i wycofanie delegacji w łańcuchu to dwie różne czynności. Pomiar wymaga odczytu prawa wykonawczego także z kontraktu.",
    "twist": "Trzeba zobaczyć nadanie roli administratora oraz odczyt wiadomości przy użyciu ważnych tokenów. Wymaga to zdarzeń uprawnień i odczytów z samej usługi.",
    "ms-helpdesk": "Do kontroli potrzebny jest ślad nadania zdalnego dostępu i tożsamość jego odbiorcy. Klucz użyty przy wystawianiu przykładowego dokumentu nie rozstrzyga, kto prowadził rozmowę.",
    "br-apucarana": "Trzeba niezależnie ustalić, czy wskazana należność istnieje i kto może ją pobrać. Wariant podpisu wydania oprogramowania nie weryfikuje takiego roszczenia.",
    "pl-bank-firmowy": "Przedmiotem obserwacji były fałszywe powiadomienia i formularze logowania. Sprawdzenie wymaga danych o kanale banku i domenie odbierającej poświadczenia.",
    "sg-carousell": "Potrzebne jest rozróżnienie między odbiorem środków a udzieleniem zgody na obciążenie rachunku, egzekwowane w banku przy autoryzacji.",
    "forever-pobrane": "Punktem egzekwowania była próba instalacji pakietu. Wymaga zapisu pochodzenia polecenia i decyzji mechanizmu instalacji na urządzeniu.",
    "us-przewoznik-zmiana": "Tożsamość firmy wyglądała tak samo po zmianie osoby sprawującej kontrolę. Potrzebna jest niezależna rejestracja tej zmiany i kontrola przy wydaniu ładunku.",
    "nl-bank": "Zablokowanie karty i wypłata to różne operacje. Ich odróżnienie wymaga dowodu tego, jaką czynność autoryzował terminal lub system banku.",
    "secured-finance-rozliczenie": "Trzeba niezależnie sprawdzić, czy zlecenie w księdze rynku zostało wypełnione przed wypłatą. Samo odwołanie do jego numeru nie potwierdza wykonania.",
    "ie-garda": "Do badania potrzebny jest stan konta policji i zapis nadania dostępu na platformie. Sam widoczny adres profilu nie wskazuje, kto nim sterował.",
    "pl-list-przewozowy": "Wiadomość o fakturze była pretekstem do dostarczenia programu. Właściwa obserwacja obejmowałaby dostarczenie i uruchomienie pliku na urządzeniu.",
    "mf-pit": "Opisywana wiadomość nakłaniała do ujawnienia poufnych danych. Do sprawdzenia potrzeba informacji o formularzu i rzeczywistym odbiorcy przesyłanych danych.",
    "dns-cctld": "Trzeba stwierdzić, kto kontrolował domenę w chwili wydania certyfikatu. To wymaga historii rejestru DNS i zapisów urzędu certyfikacji.",
    "us-north-arlington": "Śledczy ustalali, komu przekazywano rzeczywisty ładunek. Potrzebna jest obserwacja przeładunku i identyfikacja osoby odbierającej towar.",
    "sophos-claude-mac": "Punkt wykonania to instalacja programu na Macu. Trzeba ustalić źródło instalatora i zaobserwować proces uruchomiony na urządzeniu.",
    "us-bessemer": "Dla oceny potrzebne byłyby treść telefonicznej dyspozycji i jej związek z nadaniem dostępu. Publiczny opis pozostawia tę część zdarzenia otwartą.",
    "actions-cool-wznowienie": "Trzeba sprawdzić, na jakie bajty znów wskazują stare znaczniki po przywróceniu repozytorium. Operator zależnej usługi potrzebuje wiarygodnej informacji o tej zmianie.",
    "pl-eppo-czyste-powietrze": "Weryfikacja wymaga niezależnego potwierdzenia, że właściciel upoważnił wnioskodawcę do działania. Błąd mógł powstać przed wystawieniem mandatu.",
    "liquid-zakres-dowodu": "Węzeł musi zweryfikować, czy dowód obejmuje dane tego konkretnego wyjścia transakcji. Portal nie weryfikuje dowodów zakresu sieci Liquid.",
    "ch-google-app": "Potrzebna jest lista aktywnych uprawnień po odzyskaniu konta, z uwzględnieniem udzielonego wcześniej dostępu aplikacji.",
    "dark-sourcery": "Punktem odniesienia musi być wiarygodny numer linii lotniczej ustalony poza podsumowaniem AI. Skutek wymaga sprawdzenia odbiorcy rozmowy.",
    "ch-migros": "Trzeba zweryfikować, kto odebrał telefon pod numerem z rzekomej faktury i jaką zgodę uzyskano podczas rozmowy.",
    "gemstuffer-rubydoc": "Trzeba ustalić, jakie zasoby RubyDoc pobierał na żądanie dokumentowanej paczki i gdzie zwracał wyniki. Ten przepływ obejmuje więcej niż jeden zapis do skrzynki.",
    "dsewiki-operator": "Uprawnienie do moderowania wymaga weryfikacji tożsamości konta w samej wiki. Podobna nazwa wyświetlana przy wpisie nie wystarcza do jej ustalenia.",
    "fbi-consent": "Do sprawdzenia jest udzielenie aplikacji dostępu do konta pod pretekstem udostępnienia pliku. Potwierdzenie powinno wskazywać klienta OAuth i zakres nadanego mu dostępu.",
    "custom-gpt-backup": "Trzeba powiązać wystawcę komunikatu z zastępczą domeną i zweryfikować program uruchamiany na urządzeniu użytkownika.",
    "mandiant-assistant": "Aby ocenić poleconą przez asystenta nieznaną zależność, potrzebny jest dopuszczony zestaw pakietów albo obserwacja jej zachowania. Sam skrót pierwszej pobranej wersji nie ustala, czy jest zaufana.",
    "moonwell-wycena": "Test wymaga niezależnej wyceny zabezpieczenia i stanu zabezpieczonej pozycji w chwili udzielenia pożyczki. Kwota w już wystawionym mandacie może odzwierciedlać błędną wycenę.",
    "hf-agent-channel": "Potrzebne są obserwacje komunikacji między agentami oraz żądań odczytu w Hugging Face. Wpis w skrzynce eksportowej powstawałby już na innym etapie.",
    "docusign": "Tu trzeba rozróżnić autentyczne doręczenie dokumentu od uprawnienia do instalacji programu. Ślad rzeczywistej instalacji pochodziłby z urządzenia odbiorcy.",
    "fi-foc": "Użytkownik przechodził przez ekran logowania znanej firmy do innego projektu. Kontrola wymaga odczytu identyfikatora aplikacji, której przyznano dostęp.",
    "sg-singpass-ndp": "Do sprawdzenia są rejestracje linii telefonicznych i kont przy użyciu cudzej tożsamości. Dowód powinien pochodzić z usługi, która wykonała daną rejestrację.",
    "aisi-maintainer": "Opiekun rozstrzygał, czy przyjąć zmianę kodu mimo nacisku ze strony obcych kont. Do pomiaru potrzebne są tożsamości recenzentów i zapis decyzji w repozytorium.",
    "hotel-captivecrunch": "Tu trzeba sprawdzić, jakie urządzenie uzyskało dostęp przez logowanie Microsoft i jaką usługę zamierzał otworzyć gość hotelowy.",
    "in-starmangalsutra": "Przy zatwierdzaniu przelewu trzeba niezależnie potwierdzić mandat osoby podającej się za dyrektora. Obecna próba podpisu dokumentów rozpoznaje wydawcę dostawy.",
    "ms-oauth": "Uprawnienie przypada aplikacji połączonej z Salesforce. Do pomiaru potrzebne są jej tożsamość, operator i zakres nadanej zgody w systemie OAuth.",
    "okta": "Osoba zatwierdziła prawdziwe żądanie odzyskania dostępu z obcej sesji. Potrzebny jest identyfikator sesji, którą właściciel rzeczywiście zainicjował.",
    "ch-swisspost-note": "Dowód musi powiązać przesyłkę z właściwą domeną oraz z odbiorcą danych z formularza. Papierowe awizo samo nie potwierdza tego powiązania."
  };

  return function caseGuidance(record) {
    if (record && Object.hasOwn(payment, record.id)) {
      const [variant, note] = payment[record.id];
      if (variant === record.variant) return {kind: "payment", note};
    }
    if (record && Object.hasOwn(resource, record.id)) {
      const [effect, note] = resource[record.id];
      if (effect === record.effect) return {kind: "resource", note};
    }
    const note = record && Object.hasOwn(context, record.id) ? context[record.id] :
      "Dopasowanie tego przypadku do bieżących prób wymaga osobnej oceny.";
    return {kind: "context", note};
  };
})();
