"""Held-out environment. Uses the frozen development policy equations."""

from collections import Counter

from common import competitive_prices, identifier, load, rng_for, writing_rows
from market import common_path, simulate


def delayed_inputs(key, config, lag):
    """Delay only the scheduled common wholesale cost component at seller 2."""
    inputs = common_path(key, "plateau", config)
    costs, _, _, _, episodes, *_ = inputs
    common = [0.0] * len(costs)
    for first, last, amount in episodes:
        common[first - 1 : last] = [amount] * (last - first + 1)
    for t, pair in enumerate(costs):
        delayed = common[t - lag] if t >= lag else 0.0
        pair[1] += round(config["ticks_per_unit"] * (delayed - common[t]))
    return inputs


def delayed_market(spec, config, lag):
    ids, key, mechanism, shock, speed = spec
    costs, shifts, discounts, noise, pulses, sales, partner_sales, participation = (
        delayed_inputs(key, config, lag)
    )
    sim, demand, scale = config["simul"], config["demand"], config["ticks_per_unit"]
    # Paired sisters share all parameters and shocks except the stated policy treatment.
    rng = rng_for(*key, "policy_parameters")
    adjustment = rng.uniform(*sim[speed + "_adjustment"])
    premium = rng.uniform(*sim["markup"])
    trigger = rng.uniform(*sim["gap_trigger"])
    length = rng.randint(*sim["response_periods"])
    markup = 0.0 if mechanism == "pass_through" else premium
    monitor_probability = rng.uniform(*sim["monitor_probability"])
    monitoring = rng_for(*key, "monitoring-schedule")
    prices, reactions, restorations = [], [], []
    restore_until = 0
    previous = None
    responder, punishment_end, next_trigger = 0, 0, 0
    min_quantity = float("inf")
    for t, ((c1, c2), shift) in enumerate(zip(costs, shifts)):
        demand_shift = shift / scale
        base = competitive_prices(c1 / scale, c2 / scale, demand, demand_shift)
        observing = monitoring.random() < monitor_probability
        if previous is None:
            previous = [p + markup for p in base]
        elif mechanism == "punitive" and observing and t >= next_trigger:
            # A seller reacts at t only to an observed undercut at t-1.
            gap = previous[0] - previous[1]
            if abs(gap) > trigger:
                responder = 0 if gap > 0 else 1
                punishment_end = t + length
                restore_until = punishment_end + sim["restoration_periods"]
                next_trigger = max(restore_until, punishment_end + sim["cooldown"])
                if punishment_end < len(costs):
                    restorations.append(
                        [punishment_end + 1, min(len(costs), restore_until)]
                    )
                reactions.append(
                    [t + 1, min(len(costs), punishment_end), responder + 1]
                )
        target = [base[i] + markup - discounts[t][i] for i in range(2)]
        if t < punishment_end:
            target[responder] -= premium + 0.30
        elif t < restore_until:
            target = [p + sim["restoration_markup_ratio"] * premium for p in target]
        quotes = [
            round(
                scale
                * (previous[i] + adjustment * (target[i] - previous[i]) + noise[t][i])
            )
            for i in range(2)
        ]
        previous = [p / scale for p in quotes]
        quantities = [
            demand["intercept"]
            + demand_shift
            - demand["own_slope"] * previous[i]
            + demand["cross_slope"] * previous[1 - i]
            for i in range(2)
        ]
        min_quantity = min(min_quantity, *quantities)
        prices.append(quotes)
    if min_quantity <= 0 or min(min(pair) for pair in costs) <= 0:
        raise ValueError(f"interior-market check failed for {ids['market_id']}")
    private = {
        **ids,
        "mechanism": mechanism,
        "shock": shock,
        "recovery": speed,
        "adjustment": adjustment,
        "markup": markup,
        "trigger": trigger,
        "response_length": length,
        "reactions": reactions,
        "costs": costs,
        "demand_shift": shifts,
        "shock_episodes": pulses,
        "promotions": sales,
        "minimum_quantity": min_quantity,
        "restorations": restorations,
        "partner_promotions": partner_sales,
        "campaign_participation": participation,
        "monitor_probability": monitor_probability,
    }
    return {**ids, "prices": prices}, private


def generate_panel(root):
    design, parent = load(root / "config.json"), load(root / "development.json")
    previous = {
        k: set(v) for k, v in load(root / "design/development_ids.json").items()
    }
    fixture = load(root / "checks/counterfactual.json")
    if not fixture["same_price_invariant"] or not fixture["no_event_fallback"]:
        raise ValueError("counterfactual checks must pass before held-out generation")
    specs = []
    for shock in design["shocks"]:
        for speed in design["speeds"]:
            for i in range(design["paths_per_cell"]):
                key = (design["seed"], design["namespace"], shock, speed, i)
                for mech in design["mechanisms"]:
                    ids = {
                        "market_id": identifier(*key, mech, "market"),
                        "policy_id": identifier(*key, mech, "policy"),
                        "path_id": identifier(*key, "path"),
                    }
                    specs.append((ids, key, mech, shock, speed))
    counts, seen, paired = Counter(), {k: set() for k in previous}, {}
    with (
        writing_rows(root / "public/holdout.jsonl.gz") as public,
        writing_rows(root / "private/costs.jsonl.gz") as vault,
        writing_rows(root / "private/labels.jsonl.gz") as labels,
    ):
        for spec in sorted(specs, key=lambda s: s[0]["market_id"]):
            ids, key, mech, shock, speed = spec
            lag = design["staggered_lag_periods"] if shock == "staggered" else 0
            tape, truth = (
                delayed_market(spec, parent, lag) if lag else simulate(spec, parent)
            )
            costs = truth.pop("costs")
            public(tape)
            vault({**ids, "costs": costs})
            labels({**truth, "seller2_common_lag": lag})
            for field, value in ids.items():
                if value in previous[field] or (
                    field != "path_id" and value in seen[field]
                ):
                    raise ValueError(
                        "development overlap or reused policy/market instance"
                    )
                seen[field].add(value)
            partners = paired.setdefault(ids["path_id"], set())
            if mech in partners:
                raise ValueError("duplicate paired mechanism")
            partners.add(mech)
            counts["/".join((shock, speed, mech))] += 1
    if not all(v == set(design["mechanisms"]) for v in paired.values()):
        raise ValueError("incomplete matched market triplet")
    return {
        "counts": dict(counts),
        "id_counts": {k: len(v) for k, v in seen.items()},
        "overlap_with_001_002": {k: len(v & previous[k]) for k, v in seen.items()},
        "lag": design["staggered_lag_periods"],
        "policy_kernel": "frozen development configuration",
    }
