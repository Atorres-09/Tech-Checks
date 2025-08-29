#!/usr/bin/env python3
"""
log_analyzer.py — Quick, practical log file analyzer.

Features:
- Counts log levels (INFO/WARNING/ERROR/CRITICAL/DEBUG).
- Prints top recurring error/warning messages (optionally "de-noised" to group IDs).
- Optional time window filtering (--since/--until, ISO8601).
- Works with a file path or stdin (use "-" for stdin).
- Clean, interview-friendly code: type hints, docstrings, small functions.

Usage:
  python log_analyzer.py app.log
  python log_analyzer.py - --top 10 < app.log
  python log_analyzer.py app.log --since "2025-08-27 00:00:00" --until "2025-08-28 23:59:59"
"""

from __future__ import annotations
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Optional, Tuple
import argparse
import io
import re
import sys

# Regex tries to capture: timestamp, level, and message.
# It tolerates common formats, e.g.:
# "2025-08-28 11:22:33,123 ERROR Something failed id=42"
# "2025-08-28T11:22:33Z WARNING User not found: 123"
# "ERROR: could not connect to DB"
TIMESTAMP_RE = r"(?P<ts>\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z)?)"
LEVEL_RE = r"(?P<level>DEBUG|INFO|WARNING|ERROR|CRITICAL)"
LINE_RE = re.compile(
    rf"^(?:{TIMESTAMP_RE}.*?)?{LEVEL_RE}\b[:\-\s]*?(?P<msg>.*)$"
)

# A lighter pattern to detect level only when timestamp missing or different order
LEVEL_ONLY_RE = re.compile(rf"\b{LEVEL_RE}\b[:\-\s]*?(?P<msg>.*)$")

ISO_IN_FMT = [
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S,%f",
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S,%f",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%SZ",
]

@dataclass
class ParsedLine:
    ts: Optional[datetime]
    level: str
    msg: str

def parse_iso(s: str) -> Optional[datetime]:
    for fmt in ISO_IN_FMT:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None

def parse_line(line: str) -> Optional[ParsedLine]:
    line = line.rstrip("\n")
    m = LINE_RE.search(line)
    if not m:
        # fallback: try level-only
        m2 = LEVEL_ONLY_RE.search(line)
        if not m2:
            return None
        return ParsedLine(ts=None, level=m2.group("level"), msg=m2.group("msg").strip())

    ts_raw = m.groupdict().get("ts")
    ts = parse_iso(ts_raw) if ts_raw else None
    level = m.group("level")
    msg = m.group("msg").strip()
    return ParsedLine(ts=ts, level=level, msg=msg)

def message_denoise(msg: str) -> str:
    """
    Replace obvious variable tokens (numbers, hex IDs, UUIDs, emails) with placeholders
    so that recurring errors group together. Keeps it simple but effective.
    """
    msg = re.sub(r"\b[0-9a-f]{8,}\b", "{hex}", msg, flags=re.IGNORECASE)  # hex-ish IDs
    msg = re.sub(r"\b[0-9]+\b", "{n}", msg)                               # integers
    msg = re.sub(r"[0-9a-f]{4,}-[0-9a-f\-]{10,}", "{uuid}", msg, flags=re.IGNORECASE)  # uuid-like
    msg = re.sub(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", "{email}", msg)   # emails
    return msg

@dataclass
class AnalysisResult:
    total_lines: int
    parsed_lines: int
    level_counts: Counter
    top_messages: list[Tuple[str, int]]

def iter_lines(path: str) -> Iterable[str]:
    if path == "-":
        # stdin
        for ln in sys.stdin:
            yield ln
    else:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for ln in f:
                yield ln

def in_window(ts: Optional[datetime], since: Optional[datetime], until: Optional[datetime]) -> bool:
    if ts is None:
        return True  # keep lines without ts to avoid hiding useful info
    if since and ts < since:
        return False
    if until and ts > until:
        return False
    return True

def analyze_log(
    path: str,
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    top: int = 5,
    include_levels: Tuple[str, ...] = ("ERROR", "CRITICAL", "WARNING"),
    denoise: bool = True,
) -> AnalysisResult:
    total = 0
    parsed = 0
    level_counts: Counter = Counter()
    msg_counts: Counter = Counter()

    for raw in iter_lines(path):
        total += 1
        p = parse_line(raw)
        if not p:
            continue
        if not in_window(p.ts, since, until):
            continue
        parsed += 1
        level_counts[p.level] += 1
        if p.level in include_levels:
            msg = message_denoise(p.msg) if denoise else p.msg
            msg_counts[msg] += 1

    top_messages = msg_counts.most_common(top)
    return AnalysisResult(
        total_lines=total,
        parsed_lines=parsed,
        level_counts=level_counts,
        top_messages=top_messages,
    )

def pretty_print(res: AnalysisResult) -> None:
    print("\n=== Log Summary ===")
    print(f"Lines (total/parsed): {res.total_lines}/{res.parsed_lines}")
    if res.level_counts:
        print("Levels:")
        for lvl in ("CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"):
            if lvl in res.level_counts:
                print(f"  {lvl:<9} {res.level_counts[lvl]}")
    if res.top_messages:
        print("\nTop recurring issues:")
        for i, (msg, cnt) in enumerate(res.top_messages, 1):
            clipped = (msg[:120] + "…") if len(msg) > 120 else msg
            print(f"  {i:>2}. [{cnt}] {clipped}")
    print()  # trailing newline

def build_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Analyze a log file for levels and recurring issues.")
    p.add_argument("path", help="Path to log file, or '-' for stdin")
    p.add_argument("--since", help="Start time (ISO8601), e.g. '2025-08-28 00:00:00'")
    p.add_argument("--until", help="End time (ISO8601), e.g. '2025-08-28 23:59:59'")
    p.add_argument("--top", type=int, default=5, help="Show top N recurring issues (default: 5)")
    p.add_argument(
        "--levels",
        nargs="+",
        default=["ERROR", "CRITICAL", "WARNING"],
        help="Levels to include in top-issues grouping (default: ERROR CRITICAL WARNING)",
    )
    p.add_argument("--no-denoise", action="store_true", help="Disable message de-noising")
    return p.parse_args(argv)

def main(argv: Optional[list[str]] = None) -> int:
    args = build_args(argv)
    since = parse_iso(args.since) if args.since else None
    until = parse_iso(args.until) if args.until else None

    res = analyze_log(
        path=args.path,
        since=since,
        until=until,
        top=args.top,
        include_levels=tuple(args.levels),
        denoise=not args.no_denoise,
    )
    pretty_print(res)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
