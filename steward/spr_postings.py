"""Fetch DOE Strategic Petroleum Reserve sale and exchange postings from www.spr.doe.gov.

The notice pages on spr.doe.gov are built by a small web app that reads JSON from
https://www.spr.doe.gov/posting/<type>/current. Each active posting lists its
documents. For each active sale or exchange (emergency loans are posted as
exchanges) this steward makes:

- a posting record: the posting is active (series DOE.SPR.<TYPE>.POSTING);
- an award record when the "Award Information" PDF reads cleanly: the barrels
  awarded and the "as of" date (series DOE.SPR.<TYPE>.AWARDED, thousand barrels);
- one event (instrument spr_release): "proposed" while there is no award file,
  "enacted" once there is. The delivery window comes from the months in section
  B.1 of the "Request for Proposal" PDF, or is "unknown".

Numbers are read by fixed patterns in code, never by a model. PDF text is data:
it is checked for instruction-like text and only dates and numbers are kept.
DOE's file dates look like re-upload dates, so published_at is the time we first
saw a record (the store keeps the first copy). Purchases (refills) are not
releases and are not fetched.

Problems never stop a run: they come back as warnings.
"""
from __future__ import annotations

import calendar
import io
import json
import re
import unicodedata
import zlib
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from jsonschema import Draft202012Validator, FormatChecker

from steward.spr_notices import NoticeResult

BASE = "https://www.spr.doe.gov/posting"
POSTING_TYPES = ("sale", "exchange")
SOURCE_ID = "spr_doe"

_CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"
_EVIDENCE = Draft202012Validator(
    json.loads((_CONTRACTS / "evidence_record.schema.json").read_text()), format_checker=FormatChecker()
)
_EVENT = Draft202012Validator(
    json.loads((_CONTRACTS / "event.schema.json").read_text()), format_checker=FormatChecker()
)

# A posting name reaches the agents as an event title, so it must look like one.
_SAFE_NAME = re.compile(r"[A-Za-z0-9 .,&()/'-]{1,120}")
_AWARD = re.compile(
    r"As\s+of\s+([A-Z][a-z]+\s+\d{1,2},\s+\d{4}),\s+the\s+following\s+contracts\s+for\s+the\s+"
    r"(?:exchange|sale|loan)\s+of\s+([\d,]+)\s+barrels"
)
_MONTH = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)-(\d{2})\b")
_MONTHS = {name: i for i, name in enumerate(calendar.month_abbr) if name}
# Headings, not table-of-contents lines (those are followed by dots).
_B1 = re.compile(r"B\.1\s+INTRODUCTION(?!\s*\.)")
_B2 = re.compile(r"B\.2\s+DESCRIPTION(?!\s*\.)")
# Zero-width spaces and joiners, word joiners, byte-order mark, soft hyphen.
_ZERO_WIDTH_CHARS = "".join(map(chr, [*range(0x200B, 0x2010), *range(0x2060, 0x2065), 0xFEFF, 0xAD]))
_ZERO_WIDTH = re.compile("[" + re.escape(_ZERO_WIDTH_CHARS) + "]")


def award_from_text(text: str) -> tuple[str, int] | None:
    """(as-of date, barrels awarded) from an Award Information PDF, or None."""
    match = _AWARD.search(text)
    if match is None:
        return None
    try:
        as_of = datetime.strptime(" ".join(match.group(1).split()), "%B %d, %Y").date()
    except ValueError:
        return None
    return as_of.isoformat(), int(match.group(2).replace(",", ""))


def delivery_months(text: str) -> tuple[str, str] | None:
    """(first day, last day) of the delivery months in section B.1 of an RFP, or None."""
    start = _B1.search(text)
    if start is None:
        return None
    end = _B2.search(text, start.end())
    section = text[start.end(): end.start() if end else len(text)]
    months = sorted({(2000 + int(yy), _MONTHS[mon]) for mon, yy in _MONTH.findall(section)})
    if not months:
        return None
    (y0, m0), (y1, m1) = months[0], months[-1]
    return date(y0, m0, 1).isoformat(), date(y1, m1, calendar.monthrange(y1, m1)[1]).isoformat()


def fetch_spr_postings(
    *,
    retrieved_at: datetime,
    get_bytes: Callable[[str], bytes] | None = None,
    pdf_text: Callable[[bytes], str] | None = None,
) -> NoticeResult:
    """Read every active SPR sale and exchange posting. Pass the readers in tests."""
    if retrieved_at.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware")
    read = get_bytes or _default_get_bytes
    to_text = pdf_text or _default_pdf_text
    result = NoticeResult()
    for kind in POSTING_TYPES:
        url = f"{BASE}/{kind}/current"
        try:
            postings = json.loads(read(url).decode("latin-1"))
        except Exception as exc:
            result.warnings.append(f"{url} could not be read: {type(exc).__name__}")
            continue
        if not isinstance(postings, list):
            result.warnings.append(f"{url} was not a list of postings")
            continue
        for posting in postings:
            if isinstance(posting, dict) and not posting.get("empty", False):
                _one_posting(posting, kind, url, retrieved_at, read, to_text, result)
    return result


def _one_posting(posting, kind, list_url, retrieved_at, read, to_text, result) -> None:
    raw_name = posting.get("name")
    title = re.sub(r"^\d+-", "", raw_name) if isinstance(raw_name, str) else ""
    if not _SAFE_NAME.fullmatch(title):
        result.warnings.append(f"a {kind} posting was skipped: its name has unexpected characters")
        return

    files = {}  # file name -> address
    for folder in posting.get("folders") or []:
        for item in folder.get("files") or []:
            name = item.get("name")
            if isinstance(name, str) and isinstance(folder.get("name"), str):
                files[name] = "/".join(
                    [BASE, kind, quote(raw_name), quote(folder["name"]), quote(name)]
                )
    award_url = next((u for n, u in files.items() if n.endswith("Award Information.pdf")), None)
    rfp_url = next((u for n, u in files.items() if n.endswith("Request for Proposal.pdf")), None)

    fy = re.search(r"\bFY(\d{2})\b", title)
    year = 2000 + int(fy.group(1)) if fy else retrieved_at.year
    key = f"{year}_{zlib.crc32(f'{kind}|{title}'.encode()) % 1_000_000:06d}"
    seen = _iso_z(retrieved_at)
    today = retrieved_at.astimezone(timezone.utc).date().isoformat()

    base = {
        "source": "DOE",
        "geography": "US",
        "published_at": seen,
        "retrieved_at": seen,
        "vintage": "first_release",
        "quality_flags": ["ok"],
    }
    records = [{
        **base,
        "record_id": f"ev_DOE_SPR_{key}_posting",
        "source_url": list_url,
        "series_id": f"DOE.SPR.{kind.upper()}.POSTING",
        "observation_type": "document",
        "value": title,
        "unit": "posting",
        "observation_period": {"start": today, "end": today},
    }]

    if award_url is not None:
        award = _read_pdf(award_url, read, to_text, title, "award", result)
        parsed = award_from_text(award) if award is not None else None
        if award is not None and parsed is None:
            result.warnings.append(f"{title}: award information could not be read; volume missing")
        if parsed is not None:
            as_of, barrels = parsed
            kbbl = barrels / 1000
            records.append({
                **base,
                "record_id": f"ev_DOE_SPR_{key}_award_{as_of.replace('-', '')}",
                "source_url": award_url,
                "series_id": f"DOE.SPR.{kind.upper()}.AWARDED",
                "observation_type": "quantity",
                "value": int(kbbl) if kbbl.is_integer() else kbbl,
                "unit": "thousand barrels",
                "observation_period": {"start": as_of, "end": as_of},
            })

    window = None
    if rfp_url is not None:
        rfp = _read_pdf(rfp_url, read, to_text, title, "request for proposal", result)
        window = delivery_months(rfp) if rfp is not None else None
    if window is None:
        result.warnings.append(f"{title}: delivery window could not be read; left unknown")

    status = "enacted" if award_url is not None else "proposed"
    event = {
        "event_id": f"evt_{key}",
        "title": title,
        "jurisdictions": ["US"],
        "entities": ["US Department of Energy"],
        "instrument": "spr_release",
        "status": status,
        "announced_at": None,
        "effective_at": f"{window[0]}T00:00:00Z" if window else None,
        "enforcement": "unknown",
        "covered": ["US crude oil"],
        "disruption_type": "none",
        "expected_lags": {"delivery_window": f"{window[0]} to {window[1]}" if window else "unknown"},
        "primary_sources": [r["record_id"] for r in records],
        "history": [{"at": seen, "status": status, "source_record": records[-1]["record_id"]}],
    }
    for record in records:
        if not _EVIDENCE.is_valid(record):
            result.warnings.append(f"{title}: a record failed the evidence schema and was dropped")
            return
    if not _EVENT.is_valid(event):
        result.warnings.append(f"{title}: the event failed its schema and was dropped")
        return
    result.records.extend(records)
    result.events.append(event)


def _read_pdf(url, read, to_text, title, what, result) -> str | None:
    """Text of one PDF, or None with a warning. Instruction-like text is refused."""
    from core.gateway import BasicEvaluator  # the same check the gateway runs on raw bytes

    try:
        text = to_text(read(url))
    except Exception as exc:
        result.warnings.append(f"{title}: {what} PDF could not be read: {type(exc).__name__}")
        return None
    # Flatten look-alike letters and drop zero-width characters before the scan.
    flat = _ZERO_WIDTH.sub("", unicodedata.normalize("NFKC", text))
    if BasicEvaluator.PATTERNS.search(flat.encode("utf-8", "ignore")):
        result.warnings.append(f"{title}: {what} PDF contains instruction-like text and was ignored")
        return None
    return text


def _default_get_bytes(url: str) -> bytes:
    # All network traffic goes through the security gateway (AGENTS.md rule 8).
    from core.gateway import default_gateway

    return default_gateway().fetch(SOURCE_ID, url)


def _default_pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)


def _iso_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
