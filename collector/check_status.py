#!/usr/bin/env python3
"""Exit with an error if any source failed, so GitHub emails you. Run after committing."""
import csv
import os
import sys

path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "source_status.csv")
with open(path, newline="", encoding="utf-8") as fh:
    rows = list(csv.DictReader(fh))
bad = [r for r in rows if r["status"] == "FAILED"]
for r in rows:
    print(f"{r['source_id']:14s} {r['status']:12s} {r['latest_observation']:11s} {r['message'][:160]}")
sys.exit(1 if bad else 0)
