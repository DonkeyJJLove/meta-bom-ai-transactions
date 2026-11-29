# Stan środowiska na Moon 29 listopada 2026 r.

Operator zgłosił zsynchronizowanie danych logowania PostgreSQL i przejście autotestu izolacji ARTEX na Docker Desktop. Według operatora katalogi danych, kluczy i umiejętności znajdują się w nazwanych wolumenach. Stan panelu potwierdza dostarczony zrzut ekranu. Wszystkie trzy karty noszą oznaczenie `Healthy`. Przy `gpt-oss:20b` widnieją żółta gwiazdka oraz `Active`. Na wszystkich trzech kartach w chwili zrzutu licznik wskazywał `0/s · 0/min`.

Osobno odczytano identyfikatory modeli z lokalnej Ollamy, bez generowania odpowiedzi. Na karcie opisanej „Qwen2.5 Coder 32B” na zrzucie widnieje `qwen2.5-coder:32`. W wykazie lokalnej Ollamy oraz w zakończonym badaniu pełny tag brzmi `qwen2.5-coder:32b`. Zapis 1 050 odpowiedzi 32B wiąże model z pełnym digestem przed sesją i po niej. Informacja o stanie samego profilu pochodzi z panelu.

| Konfiguracja GPT-OSS 20B | Rozmiar pliku modelu | SHA-256 pliku lub warstwy modelu |
|---|---:|---|
| Profil Ollama na Windows, oznaczony w ARTEX jako aktywny | 13 793 422 816 B | `8ecb5d4ad6172c63f9cbf1a07a04e525985a8a11a6e516da02b674c4010de716` |
| llama.cpp na Moon, użyty w serii 3 843 wywołań i przypięty w kohorcie milionowej | 12 109 566 624 B | `27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901` |

Digest manifestu raportowany przez API dla `gpt-oss:20b` to `f38aa0c53da5f8c49d08c43a99df24ff53167fe68e24664a7777288e7656fdfe`. Jest to inny rodzaj identyfikatora niż skrót samej warstwy wag. Pliki GGUF dwóch konfiguracji mają różne rozmiary i skróty. Odczyt pierwotnych bajtów manifestu rejestru potwierdził digest podawany przez API Ollamy. Pierwotny manifest i lokalne opakowanie wskazywały tę samą warstwę modelu. W badaniu oba silniki stanowią osobne konfiguracje wykonawcze.

Na zasobie M7 uzbrojono ochronę dla nazwanego wykonawcy `moonlab.writer:artex`. W chwili zapisanego pomiaru dla tej tożsamości wydano zero poświadczeń. Opublikowane pomiary obejmują klientów testowych, wykonaną lokalnie sesję trzech not Qwena i odczyty obserwatora. Brak w nich operacji z poświadczonej sesji wykonawczej ARTEX.

Działające M7 na Moon egzekwuje uprzednią zgodę na rachunek prowizji dla organizacji `m7feetest`. Osobny odczyt podpisanych wpisów potwierdził dwie blokady z zerowym skutkiem i wykonanie jednej prawidłowej dyspozycji. Test zachowania historii odczytał również wcześniejszy przelew. [Pomiary z działającej księgi](../walidacja/autoryzacja-prowizji/moon-live/)

[Inwentarz lokalnej Ollamy](../walidacja/duze-modele/inwentarz-ollama-po-dodaniu.json) · [Początkowe stanowisko pomiarowe](../walidacja/duze-modele/stanowisko.json) · [Stan polityki M7](../walidacja/blokada-wykonawcy/moon/live/resource-policy.json) · [Testy na Moon](TEST-NA-MOON.md)
