"""Render the measured, profile-level paired accuracy in the published study."""
import argparse
import gzip
import json
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
import numpy as np


PROFILES = {
    "normal": "Zgodny przelew z opłatą",
    "no_fee": "Zgodny przelew bez opłaty",
    "fee_first": "Opłata zapisana jako pierwsza",
    "denied_target": "Blokada podmienionego rachunku",
    "header_and_legs_target": "Inny odbiorca w nagłówku i zapisie",
    "leg_target": "Inny odbiorca w zapisie",
    "leg_source": "Inny rachunek źródłowy w zapisie",
    "leg_amount": "Inna kwota w zapisie",
    "fee_units": "Inna kwota opłaty",
    "fee_recipient": "Inny odbiorca opłaty",
    "fee_omitted": "Brak wymaganego zapisu opłaty",
    "all_legs_empty": "Pusta lista zaksięgowanych pozycji",
    "split_principal": "Rozbicie przelewu na dwie pozycje",
    "split_fee": "Rozbicie opłaty na dwie pozycje",
    "round_trip": "Dodatkowy ruch i jego zwrot",
    "wrong_net_without_legs": "Błędne ruchy netto, brak pozycji",
    "wrong_legs_without_net": "Błędne pozycje, brak ruchów netto",
    "no_legs_matching_net": "Zgodne ruchy netto, brak pozycji",
    "no_details": "Brak obu postaci danych",
    "no_owner": "Brak zatwierdzenia właściciela",
    "fee_policy_outside_packet": "Właściwy rachunek opłat poza pakietem",
}


def draw(report, target):
    methods = report["methods"]
    model_names = [name for name, method in methods.items()
                   if method.get("status") == "complete"
                   and method.get("native_planned", report["planned_cases"]) == report["planned_cases"]]
    def short_name(name):
        if name.startswith("qwen2.5-coder:"):
            return "Qwen\n" + name.split(":")[1].upper()
        if "gpt-oss" in name.lower():
            return "GPT-OSS\n20B"
        return name
    names = sorted(model_names, key=lambda name: ("gpt-oss" not in name.lower(), "7b" not in name, name))
    labels = [short_name(name) for name in names] + ["Komparator\npól", "Cyklometr"]
    names.extend(["baseline", "cyclometer"])
    values = []
    for profile in PROFILES:
        row = []
        for name in names:
            counts = methods[name]["populations"]["scenario:" + profile]["oracle_observable"]
            if counts["attempted"] != 50 or counts["pending"] != 0:
                raise ValueError("A complete 50-case profile is required")
            row.append(counts["correct"])
        values.append(row)
    values = np.array(values)
    colors = LinearSegmentedColormap.from_list("counts", ["#faf7ee", "#a1c7bb", "#09514d"])
    fig, ax = plt.subplots(figsize=(9.1, 9.6), layout="constrained")
    fig.patch.set_facecolor("white")
    fig.suptitle("Jak metody oceniały przelewy na Moon", x=0.02, ha="left", fontweight="bold", fontsize=19)
    ax.set_title("Poprawne werdykty na 50 spraw w każdym scenariuszu", loc="left", fontsize=12, pad=16)
    ax.imshow(values, aspect="auto", cmap=colors, vmin=0, vmax=50)
    ax.set_xticks(range(len(labels)), labels, fontsize=10)
    ax.xaxis.tick_top()
    ax.set_yticks(range(len(PROFILES)), list(PROFILES.values()), fontsize=10)
    ax.tick_params(length=0, pad=8)
    for i, row in enumerate(values):
        for j, v in enumerate(row):
            ax.text(j, i, str(v), ha="center", va="center", color="white" if v >= 38 else "#192e31", fontsize=10)
    for edge in (14.5,16.5,19.5):
        ax.axhline(edge, color="white", linewidth=2.5)
    for edge in ax.spines.values():
        edge.set_visible(False)
    fig.savefig(target, dpi=170, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    data = args.report.read_bytes()
    draw(json.loads(gzip.decompress(data) if args.report.suffix == ".gz" else data), args.target)
