"""What a steward returns after reading one source payload."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class StewardResult:
    """Records that passed the schema, rows that did not, and problems that are not one row."""

    records: list[dict] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    open_issues: list[str] = field(default_factory=list)
