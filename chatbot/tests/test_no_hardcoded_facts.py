"""Verify that no hardcoded factual business content exists in runtime config or Python source files.

These tests catch regressions where addresses, phone numbers, emails, or person names
are re-introduced into code or config that gets injected into LLM prompts.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).parent.parent.parent

_PATTERNS = {
    "email_technossus": re.compile(r"contact@technossus\.com", re.I),
    "phone_number": re.compile(r"\+?1?\s*[\(\-]?\d{3}[\)\-\s]\s*\d{3}[\-\s]\d{4}"),
    "street_address": re.compile(r"\d{3,5}\s+\w+\s+(St|Ave|Blvd|Rd|Dr|Ln|Way|Ste)\.?", re.I),
    "person_ravnish": re.compile(r"Ravnish\s+Bhalla", re.I),
    "person_giri": re.compile(r"Giri\s+Kalluri", re.I),
}

_EXCLUDED_FILES = {
    "company_profile.yaml",
    "test_no_hardcoded_facts.py",
}

_EXCLUDED_DIRS = {"__pycache__", ".git", "node_modules", ".venv", "venv", "site-packages", ".tox"}


def _collect_files() -> list[Path]:
    files = []
    for ext in ("*.py", "*.yaml", "*.yml"):
        for path in _REPO_ROOT.rglob(ext):
            if any(part in _EXCLUDED_DIRS for part in path.parts):
                continue
            if path.name in _EXCLUDED_FILES:
                continue
            files.append(path)
    return files


def _scan_file(path: Path) -> list[tuple[str, int, str]]:
    violations = []
    try:
        text = path.read_text(errors="replace")
    except Exception:
        return violations
    for name, pattern in _PATTERNS.items():
        for m in pattern.finditer(text):
            line_no = text[: m.start()].count("\n") + 1
            violations.append((name, line_no, m.group()))
    return violations


def test_no_hardcoded_contact_details_or_names() -> None:
    all_violations = []
    for path in _collect_files():
        rel = path.relative_to(_REPO_ROOT)
        for pattern_name, line_no, matched in _scan_file(path):
            all_violations.append(f"{rel}:{line_no}  [{pattern_name}]  {matched!r}")

    if all_violations:
        joined = "\n".join(all_violations)
        pytest.fail(
            f"Hardcoded factual content found in {len(all_violations)} location(s):\n{joined}"
        )
