"""Версия ruff в хуке pre-commit и в requirements-dev.txt одна и та же."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
RUFF_HOOK = "https://github.com/astral-sh/ruff-pre-commit"


def test_ruff_version_is_the_same_in_hook_and_lock_file():
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    lock = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")

    hook = [repo["rev"].removeprefix("v") for repo in config["repos"] if repo["repo"] == RUFF_HOOK]
    locked = re.findall(r"^ruff==([^\s\\]+)", lock, re.MULTILINE)

    assert len(hook) == 1, f"expected one {RUFF_HOOK} in .pre-commit-config.yaml, found {hook}"
    assert len(locked) == 1, f"expected one ruff== in requirements-dev.txt, found {locked}"
    assert hook == locked, (
        f"ruff versions differ: .pre-commit-config.yaml has {hook[0]}, "
        f"requirements-dev.txt has {locked[0]}. "
        f"Set rev: v{locked[0]} for ruff-pre-commit in .pre-commit-config.yaml"
    )
