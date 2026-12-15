"""Allow-list enforcement for user-supplied input files.

Inputs originate from outside the app, so paths are confined to configured
``RDA_ALLOWED_DATA_ROOTS``. An empty allow-list denies everything (fail-closed).
"""

from __future__ import annotations

from pathlib import Path


class PathNotAllowedError(PermissionError):
    """Raised when an input path falls outside the configured allow-list."""


def path_is_allowed(path: str | Path, roots: list[str]) -> bool:
    """True only when ``path`` equals or lives under a configured root."""
    if not roots:
        return False
    resolved = Path(path).resolve()
    for root in roots:
        root_path = Path(root).resolve()
        if resolved == root_path or root_path in resolved.parents:
            return True
    return False


def ensure_allowed_files(
    inputs: dict[str, str | Path], roots: list[str]
) -> dict[str, Path]:
    if not roots:
        raise PathNotAllowedError(
            "no allowed data roots configured (set RDA_ALLOWED_DATA_ROOTS)"
        )
    resolved: dict[str, Path] = {}
    for key, raw in inputs.items():
        path = Path(raw).resolve()
        if not path_is_allowed(path, roots):
            raise PathNotAllowedError(
                f"input {key!r} is outside allowed data roots: {path}"
            )
        resolved[key] = path
    return resolved
