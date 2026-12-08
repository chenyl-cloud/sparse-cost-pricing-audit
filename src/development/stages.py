"""Launch one development stage with explicit data-file permissions and a record of actual opens."""

import json
import os
import resource
import sys
import time
from pathlib import Path

from common import digest, dump
from diagnostics import OUTPUTS, diagnose
from gateway import reveal
from market import generate
from scoring import calibrate, fit_score
from selection import fit_rule, make_plans

PUBLIC = ["public/fit.jsonl.gz", "public/calibration.jsonl.gz"]
PLANS = ["plans/fit.jsonl.gz", "plans/calibration.jsonl.gz"]
TRUTH = ["scorer/fit.jsonl.gz", "scorer/calibration.jsonl.gz"]
PAID = ["audit/fit.jsonl.gz", "audit/calibration.jsonl.gz"]
DESIGN = "public/design.json"
PRICE_RULE = "frozen/price_rule.json"
SCORE_RULE = "frozen/score_rule.json"
SEAL = "frozen/selection_seal.json"
MEMBERS = "fit/members.json"
SEAL_INPUTS = [*PUBLIC, *PLANS, DESIGN, PRICE_RULE]


def seal_plans(root):
    receipt = {
        "sha256": {p: digest(root / p) for p in SEAL_INPUTS},
        "scope": "Development cost selections were sealed before the first cost query.",
    }
    dump(root / SEAL, receipt)
    return receipt


STAGES = {
    "generate": (
        generate,
        ["config.json"],
        [*PUBLIC, *TRUTH, MEMBERS, DESIGN, "scorer/calibration_strata.json"],
    ),
    "fit_price_rule": (fit_rule, [PUBLIC[0], DESIGN, MEMBERS], [PRICE_RULE]),
    "select": (make_plans, [*PUBLIC, PRICE_RULE, DESIGN], PLANS),
    "seal_selections": (seal_plans, SEAL_INPUTS, [SEAL]),
    "reveal_selected": (reveal, [*TRUTH, *PLANS, DESIGN, SEAL], PAID),
    "fit_score": (
        fit_score,
        [PUBLIC[0], PLANS[0], PAID[0], DESIGN, MEMBERS],
        ["fit/reference_rows.csv", SCORE_RULE],
    ),
    "calibrate": (
        calibrate,
        [PUBLIC[1], PLANS[1], PAID[1], DESIGN, SCORE_RULE],
        [
            "calibration/scores.csv",
            "frozen/thresholds.csv",
            "frozen/ablation_thresholds.csv",
        ],
    ),
    "fit_diagnostics": (
        diagnose,
        [
            *PUBLIC,
            *PLANS,
            *PAID,
            TRUTH[0],
            "scorer/calibration_strata.json",
            DESIGN,
            PRICE_RULE,
            SCORE_RULE,
            MEMBERS,
            "calibration/scores.csv",
            "frozen/thresholds.csv",
            "frozen/ablation_thresholds.csv",
        ],
        ["verification/" + name for name in OUTPUTS],
    ),
}


def run_stage(name, root):
    function, can_read, can_write = STAGES[name]
    permitted = {"read": set(can_read), "write": set(can_write)}
    opened = {"read": set(), "write": set()}

    def record_open(event, args):
        if event != "open":
            return
        filename, _, flags = args
        if not isinstance(filename, (str, bytes)):
            raise PermissionError("stage attempted an undeclared descriptor open")
        path = Path(os.fsdecode(filename)).resolve()
        operation = (
            "write"
            if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)
            else "read"
        )
        relative = (
            path.relative_to(root).as_posix()
            if path.is_relative_to(root)
            else str(path)
        )
        if relative not in permitted[operation]:
            raise PermissionError(f"{name}: undeclared {operation} of {relative}")
        opened[operation].add(relative)

    sys.addaudithook(record_open)
    start = time.monotonic()
    result = function(root)
    if opened != permitted:
        raise RuntimeError(f"{name}: observed file accesses differ from stage contract")
    return {
        "stage": name,
        "opens": {k: sorted(v) for k, v in opened.items()},
        "result": result,
        "elapsed_seconds": time.monotonic() - start,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    stage_name, output_root = sys.argv[1:]
    print(
        json.dumps(
            run_stage(stage_name, Path(output_root).resolve()), indent=2, sort_keys=True
        )
    )
