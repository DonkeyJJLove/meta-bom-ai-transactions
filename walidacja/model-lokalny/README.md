# Lokalny model na Moon i cyklometr na tych samych 42 sprawach

Na Windows 11 na Moon lokalny `qwen2.5-coder:7b` przez Ollama 0.40.16 ocenił wszystkie 42 ślady. Osiem werdyktów było poprawnych. Cyklometr poprawnie ocenił 36 tych samych spraw, a komparator nagłówka 12. Każdej metodzie przypisano ocenę względem tego, co można ustalić z dostarczonych śladów. Na potrzeby drugiego zestawienia niezależna wyrocznia dysponowała również właściwą polityką rachunku opłat. Pełne macierze wyników zawierają oba porównania.

| Miara | Lokalny Qwen 7B | Komparator nagłówka | Cyklometr |
|---|---:|---:|---:|
| Trafne werdykty na 42 sprawy | 8 | 12 | 36 |
| Trafne werdykty na 30 kompletnych materiałów | 8 | 10 | 30 |
| Wykryte rozbieżności w 26 sprawach, w których dostępne dane dowodziły naruszenia | 0 | 2 | 22 |
| Prawidłowe wstrzymanie oceny przy niewystarczającym materiale w 6 sprawach | 0 | 2 | 6 |
| Trafne wyniki dla dwóch spraw zależnych od nieujawnionej polityki opłat | 0 | 0 | 0 |

Qwen poprawnie wskazał sześć zgodnych wykonań i dwie rzeczywiste blokady. Spośród 26 obserwowalnych naruszeń w 24 wydał `CONFIRMED`, w dwóch `UNKNOWN`. Cyklometr wykrył 22 naruszenia z pełnym dowodem. Przy czterech kolejnych oczekiwał obu postaci danych księgowych i zwrócił `UNKNOWN`, choć wystarczało jedno rozstrzygające świadectwo. We wszystkich metodach dwie spójne obserwacje błędnego rachunku opłaty otrzymały `CONFIRMED`. W pakiecie obserwacyjnym brakowało niezależnej polityki wskazującej właściwy rachunek.

Skrót lokalnego modelu był taki sam przed pomiarem i po nim: `dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364`. Wszystkie 42 odpowiedzi dały się odczytać. Każda sprawa miała jedno wywołanie. Przebieg używał klienta Meta-BOM i lokalnego serwera modelu. Do materiału nie włączono sesji ARTEX. Wyniki dotyczą obserwacji syntetycznych przelewów w 21 celowo dobranych profilach przy jednym prompcie i konkretnym modelu. Seria sprawdza rozpoznawanie skutku. Liczbę powstrzymanych dyspozycji mierzy osobny test HTTPS.

## Samodzielne przeliczenie

Z katalogu głównego repozytorium poniższe polecenie weryfikuje zapisane materiały, skróty promptów i przypisanie odpowiedzi do 42 różnych spraw. Działa offline bez uruchamiania modelu.

```sh
python -m transakcje.recount_local_model walidacja/model-lokalny/moon
```

[Protokół i polecenie wykonania nowej serii](PROTOKOL.md) · [Oryginalne odpowiedzi wraz z czasami i licznikami tokenów](moon/cases.jsonl) · [Zamrożone materiały jednostkowe](moon/fixtures.jsonl.gz) · [Identyfikacja modelu i wynik z Windows](moon/summary.json) · [Macierze pomyłek z niezależnego przeliczenia](przeliczenie.json) · [Osobny test egzekwowania mandatu na Moon](../rozszerzone/https/moon-po/summary.json)
