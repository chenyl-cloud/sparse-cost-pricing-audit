"""Data formats used by the synthetic development experiment (Python stdlib)."""

import csv
import gzip
import hashlib
import io
import json
import random
from contextlib import contextmanager
from pathlib import Path


def identifier(*parts):
    message = json.dumps(parts, separators=(",", ":"), ensure_ascii=True).encode()
    return hashlib.sha256(message).hexdigest()[:24]


def rng_for(*parts):
    return random.Random(int(identifier(*parts), 16))


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as src:
        for chunk in iter(lambda: src.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dump(path, value):
    with Path(path).open("x", encoding="utf-8") as out:
        json.dump(
            value, out, indent=2, sort_keys=True, allow_nan=False, ensure_ascii=False
        )
        out.write("\n")


def load(path):
    with Path(path).open(encoding="utf-8") as src:
        return json.load(src)


@contextmanager
def writing_rows(path):
    with Path(path).open("xb") as raw:
        with gzip.GzipFile(
            filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=4
        ) as gz:
            with io.TextIOWrapper(gz, encoding="utf-8", newline="\n") as out:

                def append(row):
                    out.write(
                        json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n"
                    )

                yield append


def rows(path):
    with gzip.open(path, "rt", encoding="utf-8") as src:
        for line in src:
            yield json.loads(line)


def write_csv(path, fieldnames, records):
    with Path(path).open("x", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def market_key(row):
    return row["market_id"], row["policy_id"], row["path_id"]


def market_ids(row):
    return {k: row[k] for k in ("market_id", "policy_id", "path_id")}


def competitive_prices(cost1, cost2, demand, shift=0.0):
    """Unique interior static Bertrand prices for q_i = a+shift-b*p_i+d*p_j."""
    a = demand["intercept"] + shift
    b, d = demand["own_slope"], demand["cross_slope"]
    det = (2 * b) ** 2 - d * d
    rhs1, rhs2 = a + b * cost1, a + b * cost2
    return (2 * b * rhs1 + d * rhs2) / det, (d * rhs1 + 2 * b * rhs2) / det
