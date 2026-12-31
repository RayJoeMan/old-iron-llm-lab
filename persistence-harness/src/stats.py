#!/usr/bin/env python3
"""Print run statistics from archive/archive.jsonl (see loop.compute_stats)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from loop import Archive, DEFAULTS, print_stats
import json

if __name__ == "__main__":
    cfg = dict(DEFAULTS)
    p = Path(__file__).resolve().parent / "config.json"
    if p.exists():
        cfg.update(json.loads(p.read_text(encoding="utf-8")))
    print_stats(Archive(cfg))
