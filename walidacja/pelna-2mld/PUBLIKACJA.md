# Wydanie wyników z Moon

Wydanie ma dwa osobne zestawy dowodów. Pierwszy odtwarza ręczną sesję operatora ARTEX i wiąże cztery odpowiedzi z wpisami w księdze. Drugi opisuje działanie algorytmu M7 na proceduralnie wygenerowanych sprawach. Publiczny raport ma podawać jednostkę każdego pomiaru, wersję kodu, miejsce wykonania, źródło oczekiwanej decyzji i mianownik.

## Zakres wydania z 29 listopada 2026 r.

Pierwotny protokół przewidywał dwa miliardy pełnych przejść M7. Operator ograniczył czas nowego badania do jednej godziny i po jej zakończeniu zlecił publikację wszystkich dotychczasowych materiałów. Pełna ścieżka zamknęła 8 788 096 spraw przed upływem godziny. Komparator wykonał dwa miliardy porównań na tym samym korpusie. Każdy z tych wyników ma osobny licznik i własny dowód. [Rozliczenie godziny](../godzina/README.md) · [Dokumentacja procesu i jego semantyki](../../docs/SEMANTYKA-PROCESOW.md)

Dwa wcześniejsze długie przebiegi mają własne manifesty, kody zakończenia, liczniki i zasady retencji. Materiał obejmuje zachowane rekordy, pełne raporty w zakresie retencji danego przebiegu oraz dostępne ślady otwartych bloków. Pasywne odpowiedzi modeli pochodzą z datowanego odczytu działającego badania. [Archiwum z próbkowaniem](pierwsza-kohorta-po-stop.json) · [Archiwum pełnych raportów](kohorta-v3-po-stop.json)

## Materiał wydania

Udostępnij opis cyklometru i Meta-BOM, źródła oraz wersje wykorzystanych zależności, protokół, kody generatora i niezależnego czytnika, datowane manifesty i sumy SHA-256. Dołącz zbiorcze statystyki każdej warstwy, dane bloków, wszystkie zachowane podpisane świadectwa, opis odtwarzania pól i materiał z ręcznej sesji ARTEX. Dwa miliardy odczytanych wejść oraz dwa miliardy wywołań komparatora mają własne liczniki. Zawartość i integralność dostarczonych plików sprawdź po pobraniu z publikacji. Klucze prywatne i poświadczenia pozostają na stanowisku.

Duże archiwa danych można udostępnić w częściach jako załączniki wydania w repozytorium, z indeksem i skrótami każdej części. Dla deterministycznie spakowanego korpusu sprawdź na Moon, że rozpakowanie odtwarza każdy z 200 skrótów surowych wejść. Pliki źródłowe i dokumentację powiąż ze stałym identyfikatorem wydania.

Przed przesłaniem policz bajty i liczbę części. GitHub dokumentuje limit 1000 załączników w wydaniu i rozmiar pojedynczego pliku poniżej 2 GiB. Gdy archiwum wymaga wielu zestawów załączników, przygotuj wspólny indeks w repozytorium i skoordynuj udostępnienie całości po audycie. Do tego czasu materiały pozostają na Moon. Po opublikowaniu sprawdź rozmiar i SHA-256 każdej pobranej części. [Limity załączników GitHub Releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases#storage-and-bandwidth-quotas)

[Protokół](PROTOKOL.md) · [Dokumentacja dużych plików GitHub](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github)
