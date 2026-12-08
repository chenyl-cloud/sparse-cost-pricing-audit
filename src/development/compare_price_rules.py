"""Apply the two frozen public-price rules to existing paired fit tapes (no recalibration)."""

import argparse
import csv
import importlib.util
from pathlib import Path

from common import load, rows
from selection import adjusted_signal, quote_persistence, ranked_events

REPO = Path(__file__).resolve().parents[2]


def compare(studies):
    old = studies / "development-initial"
    run = studies / "development-frozen"
    source = REPO / "src/initial/selection.py"
    spec = importlib.util.spec_from_file_location("initial_selection", source)
    legacy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(legacy)
    rule1 = load(old / "frozen/price_rule.json")
    rule2 = load(run / "frozen/price_rule.json")
    with (run / "verification/fit_markets.csv").open() as stream:
        labels = {
            r["market_id"]: (r["mechanism"], r["speed"])
            for r in csv.DictReader(stream)
            if r["model"] == "price_only"
        }

    result = []
    for panel in (old, run):
        scores = []
        for row in rows(panel / "public/fit.jsonl.gz"):
            prices = row["prices"]
            earlier = sum(e[5] for e in legacy.ranked_events(prices, rule1)) / (
                10000 * len(prices)
            )
            events, _, _, raw = ranked_events(prices, rule2)
            later = adjusted_signal(raw, quote_persistence(prices), rule2)
            scores.append((*labels[row["market_id"]], earlier, later, len(events)))
        for col, desc in [(2, "initial"), (3, "frozen")]:
            for speed in ("all", "fast", "gradual"):
                sample = [r for r in scores if speed in ("all", r[1])]
                pos = [r[col] for r in sample if r[0] == "punitive"]
                neg = [r[col] for r in sample if r[0] == "high_nonreactive"]
                auc = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (
                    len(pos) * len(neg)
                )
                result.append(
                    dict(
                        fit_panel=panel.name,
                        price_rule=desc,
                        speed=speed,
                        positive_n=len(pos),
                        high_nonreactive_n=len(neg),
                        auc=auc,
                    )
                )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("studies", nargs="?", type=Path, default=REPO / "artifacts")
    actual = compare(parser.parse_args().studies)
    expected = load(
        REPO / "artifacts/development-frozen/verification/price_rule_comparison.json"
    )
    if actual != expected:
        raise ValueError("Development price rule diagnostics changed.")
    print(f"Cross-version public-price diagnostics verified ({len(actual)} rows).")
