"""Regenerate the development studies and held-out analysis in a new directory."""

import argparse
import gzip
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from verify_artifacts import ROOT, sha256, verify

ARTIFACTS = ROOT / "artifacts"
SOURCE = ROOT / "src"
INITIAL = "development-initial"
DEVELOPMENT = "development-frozen"
HOLDOUT = "holdout"
DEVELOPMENT_FOLDERS = (
    "audit",
    "calibration",
    "fit",
    "frozen",
    "logs",
    "plans",
    "public",
    "scorer",
    "verification",
)
HOLDOUT_FOLDERS = (
    "audit",
    "blind",
    "checks",
    "design",
    "fixtures",
    "frozen",
    "locks",
    "logs",
    "plans",
    "private",
    "public",
    "results",
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def jsonl_gzip(path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for row in stream:
            yield json.loads(row)


def write_json(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(
            value, stream, allow_nan=False, sort_keys=True, ensure_ascii=False, indent=2
        )
        stream.write("\n")


def prepare(run, folders, reference):
    run.mkdir()
    for subfolder in folders:
        (run / subfolder).mkdir()
    shutil.copyfile(reference / "config.json", run / "config.json")


def subprocess_env(import_path):
    return {**os.environ, "PYTHONPATH": str(import_path), "PYTHONHASHSEED": "0"}


def execute(run, reference, module_dir, import_path):
    outputs = set()
    stage_names = read_json(reference / "execution.json")["stage_order"]
    for index, stage in enumerate(stage_names, start=1):
        log_name = f"logs/{index:02d}_{stage}.json"
        log_path = run / log_name
        command = [sys.executable, "-B", str(module_dir / "stages.py"), stage, str(run)]
        with log_path.open("x", encoding="utf-8") as stdout:
            subprocess.run(
                command, check=True, stdout=stdout, env=subprocess_env(import_path)
            )
        actual = read_json(log_path)
        expected = read_json(reference / log_name)
        for key in ("stage", "opens", "result"):
            if actual[key] != expected[key]:
                raise ValueError(f"Stage evidence mismatch ({key}): {run.name}/{stage}")
        outputs.update(actual["opens"]["write"])
        print(
            f"{run.name}/{stage}: file accesses and stage results matched", flush=True
        )
    return outputs


def assert_byte_identity(run, reference, files):
    for name in sorted(files):
        if sha256(run / name) != sha256(reference / name):
            raise ValueError(f"Reproduced bytes differ: {run.name}/{name}")
    print(
        f"{run.name}: {len(files)} deterministic artifacts matched byte-for-byte.",
        flush=True,
    )
    return len(files)


def reproduce_development(output, study, source):
    run, reference = output / study, ARTIFACTS / study
    prepare(run, DEVELOPMENT_FOLDERS, reference)
    outputs = execute(run, reference, SOURCE / source, SOURCE / source)
    seal = read_json(run / "frozen/selection_seal.json")["sha256"]
    for name, digest in seal.items():
        if sha256(run / name) != digest:
            raise ValueError(f"Selection seal mismatch: {run.name}/{name}")
    return assert_byte_identity(run, reference, outputs)


def prepare_holdout(run, output):
    development = output / DEVELOPMENT
    files = []
    for frozen in sorted((development / "frozen").iterdir()):
        name = f"frozen/{frozen.name}"
        shutil.copyfile(frozen, run / name)
        files.append(name)
    shutil.copyfile(development / "public/design.json", run / "public/design.json")
    shutil.copyfile(development / "config.json", run / "development.json")
    ids = {field: set() for field in ("market_id", "policy_id", "path_id")}
    for study in (INITIAL, DEVELOPMENT):
        for split in ("fit", "calibration"):
            for row in jsonl_gzip(output / study / f"public/{split}.jsonl.gz"):
                for field in ids:
                    ids[field].add(row[field])
    write_json(
        run / "design/development_ids.json", {k: sorted(v) for k, v in ids.items()}
    )
    public = jsonl_gzip(development / "public/fit.jsonl.gz")
    plans = jsonl_gzip(development / "plans/fit.jsonl.gz")
    example = next(
        {"public": quote, "plan": plan}
        for quote, plan in zip(public, plans, strict=True)
        if len(plan["events"]) >= 10
    )
    write_json(run / "design/development_example.json", example)
    return [
        *files,
        "public/design.json",
        "development.json",
        "config.json",
        "design/development_ids.json",
        "design/development_example.json",
    ]


def reproduce_holdout(output):
    run, reference = output / HOLDOUT, ARTIFACTS / HOLDOUT
    prepare(run, HOLDOUT_FOLDERS, reference)
    inputs = prepare_holdout(run, output)
    frozen = {name: sha256(run / name) for name in inputs}
    frozen_sources = {
        path.relative_to(ROOT).as_posix(): sha256(path)
        for module in ("development", "holdout")
        for path in sorted((SOURCE / module).glob("*.py"))
    }
    write_json(
        run / "design/input-lock.json",
        {"inputs": frozen, "source_files": frozen_sources},
    )
    outputs = execute(run, reference, SOURCE / "holdout", SOURCE / "development")
    for name, digest in frozen.items():
        if sha256(run / name) != digest:
            raise ValueError(f"Frozen holdout input changed: {name}")
    for name, digest in frozen_sources.items():
        if sha256(ROOT / name) != digest:
            raise ValueError(f"Holdout source changed: {name}")
    return assert_byte_identity(run, reference, set(inputs) | outputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("reproduction-output"))
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 10):
        parser.error(
            "Use Ubuntu 22.04 x86-64 with its system CPython 3.10 for byte comparison."
        )
    output = args.output.resolve()
    if output.exists():
        parser.error(f"Use a fresh output path: {output}")
    if any(output.is_relative_to(d) for d in (ARTIFACTS, SOURCE, ROOT / ".git")):
        parser.error(
            "Place replay output outside the archived artifacts, source or Git data."
        )
    verify()
    output.mkdir(parents=True)
    total = reproduce_development(output, INITIAL, "initial")
    total += reproduce_development(output, DEVELOPMENT, "development")
    total += reproduce_holdout(output)
    subprocess.run(
        [
            sys.executable,
            "-B",
            str(SOURCE / "development/compare_price_rules.py"),
            str(output),
        ],
        check=True,
        env=subprocess_env(SOURCE / "development"),
    )
    subprocess.run(
        [
            sys.executable,
            "-B",
            str(SOURCE / "initial/check_initial.py"),
            str(output / INITIAL),
        ],
        check=True,
        env=subprocess_env(SOURCE / "initial"),
    )
    subprocess.run(
        [
            sys.executable,
            "-B",
            str(SOURCE / "holdout/independent_statistics.py"),
            str(output / HOLDOUT),
        ],
        check=True,
    )
    write_json(output / "verification.json", {"byte_identical_artifacts": total})
    print(
        f"Verified all three runs, {total} byte-identical artifacts, and independent analysis."
    )


if __name__ == "__main__":
    main()
