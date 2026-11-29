# Jak powtórzyć porównanie na własnym stanowisku

Polecenia wykonuje się z katalogu głównego repozytorium. Przeliczenie archiwum jest niezależne od dostępności GPU, modeli i usług sieciowych. Do ponownej inferencji potrzebne są działające lokalne serwery i pliki modeli o wskazanych skrótach. Znaczenie klas i dobór przypadków opisuje [protokół](PROTOKOL.md).

## Przeliczenie opublikowanych odpowiedzi

```powershell
$badanie = "walidacja/duze-modele"
python -m transakcje.large_model_report $badanie "$badanie/qwen7b" "$badanie/qwen32b" "$badanie/gptoss64" --configuration Qwen-7B-512 "$badanie/korpus-105" "$badanie/qwen7b512" --configuration Qwen-32B-512 "$badanie/korpus-105" "$badanie/qwen32b512" --configuration GPT-OSS-512 "$badanie/korpus-105" "$badanie/gptoss512" --repeat-prefix "$badanie/qwen32b" "$badanie/qwen32b-partial" --order-probe "$badanie/qwen7b" "$badanie/order-qwen7b" --order-probe "$badanie/qwen32b" "$badanie/order-qwen32b" --order-probe "$badanie/gptoss64" "$badanie/order-gptoss" --out wynik-lokalny.json.gz --csv wynik-lokalny.csv.gz
```

Program buduje lokalne księgi kalibracyjne, odtwarza wyrocznie i sprawdza, czy identyfikator sprawy, skrót promptu i odpowiedzi bazowe z każdego pliku pasują do zamrożonej obserwacji. Weryfikuje tożsamość podaną w dziennikach przebiegu oraz ponownie interpretuje zapisane końcowe odpowiedzi. Nowa próba pomiaru tożsamości modelu wymaga dostępu do odpowiedniego lokalnego serwera.

## Wykonanie nowych wywołań

```powershell
$nowy = "pomiary-$(Get-Date -Format yyyyMMdd-HHmmss)"
python -m transakcje.large_model_eval prepare --out "$nowy/korpus"
python -m transakcje.large_model_eval run --dataset "$nowy/korpus" --out "$nowy/qwen7b" --model qwen2.5-coder:7b --expected-digest dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364
python -m transakcje.large_model_eval run --dataset "$nowy/korpus" --out "$nowy/qwen32b" --model qwen2.5-coder:32b --expected-digest b92d6a0bd47ee79114298de0177bf920c05a706d12633950b3936778492bef41
python -m transakcje.local_completion_backend run "$nowy/korpus" "$nowy/gptoss64" --model-name gpt-oss-20b-MXFP4.gguf --digest 27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901 --max-tokens 64
```

Jeżeli lokalny serwer llama.cpp nie zwraca ścieżki pliku GGUF, podaj własny, zaufany plik przez `--model-file`. Dziennik wynikowy zawiera publiczną nazwę i skrót. Każda sprawa ma jedno zarezerwowane miejsce w lokalnym dzienniku. Przerwany przebieg można wznowić tymi samymi parametrami, dodając `--resume`. Jeśli wynik wywołania będącego w toku został utracony, zapis pozostaje oznaczony jako brak odpowiedzi.

Osobną kalibrację budżetu GPT-OSS wykonuje się według warunku z protokołu.

```powershell
python -m transakcje.large_model_eval prepare --out "$nowy/korpus-105" --per-profile 1
python -m transakcje.local_completion_backend run "$nowy/korpus-105" "$nowy/gptoss512" --model-name gpt-oss-20b-MXFP4.gguf --digest 27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901 --max-tokens 512
```

Dodatkowe kontrole obu modeli Qwen w tym samym budżecie 512 korzystają z tego samego katalogu 105 przypadków.

```powershell
python -m transakcje.local_budget_control --dataset "$nowy/korpus-105" --out "$nowy/qwen7b512" --model qwen2.5-coder:7b --expected-digest dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364 --max-tokens 512
python -m transakcje.local_budget_control --dataset "$nowy/korpus-105" --out "$nowy/qwen32b512" --model qwen2.5-coder:32b --expected-digest b92d6a0bd47ee79114298de0177bf920c05a706d12633950b3936778492bef41 --max-tokens 512
```

[Oryginalny plan zmiany kolejności pól i komendy dla obu silników](../../docs/KONTROLA_KOLEJNOSCI.md) · [Odbiornik pasywnych dowodów HAR](pasywny-har/README.md)
