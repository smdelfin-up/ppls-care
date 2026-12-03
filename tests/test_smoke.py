"""Smoke tests for the PPLS-CARE shared package (Phase 8.1 CI).

These are the repo's first tests. They verify the shared kernel is importable
and structurally complete. Per-service unit tests land in Phase 9.
"""

from __future__ import annotations

from pathlib import Path

import ppls_core

# Submodules that make up the shared kernel (QA-02).
_EXPECTED_SUBMODULES = (
    "audit",
    "base",
    "blobs",
    "config",
    "db",
    "dependencies",
    "events",
    "logging",
    "rbac",
)


def test_shared_package_imports_and_is_versioned() -> None:
    assert ppls_core.__version__ == "1.0.0"


def test_shared_package_exposes_expected_submodules() -> None:
    package_dir = Path(ppls_core.__file__).parent
    for name in _EXPECTED_SUBMODULES:
        assert (package_dir / f"{name}.py").is_file(), f"missing ppls_core.{name}"