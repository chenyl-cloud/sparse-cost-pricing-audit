"""Isolated read/write contracts for the holdout stages. Launch each stage in a fresh process."""

import json
import os
import resource
import sys
import time
from pathlib import Path

from audit import (
    ABLATION,
    BLIND,
    COSTS,
    DESIGN,
    LABELS,
    PAID,
    PLANS,
    PRE_COST,
    PRED,
    PRICE,
    PRICE_ONLY,
    PUBLIC,
    SCORE,
    SEAL,
    THRESH,
    blind_scores,
    counterfactual,
    prepare_fixtures,
    price_only,
    reveal,
    seal_decisions,
    seal_points,
    select_panel,
)
from environment import generate_panel
from evaluation import aligned_examples, evaluate
from metrics import summarize

FIX_A = "fixtures/responsive_costs.json"
FIX_B = "fixtures/competitive_costs.json"
FIX_PUBLIC = "fixtures/public.json"
FIX_HASH = "fixtures/commitments.json"
CF = "checks/counterfactual.json"
STAGES = {
    "fixtures": (
        prepare_fixtures,
        [DESIGN, FIX_A, FIX_B],
        [FIX_PUBLIC, FIX_A, FIX_B, FIX_HASH],
    ),
    "counterfactual": (
        counterfactual,
        [FIX_PUBLIC, FIX_HASH, PRICE, DESIGN, "design/development_example.json"],
        [CF],
    ),
    "generate": (
        generate_panel,
        ["config.json", "development.json", "design/development_ids.json", CF],
        [PUBLIC, COSTS, LABELS],
    ),
    "select": (select_panel, [PUBLIC, PRICE, DESIGN], [PLANS]),
    "price_only": (price_only, [PLANS, SCORE, ABLATION], [PRICE_ONLY]),
    "seal_points": (seal_points, [*PRE_COST, SEAL], [SEAL]),
    "reveal": (reveal, [SEAL, PLANS, DESIGN, COSTS], [PAID]),
    "blind_scores": (
        blind_scores,
        [SEAL, PUBLIC, PLANS, PAID, DESIGN, SCORE, THRESH, ABLATION],
        [PRED],
    ),
    "seal_decisions": (seal_decisions, [*PRE_COST, SEAL, PAID, PRED, BLIND], [BLIND]),
    "evaluate": (
        evaluate,
        [
            BLIND,
            SEAL,
            PAID,
            PRED,
            PRICE_ONLY,
            DESIGN,
            SCORE,
            THRESH,
            ABLATION,
            PUBLIC,
            PLANS,
            COSTS,
            LABELS,
        ],
        ["results/market_scores.csv", "results/market_timing.csv"],
    ),
    "summarize": (
        summarize,
        ["config.json", DESIGN, "results/market_scores.csv"],
        [
            "results/rates.csv",
            "results/paired_differences.csv",
            "results/paired_pauc.csv",
            "results/worst.csv",
        ],
    ),
    "examples": (
        aligned_examples,
        [PUBLIC, PLANS, LABELS, COSTS],
        ["results/examples.json"],
    ),
}


def run(name, root):
    fn, reads, writes = STAGES[name]
    allowed = {"read": set(reads), "write": set(writes)}
    opened = {"read": set(), "write": set()}

    def audit(event, args):
        if event != "open":
            return
        f, _, flags = args
        if not isinstance(f, (str, bytes)):
            raise PermissionError("undeclared descriptor")
        p = Path(os.fsdecode(f)).resolve()
        loc = p.relative_to(root).as_posix() if p.is_relative_to(root) else str(p)
        op = (
            "write"
            if flags & (os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC)
            else "read"
        )
        if loc not in allowed[op]:
            raise PermissionError(f"{name}: {op} {loc}")
        opened[op].add(loc)

    sys.addaudithook(audit)
    start = time.monotonic()
    value = fn(root)
    if allowed != opened:
        raise RuntimeError(f"{name} stage contract mismatch: {opened}")
    return {
        "stage": name,
        "result": value,
        "opens": {k: sorted(v) for k, v in opened.items()},
        "elapsed_seconds": time.monotonic() - start,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    name, dir_name = sys.argv[1:]
    print(
        json.dumps(
            run(name, Path(dir_name).resolve()),
            indent=2,
            sort_keys=True,
            allow_nan=False,
        )
    )
