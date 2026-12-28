#!/usr/bin/env python3
"""Verify integrity of archived-2017-mcgill/ against SHA256SUMS and git tag."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def verify_archive(repo_root: Path) -> list[str]:
    """Return a list of error strings; empty list means the archive is intact."""
    errors: list[str] = []
    archive_dir = repo_root / "archived-2017-mcgill"
    sums_file = archive_dir / "SHA256SUMS"
    if not sums_file.is_file():
        return [f"Missing manifest: {sums_file}"]

    for raw_line in sums_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        expected_hash, rel_name = line.split(None, 1)
        target = archive_dir / rel_name.strip()
        if not target.is_file():
            errors.append(f"Missing archived file: {target}")
            continue
        actual_hash = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual_hash != expected_hash:
            errors.append(f"Checksum mismatch for {rel_name}: {actual_hash} != {expected_hash}")

    icon_file = archive_dir / "Icon\r"
    if not icon_file.is_file():
        errors.append(f"Missing macOS Finder marker: {icon_file}")
    else:
        icon_hash = hashlib.sha256(icon_file.read_bytes()).hexdigest()
        if icon_hash != EMPTY_SHA256:
            errors.append(f"Unexpected bytes in Icon\\r: {icon_hash}")

    tag_proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--verify", "refs/tags/archive-2017-original"],
        capture_output=True,
        text=True,
        check=False,
    )
    if tag_proc.returncode != 0:
        errors.append("Missing git tag archive-2017-original")

    return errors


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    errors = verify_archive(root)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    print(
        "OK: archived-2017-mcgill SHA256SUMS, Icon\\r, and git tag archive-2017-original verified."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
