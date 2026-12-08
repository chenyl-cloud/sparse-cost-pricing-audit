"""Construct only the two development panels. All times in persisted files are 1-based."""

from collections import Counter

from common import competitive_prices, dump, identifier, load, rng_for, writing_rows


def development_design(config, split):
    dev = config["development"]
    count = {"fit": dev["fit_blocks"], "calibration": dev["calibration_blocks"]}[split]
    specs = []
    for block in range(count):
        shock = dev["fit_shocks"][block % 2]
        speed = dev["speeds"][(block // 2) % 2]
        mechanisms = (
            dev["negatives"] + [dev["positive"]]
            if split == "fit"
            else [dev["negatives"][(block // 4) % 2]]
        )
        namespace = "G1" if split == "fit" else dev["calibration_namespace"]
        key = (dev["environment_seed"], namespace, split, block)
        for mechanism in mechanisms:
            ids = {
                "market_id": identifier(*key, mechanism, "market"),
                "policy_id": identifier(*key, mechanism, "policy"),
                "path_id": identifier(*key, "path"),
            }
            specs.append((ids, key, mechanism, shock, speed))
    # Public file order does not identify a policy class.
    return sorted(specs, key=lambda spec: spec[0]["market_id"])


def common_path(key, shock_kind, config):
    rng = rng_for(*key, "environment")
    n, scale = config["periods"], config["ticks_per_unit"]
    duration = config["simul"][shock_kind + "_duration"]
    pulses, start = [], 35
    shared_shift = [0.0] * n
    while start < n:
        length = rng.randint(*duration)
        amplitude = rng.uniform(0.45, 1.35) * rng.choice([-1, 1])
        for t in range(start, min(n, start + length)):
            shared_shift[t] = amplitude
        pulses.append([start + 1, min(n, start + length), amplitude])
        start += length + rng.randint(35, 85)

    sales, start = [], rng.randint(12, 45)
    discounts = [[0.0, 0.0] for _ in range(n)]
    while start < n:
        seller, length = rng.randrange(2), rng.randint(1, 3)
        amount = rng.uniform(0.7, 1.45)
        for t in range(start, min(n, start + length)):
            discounts[t][seller] = amount
        sales.append([start + 1, min(n, start + length), seller + 1, amount])
        start += rng.randint(20, 57)

    cost_levels = [rng.uniform(2.9, 3.2) for _ in range(2)]
    common, demand_shift = 0.0, 0.0
    idiosyncratic = [0.0, 0.0]
    costs, shifts, quote_noise = [], [], []
    for t in range(n):
        common = 0.82 * common + rng.gauss(0.0, 0.06)
        demand_shift = 0.8 * demand_shift + rng.gauss(0.0, 0.14)
        for i in range(2):
            idiosyncratic[i] = 0.68 * idiosyncratic[i] + rng.gauss(0.0, 0.09)
        costs.append(
            [
                round(scale * (base + common + shared_shift[t] + personal))
                for base, personal in zip(cost_levels, idiosyncratic)
            ]
        )
        shifts.append(round(scale * demand_shift))
        quote_noise.append([rng.gauss(0, 0.045), rng.gauss(0, 0.045)])
    # Prebooked retail promotions. Both timing and depth are set without quotes or labels.
    campaign_rng = rng_for(*key, "retail-calendar")
    sim = config["simul"]
    participation = campaign_rng.uniform(*sim["campaign_participation"])
    partner_sales = []
    for first, last, initiator, amount in sales:
        if campaign_rng.random() >= participation:
            continue
        begin = first + campaign_rng.randint(*sim["campaign_lag"])
        end = min(n, begin + campaign_rng.randint(1, 3) - 1)
        if begin > end:
            continue
        partner = 3 - initiator
        depth = amount * campaign_rng.uniform(*sim["campaign_depth_ratio"])
        for period in range(begin, end + 1):
            discounts[period - 1][partner - 1] = depth
        partner_sales.append([begin, end, partner, depth])
    return (
        costs,
        shifts,
        discounts,
        quote_noise,
        pulses,
        sales,
        partner_sales,
        participation,
    )


def simulate(spec, config):
    ids, key, mechanism, shock, speed = spec
    costs, shifts, discounts, noise, pulses, sales, partner_sales, participation = (
        common_path(key, shock, config)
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


def generate(root):
    config = load(root / "config.json")
    demand = config["demand"]
    if not 0 < demand["cross_slope"] < demand["own_slope"]:
        raise ValueError(
            "demand slopes do not give the specified unique interior benchmark"
        )
    spec = {
        k: config[k]
        for k in ("periods", "ticks_per_unit", "demand", "selection", "scoring")
    }
    dump(root / "public/design.json", spec)
    members = {"competitive": [], "negative": []}
    stats = {}
    partitions = {}
    calibration_strata = {}
    for split in ("fit", "calibration"):
        strata = Counter()
        minima, nonresponses = [], []
        groups = {"market_id": set(), "policy_id": set(), "path_id": set()}
        with (
            writing_rows(root / "public" / (split + ".jsonl.gz")) as public_out,
            writing_rows(root / "scorer" / (split + ".jsonl.gz")) as private_out,
        ):
            for item in development_design(config, split):
                ids, _, mechanism, shock, speed = item
                public, private = simulate(item, config)
                public_out(public)
                private_out(private)
                for name in groups:
                    groups[name].add(ids[name])
                strata["/".join((mechanism, shock, speed))] += 1
                minima.append(private["minimum_quantity"])
                if mechanism == "punitive" and not private["reactions"]:
                    nonresponses.append(ids["market_id"])
                if split == "calibration":
                    calibration_strata[ids["market_id"]] = [mechanism, speed, shock]
                if split == "fit" and mechanism in config["development"]["negatives"]:
                    members["negative"].append(ids["market_id"])
                    if mechanism == "pass_through":
                        members["competitive"].append(ids["market_id"])
        if len(groups["market_id"]) != len(minima) or len(groups["policy_id"]) != len(
            minima
        ):
            raise ValueError("duplicate market or policy instance")
        if split == "calibration" and len(groups["path_id"]) != len(minima):
            raise ValueError(
                "calibration requires one negative per independent shock path"
            )
        partitions[split] = groups
        stats[split] = {
            "strata": dict(sorted(strata.items())),
            "markets": len(minima),
            "paths": len(groups["path_id"]),
            "min_quantity": min(minima),
            "punitive_markets_without_response": nonresponses,
        }
    if any(
        partitions["fit"][k] & partitions["calibration"][k] for k in partitions["fit"]
    ):
        raise ValueError("development partitions overlap")
    dump(root / "fit/members.json", members)
    dump(root / "scorer/calibration_strata.json", calibration_strata)
    return stats
