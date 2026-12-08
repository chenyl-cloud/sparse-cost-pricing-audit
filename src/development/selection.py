"""Public-price rule fitting and selection. This module has no vault interface."""

import math
from collections import Counter
from statistics import median

from common import dump, load, market_ids, rng_for, rows, writing_rows

PUBLIC_COLUMNS = {"market_id", "policy_id", "path_id", "prices"}


def price_windows(prices, spec):
    """Scale gap innovations by the median absolute local innovation of this public tape."""
    gaps = [p1 - p2 for p1, p2 in prices]
    past, future = spec["lookback"], spec["lookahead"]
    windows = []
    for t in range(past, len(prices) - future):
        center = median(gaps[t - past : t])
        windows.append((t, center, gaps[t] - center))
    noise = max(1.0, median(abs(delta) for _, _, delta in windows))
    return windows, noise


def quote_persistence(prices):
    """Lag-one persistence of winsorized public midquote changes, measured over the whole tape."""
    midpoint = [
        p1 + p2 for p1, p2 in prices
    ]  # twice the midquote; correlation is scale-free
    changes = [b - a for a, b in zip(midpoint, midpoint[1:])]
    ordered = sorted(changes)
    low, high = ordered[len(ordered) // 10], ordered[-1 - len(ordered) // 10]
    clipped = [min(high, max(low, x)) for x in changes]
    mean_change = sum(clipped) / len(clipped)
    centered = [x - mean_change for x in clipped]
    energy = sum(x * x for x in centered)
    return (
        sum(a * b for a, b in zip(centered, centered[1:])) / energy if energy else 0.0
    )


def adjusted_signal(raw, persistence, rule):
    bounded = min(rule["persistence_max"], max(rule["persistence_min"], persistence))
    return raw - rule["persistence_slope"] * (bounded - rule["persistence_mean"])


def fit_rule(root):
    design = load(root / "public/design.json")
    selection = design["selection"]
    negative = set(load(root / "fit/members.json")["negative"])
    fitted, innovations = set(), []
    for market in rows(root / "public/fit.jsonl.gz"):
        if set(market) != PUBLIC_COLUMNS:
            raise ValueError("unexpected public fields")
        mid = market["market_id"]
        if mid in negative:
            windows, noise = price_windows(market["prices"], selection)
            innovations.extend(abs(delta) / noise for _, _, delta in windows)
            fitted.add(mid)
    if fitted != negative or not innovations:
        raise ValueError("missing training market or price window")
    innovations.sort()
    rank = math.ceil(selection["fit_negative_quantile"] * len(innovations))
    rule = {
        **selection,
        "gap_multiple": innovations[rank - 1],
        "rank": rank,
        "fit_negative_markets": len(fitted),
        "eligible_fit_windows": len(innovations),
        "scale": "median absolute departure from trailing gap median; floor one tick",
        "public_signal": "sum of bounded bilateral cycle strengths / all eligible undercut opportunities",
        "event_order": "descending minimum of the two public recoveries, earlier recovery, earlier onset",
        "dates": "1-based; both onset and selected recovery have full lookback/lookahead",
    }
    # Remove the predictable adjustment-speed component using only fit-negative public tapes.
    pairs = []
    for market in rows(root / "public/fit.jsonl.gz"):
        if market["market_id"] in negative:
            _, _, _, raw = ranked_events(market["prices"], rule)
            pairs.append((quote_persistence(market["prices"]), raw))
    x_mean = sum(x for x, _ in pairs) / len(pairs)
    y_mean = sum(y for _, y in pairs) / len(pairs)
    variance = sum((x - x_mean) ** 2 for x, _ in pairs)
    covariance = sum((x - x_mean) * (y - y_mean) for x, y in pairs)
    rule.update(
        {
            "persistence_mean": x_mean,
            "persistence_slope": covariance / variance if variance else 0.0,
            "persistence_min": min(x for x, _ in pairs),
            "persistence_max": max(x for x, _ in pairs),
            "speed_adjustment": "OLS on fit-negative public quotes; clip proxy to fitting range",
        }
    )
    dump(root / "frozen/price_rule.json", rule)
    return {
        k: rule[k]
        for k in ("gap_multiple", "fit_negative_markets", "eligible_fit_windows")
    }


def bilateral_cycle(prices, t, center, delta, noise, rule):
    leader = 1 if delta > 0 else 0
    rival = 1 - leader
    excursion = abs(delta)
    trough = min(
        range(t + 1, t + rule["follow_horizon"] + 1), key=lambda u: prices[u][rival]
    )
    rival_drop = prices[t][rival] - prices[trough][rival]
    if rival_drop < max(noise, rule["rival_drop_fraction"] * excursion):
        return None
    last = min(t + rule["lookahead"], len(prices) - 1 - rule["lookahead"])
    best = None
    for r in range(trough + 1, last + 1):
        lead_gain = prices[r][leader] - prices[t][leader]
        rival_gain = prices[r][rival] - prices[trough][rival]
        gap = prices[r][0] - prices[r][1]
        if (
            lead_gain < rule["leader_recovery_fraction"] * excursion
            or rival_gain < rule["rival_recovery_fraction"] * rival_drop
            or abs(gap - center) > rule["return_fraction"] * excursion
        ):
            continue
        paired = min(lead_gain, rival_gain)
        if best is None or paired > best["paired_rebound_ticks"]:
            best = {
                "onset": t + 1,
                "leader": leader + 1,
                "rival_trough": trough + 1,
                "recovery": r + 1,
                "gap_center_ticks": center,
                "excursion_ticks": excursion,
                "rival_drop_ticks": rival_drop,
                "leader_rebound_ticks": lead_gain,
                "rival_rebound_ticks": rival_gain,
                "paired_rebound_ticks": paired,
                "strength": min(1.0, rival_drop / excursion, paired / excursion),
            }
    return best


def ranked_events(prices, rule):
    windows, noise = price_windows(prices, rule)
    limit = noise * rule["gap_multiple"]
    events, opportunities = [], []
    next_onset = rule["lookback"]
    for t, center, delta in windows:
        if t < next_onset or abs(delta) <= limit:
            continue
        leader = 1 if delta > 0 else 0
        # A widening gap caused only by the other seller raising its quote is not an undercut.
        if (
            prices[t - 1][leader] - prices[t][leader]
            < rule["minimum_tick_move_fraction"] * limit
        ):
            continue
        opportunities.append(t + 1)
        next_onset = t + rule["minimum_onset_spacing"]
        event = bilateral_cycle(prices, t, center, delta, noise, rule)
        if event is not None:
            events.append(event)
    events.sort(key=lambda e: (-e["paired_rebound_ticks"], e["recovery"], e["onset"]))
    signal = sum(e["strength"] for e in events) / max(1, len(opportunities))
    return events, opportunities, noise, signal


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
    n = design["periods"]
    summary = {}
    for split in ("fit", "calibration"):
        reasons, zero_ids = Counter(), []
        with writing_rows(root / "plans" / (split + ".jsonl.gz")) as emit:
            for m in rows(root / "public" / (split + ".jsonl.gz")):
                if set(m) != PUBLIC_COLUMNS or len(m["prices"]) != n:
                    raise ValueError("public price schema or horizon mismatch")
                prices = m["prices"]
                events, opportunities, noise, raw_signal = ranked_events(prices, rule)
                persistence = quote_persistence(prices)
                signal = adjusted_signal(raw_signal, persistence, rule)
                if not events:
                    zero_ids.append(m["market_id"])
                ranked = [ev["recovery"] for ev in events]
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
                emit(
                    {
                        **market_ids(m),
                        "opportunities": opportunities,
                        "noise_ticks": noise,
                        "events": events,
                        "raw_signal": raw_signal,
                        "persistence": persistence,
                        "public_signal": signal,
                        "requests": requests,
                    }
                )
        summary[split] = {
            "selected_periods_by_source": dict(sorted(reasons.items())),
            "markets_without_events": zero_ids,
        }
    return summary
