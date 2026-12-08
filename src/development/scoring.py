"""Estimate the shared competition reference and calibrate a strict upper-tail test."""

from collections import defaultdict
from itertools import chain
from statistics import fmean, stdev

from common import (
    competitive_prices,
    dump,
    load,
    market_ids,
    market_key,
    rows,
    write_csv,
)


def observation_accounts(root, split, design):
    """Join public prices to exactly the periods in one paid reveal account at a time."""
    scale = design["ticks_per_unit"]
    paid = iter(rows(root / "audit" / (split + ".jsonl.gz")))
    markets = rows(root / "public" / (split + ".jsonl.gz"))
    plans = rows(root / "plans" / (split + ".jsonl.gz"))
    for m, plan in zip(markets, plans, strict=True):
        if market_key(m) != market_key(plan):
            raise ValueError("public/selection key mismatch")
        for req in plan["requests"]:
            receipt = next(paid)
            method, budget = req["method"], req["budget"]
            if (
                market_key(m) != market_key(receipt)
                or (method, budget) != (receipt["method"], receipt["budget"])
                or [item[:2] for item in receipt["records"]] != req["points"]
            ):
                raise ValueError("audit receipt mismatch")
            residuals = []
            for t, _, c1, c2 in receipt["records"]:
                p = m["prices"][t - 1]
                # Only declared demand parameters enter the auditor's zero-mean-shock reference.
                pstar = competitive_prices(c1 / scale, c2 / scale, design["demand"])
                residuals.extend(p[i] / scale - pstar[i] for i in range(2))
            if len(residuals) != 2 * budget:
                raise ValueError("unexpected number of revealed seller-periods")
            row = {
                **market_ids(m),
                "method": method,
                "budget": budget,
                "events": len(plan["events"]),
                "target_fraction": req["target_fraction"],
                "public_signal": plan["public_signal"],
            }
            yield row, residuals
    if next(paid, None) is not None:
        raise ValueError("unmatched audit receipt")


def positive_excess(residuals, offset):
    return fmean(max(0.0, r - offset) for r in residuals)


def fit_score(root):
    design = load(root / "public/design.json")
    membership = load(root / "fit/members.json")
    negative, competitive = set(membership["negative"]), set(membership["competitive"])
    if not competitive <= negative:
        raise ValueError("invalid fitting partition")
    samples = []
    for row, residuals in observation_accounts(root, "fit", design):
        if (
            row["method"] == "random"
            and row["budget"] == 10
            and row["market_id"] in negative
        ):
            samples.append((row, residuals))
    if (
        len(samples) != len(negative)
        or {r["market_id"] for r, _ in samples} != negative
    ):
        raise ValueError("missing or duplicate scale sample")
    # Equal B and two sellers guarantee equal weight per market.
    offset = fmean(
        r
        for row, residuals in samples
        if row["market_id"] in competitive
        for r in residuals
    )
    audit_rows = []
    for row, residuals in samples:
        audit_rows.append(
            {
                **row,
                "competitive": int(row["market_id"] in competitive),
                "mean_raw_residual": fmean(residuals),
                "cost_evidence": positive_excess(residuals, offset),
            }
        )
    price = [r["public_signal"] for r in audit_rows]
    cost = [r["cost_evidence"] for r in audit_rows]
    rule = {
        "benchmark": "unique interior static Nash at declared demand, shift=0; fit one common intercept correction",
        "offset": offset,
        "competitive_fit_markets": len(competitive),
        "offset_revealed_periods": 10 * len(competitive),
        "negative_fit_markets": len(negative),
        "negative_fit_paths": len({r["path_id"] for r in audit_rows}),
        "price_mean": fmean(price),
        "price_sd": stdev(price),
        "cost_mean": fmean(cost),
        "cost_sd": stdev(cost),
        "price_evidence": "bilateral follow-and-recover strength per observed undercut opportunity, adjusted for fit-negative public quote persistence",
        "cost_evidence": "mean max(0, posted - analytic_reference - offset) across the 2B seller quotes",
        "score": "min(price_z, cost_z)",
        "scale": "sample SD, ddof=1; same for all methods and budgets",
        "reference_draw": "uniform random B=10, no extra cost queries",
        "ties": "score > cutoff",
    }
    if min(rule["price_sd"], rule["cost_sd"]) <= 0:
        raise ValueError("degenerate development scale")
    write_csv(root / "fit/reference_rows.csv", list(audit_rows[0]), audit_rows)
    dump(root / "frozen/score_rule.json", rule)
    return rule


def upper_tail(records, field, target):
    scores = sorted((r[field] for r in records), reverse=True)
    n = len(scores)
    k = n * target["numerator"] // target["denominator"]
    cutoff = scores[k]
    above = sum(x > cutoff for x in scores)
    equal = scores.count(cutoff)
    if not above <= k < above + equal:
        raise ValueError("invalid conservative threshold")
    return {
        "markets": n,
        "target_fpr": target["numerator"] / target["denominator"],
        "empirical_grid_step": 1 / n,
        "max_allowed": k,
        "strict_gt_cutoff": cutoff,
        "above": above,
        "tied_at_cutoff": equal,
        "realized_fpr": above / n,
        "fpr_if_boundary_included": (above + equal) / n,
        "distinct_scores": len(set(scores)),
    }


def calibrate(root):
    design = load(root / "public/design.json")
    rule = load(root / "frozen/score_rule.json")
    cases = defaultdict(list)
    for row, residuals in observation_accounts(root, "calibration", design):
        cost = positive_excess(residuals, rule["offset"])
        pz = (row["public_signal"] - rule["price_mean"]) / rule["price_sd"]
        cz = (cost - rule["cost_mean"]) / rule["cost_sd"]
        cases[row["method"], row["budget"]].append(
            {
                **row,
                "cost_evidence": cost,
                "price_z": pz,
                "cost_z": cz,
                "score": min(pz, cz),
            }
        )
    target = design["scoring"]["target_fpr"]
    expected = {
        (m, b)
        for m in design["selection"]["methods"]
        for b in design["selection"]["budgets"]
    }
    if cases.keys() != expected:
        raise ValueError("incomplete calibration panel")
    thresholds, ablations = [], []
    panel_ids = None
    for (method, budget), records in cases.items():
        panel = {market_key(row) for row in records}
        n = len(records)
        independent_paths = len({row["path_id"] for row in records})
        if (
            len(panel) != n
            or independent_paths != n
            or (panel_ids is not None and panel != panel_ids)
        ):
            raise ValueError(
                "calibration panel is not independent or paired across methods"
            )
        panel_ids = panel
        tail = upper_tail(records, "score", target)
        for r in records:
            r["calibration_alarm"] = int(r["score"] > tail["strict_gt_cutoff"])
        thresholds.append(
            {
                "method": method,
                "budget": budget,
                "independent_paths": independent_paths,
                **tail,
            }
        )
        ablations.append(
            {
                "method": method,
                "budget": budget,
                "field": "cost_z",
                **upper_tail(records, "cost_z", target),
            }
        )
        if method == "random" and budget == 10:
            ablations.append(
                {
                    "method": "price_only",
                    "budget": 0,
                    "field": "price_z",
                    **upper_tail(records, "price_z", target),
                }
            )
    write_csv(root / "frozen/ablation_thresholds.csv", list(ablations[0]), ablations)
    all_rows = list(chain.from_iterable(cases.values()))
    write_csv(root / "calibration/scores.csv", list(all_rows[0]), all_rows)
    write_csv(root / "frozen/thresholds.csv", list(thresholds[0]), thresholds)
    return {"score_rows": len(all_rows), "cutoffs": thresholds}
