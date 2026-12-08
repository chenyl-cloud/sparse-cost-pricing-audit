"""Verify the byte identity and safe paths of the versioned research archive."""

import hashlib
import re
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
DIGEST = re.compile(r"[a-f0-9]{64}")


def sha256(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            checksum.update(block)
    return checksum.hexdigest()


def verify(root=ROOT):
    entries = {}
    for line in (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        rel = PurePosixPath(name)
        path = root / rel
        if (
            not DIGEST.fullmatch(digest)
            or rel.is_absolute()
            or ".." in rel.parts
            or name != rel.as_posix()
            or name in entries
            or root / rel != path.resolve()
        ):
            raise ValueError(f"Invalid manifest entry: {name}")
        if not path.is_file() or sha256(path) != digest:
            raise ValueError(f"Artifact checksum mismatch: {name}")
        entries[name] = digest
    if not entries:
        raise ValueError("Empty artifact manifest")
    return entries


if __name__ == "__main__":
    print(f"Verified {len(verify())} files against SHA-256.")
