"""Holdout price-only selection, sealed cost gateway, and blind decisions."""

import csv
from collections import Counter

from common import (
    competitive_prices,
    digest,
    dump,
    identifier,
    load,
    market_ids,
    market_key,
    rng_for,
    rows,
    write_csv,
    writing_rows,
)
from scoring import observation_accounts, positive_excess
from selection import (
    PUBLIC_COLUMNS,
    adjusted_signal,
    choose,
    quote_persistence,
    ranked_events,
)

PUBLIC = "public/holdout.jsonl.gz"
PLANS = "plans/holdout.jsonl.gz"
PAID = "audit/holdout.jsonl.gz"
COSTS = "private/costs.jsonl.gz"
LABELS = "private/labels.jsonl.gz"
PRICE = "frozen/price_rule.json"
SCORE = "frozen/score_rule.json"
THRESH = "frozen/thresholds.csv"
ABLATION = "frozen/ablation_thresholds.csv"
DESIGN = "public/design.json"
PRICE_ONLY = "blind/price_only.csv"
PRED = "blind/budget_scores.csv"
PRE_COST = [PUBLIC, PLANS, PRICE_ONLY, DESIGN, PRICE, SCORE, THRESH, ABLATION]
SEAL = "locks/selection.json"
BLIND = "locks/decisions.json"


def ensure(value, message):
    if not value:
        raise ValueError(message)


def read_csv(root, file):
    with (root / file).open(newline="") as f:
        return list(csv.DictReader(f))


def thresholds(root):
    return {
        (r["method"], int(r["budget"])): float(r["strict_gt_cutoff"])
        for r in read_csv(root, THRESH)
    }


def freeze(root, output, files):
    hashes = {f: digest(root / f) for f in files}
    dump(root / output, hashes)
    return {"files": len(hashes), "sha256": digest(root / output)}


def check_seal(root, file, files):
    saved = load(root / file)
    for name in files:
        ensure(digest(root / name) == saved[name], f"sealed input changed: {name}")


def permutation(path_id, rule, n):
    order = list(range(1, n + 1))
    rng_for(rule["seed"], path_id, "uniform-permutation").shuffle(order)
    return order


def select_market(market, rule, n):
    ensure(
        set(market) == PUBLIC_COLUMNS and len(market["prices"]) == n,
        "public tape schema",
    )
    tape = market["prices"]
    events, opportunities, noise, raw = ranked_events(tape, rule)
    persistence = quote_persistence(tape)
    ranking = [e["recovery"] for e in events]
    highest = sorted(range(1, n + 1), key=lambda t: (-sum(tape[t - 1]), t))
    order = permutation(market["path_id"], rule, n)
    requests = []
    for b in rule["budgets"]:
        for m in rule["methods"]:
            points = choose(m, b, ranking, highest, order)
            ensure(
                len(points) == len({t for t, _ in points}) == b,
                "duplicate or missing budget slot",
            )
            selected = sum(reason in ("highest", "recovery") for _, reason in points)
            requests.append(
                {
                    "method": m,
                    "budget": b,
                    "points": points,
                    "target_fraction": selected / b,
                    "random_fraction": (b - selected) / b,
                }
            )
    return {
        **market_ids(market),
        "opportunities": opportunities,
        "noise_ticks": noise,
        "events": events,
        "raw_signal": raw,
        "persistence": persistence,
        "public_signal": adjusted_signal(raw, persistence, rule),
        "requests": requests,
    }


def prepare_fixtures(root):
    design = load(root / DESIGN)
    n, scale = design["periods"], design["ticks_per_unit"]
    high = 76000
    prices = []
    for t in range(n):
        sale = t >= 40 and (t - 40) % 40 in (0, 1)
        response = bool(prices and prices[-1][0] < high)
        prices.append([high - 9000 * sale, high - 8200 * response])
    fixed = [[31000, 31000] for _ in prices]
    d = design["demand"]
    inverse = []
    reconstructed = []
    for p, q in prices:

        def cost(x, y):
            return round(
                (2 * d["own_slope"] * x - d["cross_slope"] * y - scale * d["intercept"])
                / d["own_slope"]
            )

        c, e = cost(p, q), cost(q, p)
        inverse.append([c, e])
        reconstructed.append(
            [round(scale * v) for v in competitive_prices(c / scale, e / scale, d)]
        )
    ensure(
        reconstructed == prices and fixed != inverse,
        "different private models must produce exactly equal quotes",
    )
    tapes = [prices, reconstructed, [[high, high] for _ in prices]]
    keys = [
        {
            "market_id": identifier("fixture", i, "market"),
            "policy_id": identifier("fixture", i, "policy"),
            "path_id": identifier("fixture", "shared"),
        }
        for i in range(3)
    ]
    dump(
        root / "fixtures/public.json",
        [{**k, "prices": p} for k, p in zip(keys, tapes, strict=True)],
    )
    for name, values in (("responsive", fixed), ("competitive", inverse)):
        dump(root / ("fixtures/" + name + "_costs.json"), values)
    file_a, file_b = (
        digest(root / ("fixtures/" + n + "_costs.json"))
        for n in ("responsive", "competitive")
    )
    dump(
        root / "fixtures/commitments.json",
        {
            "responsive_costs": file_a,
            "competitive_costs": file_b,
            "exact_public_quotes": n,
            "fixed_cost_mechanism": "seller 2 cuts after observing previous seller 1 promotion",
            "competitive_mechanism": "two static competitive best responses under a prebooked input-cost schedule",
        },
    )
    return {"two_distinct_cost_vaults": file_a != file_b, "identical_price_periods": n}


def counterfactual(root):
    public = load(root / "fixtures/public.json")
    committed = load(root / "fixtures/commitments.json")
    rule, design = load(root / PRICE), load(root / DESIGN)
    n = design["periods"]
    inherited = load(root / "design/development_example.json")
    ensure(
        select_market(inherited["public"], rule, n) == inherited["plan"],
        "G1 selection parity",
    )
    a, b, flat = [select_market(m, rule, n) for m in public]
    ensure(
        public[0]["prices"] == public[1]["prices"]
        and committed["responsive_costs"] != committed["competitive_costs"],
        "invalid same-price control",
    )
    ensure(
        a["requests"] == b["requests"]
        and a["events"] == b["events"]
        and len(a["events"]) >= max(rule["budgets"]),
        "sealed costs affected points or test degenerate",
    )
    ensure(
        not flat["opportunities"] and not flat["events"], "flat tape triggered an event"
    )
    order = permutation(flat["path_id"], rule, n)
    checked = []
    for req in flat["requests"]:
        method, budget = req["method"], req["budget"]
        if method in ("recovery", "mix_one", "mix_half"):
            reserved = {"recovery": 0, "mix_one": 1, "mix_half": (budget + 1) // 2}[
                method
            ]
            expected = [
                [t, "reserved" if j < reserved else "fallback"]
                for j, t in enumerate(order[:budget])
            ]
            ensure(
                req["points"] == expected and all(1 <= t <= n for t, _ in expected),
                "empty-window fallback mismatch",
            )
            checked.append(req)
    proof = {
        "development_plan_reproduced": True,
        "same_price_invariant": True,
        "no_event_fallback": True,
        "paired_accounts": len(a["requests"]),
        "nontrivial_events": len(a["events"]),
        "flat_checked": checked,
        "sealed_tape_A": a["requests"],
        "sealed_tape_B": b["requests"],
        "cost_commitments": committed,
    }
    dump(root / "checks/counterfactual.json", proof)
    return {
        "pair_accounts": len(a["requests"]),
        "events": len(a["events"]),
        "flat_accounts": len(checked),
    }


def select_panel(root):
    rule, design = load(root / PRICE), load(root / DESIGN)
    count = 0
    with writing_rows(root / PLANS) as emit:
        for market in rows(root / PUBLIC):
            emit(select_market(market, rule, design["periods"]))
            count += 1
    return {"public_markets": count}


def price_only(root):
    rule = load(root / SCORE)
    cutoff = next(
        float(r["strict_gt_cutoff"])
        for r in read_csv(root, ABLATION)
        if r["method"] == "price_only"
    )
    predictions = []
    for plan in rows(root / PLANS):
        pz = (plan["public_signal"] - rule["price_mean"]) / rule["price_sd"]
        predictions.append(
            {
                **market_ids(plan),
                "method": "price_only",
                "budget": 0,
                "score": pz,
                "cutoff": cutoff,
                "alarm": int(pz > cutoff),
            }
        )
    write_csv(root / PRICE_ONLY, list(predictions[0]), predictions)
    return {"markets": len(predictions), "revealed_periods": 0}


def reveal(root):
    check_seal(root, SEAL, [PLANS, DESIGN])
    design = load(root / DESIGN)
    cases = {
        (m, b)
        for m in design["selection"]["methods"]
        for b in design["selection"]["budgets"]
    }
    seen = set()
    charges = Counter()
    with writing_rows(root / PAID) as emit:
        for plan, vault in zip(rows(root / PLANS), rows(root / COSTS), strict=True):
            key = market_key(plan)
            ensure(
                key == market_key(vault) and len(vault["costs"]) == design["periods"],
                "vault key or horizon",
            )
            requests = plan["requests"]
            ensure(
                {(r["method"], r["budget"]) for r in requests} == cases,
                "missing or unknown account",
            )
            for req in requests:
                method, budget = req["method"], req["budget"]
                account = (*key, method, budget)
                points = req["points"]
                dates = {t for t, _ in points}
                ensure(
                    account not in seen
                    and len(points) == len(dates) == budget
                    and all(
                        type(t) is int and 1 <= t <= design["periods"] for t in dates
                    ),
                    "invalid withdrawal",
                )
                seen.add(account)
                records = [[t, reason, *vault["costs"][t - 1]] for t, reason in points]
                emit(
                    {
                        **market_ids(plan),
                        "method": method,
                        "budget": budget,
                        "records": records,
                    }
                )
                charges[f"{method}/B{budget}"] += budget
    return {
        "accounts": len(seen),
        "charged_periods": sum(charges.values()),
        "by_case": dict(charges),
    }


def blind_scores(root):
    check_seal(root, SEAL, [PUBLIC, PLANS, DESIGN, SCORE, THRESH, ABLATION])
    design, norm = load(root / DESIGN), load(root / SCORE)
    cut = thresholds(root)
    ab = {
        (r["method"], int(r["budget"])): float(r["strict_gt_cutoff"])
        for r in read_csv(root, ABLATION)
    }
    results = []
    for row, residuals in observation_accounts(root, "holdout", design):
        case = row["method"], row["budget"]
        cost = positive_excess(residuals, norm["offset"])
        pz = (row["public_signal"] - norm["price_mean"]) / norm["price_sd"]
        cz = (cost - norm["cost_mean"]) / norm["cost_sd"]
        score = min(pz, cz)
        results.append(
            {
                **row,
                "cost_evidence": cost,
                "price_z": pz,
                "cost_z": cz,
                "score": score,
                "cutoff": cut[case],
                "alarm": int(score > cut[case]),
                "cost_only_alarm": int(cz > ab[case]),
            }
        )
    write_csv(root / PRED, list(results[0]), results)
    return {"blind_accounts": len(results)}


def seal_points(root):
    return freeze(root, SEAL, PRE_COST)


def seal_decisions(root):
    check_seal(root, SEAL, PRE_COST)
    return freeze(root, BLIND, [SEAL, PAID, PRED, PRICE_ONLY])
