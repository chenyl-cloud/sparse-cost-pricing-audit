"""Rebuild development diagnostics. All full-cost discrimination is restricted to fit."""

import csv
import io
import json
import math
from collections import Counter, defaultdict
from statistics import fmean, median, stdev

from common import load, market_key, rng_for, rows

OUTPUTS = [
    "fit_markets.csv",
    "fit_strata.csv",
    "fit_auc.csv",
    "fit_timing.csv",
    "calibration_strata.csv",
    "check_result.json",
]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def near(a, b):
    require(
        math.isclose(a, b, rel_tol=1e-11, abs_tol=1e-12), f"numeric mismatch {a} / {b}"
    )


def read_csv(root, name):
    with (root / name).open(newline="") as src:
        return list(csv.DictReader(src))


def quote_check(tape, plan, rule):
    past, forward = rule["lookback"], rule["lookahead"]
    gaps = [p - q for p, q in tape]
    centers = [median(gaps[t - past : t]) for t in range(past, len(gaps) - forward)]
    departures = [gaps[t] - center for t, center in enumerate(centers, past)]
    scale = max(1, median(map(abs, departures)))
    near(scale, plan["noise_ticks"])
    eligible, events = [], []
    limit = scale * rule["gap_multiple"]
    for t, delta in enumerate(departures, past):
        if eligible and t + 1 - eligible[-1] < rule["minimum_onset_spacing"]:
            continue
        i = int(delta > 0)
        j = 1 - i
        if (
            abs(delta) <= limit
            or tape[t - 1][i] - tape[t][i] < rule["minimum_tick_move_fraction"] * limit
        ):
            continue
        eligible.append(t + 1)
        low = min(
            range(t + 1, t + rule["follow_horizon"] + 1), key=lambda s: tape[s][j]
        )
        decline = tape[t][j] - tape[low][j]
        if decline < max(scale, rule["rival_drop_fraction"] * abs(delta)):
            continue
        qualifying = []
        for r in range(low + 1, min(t + forward + 1, len(tape) - forward)):
            first, second = tape[r][i] - tape[t][i], tape[r][j] - tape[low][j]
            if (
                first >= rule["leader_recovery_fraction"] * abs(delta)
                and second >= rule["rival_recovery_fraction"] * decline
                and abs(gaps[r] - centers[t - past])
                <= rule["return_fraction"] * abs(delta)
            ):
                qualifying.append((min(first, second), -r))
        if qualifying:
            rebound, neg_time = max(qualifying)
            events.append(
                (
                    t + 1,
                    i + 1,
                    low + 1,
                    1 - neg_time,
                    rebound,
                    min(1, decline / abs(delta), rebound / abs(delta)),
                )
            )
    events.sort(key=lambda x: (-x[4], x[3], x[0]))
    observed = [
        (
            e["onset"],
            e["leader"],
            e["rival_trough"],
            e["recovery"],
            e["paired_rebound_ticks"],
            e["strength"],
        )
        for e in plan["events"]
    ]
    require(
        eligible == plan["opportunities"] and events == observed,
        "bilateral event reconstruction",
    )
    raw = sum(x[5] for x in events) / max(1, len(eligible))
    near(raw, plan["raw_signal"])
    increments = [sum(q) - sum(p) for p, q in zip(tape, tape[1:])]
    ordered = sorted(increments)
    k = len(ordered) // 10
    trimmed = [max(ordered[k], min(v, ordered[-k - 1])) for v in increments]
    mean = fmean(trimmed)
    centered = [v - mean for v in trimmed]
    ss = sum(v * v for v in centered)
    rho = sum(x * y for x, y in zip(centered, centered[1:])) / ss if ss else 0.0
    near(rho, plan["persistence"])
    proxy = max(rule["persistence_min"], min(rho, rule["persistence_max"]))
    near(
        raw - rule["persistence_slope"] * (proxy - rule["persistence_mean"]),
        plan["public_signal"],
    )
    return [abs(x) / scale for x in departures], rho, raw


def residuals(tape, periods_and_costs, design, shifts=None):
    # Solve the two FOCs in sum/difference coordinates; benchmarks use only paid costs.
    a, b, d = (design["demand"][k] for k in ("intercept", "own_slope", "cross_slope"))
    scale = design["ticks_per_unit"]
    result = []
    for t, c, e in periods_and_costs:
        intercept = a if shifts is None else a + shifts[t - 1] / scale
        total = (2 * intercept + b * (c + e) / scale) / (2 * b - d)
        diff = b * (c - e) / scale / (2 * b + d)
        p, q = tape[t - 1]
        result.append((p / scale - (total + diff) / 2, q / scale - (total - diff) / 2))
    return result


def evidence(pairs, offset):
    return fmean(max(0.0, x - offset) for pair in pairs for x in pair)


def auc(positive, negative):
    return fmean((p > n) + 0.5 * (p == n) for p in positive for n in negative)


def read_thresholds(root):
    main = {
        (r["method"], int(r["budget"])): r
        for r in read_csv(root, "frozen/thresholds.csv")
    }
    ablations = {
        (r["method"], int(r["budget"])): r
        for r in read_csv(root, "frozen/ablation_thresholds.csv")
    }
    return main, ablations


def verify_picks(req, plan, tape, permutation, order_by_price):
    method, budget = req["method"], req["budget"]
    target_periods = [e["recovery"] for e in plan["events"]]
    if method == "random":
        expected = [[t, "random"] for t in permutation[:budget]]
    elif method == "highest":
        expected = [[t, "highest"] for t in order_by_price[:budget]]
    else:
        reserve = {"recovery": 0, "mix_one": 1, "mix_half": math.ceil(budget / 2)}[
            method
        ]
        top = target_periods[: budget - reserve]
        rest = [t for t in permutation if t not in top]
        expected = [[t, "recovery"] for t in top] + [
            [t, "reserved" if j < reserve else "fallback"]
            for j, t in enumerate(rest[: budget - len(top)])
        ]
    require(
        req["points"] == expected and len(set(t for t, _ in expected)) == budget,
        "selection mismatch",
    )
    target = sum(reason in ("recovery", "highest") for _, reason in expected) / budget
    near(req["target_fraction"], target)
    near(req["random_fraction"], 1 - target)


def grouped_tables(market_rows, timing):
    strata, curves, time_groups = (
        defaultdict(list),
        defaultdict(list),
        defaultdict(list),
    )
    for row in market_rows:
        key = row["model"], row["budget"]
        strata[(*key, row["mechanism"], row["speed"])].append(row)
        for speed in ("all", row["speed"]):
            curves[(*key, speed)].append(row)
    strata_rows = []
    for (model, budget, mechanism, speed), group in sorted(strata.items()):
        n = len(group)
        paid = sum(r["select_n"] for r in group)
        fallback = sum(r["fallback"] for r in group)
        strata_rows.append(
            dict(
                model=model,
                budget=budget,
                mechanism=mechanism,
                speed=speed,
                markets=n,
                opportunities=sum(r["opportunities"] for r in group),
                events=sum(r["events"] for r in group),
                zero_event_markets=sum(r["events"] == 0 for r in group),
                fallback=fallback,
                selected=paid,
                fallback_fraction=fallback / paid if paid else "",
                mean_price_z=fmean(r["price_z"] for r in group),
                mean_score=fmean(r["score"] for r in group),
                alarms=sum(r["alarm"] for r in group),
                alarm_rate=fmean(r["alarm"] for r in group),
                cutoff=group[0]["cutoff"],
                basis=group[0]["basis"],
                price_alarms_at_same_cutoff=sum(
                    r["price_z"] > r["cutoff"] for r in group
                ),
                cost_veto_at_same_cutoff=sum(
                    r["price_z"] > r["cutoff"] and not r["alarm"] for r in group
                )
                if model.startswith("joint/") or model == "oracle_joint"
                else "",
            )
        )
    auc_rows = []
    for (model, budget, speed), group in sorted(curves.items()):
        pos = [r["score"] for r in group if r["mechanism"] == "punitive"]
        for kind in ("all", "high_nonreactive", "pass_through"):
            neg = [
                r["score"]
                for r in group
                if r["mechanism"] != "punitive" and kind in ("all", r["mechanism"])
            ]
            auc_rows.append(
                dict(
                    model=model,
                    budget=budget,
                    speed=speed,
                    negative=kind,
                    n_positive=len(pos),
                    n_negative=len(neg),
                    auc=auc(pos, neg),
                )
            )
    for row in timing:
        for speed in ("all", row["speed"]):
            time_groups[row["method"], row["budget"], row["mechanism"], speed].append(
                row
            )
    time_rows = []
    for (method, budget, kind, speed), group in sorted(time_groups.items()):
        n = sum(r["n"] for r in group)
        amounts = {
            k: sum(r[k] for r in group)
            for k in ("in_punishment", "in_restoration", "above_ref", "upper_quartile")
        }
        time_rows.append(
            dict(
                method=method,
                budget=budget,
                mechanism=kind,
                speed=speed,
                markets=len(group),
                checked=n,
                **amounts,
                mean_true_signed_excess=sum(r["true_excess_sum"] for r in group) / n,
                mean_audit_cost_evidence=fmean(r["audit_cost"] for r in group),
            )
        )
    return strata_rows, auc_rows, time_rows


def calculate(root):
    spec = load(root / "public/design.json")
    window = load(root / "frozen/price_rule.json")
    norm = load(root / "frozen/score_rule.json")
    main, ab = read_thresholds(root)
    price_cut = float(ab["price_only", 0]["strict_gt_cutoff"])
    fit_members = load(root / "fit/members.json")
    negatives, competitive = map(
        set, (fit_members["negative"], fit_members["competitive"])
    )
    labels = load(root / "scorer/calibration_strata.json")
    cal_rows = read_csv(root, "calibration/scores.csv")
    saved = {(r["market_id"], r["method"], int(r["budget"])): r for r in cal_rows}
    require(len(saved) == len(cal_rows), "duplicate calibration score")
    used = set()
    fit_rows, timing, gaps, regress, fit_draws = [], [], [], [], {}
    cohorts, counts = {}, {}
    cal_alarms, cal_counts, observed_costs = Counter(), Counter(), defaultdict(list)
    max_error = 0.0
    for split in ("fit", "calibration"):
        market_ids, policy_ids, path_ids = set(), set(), set()
        cohort = market_ids, policy_ids, path_ids
        cohorts[split] = cohort
        lists = charges = 0
        payments = iter(rows(root / "audit" / (split + ".jsonl.gz")))
        vault = iter(rows(root / "scorer/fit.jsonl.gz")) if split == "fit" else None
        tapes = rows(root / "public" / (split + ".jsonl.gz"))
        plans = rows(root / "plans" / (split + ".jsonl.gz"))
        for pub, plan in zip(tapes, plans, strict=True):
            key = market_key(pub)
            mid, pid, path = key
            require(
                key == market_key(plan)
                and set(pub) == {"market_id", "policy_id", "path_id", "prices"},
                "public keys",
            )
            require(
                mid not in market_ids and pid not in policy_ids,
                "duplicate market or policy",
            )
            for ids, value in zip(cohort, key):
                ids.add(value)
            tape = pub["prices"]
            require(len(tape) == spec["periods"], "period count")
            deviations, rho, raw = quote_check(tape, plan, window)
            signal = plan["public_signal"]
            pz = (signal - norm["price_mean"]) / norm["price_sd"]
            n_events = len(plan["events"])
            n_opps = len(plan["opportunities"])
            if split == "fit":
                truth = next(vault)
                require(key == market_key(truth), "fit truth join")
                kind, speed = truth["mechanism"], truth["recovery"]
                require(
                    (mid in negatives) == (kind != "punitive")
                    and (mid in competitive) == (kind == "pass_through"),
                    "fit membership",
                )
                if mid in negatives:
                    gaps.extend(deviations)
                    regress.append((rho, raw))
                costs = truth["costs"]
                all_costs = [(k, *pair) for k, pair in enumerate(costs, 1)]
                oracle_cost = evidence(residuals(tape, all_costs, spec), norm["offset"])
                oracle_cz = (oracle_cost - norm["cost_mean"]) / norm["cost_sd"]
                true_excess = [
                    fmean(pair)
                    for pair in residuals(tape, all_costs, spec, truth["demand_shift"])
                ]
                q75 = sorted(true_excess)[math.ceil(0.75 * len(tape)) - 1]
                active = {
                    t
                    for first, last, _ in truth["reactions"]
                    for t in range(first, last + 1)
                }
                restore = {
                    t
                    for first, last in truth["restorations"]
                    for t in range(first, last + 1)
                }
                meta = dict(
                    market_id=mid,
                    policy_id=pid,
                    path_id=path,
                    mechanism=kind,
                    speed=speed,
                    shock=truth["shock"],
                    opportunities=n_opps,
                    events=n_events,
                    raw_signal=raw,
                    persistence=rho,
                    price_z=pz,
                )
                for model, budget, value, cut, basis in [
                    (
                        "price_only",
                        0,
                        pz,
                        price_cut,
                        "price-only independent calibration",
                    ),
                    (
                        "oracle_joint",
                        1000,
                        min(pz, oracle_cz),
                        float(main["random", 10]["strict_gt_cutoff"]),
                        "fixed joint/random B10 boundary",
                    ),
                    (
                        "oracle_cost",
                        1000,
                        oracle_cz,
                        float(ab["random", 10]["strict_gt_cutoff"]),
                        "fixed cost/random B10 boundary",
                    ),
                ]:
                    fit_rows.append(
                        dict(
                            **meta,
                            model=model,
                            budget=budget,
                            select_n=0,
                            fallback=0,
                            cost_z=oracle_cz if budget else "",
                            score=value,
                            cutoff=cut,
                            basis=basis,
                            alarm=int(value > cut),
                        )
                    )
            else:
                kind, speed, _ = labels[mid]
                require(
                    kind in ("pass_through", "high_nonreactive"),
                    "positive calibration label",
                )
            permutation = list(range(1, len(tape) + 1))
            rng_for(window["seed"], path, "uniform-permutation").shuffle(permutation)
            highest = sorted(permutation, key=lambda t: (-sum(tape[t - 1]), t))
            requests = plan["requests"]
            require(
                {(v["method"], v["budget"]) for v in requests} == main.keys()
                and len(requests) == len(main),
                "missing budget cell",
            )
            for req in requests:
                receipt = next(payments)
                method, budget = req["method"], req["budget"]
                case = method, budget
                require(
                    market_key(receipt) == key
                    and case == (receipt["method"], receipt["budget"]),
                    "receipt key",
                )
                verify_picks(req, plan, tape, permutation, highest)
                records = receipt["records"]
                require(
                    req["points"] == [rec[:2] for rec in records], "unpaid observation"
                )
                points = [t for t, _, _, _ in records]
                paid = [(t, c, e) for t, _, c, e in records]
                pairs = residuals(tape, paid, spec)
                cost = evidence(pairs, norm["offset"])
                cz = (cost - norm["cost_mean"]) / norm["cost_sd"]
                joint = min(pz, cz)
                lists += 1
                charges += len(points)
                if split == "fit":
                    require(
                        all([c, e] == costs[t - 1] for t, c, e in paid),
                        "wrong fit cost",
                    )
                    if case == ("random", 10) and mid in negatives:
                        fit_draws[mid] = (
                            signal,
                            cost,
                            fmean(v for pair in pairs for v in pair),
                        )
                    filled = sum(reason == "fallback" for _, reason in req["points"])
                    for prefix, value, cut in [
                        ("joint", joint, main[case]),
                        ("cost", cz, ab[case]),
                    ]:
                        bound = float(cut["strict_gt_cutoff"])
                        fit_rows.append(
                            dict(
                                **meta,
                                model=prefix + "/" + method,
                                budget=budget,
                                select_n=budget,
                                fallback=filled,
                                cost_z=cz,
                                score=value,
                                cutoff=bound,
                                basis="own independent calibration",
                                alarm=int(value > bound),
                            )
                        )
                    timing.append(
                        dict(
                            method=method,
                            budget=budget,
                            mechanism=kind,
                            speed=speed,
                            n=budget,
                            in_punishment=sum(t in active for t in points),
                            in_restoration=sum(t in restore for t in points),
                            above_ref=sum(true_excess[t - 1] > 0 for t in points),
                            upper_quartile=sum(
                                true_excess[t - 1] > q75 for t in points
                            ),
                            true_excess_sum=sum(true_excess[t - 1] for t in points),
                            audit_cost=cost,
                        )
                    )
                else:
                    row = saved[mid, method, budget]
                    used.add((mid, method, budget))
                    actual = float(row["score"])
                    near(joint, actual)
                    near(pz, float(row["price_z"]))
                    near(cz, float(row["cost_z"]))
                    max_error = max(max_error, abs(joint - actual))
                    alarm = int(actual > float(main[case]["strict_gt_cutoff"]))
                    require(alarm == int(row["calibration_alarm"]), "calibration alarm")
                    for model, value, cut in [
                        (method, actual, main[case]),
                        ("cost/" + method, float(row["cost_z"]), ab[case]),
                    ]:
                        group = model, budget, kind, speed
                        cal_counts[group] += 1
                        cal_alarms[group] += int(value > float(cut["strict_gt_cutoff"]))
                        observed_costs[(model, budget)].append(value)
                    if case == ("random", 10):
                        group = "price_only", 0, kind, speed
                        cal_counts[group] += 1
                        cal_alarms[group] += int(float(row["price_z"]) > price_cut)
                        observed_costs["price_only", 0].append(float(row["price_z"]))
        require(
            next(payments, None) is None
            and (vault is None or next(vault, None) is None),
            "extra rows",
        )
        counts[split] = dict(
            markets=len(market_ids),
            paths=len(path_ids),
            accounts=lists,
            charged_periods=charges,
        )
    require(
        all(a.isdisjoint(b) for a, b in zip(cohorts["fit"], cohorts["calibration"])),
        "overlapping splits",
    )
    require(
        set(labels) == cohorts["calibration"][0]
        and counts["calibration"]["paths"] == counts["calibration"]["markets"] == 200,
        "calibration clusters",
    )
    require(used == set(saved) and set(fit_draws) == negatives, "incomplete scores")
    gaps.sort()
    near(
        gaps[math.ceil(len(gaps) * window["fit_negative_quantile"]) - 1],
        window["gap_multiple"],
    )
    xm, ym = map(fmean, zip(*regress))
    near(xm, window["persistence_mean"])
    near(
        sum((x - xm) * (y - ym) for x, y in regress)
        / sum((x - xm) ** 2 for x, y in regress),
        window["persistence_slope"],
    )
    near(fmean(fit_draws[m][2] for m in competitive), norm["offset"])
    p_values, c_values, _ = zip(*fit_draws.values())
    for key, value in [
        ("price_mean", fmean(p_values)),
        ("price_sd", stdev(p_values)),
        ("cost_mean", fmean(c_values)),
        ("cost_sd", stdev(c_values)),
    ]:
        near(value, norm[key])
    for (model, budget), values in observed_costs.items():
        if model == "price_only":
            cutoff = ab["price_only", 0]
        elif model.startswith("cost/"):
            cutoff = ab[model[5:], budget]
        else:
            cutoff = main[model, budget]
        bound = float(cutoff["strict_gt_cutoff"])
        require(
            sorted(values, reverse=True)[len(values) // 20] == bound, "order statistic"
        )
        above = sum(x > bound for x in values)
        equal = values.count(bound)
        require(
            above == int(cutoff["above"]) and equal == int(cutoff["tied_at_cutoff"]),
            "strict boundary counts",
        )
    cal_summary = [
        dict(
            model=m,
            budget=b,
            mechanism=k,
            speed=s,
            markets=n,
            alarms=cal_alarms[m, b, k, s],
            fpr=cal_alarms[m, b, k, s] / n,
        )
        for (m, b, k, s), n in sorted(cal_counts.items())
    ]
    strata, curves, time_rows = grouped_tables(fit_rows, timing)
    report = {
        "populations": counts,
        "fit_windows": len(gaps),
        "fit_price_only_oracle_markets": counts["fit"]["markets"],
        "frozen_main_thresholds": len(main),
        "frozen_ablation_thresholds": len(ab),
        "calibration_scores_reconstructed": len(used),
        "max_absolute_score_error": max_error,
        "full_cost_scope": "fit only; oracle rates at fixed independent random/B10 cutoff",
        "calibration_truth_projection": "mechanism, speed, shock only; no calibration oracle",
        "holdout_materialized": False,
    }
    return [fit_rows, strata, curves, time_rows, cal_summary, report]


def encode(name, table):
    if name.endswith(".json"):
        return (
            json.dumps(table, indent=2, sort_keys=True, allow_nan=False) + "\n"
        ).encode()
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(table[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(table)
    return buf.getvalue().encode()


def diagnose(root):
    tables = calculate(root)
    for name, table in zip(OUTPUTS, tables, strict=True):
        with (root / "verification" / name).open("xb") as dest:
            dest.write(encode(name, table))
    return tables[-1]
