"""Open sealed holdout predictions, join labels, and validate paid observations against the vault."""

import math
from collections import Counter
from statistics import fmean

from audit import (
    ABLATION,
    BLIND,
    COSTS,
    DESIGN,
    LABELS,
    PAID,
    PLANS,
    PRED,
    PRICE_ONLY,
    PUBLIC,
    SCORE,
    SEAL,
    check_seal,
    ensure,
    read_csv,
    thresholds,
)
from common import (
    competitive_prices,
    dump,
    load,
    market_ids,
    market_key,
    rows,
    write_csv,
)
from scoring import positive_excess


def near(a, b):
    ensure(
        math.isclose(a, b, rel_tol=1e-11, abs_tol=1e-12),
        "score reconstruction mismatch",
    )


def pair_residuals(pair, costs, design, shift=0):
    # Sum/difference of the two competition FOCs, independent of the audit equation implementation.
    demand, unit = design["demand"], design["ticks_per_unit"]
    a, b, d = (
        demand["intercept"] + shift / unit,
        demand["own_slope"],
        demand["cross_slope"],
    )
    total = (2 * a + b * sum(costs) / unit) / (2 * b - d)
    diff = b * (costs[0] - costs[1]) / unit / (2 * b + d)
    return pair[0] / unit - (total + diff) / 2, pair[1] / unit - (total - diff) / 2


def evaluate(root):
    check_seal(root, BLIND, [SEAL, PAID, PRED, PRICE_ONLY])
    design, norm = load(root / DESIGN), load(root / SCORE)
    cut = thresholds(root)
    price_bound = next(
        float(r["strict_gt_cutoff"])
        for r in read_csv(root, ABLATION)
        if r["method"] == "price_only"
    )
    measured = iter(read_csv(root, PRED))
    quotes_only = iter(read_csv(root, PRICE_ONLY))
    paid = iter(rows(root / PAID))
    result, timing = [], []
    pay_count = 0
    max_difference = 0
    streams = [rows(root / f) for f in (PUBLIC, PLANS, COSTS, LABELS)]
    for pub, plan, vault, truth in zip(*streams, strict=True):
        key = market_key(pub)
        quote = next(quotes_only)
        ensure(
            all(market_key(v) == key for v in (plan, vault, truth, quote)),
            "unblinding key mismatch",
        )
        tape, costs = pub["prices"], vault["costs"]
        base = {
            **market_ids(pub),
            "mechanism": truth["mechanism"],
            "speed": truth["recovery"],
            "shock": truth["shock"],
            "event_count": len(plan["events"]),
        }
        pz = (plan["public_signal"] - norm["price_mean"]) / norm["price_sd"]
        near(pz, float(quote["score"]))
        ensure(
            float(quote["cutoff"]) == price_bound
            and int(quote["alarm"]) == int(pz > price_bound),
            "price decision",
        )
        result.append(
            {
                **base,
                "method": "price_only",
                "budget": 0,
                "price_z": pz,
                "cost_z": "",
                "score": pz,
                "cutoff": price_bound,
                "alarm": int(quote["alarm"]),
                "role": "public benchmark",
            }
        )
        all_residuals = [
            pair_residuals(pair, c, design) for pair, c in zip(tape, costs, strict=True)
        ]
        true_excess = [
            fmean(pair_residuals(pair, c, design, u))
            for pair, c, u in zip(tape, costs, truth["demand_shift"], strict=True)
        ]
        high = sorted(true_excess)[math.ceil(0.75 * len(tape)) - 1]
        in_punishment = {
            t for first, last, _ in truth["reactions"] for t in range(first, last + 1)
        }
        restored = {
            t for first, last in truth["restorations"] for t in range(first, last + 1)
        }
        # Calculate the oracle with the frozen reference at u=0, exactly as in G1.
        raw = []
        for p, c in zip(tape, costs, strict=True):
            comp = competitive_prices(
                c[0] / design["ticks_per_unit"],
                c[1] / design["ticks_per_unit"],
                design["demand"],
            )
            raw.extend(p[i] / design["ticks_per_unit"] - comp[i] for i in (0, 1))
        oracle_cost = positive_excess(raw, norm["offset"])
        full_z = (oracle_cost - norm["cost_mean"]) / norm["cost_sd"]
        oracle = min(pz, full_z)
        oracle_bound = cut["random", 10]
        result.append(
            {
                **base,
                "method": "full_cost",
                "budget": 1000,
                "price_z": pz,
                "cost_z": full_z,
                "score": oracle,
                "cutoff": oracle_bound,
                "alarm": int(oracle > oracle_bound),
                "role": "all-cost diagnostic",
            }
        )
        for req in plan["requests"]:
            obs, pred = next(paid), next(measured)
            case = req["method"], req["budget"]
            ensure(
                key == market_key(obs) == market_key(pred)
                and case == (obs["method"], obs["budget"])
                and case == (pred["method"], int(pred["budget"])),
                "misaligned budget account",
            )
            ensure(
                [rec[:2] for rec in obs["records"]] == req["points"],
                "paid unplanned date",
            )
            dates = [t for t, _ in req["points"]]
            ensure(len(dates) == len(set(dates)) == case[1], "bad budget")
            for t, _, c1, c2 in obs["records"]:
                ensure([c1, c2] == costs[t - 1], "revealed value differs from vault")
            cost = positive_excess(
                [x for t in dates for x in all_residuals[t - 1]], norm["offset"]
            )
            cz = (cost - norm["cost_mean"]) / norm["cost_sd"]
            near(cost, float(pred["cost_evidence"]))
            near(pz, float(pred["price_z"]))
            near(cz, float(pred["cost_z"]))
            score = float(pred["score"])
            near(min(pz, cz), score)
            max_difference = max(max_difference, abs(min(pz, cz) - score))
            bound = cut[case]
            ensure(
                float(pred["cutoff"]) == bound
                and int(pred["alarm"]) == int(score > bound),
                "threshold changed",
            )
            result.append(
                {
                    **base,
                    "method": case[0],
                    "budget": case[1],
                    "price_z": pz,
                    "cost_z": float(pred["cost_z"]),
                    "score": score,
                    "cutoff": bound,
                    "alarm": int(pred["alarm"]),
                    "role": "budgeted",
                }
            )
            reasons = Counter(reason for _, reason in req["points"])
            timing.append(
                {
                    **base,
                    "method": case[0],
                    "budget": case[1],
                    "fallback": reasons["fallback"],
                    "reserved": reasons["reserved"],
                    "targeted": reasons["recovery"] + reasons["highest"],
                    "in_response": sum(t in in_punishment for t in dates),
                    "in_restoration": sum(t in restored for t in dates),
                    "high_excess": sum(true_excess[t - 1] > high for t in dates),
                    "true_excess_sum": sum(true_excess[t - 1] for t in dates),
                    "paid_evidence": cost,
                }
            )
            pay_count += len(dates)
    ensure(
        all(next(it, None) is None for it in (paid, measured, quotes_only)),
        "unexpected trailing records",
    )
    write_csv(root / "results/market_scores.csv", list(result[0]), result)
    write_csv(root / "results/market_timing.csv", list(timing[0]), timing)
    return {
        "scored_rows": len(result),
        "accounts": len(timing),
        "checked_withdrawals": pay_count,
        "max_abs_independent_score_difference": max_difference,
    }


def aligned_examples(root):
    # Match contemporaneous cycles of paired policies before consulting any audit classifications.
    events_by_side = {"high_nonreactive": {}, "punitive": {}}
    for pub, plan, truth in zip(
        *(rows(root / f) for f in (PUBLIC, PLANS, LABELS)), strict=True
    ):
        ensure(market_key(pub) == market_key(plan) == market_key(truth), "example join")
        kind = truth["mechanism"]
        if kind not in events_by_side:
            continue
        tape = pub["prices"]
        episodes = (
            truth["reactions"] if kind == "punitive" else truth["partner_promotions"]
        )
        for ev in plan["events"]:
            onset, leader, trough, recovery = (
                ev[k] for k in ("onset", "leader", "rival_trough", "recovery")
            )
            overlap = any(
                a <= trough and b >= onset + 1 and seller == 3 - leader
                for a, b, seller, *_ in episodes
            )
            if not overlap or (
                kind == "punitive"
                and not any(a <= recovery <= b for a, b in truth["restorations"])
            ):
                continue
            window = tape[onset - 2 : onset + 12]
            shape = tuple(
                pair[i] - window[0][i]
                for pair in window
                for i in (leader - 1, 2 - leader)
            )
            side = events_by_side[kind]
            side[(pub["path_id"], onset, leader)] = (
                shape,
                ev,
                pub["market_id"],
                truth["shock"],
                truth["recovery"],
            )
    neg, pos = events_by_side["high_nonreactive"], events_by_side["punitive"]
    best = {}
    counts = Counter()
    for key in sorted(neg.keys() & pos.keys()):
        a, b = neg[key], pos[key]
        cell = a[3], a[4]
        counts[cell] += 1
        square = sum((x - y) ** 2 for x, y in zip(a[0], b[0], strict=True))
        rank = (square, key)
        if cell not in best or rank < best[cell][0]:
            best[cell] = (rank, a, b)
    chosen = {}
    for cell, (rank, a, b) in sorted(best.items()):
        for item in (a, b):
            chosen[item[2]] = (item[1], rank, counts[cell], len(item[0]))
    examples = []
    for pub, plan, truth, vault in zip(
        *(rows(root / f) for f in (PUBLIC, PLANS, LABELS, COSTS)), strict=True
    ):
        if pub["market_id"] not in chosen:
            continue
        ev, rank, n, dims = chosen[pub["market_id"]]
        t = ev["onset"]
        b10 = next(
            x["points"]
            for x in plan["requests"]
            if (x["method"], x["budget"]) == ("recovery", 10)
        )
        examples.append(
            {
                **market_ids(pub),
                "mechanism": truth["mechanism"],
                "shock": truth["shock"],
                "speed": truth["recovery"],
                "paired_candidates": n,
                "shape_rmse_in_price_units": math.sqrt(rank[0] / dims) / 10000,
                "event": ev,
                "window_first_period": t - 1,
                "quotes_ticks": pub["prices"][t - 2 : t + 12],
                "scorer_only_cost_ticks": vault["costs"][t - 2 : t + 12],
                "paid_points_recovery_b10": b10,
                "overlapping_response": [
                    x for x in truth["reactions"] if x[0] <= t + 12 and x[1] >= t - 1
                ],
                "overlapping_prebooked_promotion": [
                    x
                    for x in truth["partner_promotions"]
                    if x[0] <= t + 12 and x[1] >= t - 1
                ],
            }
        )
    dump(root / "results/examples.json", examples)
    return {
        "matched_cells": len(best),
        "paired_examples": len(examples) // 2,
        "eligible_pairs": {"/".join(cell): v for cell, v in sorted(counts.items())},
    }
