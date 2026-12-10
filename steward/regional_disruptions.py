"""Read the regional disruption ledger that the owner typed in.

config/regional_disruptions.yaml lists hurricanes, refinery, port, pipeline and
storage outages at the Gulf Coast and Cushing. Each entry is checked against
contracts/regional_disruption.schema.json and a few rules the schema cannot
express. The rules for which weeks an entry excludes are in core/disruptions.py.

Nothing here touches the network. The file is data, never instructions.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from jsonschema import Draft202012Validator, FormatChecker

KINDS = {
    "gulf_coast": ("refinery", "port", "upstream"),
    "cushing": ("pipeline_inbound", "pipeline_outbound", "storage"),
}

_SCHEMA = json.loads(
    (Path(__file__).resolve().parents[1] / "contracts" / "regional_disruption.schema.json").read_text()
)
_VALIDATOR = Draft202012Validator(_SCHEMA, format_checker=FormatChecker())


@dataclass
class DisruptionResult:
    """Entries that passed, and those that did not with the reason."""

    entries: list[dict] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)


def load_regional_disruptions(path: Path | str) -> DisruptionResult:
    """Check every entry in the file. A missing file means no disruptions."""
    result = DisruptionResult()
    file = Path(path)
    if not file.is_file():
        return result
    document = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    entries = document.get("disruptions") if isinstance(document, dict) else None
    if entries is None:
        entries = []
    if not isinstance(entries, list):
        result.rejected.append({"disruption": None, "reason": "disruptions must be a list"})
        return result

    seen: set[str] = set()
    for raw in entries:
        name = raw.get("disruption_id") if isinstance(raw, dict) else None
        if name in seen:
            result.rejected.append({"disruption": name, "reason": "disruption_id appears twice in the file"})
            continue
        reason = None
        entry = None
        if not isinstance(raw, dict):
            reason = "an entry must be a set of fields"
        else:
            # YAML reads an unquoted 2021-08-29 as a date; the schema wants text.
            entry = {key: value.isoformat() if isinstance(value, date) else value for key, value in raw.items()}
            reason = _problem(entry)
        if reason:
            result.rejected.append({"disruption": name, "reason": reason})
            continue
        seen.add(name)
        result.entries.append(entry)
    return result


def _problem(entry: dict) -> str | None:
    errors = sorted(_VALIDATOR.iter_errors(entry), key=lambda e: list(e.path))
    if errors:
        where = ".".join(str(p) for p in errors[0].path) or "entry"
        return f"{where}: {errors[0].message}"
    if entry["kind"] not in KINDS[entry["location"]]:
        return f"kind {entry['kind']!r} is not one of {', '.join(KINDS[entry['location']])} for {entry['location']}"
    if entry["restoration"] is not None and entry["restoration"] < entry["start"]:
        return "restoration is before start"
    for url in entry["evidence_urls"]:
        if urlsplit(url).scheme != "https":
            return f"evidence link must be https: {url}"
    return None
