"""Reconstruct the initial development budgets, scores and calibration."""

import argparse
import csv
import gzip
import hashlib
import json
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path

REFERENCE = Path(__file__).resolve().parents[2] / "artifacts/development-initial"
ROOT = REFERENCE


def read_json(path):
    return json.loads((ROOT / path).read_text())


def json_rows(path):
    with gzip.open(ROOT / path, "rt") as src:
        yield from (json.loads(line) for line in src)


def csv_rows(path):
    with (ROOT / path).open(newline="") as src:
        return list(csv.DictReader(src))


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def close(left, right):
    if not math.isclose(left, right, rel_tol=1e-12, abs_tol=1e-12):
        raise AssertionError((left, right))


def main():
    contract = read_json("frozen/selection_seal.json")["sha256"]
    assert all(sha(ROOT / p) == h for p, h in contract.items())
    selector = read_json("logs/03_select.json")["opens"]
    assert set(selector["read"]) == {
        "public/design.json",
        "public/fit.jsonl.gz",
        "public/calibration.jsonl.gz",
        "frozen/price_rule.json",
    }
    design = read_json("public/design.json")
    d = design["demand"]
    a, b, cross = d["intercept"], d["own_slope"], d["cross_slope"]
    scale, periods = design["ticks_per_unit"], design["periods"]
    methods = design["selection"]["methods"]
    cases = {(m, bgt) for m in methods for bgt in (5, 10)}
    members = read_json("fit/members.json")
    neg, competitive = set(members["negative"]), set(members["competitive"])
    fit, scored = {}, {}
    market_sets, policy_sets, path_sets = {}, {}, {}
    event_counts, fallback, quantities = {}, {}, {}
    gap_samples = []
    for split in ("fit", "calibration"):
        mids, pids, paths = set(), set(), set()
        market_sets[split], policy_sets[split], path_sets[split] = mids, pids, paths
        counts, sources, charges, nlist = [], Counter(), 0, 0
        receipts = iter(json_rows("audit/" + split + ".jsonl.gz"))
        prices = json_rows("public/" + split + ".jsonl.gz")
        plans = json_rows("plans/" + split + ".jsonl.gz")
        for pub, plan in zip(prices, plans, strict=True):
            assert set(pub) == {"market_id", "policy_id", "path_id", "prices"}
            mid, pid, path = (pub[k] for k in ("market_id", "policy_id", "path_id"))
            assert mid not in mids and pid not in pids
            mids.add(mid)
            pids.add(pid)
            paths.add(path)
            tape = pub["prices"]
            assert len(tape) == periods
            if split == "fit" and mid in neg:
                gap = [p - q for p, q in tape]
                gap_samples.extend(
                    abs(gap[t] - statistics.median(gap[t - 20 : t]))
                    for t in range(20, len(gap) - 5)
                )
            counts.append(len(plan["events"]))
            signal = sum(event[-1] for event in plan["events"]) / (scale * periods)
            assert signal == plan["public_signal"]
            requests = plan["requests"]
            assert {(v["method"], v["budget"]) for v in requests} == cases and len(
                requests
            ) == len(cases)
            for req in requests:
                paid = next(receipts)
                for k in ("market_id", "policy_id", "path_id"):
                    assert pub[k] == plan[k] == paid[k]
                method, budget = req["method"], req["budget"]
                assert (method, budget) == (paid["method"], paid["budget"])
                assert [rec[:2] for rec in paid["records"]] == req["points"]
                times = [rec[0] for rec in paid["records"]]
                assert (
                    len(times) == len(set(times)) == budget
                    and min(times) >= 1
                    and max(times) <= periods
                )
                reasons = Counter(rec[1] for rec in paid["records"])
                sources[(method, budget, "filled")] += reasons["fallback"]
                sources[(method, budget, "affected")] += reasons["fallback"] > 0
                nlist += 1
                charges += budget
                if split == "fit" and (method, budget, mid in neg) != (
                    "random",
                    10,
                    True,
                ):
                    continue
                residuals = []
                for t, _, x, y in paid["records"]:
                    c1, c2 = x / scale, y / scale
                    # Alternative solution in the sum and difference coordinates.
                    pair_sum = (2 * a + b * (c1 + c2)) / (2 * b - cross)
                    pair_diff = b * (c1 - c2) / (2 * b + cross)
                    p1, p2 = tape[t - 1]
                    residuals.extend(
                        (
                            p1 / scale - (pair_sum + pair_diff) / 2,
                            p2 / scale - (pair_sum - pair_diff) / 2,
                        )
                    )
                if split == "fit":
                    fit[mid] = signal, residuals
                else:
                    scored[mid, method, budget] = signal, residuals
        assert next(receipts, None) is None
        event_counts[split] = {
            "events": sum(counts),
            "zero_event_markets": counts.count(0),
            "min": min(counts),
            "max": max(counts),
        }
        fallback[split] = {
            f"{m}/B{bgt}": {
                "filled": sources[m, bgt, "filled"],
                "markets": sources[m, bgt, "affected"],
            }
            for m in methods
            for bgt in (5, 10)
        }
        quantities[split] = {
            "markets": len(mids),
            "independent_paths": len(paths),
            "lists": nlist,
            "charged_periods": charges,
        }
    for groups in (market_sets, policy_sets, path_sets):
        assert groups["fit"].isdisjoint(groups["calibration"])
    assert len(path_sets["calibration"]) == len(market_sets["calibration"]) == 200
    assert set(fit) == neg
    rule = read_json("frozen/price_rule.json")
    gap_samples.sort()
    assert len(gap_samples) == rule["eligible_fit_windows"]
    assert (
        gap_samples[math.ceil(0.975 * len(gap_samples)) - 1]
        == rule["gap_threshold_ticks"]
    )

    score_rule = read_json("frozen/score_rule.json")
    avg = statistics.fmean
    offset = avg(r for mid in competitive for r in fit[mid][1])
    close(offset, score_rule["offset"])

    def cost(residuals):
        return avg(max(0.0, x - offset) for x in residuals)

    signals, costs = zip(*[(s, cost(r)) for s, r in fit.values()])
    pm, ps = avg(signals), statistics.stdev(signals)
    cm, cs = avg(costs), statistics.stdev(costs)
    for actual, key in zip(
        [pm, ps, cm, cs], ["price_mean", "price_sd", "cost_mean", "cost_sd"]
    ):
        close(actual, score_rule[key])
    raw = csv_rows("calibration/scores.csv")
    thresholds = {
        (r["method"], int(r["budget"])): r for r in csv_rows("frozen/thresholds.csv")
    }
    assert thresholds.keys() == cases
    observed, scores_by_case = set(), defaultdict(list)
    max_error = 0
    for row in raw:
        mid, method, budget = row["market_id"], row["method"], int(row["budget"])
        key = (mid, method, budget)
        assert key not in observed
        observed.add(key)
        signal, residuals = scored[key]
        cz, pz = (cost(residuals) - cm) / cs, (signal - pm) / ps
        close(cz, float(row["cost_z"]))
        close(pz, float(row["price_z"]))
        original = float(row["score"])
        close(original, min(cz, pz))
        max_error = max(max_error, abs(original - min(cz, pz)))
        case = method, budget
        scores_by_case[case].append(original)
        assert int(row["calibration_alarm"]) == (
            original > float(thresholds[case]["strict_gt_cutoff"])
        )
    assert observed == set(scored)
    for case, scores in scores_by_case.items():
        threshold = thresholds[case]
        ordered = sorted(scores)
        k = len(scores) // 20
        cutoff = ordered[-k - 1]
        assert float(threshold["strict_gt_cutoff"]) == cutoff
        above = sum(s > cutoff for s in scores)
        equal = scores.count(cutoff)
        assert above == int(threshold["above"]) <= k and equal == int(
            threshold["tied_at_cutoff"]
        )
        close(above / len(scores), float(threshold["realized_fpr"]))
        close(
            (above + equal) / len(scores), float(threshold["fpr_if_boundary_included"])
        )
    return {
        "scope": "Initial development integrity and score reconstruction",
        "seal_entries_verified": len(contract),
        "selection_reads": selector["read"],
        "fit_gap_windows_verified": len(gap_samples),
        "panels": quantities,
        "events": event_counts,
        "fallback_slots_and_market_counts": fallback,
        "thresholds_verified": len(thresholds),
        "calibration_scores_verified": len(observed),
        "max_abs_score_difference": max_error,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", nargs="?", type=Path, default=REFERENCE)
    ROOT = parser.parse_args().run.resolve()
    result = main()
    expected = json.loads(
        (REFERENCE / "verification/initial_integrity.json").read_text(encoding="utf-8")
    )
    if result != expected:
        raise ValueError(
            "Initial development reconstruction differs from the reference."
        )
    print("Initial study budgets, scores and strict thresholds verified.")
