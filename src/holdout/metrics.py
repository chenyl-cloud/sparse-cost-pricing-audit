"""Stratified path-cluster estimates at G1's frozen operating points."""

from array import array
from collections import defaultdict
from itertools import groupby, product
from math import floor
from random import Random

from audit import ensure, read_csv
from common import load, write_csv

NEG = ("pass_through", "high_nonreactive")
POS = "punitive"


def interval(values, alpha):
    ordered = sorted(values)

    def quantile(p):
        x = (len(ordered) - 1) * p
        i = floor(x)
        return ordered[i] + (x - i) * (
            ordered[min(i + 1, len(ordered) - 1)] - ordered[i]
        )

    return quantile(alpha / 2), quantile(1 - alpha / 2)


def areas(positive, negative, cap):
    points = sorted(
        [(p, 1) for p in positive] + [(n, 0) for n in negative], reverse=True
    )
    npos, nneg = len(positive), len(negative)
    fp = tp = 0
    full = partial = 0.0
    for _, block in groupby(points, key=lambda item: item[0]):
        labels = [b for _, b in block]
        dp = sum(labels)
        dn = len(labels) - dp
        if dn:
            full += dn * (tp + dp / 2)
            width = min(dn, max(0.0, cap * nneg - fp))
            partial += width * (tp + dp * width / (2 * dn))
        fp += dn
        tp += dp
    return full / (npos * nneg), partial / (npos * nneg)


def check_math():
    def near(x, y):
        return abs(x - y) < 1e-12

    for pos, neg, auc, part in [
        ([2, 2], [1, 1], 1, 0.1),
        ([1, 1], [2, 2], 0, 0),
        ([1, 1], [1, 1], 0.5, 0.005),
    ]:
        a, p = areas(pos, neg, 0.1)
        ensure(near(a, auc) and near(p, part), "ROC interpolation test")


def prepare(root, settings):
    raw = read_csv(root, "results/market_scores.csv")
    cells = defaultdict(dict)
    methods = load(root / "public/design.json")["selection"]["methods"]
    arms = [(m, b) for b in (5, 10) for m in methods] + [
        ("price_only", 0),
        ("full_cost", 1000),
    ]
    for row in raw:
        cell = (row["shock"], row["speed"])
        path = cells[cell].setdefault(row["path_id"], {})
        key = (row["method"], int(row["budget"])), row["mechanism"]
        ensure(key not in path, "duplicate policy outcome")
        path[key] = (float(row["score"]), int(row["alarm"]))
    want = set(product(arms, (*NEG, POS)))
    for group in cells.values():
        ensure(
            len(group) == settings["paths_per_cell"]
            and all(set(p) == want for p in group.values()),
            "unpaired outcome",
        )
    ensure(
        set(cells) == set(product(settings["shocks"], settings["speeds"])),
        "missing stratum",
    )
    return cells, arms


def bootstrap(cells, arms, spec):
    """All methods and all three policies receive the same resampled path multiplicity."""
    rng = Random(spec["seed"])
    reps = spec["replicates"]
    total = sum(map(len, cells.values()))
    weights = [bytearray(total) for _ in range(reps)]
    offset = 0
    sums = {}
    for cell in sorted(cells):
        paths = [p for _, p in sorted(cells[cell].items())]
        n = len(paths)
        draws = [array("H", rng.choices(range(n), k=n)) for _ in range(reps)]
        for w, draw in zip(weights, draws):
            for i in draw:
                w[offset + i] += 1
        for arm in arms:
            for kind in (*NEG, POS):
                v = [p[arm, kind][1] for p in paths]
                if min(v) == max(v):
                    sums[cell, arm, kind] = [sum(v)] * reps
                else:
                    sums[cell, arm, kind] = [
                        sum(map(v.__getitem__, sample)) for sample in draws
                    ]
        offset += n
    return sums, weights


def partial_boot(cells, arms, weights, cap):
    paths = [p for c in sorted(cells) for _, p in sorted(cells[c].items())]
    npos, nneg = len(paths), 2 * len(paths)
    bound = nneg * cap
    result = {}
    for arm in arms:
        ordered = sorted(
            (
                (p[arm, k][0], i, k == POS)
                for i, p in enumerate(paths)
                for k in (*NEG, POS)
            ),
            reverse=True,
        )
        # Singletons have a fast path. Tied positive/negative scores enter as one ROC segment.
        blocks = []
        for _, g in groupby(ordered, key=lambda x: x[0]):
            group = list(g)
            if len(group) == 1:
                _, idx, ispos = group[0]
                blocks.append((idx, ispos, None))
            else:
                blocks.append((-1, False, [(i, sign) for _, i, sign in group]))
        estimates = []
        for w in weights:
            fp = tp = area = 0.0
            for idx, ispos, tied in blocks:
                if tied is None:
                    count = w[idx]
                    if ispos:
                        tp += count
                        continue
                    dn, dp = count, 0
                else:
                    dp = sum(w[i] for i, s in tied if s)
                    dn = sum(w[i] for i, s in tied if not s)
                if dn:
                    width = min(dn, bound - fp)
                    area += width * (tp + dp * width / (2 * dn))
                    fp += dn
                    if fp >= bound:
                        break
                tp += dp
            estimates.append(area / (npos * bound))
        result[arm] = estimates
    return result


def pairs(arms):
    contrasts = []
    for m, b in arms:
        if b not in (5, 10):
            continue
        if m != "random":
            contrasts.append(((m, b), ("random", b)))
        if m not in ("highest", "random"):
            contrasts.append(((m, b), ("highest", b)))
        contrasts.append(((m, b), ("price_only", 0)))
        if b == 10:
            contrasts.append(((m, 10), (m, 5)))
    return contrasts


def summed_replicates(sums, cells, arm, kinds, denominator):
    parts = [sums[c, arm, k] for c in cells for k in kinds]
    return [sum(counts) / denominator for counts in zip(*parts)]


def summarize(root):
    check_math()
    settings = load(root / "config.json")
    cohorts, arms = prepare(root, settings)
    spec = settings["bootstrap"]
    cap, alpha = settings["pauc_max_fpr"], spec["alpha"]
    sums, weights = bootstrap(cohorts, arms, spec)
    pauc_boot = partial_boot(cohorts, arms, weights, cap)
    contrast = pairs(arms)
    rates, deltas, area_deltas = [], [], []
    for shock, speed in product(
        ["all", "known", *settings["shocks"]], ["all", *settings["speeds"]]
    ):
        cells = [
            c
            for c in sorted(cohorts)
            if (shock in ("all", c[0]) or shock == "known" and c[0] != "staggered")
            and speed in ("all", c[1])
        ]
        paths = [p for c in cells for p in cohorts[c].values()]
        n = len(paths)
        for negative, kinds in [("mixture", NEG), *[(k, (k,)) for k in NEG]]:
            scope = dict(shock=shock, speed=speed, negative=negative, paths=n)
            global_mix = (shock, speed, negative) == ("all", "all", "mixture")
            boots, points, paucs = {}, {}, {}
            for arm in arms:
                m, b = arm
                pos = [p[arm, POS] for p in paths]
                neg = [p[arm, k] for p in paths for k in kinds]
                tp = sum(v[1] for v in pos)
                fp = sum(v[1] for v in neg)
                tpr, fpr = tp / n, fp / len(neg)
                rb = summed_replicates(sums, cells, arm, (POS,), n)
                fb = summed_replicates(sums, cells, arm, kinds, len(neg))
                auc, partial = areas([v[0] for v in pos], [v[0] for v in neg], cap)
                tl, th = interval(rb, alpha)
                fl, fh = interval(fb, alpha)
                pl, ph = interval(pauc_boot[arm], alpha) if global_mix else ("", "")
                rates.append(
                    dict(
                        **scope,
                        method=m,
                        budget=b,
                        role="budgeted" if b in (5, 10) else "reference",
                        positives=n,
                        negatives=len(neg),
                        tp=tp,
                        fp=fp,
                        tpr=tpr,
                        tpr_lo=tl,
                        tpr_hi=th,
                        fpr=fpr,
                        fpr_lo=fl,
                        fpr_hi=fh,
                        auc=auc,
                        pauc_raw=partial,
                        pauc_norm=partial / cap,
                        pauc_norm_lo=pl,
                        pauc_norm_hi=ph,
                    )
                )
                boots[arm] = (rb, fb)
                points[arm] = (tpr, fpr)
                paucs[arm] = partial / cap
            for a, b in contrast:
                lbl = dict(
                    method=a[0], budget=a[1], reference=b[0], reference_budget=b[1]
                )
                row = dict(**scope, **lbl)
                for j, key in enumerate(("tpr", "fpr")):
                    diff = points[a][j] - points[b][j]
                    lo, hi = interval(
                        [x - y for x, y in zip(boots[a][j], boots[b][j])], alpha
                    )
                    row.update({key + "_diff": diff, key + "_lo": lo, key + "_hi": hi})
                row["fpr_difference_ci_excludes_zero"] = int(
                    row["fpr_lo"] > 0 or row["fpr_hi"] < 0
                )
                deltas.append(row)
                if global_mix:
                    lo, hi = interval(
                        [x - y for x, y in zip(pauc_boot[a], pauc_boot[b])], alpha
                    )
                    area_deltas.append(
                        dict(
                            **lbl,
                            paths=n,
                            pauc_norm_diff=paucs[a] - paucs[b],
                            lo=lo,
                            hi=hi,
                        )
                    )
    worst = []
    for m, b in arms:
        local = [
            r
            for r in rates
            if (r["method"], r["budget"]) == (m, b)
            and r["shock"] in settings["shocks"]
            and r["speed"] in settings["speeds"]
        ]
        for metric, op, rows in [
            ("tpr", min, [r for r in local if r["negative"] == "mixture"]),
            ("fpr", max, [r for r in local if r["negative"] != "mixture"]),
            ("pauc_norm", min, [r for r in local if r["negative"] != "mixture"]),
        ]:
            extreme = op(r[metric] for r in rows)
            for r in rows:
                if r[metric] == extreme:
                    worst.append(
                        dict(
                            method=m,
                            budget=b,
                            metric=metric,
                            value=extreme,
                            shock=r["shock"],
                            speed=r["speed"],
                            negative=r["negative"],
                            tp=r["tp"],
                            positives=r["positives"],
                            fp=r["fp"],
                            negatives=r["negatives"],
                        )
                    )
    for filename, records in [
        ("rates", rates),
        ("paired_differences", deltas),
        ("paired_pauc", area_deltas),
        ("worst", worst),
    ]:
        write_csv(root / ("results/" + filename + ".csv"), list(records[0]), records)
    return {
        "arms": len(arms),
        "rate_rows": len(rates),
        "contrast_rows": len(deltas),
        "overall_pauc_contrasts": len(area_deltas),
        "path_bootstrap_replicates": len(weights),
    }
