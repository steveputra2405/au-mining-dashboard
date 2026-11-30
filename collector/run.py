#!/usr/bin/env python3
"""Run every enabled source, merge into data/, and record what happened.

    python collector/run.py                 # all sources
    python collector/run.py --only rba aemo # some sources
    python collector/run.py --seed-only     # no network: write the starting dataset
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import reference  # noqa: E402
import seed  # noqa: E402
from common import Store  # noqa: E402
from sources import abs_api, aemo, disr_projects, disr_req, ga_mines, rba, usgs, worldbank  # noqa: E402

SOURCES = {
    "rba": rba.collect, "worldbank": worldbank.collect, "abs_trade": abs_api.collect_trade,
    "abs_capex": abs_api.collect_capex, "disr_req": disr_req.collect,
    "disr_projects": disr_projects.collect, "aemo": aemo.collect, "ga_mines": ga_mines.collect,
    "usgs": usgs.collect,
}


def latest_observation(store, source_id) -> str:
    """Latest ACTUAL date held for a source (forecast years are not 'latest data')."""
    if source_id == "abs_trade":
        return max((r["date"] for r in store.rows("fact_trade_country")), default="")
    if source_id == "ga_mines":
        return max((r["last_seen"] for r in store.rows("mines")), default="")
    if source_id == "disr_projects":
        return max((r["vintage"] for r in store.rows("projects")), default="")
    ids = {r["series_id"] for r in store.rows("dim_series") if r["source_id"] == source_id}
    return max((r["date"] for r in store.rows("fact_series")
                if r["series_id"] in ids and r["data_type"] in ("Actual", "Estimate")), default="")


def rows_held(store, source_id) -> int:
    if source_id == "abs_trade":
        return len(store.rows("fact_trade_country")) + len(store.rows("fact_trade_state"))
    if source_id in ("ga_mines", "disr_projects"):
        return len(store.rows("mines" if source_id == "ga_mines" else "projects"))
    ids = {r["series_id"] for r in store.rows("dim_series") if r["source_id"] == source_id}
    return sum(1 for r in store.rows("fact_series") if r["series_id"] in ids)


def set_status(store, source_id, status, added=0, revised=0, message=""):
    previous = store.tables["source_status"].get((source_id,), {})
    now = store.run_time
    ok = status in ("UPDATED", "NO NEW DATA", "PARTIAL")
    row = {"source_id": source_id, "last_attempt_utc": "" if status == "NOT RUN YET" else now,
           "last_success_utc": now if ok else previous.get("last_success_utc", ""), "status": status,
           "latest_observation": latest_observation(store, source_id),
           "rows_total": rows_held(store, source_id), "rows_added": added, "rows_revised": revised,
           "message": " ".join(message.split())[:900]}
    store.upsert("source_status", [row], track_revisions=False)
    if status != "NOT RUN YET":
        store.upsert("run_log", [{**row, "run_utc": now}], track_revisions=False)


def run(data_dir, only=None, seed_only=False, settings=None, collectors=None) -> int:
    settings = settings or json.load(open(os.path.join(HERE, "config", "settings.json"), encoding="utf-8"))
    collectors = collectors or SOURCES
    store = Store(data_dir)
    reference.write(data_dir)
    if not any(r["source_id"] == "disr_req" for r in store.rows("dim_series")):
        seed.load(store)
    if seed_only:
        for source_id in collectors:
            note = "Starting values from the Sep 2026 PDF are loaded." if source_id == "disr_req" else ""
            set_status(store, source_id, "NOT RUN YET", message=note)
        store.save()
        return 0
    failures = 0
    for source_id, collect in collectors.items():
        if only and source_id not in only:
            continue
        if not settings["enabled"].get(source_id, True):
            set_status(store, source_id, "DISABLED")
            continue
        # a source that fails half way must not leave half its rows behind
        snapshot = {name: {k: dict(v) for k, v in table.items()} for name, table in store.tables.items()}
        try:
            kwargs = {"settings": settings} if source_id == "usgs" else {}
            added, revised, problems, notes = collect(store, **kwargs)
            status = "PARTIAL" if problems else "UPDATED" if added or revised else "NO NEW DATA"
            set_status(store, source_id, status, added, revised, "; ".join(problems + notes))
        except Exception as exc:
            failures += 1
            store.tables = snapshot
            set_status(store, source_id, "FAILED", message=f"{type(exc).__name__}: {exc}")
            traceback.print_exc()
        print(f"{source_id:14s} {store.tables['source_status'][(source_id,)]['status']}")
    store.save()
    attempted = [s for s in collectors if (not only or s in only) and settings["enabled"].get(s, True)]
    return 1 if attempted and failures == len(attempted) else 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", default=os.path.join(HERE, "..", "data"))
    p.add_argument("--only", nargs="*", choices=list(SOURCES))
    p.add_argument("--seed-only", action="store_true")
    a = p.parse_args()
    sys.exit(run(a.data, a.only, a.seed_only))


if __name__ == "__main__":
    main()
