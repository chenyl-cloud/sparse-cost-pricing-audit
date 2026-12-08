"""Independent recomputation from the published holdout files."""

import argparse
import csv
import gzip
import hashlib
import json
import math
import random
import statistics
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path

REFERENCE = Path(__file__).resolve().parents[2] / "artifacts/holdout"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_jsonl_gz(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def read_csv(path: Path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def cprice(
    c1: float, c2: float, demand: dict, shift: float = 0.0
) -> tuple[float, float]:
    a = demand["intercept"] + shift
    b = demand["own_slope"]
    d = demand["cross_slope"]
    det = (2.0 * b) ** 2 - d * d
    r1 = a + b * c1
    r2 = a + b * c2
    return (2.0 * b * r1 + d * r2) / det, (d * r1 + 2.0 * b * r2) / det


def areas(pos, neg, cap: float) -> tuple[float, float]:
    pts = sorted([(p, 1) for p in pos] + [(n, 0) for n in neg], reverse=True)
    npos, nneg = len(pos), len(neg)
    fp = tp = 0
    full = partial = 0.0
    for _, block in groupby(pts, key=lambda item: item[0]):
        labels = [b for _, b in block]
        dp = sum(labels)
        dn = len(labels) - dp
        if dn:
            full += dn * (tp + dp / 2.0)
            width = min(dn, max(0.0, cap * nneg - fp))
            partial += width * (tp + dp * width / (2.0 * dn))
        fp += dn
        tp += dp
    return full / (npos * nneg), partial / (npos * nneg)


def quantile_interval(values, alpha: float = 0.05) -> tuple[float, float]:
    ordered = sorted(values)

    def q(p: float) -> float:
        x = (len(ordered) - 1) * p
        i = math.floor(x)
        return ordered[i] + (x - i) * (
            ordered[min(i + 1, len(ordered) - 1)] - ordered[i]
        )

    return q(alpha / 2.0), q(1.0 - alpha / 2.0)


def recompute(holdout):
    report = {}

    # Counterfactual checks and holdout accounting
    fix_pub = load_json(holdout / "fixtures/public.json")
    fix_resp = load_json(holdout / "fixtures/responsive_costs.json")
    fix_comp = load_json(holdout / "fixtures/competitive_costs.json")
    cf = load_json(holdout / "checks/counterfactual.json")
    same_quotes_1000 = (
        len(fix_pub[0]["prices"]) == 1000
        and fix_pub[0]["prices"] == fix_pub[1]["prices"]
    )
    distinct_cost_vaults = fix_resp != fix_comp

    dev_ids = {
        k: set(v) for k, v in load_json(holdout / "design/development_ids.json").items()
    }
    pub_rows = load_jsonl_gz(holdout / "public/holdout.jsonl.gz")
    plan_rows = load_jsonl_gz(holdout / "plans/holdout.jsonl.gz")
    cost_rows = load_jsonl_gz(holdout / "private/costs.jsonl.gz")
    label_rows = load_jsonl_gz(holdout / "private/labels.jsonl.gz")
    audit_rows = load_jsonl_gz(holdout / "audit/holdout.jsonl.gz")

    pub_map = {r["market_id"]: r for r in pub_rows}
    plan_map = {r["market_id"]: r for r in plan_rows}
    cost_map = {r["market_id"]: r for r in cost_rows}
    label_map = {r["market_id"]: r for r in label_rows}
    audit_map = {(r["market_id"], r["method"], r["budget"]): r for r in audit_rows}

    g2_ids = {
        k: {r[k] for r in pub_rows} for k in ("market_id", "policy_id", "path_id")
    }
    overlaps = {
        k: len(g2_ids[k] & dev_ids[k]) for k in ("market_id", "policy_id", "path_id")
    }

    zero_event_holdout = 0
    out_of_window_rec = 0
    budget_violations = 0
    cost_mismatches = 0
    total_accounts = 0
    total_periods = 0
    staggered_lags = Counter()
    cell_counts = Counter()

    for mid, pl in plan_map.items():
        lb = label_map[mid]
        cs = cost_map[mid]
        cell_counts[f"{lb['shock']}/{lb['recovery']}/{lb['mechanism']}"] += 1
        staggered_lags[(lb["shock"], lb["seller2_common_lag"])] += 1
        if not pl["events"]:
            zero_event_holdout += 1
        for ev in pl["events"]:
            if not (21 <= ev["onset"] <= 988 and 21 <= ev["recovery"] <= 988):
                out_of_window_rec += 1
        for req in pl["requests"]:
            total_accounts += 1
            mth, bgt = req["method"], req["budget"]
            au = audit_map[(mid, mth, bgt)]
            pts = [x[:2] for x in au["records"]]
            ts = [x[0] for x in au["records"]]
            if (
                pts != req["points"]
                or len(ts) != bgt
                or len(set(ts)) != bgt
                or not all(1 <= t <= 1000 for t in ts)
            ):
                budget_violations += 1
            total_periods += len(ts)
            for t, reason in req["points"]:
                if reason == "recovery" and not (21 <= t <= 988):
                    out_of_window_rec += 1
            for t, _, c1, c2 in au["records"]:
                if [c1, c2] != cs["costs"][t - 1]:
                    cost_mismatches += 1

    report["counterfactual_and_accounting"] = {
        "same_quotes_1000": same_quotes_1000,
        "distinct_cost_vaults": distinct_cost_vaults,
        "same_price_invariant": cf["same_price_invariant"],
        "no_event_fallback": cf["no_event_fallback"],
        "development_plan_reproduced": cf["development_plan_reproduced"],
        "nontrivial_events": cf["nontrivial_events"],
        "paired_accounts": cf["paired_accounts"],
        "flat_accounts": len(cf["flat_checked"]),
        "development_id_overlap": overlaps,
        "markets": len(pub_map),
        "paths": len(g2_ids["path_id"]),
        "accounts": total_accounts,
        "charged_periods": total_periods,
        "budget_violations": budget_violations,
        "cost_mismatches_vs_private": cost_mismatches,
        "out_of_window_recovery": out_of_window_rec,
        "zero_event_holdout_markets": zero_event_holdout,
        "staggered_lags": {
            f"{k[0]}/lag={k[1]}": v for k, v in sorted(staggered_lags.items())
        },
        "cell_count_min_max": [
            min(cell_counts.values()),
            max(cell_counts.values()),
            len(cell_counts),
        ],
    }

    # Independently recompute scores, rates, contrasts and stratified extrema
    design = load_json(holdout / "public/design.json")
    score_rule = load_json(holdout / "frozen/score_rule.json")
    g2_cfg = load_json(holdout / "config.json")
    demand = design["demand"]
    scale = design["ticks_per_unit"]
    offset = score_rule["offset"]
    pm, ps = score_rule["price_mean"], score_rule["price_sd"]
    cm, cs_sd = score_rule["cost_mean"], score_rule["cost_sd"]

    th_map = {
        (r["method"], int(r["budget"])): float(r["strict_gt_cutoff"])
        for r in read_csv(holdout / "frozen/thresholds.csv")
    }
    ab_map = {
        (r["method"], int(r["budget"])): float(r["strict_gt_cutoff"])
        for r in read_csv(holdout / "frozen/ablation_thresholds.csv")
    }
    price_cut = ab_map[("price_only", 0)]
    full_cut = th_map[("random", 10)]

    po_csv = {
        (r["market_id"], r["method"], int(r["budget"])): r
        for r in read_csv(holdout / "blind/price_only.csv")
    }
    bs_csv = {
        (r["market_id"], r["method"], int(r["budget"])): r
        for r in read_csv(holdout / "blind/budget_scores.csv")
    }
    ms_csv = {
        (r["market_id"], r["method"], int(r["budget"])): r
        for r in read_csv(holdout / "results/market_scores.csv")
    }

    max_score_diff = 0.0
    alarm_mismatches = 0
    boundary_ties = 0
    recomp_cells = defaultdict(dict)
    for mid, pub in pub_map.items():
        pl = plan_map[mid]
        lb = label_map[mid]
        cs = cost_map[mid]
        tape = pub["prices"]
        pz = (pl["public_signal"] - pm) / ps
        cell = (lb["shock"], lb["speed"] if "speed" in lb else lb["recovery"])
        pid = pub["path_id"]
        mech = lb["mechanism"]

        # price_only
        po_row = po_csv[(mid, "price_only", 0)]
        ms_po = ms_csv[(mid, "price_only", 0)]
        max_score_diff = max(
            max_score_diff,
            abs(pz - float(po_row["score"])),
            abs(pz - float(ms_po["score"])),
        )
        if pz == price_cut:
            boundary_ties += 1
        if int(pz > price_cut) != int(po_row["alarm"]) or int(pz > price_cut) != int(
            ms_po["alarm"]
        ):
            alarm_mismatches += 1
        recomp_cells[cell].setdefault(pid, {})[(("price_only", 0), mech)] = (
            float(ms_po["score"]),
            int(ms_po["alarm"]),
        )

        # full_cost (u=0, offset, fixed random/B10 cutoff)
        all_res = []
        for (p1, p2), (c1, c2) in zip(tape, cs["costs"]):
            ps1, ps2 = cprice(c1 / scale, c2 / scale, demand)
            all_res.extend([p1 / scale - ps1, p2 / scale - ps2])
        oce = statistics.fmean(max(0.0, x - offset) for x in all_res)
        ocz = (oce - cm) / cs_sd
        fc = min(pz, ocz)
        ms_fc = ms_csv[(mid, "full_cost", 1000)]
        max_score_diff = max(max_score_diff, abs(fc - float(ms_fc["score"])))
        if fc == full_cut:
            boundary_ties += 1
        if int(fc > full_cut) != int(ms_fc["alarm"]):
            alarm_mismatches += 1
        recomp_cells[cell][pid][(("full_cost", 1000), mech)] = (
            float(ms_fc["score"]),
            int(ms_fc["alarm"]),
        )

        # 10 budgeted arms
        for (mth, bgt), cut in th_map.items():
            au = audit_map[(mid, mth, bgt)]
            res = []
            for t, _, c1, c2 in au["records"]:
                p1, p2 = tape[t - 1]
                ps1, ps2 = cprice(c1 / scale, c2 / scale, demand)
                res.extend([p1 / scale - ps1, p2 / scale - ps2])
            ce = statistics.fmean(max(0.0, x - offset) for x in res)
            cz = (ce - cm) / cs_sd
            sc_val = min(pz, cz)
            bs_row = bs_csv[(mid, mth, bgt)]
            ms_row = ms_csv[(mid, mth, bgt)]
            max_score_diff = max(
                max_score_diff,
                abs(sc_val - float(bs_row["score"])),
                abs(sc_val - float(ms_row["score"])),
            )
            if sc_val == cut:
                boundary_ties += 1
            if int(sc_val > cut) != int(bs_row["alarm"]) or int(sc_val > cut) != int(
                ms_row["alarm"]
            ):
                alarm_mismatches += 1
            recomp_cells[cell][pid][((mth, bgt), mech)] = (
                float(ms_row["score"]),
                int(ms_row["alarm"]),
            )

    # Recompute rates, paired_differences, paired_pauc, worst + bootstrap with 509218 AND 2026120899
    rates_csv = read_csv(holdout / "results/rates.csv")
    diffs_csv = read_csv(holdout / "results/paired_differences.csv")
    pauc_csv = read_csv(holdout / "results/paired_pauc.csv")
    worst_csv = read_csv(holdout / "results/worst.csv")

    arms = [(m, b) for b in (5, 10) for m in design["selection"]["methods"]] + [
        ("price_only", 0),
        ("full_cost", 1000),
    ]

    def run_bootstrap(seed_val: int, all_pauc: bool = True):
        rng = random.Random(seed_val)
        reps = g2_cfg["bootstrap"]["replicates"]
        total_paths = sum(len(v) for v in recomp_cells.values())
        weights = [bytearray(total_paths) for _ in range(reps)]
        sums = {}
        off = 0
        for cell in sorted(recomp_cells):
            plist = [p for _, p in sorted(recomp_cells[cell].items())]
            n = len(plist)
            draws = [rng.choices(range(n), k=n) for _ in range(reps)]
            for w, d in zip(weights, draws):
                for idx in d:
                    w[off + idx] += 1
            for arm in arms:
                for mech in ("pass_through", "high_nonreactive", "punitive"):
                    v = [p[(arm, mech)][1] for p in plist]
                    sums[(cell, arm, mech)] = [sum(v[idx] for idx in d) for d in draws]
            off += n
        pauc_boot = {}
        if all_pauc:
            paths = [
                p
                for c in sorted(recomp_cells)
                for _, p in sorted(recomp_cells[c].items())
            ]
            npos, nneg = len(paths), 2 * len(paths)
            bound = nneg * 0.1
            for arm in arms:
                ordered = sorted(
                    (
                        (p[(arm, k)][0], i, k == "punitive")
                        for i, p in enumerate(paths)
                        for k in ("pass_through", "high_nonreactive", "punitive")
                    ),
                    reverse=True,
                )
                blocks = []
                for _, g in groupby(ordered, key=lambda x: x[0]):
                    grp = list(g)
                    if len(grp) == 1:
                        _, idx, ispos = grp[0]
                        blocks.append((idx, ispos, None))
                    else:
                        blocks.append((-1, False, [(i, s) for _, i, s in grp]))
                ests = []
                for w in weights:
                    fp = tp = area = 0.0
                    for idx, ispos, tied in blocks:
                        if tied is None:
                            cnt = w[idx]
                            if ispos:
                                tp += cnt
                                continue
                            dn, dp = cnt, 0
                        else:
                            dp = sum(w[i] for i, s in tied if s)
                            dn = sum(w[i] for i, s in tied if not s)
                        if dn:
                            width = min(dn, bound - fp)
                            area += width * (tp + dp * width / (2.0 * dn))
                            fp += dn
                            if fp >= bound:
                                break
                        tp += dp
                    ests.append(area / (npos * bound))
                pauc_boot[arm] = ests
        return sums, pauc_boot

    sums_reg, pauc_reg = run_bootstrap(g2_cfg["bootstrap"]["seed"], all_pauc=True)
    sums_alt, pauc_alt = run_bootstrap(2026120899, all_pauc=True)

    rate_mismatches = 0
    max_ci_diff_reg = 0.0
    rate_idx = {}
    for row in rates_csv:
        sh, sp, neg_t = row["shock"], row["speed"], row["negative"]
        arm = (row["method"], int(row["budget"]))
        cells = [
            c
            for c in sorted(recomp_cells)
            if (sh in ("all", c[0]) or (sh == "known" and c[0] != "staggered"))
            and sp in ("all", c[1])
        ]
        paths = [p for c in cells for p in recomp_cells[c].values()]
        kinds = ("pass_through", "high_nonreactive") if neg_t == "mixture" else (neg_t,)
        pos = [p[(arm, "punitive")] for p in paths]
        neg = [p[(arm, k)] for p in paths for k in kinds]
        tp = sum(x[1] for x in pos)
        fp = sum(x[1] for x in neg)
        tpr, fpr = tp / len(pos), fp / len(neg)
        auc_v, pauc_v = areas([x[0] for x in pos], [x[0] for x in neg], 0.1)
        rb = [
            sum(sums_reg[(c, arm, "punitive")][i] for c in cells) / len(pos)
            for i in range(2000)
        ]
        fb = [
            sum(sums_reg[(c, arm, k)][i] for c in cells for k in kinds) / len(neg)
            for i in range(2000)
        ]
        tl, th = quantile_interval(rb)
        fl, fh = quantile_interval(fb)
        if (
            tp != int(row["tp"])
            or fp != int(row["fp"])
            or abs(tpr - float(row["tpr"])) > 1e-12
            or abs(fpr - float(row["fpr"])) > 1e-12
            or abs(auc_v - float(row["auc"])) > 1e-12
            or abs(pauc_v - float(row["pauc_raw"])) > 1e-12
            or abs(pauc_v / 0.1 - float(row["pauc_norm"])) > 1e-12
        ):
            rate_mismatches += 1
        max_ci_diff_reg = max(
            max_ci_diff_reg,
            abs(tl - float(row["tpr_lo"])),
            abs(th - float(row["tpr_hi"])),
            abs(fl - float(row["fpr_lo"])),
            abs(fh - float(row["fpr_hi"])),
        )
        if (sh, sp, neg_t) == ("all", "all", "mixture"):
            pl, ph = quantile_interval(pauc_reg[arm])
            max_ci_diff_reg = max(
                max_ci_diff_reg,
                abs(pl - float(row["pauc_norm_lo"])),
                abs(ph - float(row["pauc_norm_hi"])),
            )
        rate_idx[(sh, sp, neg_t, row["method"], int(row["budget"]))] = (
            tpr,
            fpr,
            pauc_v / 0.1,
        )

    diff_mismatches = 0
    for row in diffs_csv:
        sh, sp, neg_t = row["shock"], row["speed"], row["negative"]
        a = (row["method"], int(row["budget"]))
        b = (row["reference"], int(row["reference_budget"]))
        cells = [
            c
            for c in sorted(recomp_cells)
            if (sh in ("all", c[0]) or (sh == "known" and c[0] != "staggered"))
            and sp in ("all", c[1])
        ]
        npos = sum(len(recomp_cells[c]) for c in cells)
        kinds = ("pass_through", "high_nonreactive") if neg_t == "mixture" else (neg_t,)
        nneg = npos * len(kinds)
        t_diff = rate_idx[(sh, sp, neg_t, *a)][0] - rate_idx[(sh, sp, neg_t, *b)][0]
        f_diff = rate_idx[(sh, sp, neg_t, *a)][1] - rate_idx[(sh, sp, neg_t, *b)][1]
        if (
            abs(t_diff - float(row["tpr_diff"])) > 1e-12
            or abs(f_diff - float(row["fpr_diff"])) > 1e-12
        ):
            diff_mismatches += 1
        t_b = [
            (
                sum(sums_reg[(c, a, "punitive")][i] for c in cells)
                - sum(sums_reg[(c, b, "punitive")][i] for c in cells)
            )
            / npos
            for i in range(2000)
        ]
        f_b = [
            (
                sum(sums_reg[(c, a, k)][i] for c in cells for k in kinds)
                - sum(sums_reg[(c, b, k)][i] for c in cells for k in kinds)
            )
            / nneg
            for i in range(2000)
        ]
        tl, th = quantile_interval(t_b)
        fl, fh = quantile_interval(f_b)
        max_ci_diff_reg = max(
            max_ci_diff_reg,
            abs(tl - float(row["tpr_lo"])),
            abs(th - float(row["tpr_hi"])),
            abs(fl - float(row["fpr_lo"])),
            abs(fh - float(row["fpr_hi"])),
        )

    pauc_diff_mismatches = 0
    for row in pauc_csv:
        a = (row["method"], int(row["budget"]))
        b = (row["reference"], int(row["reference_budget"]))
        pd = (
            rate_idx[("all", "all", "mixture", *a)][2]
            - rate_idx[("all", "all", "mixture", *b)][2]
        )
        if abs(pd - float(row["pauc_norm_diff"])) > 1e-12:
            pauc_diff_mismatches += 1
        pl, ph = quantile_interval([x - y for x, y in zip(pauc_reg[a], pauc_reg[b])])
        max_ci_diff_reg = max(
            max_ci_diff_reg, abs(pl - float(row["lo"])), abs(ph - float(row["hi"]))
        )

    # Key contrasts under BOTH seeds (509218 vs 2026120899)
    def contrast_cis(sums_dict, pauc_dict, sh: str, sp: str, a, b):
        cells = [
            c
            for c in sorted(recomp_cells)
            if (sh in ("all", c[0])) and (sp in ("all", c[1]))
        ]
        npos = sum(len(recomp_cells[c]) for c in cells)
        kinds = ("pass_through", "high_nonreactive")
        nneg = npos * 2
        t_pt = (
            rate_idx[(sh, sp, "mixture", *a)][0] - rate_idx[(sh, sp, "mixture", *b)][0]
        )
        f_pt = (
            rate_idx[(sh, sp, "mixture", *a)][1] - rate_idx[(sh, sp, "mixture", *b)][1]
        )
        t_b = [
            (
                sum(sums_dict[(c, a, "punitive")][i] for c in cells)
                - sum(sums_dict[(c, b, "punitive")][i] for c in cells)
            )
            / npos
            for i in range(2000)
        ]
        f_b = [
            (
                sum(sums_dict[(c, a, k)][i] for c in cells for k in kinds)
                - sum(sums_dict[(c, b, k)][i] for c in cells for k in kinds)
            )
            / nneg
            for i in range(2000)
        ]
        out = {
            "tpr_diff": t_pt,
            "tpr_ci": list(quantile_interval(t_b)),
            "fpr_diff": f_pt,
            "fpr_ci": list(quantile_interval(f_b)),
        }
        if (sh, sp) == ("all", "all"):
            out["pauc_diff"] = (
                rate_idx[("all", "all", "mixture", *a)][2]
                - rate_idx[("all", "all", "mixture", *b)][2]
            )
            out["pauc_ci"] = list(
                quantile_interval([x - y for x, y in zip(pauc_dict[a], pauc_dict[b])])
            )
        return out

    key_contrasts = [
        ("all_rec10_vs_rand10", "all", "all", ("recovery", 10), ("random", 10)),
        ("all_rec5_vs_rand5", "all", "all", ("recovery", 5), ("random", 5)),
        ("all_rec10_vs_high10", "all", "all", ("recovery", 10), ("highest", 10)),
        ("all_rec10_vs_po0", "all", "all", ("recovery", 10), ("price_only", 0)),
        ("all_rec10_vs_rec5", "all", "all", ("recovery", 10), ("recovery", 5)),
        (
            "staggered_rec10_vs_rand10",
            "staggered",
            "all",
            ("recovery", 10),
            ("random", 10),
        ),
    ]
    bootstrap_sensitivity = {}
    for label, sh, sp, a, b in key_contrasts:
        bootstrap_sensitivity[label] = {
            "seed_509218": contrast_cis(sums_reg, pauc_reg, sh, sp, a, b),
            "seed_2026120899": contrast_cis(sums_alt, pauc_alt, sh, sp, a, b),
        }

    # Check worst.csv
    worst_mismatches = 0
    expected_worst = set()
    for mth, bgt in arms:
        local = [
            r
            for r in rates_csv
            if (r["method"], int(r["budget"])) == (mth, bgt)
            and r["shock"] in g2_cfg["shocks"]
            and r["speed"] in g2_cfg["speeds"]
        ]
        for metric, op, rows_sub in [
            ("tpr", min, [r for r in local if r["negative"] == "mixture"]),
            ("fpr", max, [r for r in local if r["negative"] != "mixture"]),
            ("pauc_norm", min, [r for r in local if r["negative"] != "mixture"]),
        ]:
            ext = op(float(r[metric]) for r in rows_sub)
            for r in rows_sub:
                if float(r[metric]) == ext:
                    expected_worst.add(
                        (
                            mth,
                            bgt,
                            metric,
                            r["shock"],
                            r["speed"],
                            r["negative"],
                            int(r["tp"]),
                            int(r["fp"]),
                        )
                    )
    actual_worst = {
        (
            r["method"],
            int(r["budget"]),
            r["metric"],
            r["shock"],
            r["speed"],
            r["negative"],
            int(r["tp"]),
            int(r["fp"]),
        )
        for r in worst_csv
    }
    if expected_worst != actual_worst:
        worst_mismatches = 1

    # Check market_timing.csv & examples.json
    timing_csv = read_csv(holdout / "results/market_timing.csv")
    timing_summary = defaultdict(Counter)
    for r in timing_csv:
        k = (r["mechanism"], r["method"], int(r["budget"]))
        for fld in (
            "fallback",
            "reserved",
            "targeted",
            "in_response",
            "in_restoration",
            "high_excess",
        ):
            timing_summary[k][fld] += int(r[fld])
    examples_doc = load_json(holdout / "results/examples.json")
    ex_by_cell = defaultdict(list)
    for item in examples_doc:
        ex_by_cell[(item["shock"], item["speed"])].append(item)
    examples_ok = (
        len(examples_doc) == 12
        and len(ex_by_cell) == 6
        and all(
            len(pair) == 2
            and {pair[0]["mechanism"], pair[1]["mechanism"]}
            == {"high_nonreactive", "punitive"}
            and pair[0]["path_id"] == pair[1]["path_id"]
            and pair[0]["event"]["onset"] == pair[1]["event"]["onset"]
            and pair[0]["event"]["leader"] == pair[1]["event"]["leader"]
            and len(pair[0]["quotes_ticks"]) == 14
            and abs(
                pair[0]["shape_rmse_in_price_units"]
                - pair[1]["shape_rmse_in_price_units"]
            )
            < 1e-12
            for pair in ex_by_cell.values()
        )
    )

    report["recomputation_and_bootstrap"] = {
        "operating_point_decisions_checked": 12 * 1800,
        "max_abs_score_diff": max_score_diff,
        "alarm_mismatches": alarm_mismatches,
        "boundary_ties": boundary_ties,
        "rates_rows_checked": len(rates_csv),
        "rate_mismatches": rate_mismatches,
        "paired_diff_rows_checked": len(diffs_csv),
        "diff_mismatches": diff_mismatches,
        "paired_pauc_rows_checked": len(pauc_csv),
        "pauc_diff_mismatches": pauc_diff_mismatches,
        "worst_rows_checked": len(worst_csv),
        "worst_mismatches": worst_mismatches,
        "max_bootstrap_ci_diff_seed_509218": max_ci_diff_reg,
        "bootstrap_sensitivity": bootstrap_sensitivity,
        "timing_recovery_b10_punitive": dict(
            timing_summary[("punitive", "recovery", 10)]
        ),
        "timing_random_b10_punitive": dict(timing_summary[("punitive", "random", 10)]),
        "timing_recovery_b10_high_nonreactive": dict(
            timing_summary[("high_nonreactive", "recovery", 10)]
        ),
        "timing_recovery_b10_pass_through": dict(
            timing_summary[("pass_through", "recovery", 10)]
        ),
        "examples_verified": examples_ok,
    }

    return report


def compare_observations(actual, expected, field="report"):
    if (
        isinstance(expected, dict)
        and isinstance(actual, dict)
        and actual.keys() == expected.keys()
    ):
        for key in expected:
            compare_observations(actual[key], expected[key], f"{field}/{key}")
    elif (
        isinstance(expected, list)
        and isinstance(actual, list)
        and len(actual) == len(expected)
    ):
        for index, (a, b) in enumerate(zip(actual, expected, strict=True)):
            compare_observations(a, b, f"{field}/{index}")
    elif isinstance(expected, float) and isinstance(actual, (int, float)):
        if not math.isclose(actual, expected, rel_tol=1e-11, abs_tol=1e-12):
            raise ValueError(
                f"Independent estimate differs at {field}: {actual} vs {expected}"
            )
    elif actual != expected:
        raise ValueError(
            f"Independent evidence differs at {field}: {actual} vs {expected}"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("holdout", nargs="?", type=Path, default=REFERENCE)
    result = recompute(parser.parse_args().holdout.resolve())
    compare_observations(
        result, load_json(REFERENCE / "verification/independent_statistics.json")
    )
    stats = result["recomputation_and_bootstrap"]
    failures = {
        name: value
        for name, value in stats.items()
        if name.endswith("_mismatches") and value
    }
    if failures:
        raise ValueError(f"Independent reconstruction failed: {failures}")
    print(
        "Independent reconstruction verified 21,600 decisions, 540 rate rows, "
        "1,305 paired rate contrasts, 29 partial AUC contrasts, and 43 extrema."
    )
