"""Geoscience Australia operating mines (ArcGIS REST, CC BY 4.0).

Each run compares the layer with what was stored before, so openings, status changes
(e.g. to care and maintenance) and removals are recorded from the first run onwards.
"""
from __future__ import annotations

import json
import re

from common import http_get

QUERY = "https://services.ga.gov.au/gis/rest/services/AustralianOperatingMines/MapServer/0/query"
KEYS = [("lithium", r"lithium"), ("iron_ore", r"\biron\b"), ("gold", r"gold"), ("coal", r"coal"),
        ("bauxite_alumina", r"bauxite|alumin"), ("nickel", r"nickel"), ("copper", r"copper")]


def mine_key(group: str) -> str:
    for key, pattern in KEYS:
        if re.search(pattern, group or "", re.I):
            return key
    return "other"


def fetch_all(fetch=http_get):
    features, offset = [], 0
    while True:
        blob = fetch(QUERY, params={"where": "1=1", "outFields": "*", "returnGeometry": "false",
                                    "orderByFields": "objectid", "resultOffset": offset,
                                    "resultRecordCount": 2000, "f": "json"})
        page = json.loads(blob)
        if "error" in page or "features" not in page:
            raise RuntimeError(f"ArcGIS error: {str(page)[:300]}")
        features += [f["attributes"] for f in page["features"]]
        if not page.get("exceededTransferLimit") or not page["features"]:
            return features
        offset += len(page["features"])


def collect(store, fetch=http_get):
    today = store.run_time[:10]
    current = {}
    for a in fetch_all(fetch):
        a = {k.lower(): v for k, v in a.items()}
        name, state = (a.get("name") or "").strip(), (a.get("state") or "").strip()
        if not name:
            continue
        group = (a.get("commodity_group") or "").strip()
        mine_id = re.sub(r"[^a-z0-9]+", "-", f"{name} {state} {group}".lower()).strip("-")
        current[mine_id] = {
            "mine_id": mine_id, "name": name, "state": state, "latitude": a.get("latitude"),
            "longitude": a.get("longitude"), "status": (a.get("status") or "").strip(),
            "commodity_group": group, "mine_key": mine_key(group), "first_seen": today,
            "last_seen": today, "in_latest": "1"}
    old = {r["mine_id"]: r for r in store.rows("mines")}
    # A truncated response must not look like hundreds of closures.
    active = sum(1 for r in old.values() if r["in_latest"] == "1")
    if not current or len(current) < 0.8 * active:
        raise RuntimeError(f"only {len(current)} mines returned against {active} stored; ignored")
    changes = []

    def change(row, kind, old_status, new_status):
        changes.append({"detected_date": today, "mine_id": row["mine_id"], "name": row["name"],
                        "state": row["state"], "commodity_group": row["commodity_group"],
                        "mine_key": row["mine_key"], "change": kind,
                        "old_status": old_status, "new_status": new_status})

    if old:  # the first run is the baseline, not a list of "new" mines
        for mine_id, row in current.items():
            before = old.get(mine_id)
            if before is None:
                change(row, "Added to register", "", row["status"])
            elif before["status"] != row["status"]:
                change(row, "Status changed", before["status"], row["status"])
        for mine_id, row in old.items():
            if mine_id not in current and row["in_latest"] == "1":
                change(row, "Removed from register", row["status"], "")
                row["in_latest"] = "0"
    added, revised = store.upsert("mines", current.values())
    store.upsert("mine_changes", changes, track_revisions=False)
    return added, revised, [], [f"{len(current)} mines; {len(changes)} changes"]
