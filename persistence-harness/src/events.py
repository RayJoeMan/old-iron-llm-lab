#!/usr/bin/env python3
"""JSONL event ledger (LEDGER-SCHEMA v2; writer Step 1, store hardened Step 4).

Every record: {"ts": iso, "type": <type>, "run_id": <id>, ...type fields},
one JSON object per line, appended with flush + os.fsync per record.

Step 4 read-side hardening (plan §6):
- The FIRST record of a ledger must be the `schema` header, and its
  version must be one the reader understands; anything else is FAIL-STOP
  (LedgerError) — never a guess.
- A malformed line anywhere except the final line is fail-stop:
  read_all raises LedgerError and the run halts with a report. There is
  NO silent skip (v1's `except: pass` at loop.py:63-69 is the defect this
  replaces).
- A torn FINAL line (crash mid-append: unparseable last line) is
  quarantined at startup: the raw line is preserved in the
  `events.quarantine.jsonl` sidecar, the main file is truncated back to
  the intact prefix, and a `reconciliation` event naming the quarantined
  line is appended. Reading proceeds from the intact prefix.

The ledger lives at <home>/archive/events.jsonl; `home` is injectable so
tests run against a temp harness home.
"""
import json, os, uuid
from pathlib import Path

try:
    import loop as _loop_mod  # only for now_iso(cfg) timestamp discipline
except ImportError:  # loaded by file path without the harness dir on sys.path
    import importlib.util
    _spec = importlib.util.spec_from_file_location("loop", Path(__file__).resolve().parent / "loop.py")
    _loop_mod = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_loop_mod)

SCHEMA_VERSION = 2
SUPPORTED_SCHEMA_VERSIONS = {2}


class LedgerError(Exception):
    """Fail-stop ledger integrity error (unknown schema version, missing
    schema header, or a malformed non-final line)."""


def parse_ledger_lines(lines):
    """Strict-parse ledger lines. Returns (records, torn_raw_or_None).
    Raises LedgerError on a missing/unknown schema header or a malformed
    line anywhere except the final line; an unparseable FINAL line is
    returned as torn_raw instead of raising."""
    records = []
    torn = None
    for i, line in enumerate(lines):
        if not line.strip():
            raise LedgerError(f"ledger line {i + 1} is blank (malformed)")
        try:
            rec = json.loads(line)
        except Exception as e:
            if i == len(lines) - 1:
                torn = line
                break
            raise LedgerError(
                f"ledger line {i + 1} is malformed and is NOT the final "
                f"line — fail-stop, no silent skip: {e}") from e
        if not isinstance(rec, dict) or "type" not in rec:
            raise LedgerError(f"ledger line {i + 1} is not an event record")
        records.append(rec)
    if records:
        first = records[0]
        if first.get("type") != "schema":
            raise LedgerError(
                f"ledger's first record must be the schema header, got "
                f"{first.get('type')!r} — fail-stop")
        version = first.get("version")
        if version not in SUPPORTED_SCHEMA_VERSIONS:
            raise LedgerError(
                f"unknown ledger schema version {version!r} (reader "
                f"understands {sorted(SUPPORTED_SCHEMA_VERSIONS)}) — fail-stop")
    return records, torn


class EventLedger:
    def __init__(self, cfg, home=None, run_id=None):
        self.cfg = cfg
        self.home = Path(home) if home is not None else _loop_mod.HOME
        self.run_id = run_id or f"run-{uuid.uuid4().hex[:12]}"
        self.path = self.home / "archive" / "events.jsonl"
        self.quarantine_path = self.home / "archive" / "events.quarantine.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.quarantined = []
        if not self.path.exists() or self.path.stat().st_size == 0:
            self.append("schema", version=SCHEMA_VERSION)
        else:
            # Startup integrity pass: validate + quarantine a torn tail.
            records, torn = self._parse_file()
            if torn is not None:
                self._quarantine_torn(torn, intact_count=len(records))

    def _parse_file(self):
        lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        return parse_ledger_lines(lines)

    def _quarantine_torn(self, torn_raw, intact_count):
        """Preserve the torn final line in the sidecar, truncate the main
        ledger back to its intact prefix, and name the line in a
        `reconciliation` event."""
        with self.quarantine_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"raw": torn_raw, "reason": "torn final line "
                                "(crash mid-append)"}, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        prefix = "".join(l + "\n" for l in lines[:-1])
        with self.path.open("w", encoding="utf-8") as f:
            f.write(prefix)
            f.flush()
            os.fsync(f.fileno())
        self.quarantined.append(torn_raw)
        self.append("reconciliation", quarantined=[torn_raw],
                    resumed_from=f"intact prefix of {intact_count} records",
                    lost=[torn_raw])

    def append(self, type_, **fields):
        rec = {"ts": _loop_mod.now_iso(self.cfg), "type": type_,
               "run_id": self.run_id, **fields}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return rec

    def read_all(self):
        """Strict read (Step 4): raises LedgerError on an unknown schema
        version or a malformed non-final line; a torn final line that
        appeared after startup is quarantined the same way as at startup."""
        if not self.path.exists():
            return []
        records, torn = self._parse_file()
        if torn is not None:
            self._quarantine_torn(torn, intact_count=len(records))
            records, _ = self._parse_file()
        return records

    def tail(self, n):
        return self.read_all()[-n:] if n else []


# Alias matching the v1 Archive pattern's ergonomics.
Events = EventLedger
