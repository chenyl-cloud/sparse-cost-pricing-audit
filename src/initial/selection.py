"""Public-price rule fitting and selection. This module has no vault interface."""

import math
from collections import Counter
from statistics import median

from common import dump, load, market_ids, rng_for, rows, writing_rows

PUBLIC_COLUMNS = {"market_id", "policy_id", "path_id", "prices"}


def gap_windows(prices, spec):
    gaps = [p1 - p2 for p1, p2 in prices]
    past, future = spec["lookback"], spec["lookahead"]
    for t in range(past, len(prices) - future):
        center = median(gaps[t - past : t])
        yield t, center, gaps[t] - center


def fit_rule(root):
    design = load(root / "public/design.json")
    selection = design["selection"]
    negative = set(load(root / "fit/members.json")["negative"])
    fitted = set()
    excursions = []
    for market in rows(root / "public/fit.jsonl.gz"):
        if set(market) != PUBLIC_COLUMNS:
            raise ValueError("unexpected public fields")
        mid = market["market_id"]
        if mid in negative:
            excursions.extend(
                abs(delta) for _, _, delta in gap_windows(market["prices"], selection)
            )
            fitted.add(mid)
    if fitted != negative or not excursions:
        raise ValueError("missing training market or price window")
    excursions.sort()
    rank = math.ceil(selection["fit_negative_quantile"] * len(excursions))
    rule = {
        **selection,
        "gap_threshold_ticks": excursions[rank - 1],
        "rank": rank,
        "fit_negative_markets": len(fitted),
        "eligible_fit_windows": len(excursions),
        "gap_threshold_comparison": "strictly greater",
        "rank_definition": "nearest rank",
        "event_fields": [
            "onset",
            "recovery",
            "seller",
            "past_median_gap_ticks",
            "absolute_excursion_ticks",
            "rebound_ticks",
        ],
        "event_order": "descending rebound, earlier recovery, earlier onset",
        "dates": "1-based; onset and targeted recovery each have full 20/5 windows",
    }
    dump(root / "frozen/price_rule.json", rule)
    return {
        k: rule[k]
        for k in ("gap_threshold_ticks", "fit_negative_markets", "eligible_fit_windows")
    }


def ranked_events(prices, rule):
    future = rule["lookahead"]
    last_target = len(prices) - 1 - future
    next_onset = rule["lookback"]
    events = []
    for t, center, delta in gap_windows(prices, rule):
        if t < next_onset or abs(delta) <= rule["gap_threshold_ticks"]:
            continue
        # If the signed gap rose, seller 2 is relatively cheaper, and conversely.
        seller = 1 if delta > 0 else 0
        for r in range(t + 1, min(t + future, last_target) + 1):
            new_gap = prices[r][0] - prices[r][1]
            rebound = prices[r][seller] - prices[t][seller]
            if (
                abs(new_gap - center) <= rule["return_fraction"] * abs(delta)
                and rebound > 0
            ):
                events.append([t + 1, r + 1, seller + 1, center, abs(delta), rebound])
                next_onset = max(t + rule["minimum_onset_spacing"], r + 1)
                break
    return sorted(events, key=lambda ev: (-ev[5], ev[1], ev[0]))


def choose(method, budget, ranked, highest, draw_order):
    if method == "random":
        return [[t, "random"] for t in draw_order[:budget]]
    if method == "highest":
        return [[t, "highest"] for t in highest[:budget]]
    reserved = {"recovery": 0, "mix_one": 1, "mix_half": (budget + 1) // 2}[method]
    chosen = ranked[: budget - reserved]
    points = [[t, "recovery"] for t in chosen]
    excluded = set(chosen)
    random_slots = (t for t in draw_order if t not in excluded)
    points.extend([next(random_slots), "reserved"] for _ in range(reserved))
    points.extend([next(random_slots), "fallback"] for _ in range(budget - len(points)))
    return points


def make_plans(root):
    design = load(root / "public/design.json")
    rule = load(root / "frozen/price_rule.json")
    n, scale = design["periods"], design["ticks_per_unit"]
    summary = {}
    for split in ("fit", "calibration"):
        reasons, zero_ids = Counter(), []
        with writing_rows(root / "plans" / (split + ".jsonl.gz")) as emit:
            for m in rows(root / "public" / (split + ".jsonl.gz")):
                if set(m) != PUBLIC_COLUMNS or len(m["prices"]) != n:
                    raise ValueError("public price schema or horizon mismatch")
                prices = m["prices"]
                events = ranked_events(prices, rule)
                if not events:
                    zero_ids.append(m["market_id"])
                ranked = [ev[1] for ev in events]
                highest = sorted(
                    range(1, n + 1), key=lambda t: (-sum(prices[t - 1]), t)
                )
                draw_order = list(range(1, n + 1))
                rng_for(rule["seed"], m["path_id"], "uniform-permutation").shuffle(
                    draw_order
                )
                requests = []
                for budget in rule["budgets"]:
                    for method in rule["methods"]:
                        points = choose(method, budget, ranked, highest, draw_order)
                        if (
                            len(points) != budget
                            or len({t for t, _ in points}) != budget
                        ):
                            raise ValueError(
                                f"nonunique or incomplete selection in {m['market_id']}"
                            )
                        counts = Counter(reason for _, reason in points)
                        reasons.update(
                            {f"{method}/B{budget}/{k}": v for k, v in counts.items()}
                        )
                        requests.append(
                            {
                                "method": method,
                                "budget": budget,
                                "points": points,
                                "target_fraction": (
                                    counts["recovery"] + counts["highest"]
                                )
                                / budget,
                                "random_fraction": (
                                    counts["reserved"]
                                    + counts["fallback"]
                                    + counts["random"]
                                )
                                / budget,
                            }
                        )
                # Common full-trajectory public evidence, in price units per period.
                signal = sum(ev[5] for ev in events) / (scale * n)
                emit(
                    {
                        **market_ids(m),
                        "events": events,
                        "public_signal": signal,
                        "requests": requests,
                    }
                )
        summary[split] = {
            "selected_periods_by_source": dict(sorted(reasons.items())),
            "markets_without_events": zero_ids,
        }
    return summary
