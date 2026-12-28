"""Integrity test ensuring the 2017 McGill original archive remains untouched."""

from __future__ import annotations

import importlib.util
from pathlib import Path


def test_archived_2017_mcgill_is_intact() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    script_path = repo_root / "utils" / "verify-archive.py"
    spec = importlib.util.spec_from_file_location("verify_archive", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    errors = module.verify_archive(repo_root)
    assert errors == []
