"""One budget account per counterfactual market/method/B, served only from sealed lists."""

from collections import Counter

from common import digest, load, market_ids, market_key, rows, writing_rows


def reveal(root):
    seal = load(root / "frozen/selection_seal.json")
    design = load(root / "public/design.json")
    splits = ("fit", "calibration")
    required = ["plans/" + s + ".jsonl.gz" for s in splits] + ["public/design.json"]
    for file in required:
        if digest(root / file) != seal["sha256"][file]:
            raise ValueError("selection seal mismatch: " + file)
    expected = {
        (m, b)
        for m in design["selection"]["methods"]
        for b in design["selection"]["budgets"]
    }
    accounts = set()
    result = {}
    for split in splits:
        charged = Counter()
        plan_file = root / "plans" / (split + ".jsonl.gz")
        vault_file = root / "scorer" / (split + ".jsonl.gz")
        with writing_rows(root / "audit" / (split + ".jsonl.gz")) as emit:
            for plan, truth in zip(rows(plan_file), rows(vault_file), strict=True):
                key = market_key(plan)
                if key != market_key(truth) or len(truth["costs"]) != design["periods"]:
                    raise ValueError("seal/vault key or horizon mismatch")
                seen = set()
                for req in plan["requests"]:
                    method, budget = req["method"], req["budget"]
                    case = (method, budget)
                    account = (*key, method, budget)
                    periods = [t for t, _ in req["points"]]
                    if (
                        account in accounts
                        or case not in expected
                        or len(periods) != budget
                        or len(set(periods)) != budget
                        or not all(
                            type(t) is int and 1 <= t <= design["periods"]
                            for t in periods
                        )
                    ):
                        raise ValueError(f"invalid budget request: {account}")
                    accounts.add(account)
                    seen.add(case)
                    # Exactly one lookup and one charge returns both sellers' unit costs.
                    records = [
                        [t, reason, *truth["costs"][t - 1]]
                        for t, reason in req["points"]
                    ]
                    emit(
                        {
                            **market_ids(plan),
                            "method": method,
                            "budget": budget,
                            "records": records,
                        }
                    )
                    charged[f"{method}/B{budget}"] += len(records)
                if seen != expected:
                    raise ValueError(f"missing selection account for {key}")
        result[split] = dict(sorted(charged.items()))
    return {"charged_periods": result, "accounts": len(accounts)}
