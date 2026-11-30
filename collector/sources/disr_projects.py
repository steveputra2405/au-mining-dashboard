"""DISR Resources and Energy Major Projects list, found through the data.gov.au catalogue.

The spreadsheet layout was not available when this was written: the reader looks for a
header row that has a project column and a state or commodity column.
"""
from __future__ import annotations

import io
import json
import re

from common import http_get
from sources.ga_mines import mine_key

CATALOGUE = "https://data.gov.au/data/api/3/action/package_show?id=resources-and-energy-major-projects"
COLUMNS = {  # output field: header patterns, first match wins
    "project": [r"^project( name)?$", r"project"],
    "company": [r"company|proponent"],
    "state": [r"^state"],
    "commodity": [r"commodity", r"^resource"],
    "status": [r"status", r"stage"],
    "estimated_cost": [r"cost|capex|value"],
    "start": [r"start|operation|completion|commission"],
}


def latest_file(fetch):
    meta = json.loads(fetch(CATALOGUE))
    if not meta.get("success"):
        raise RuntimeError("data.gov.au catalogue call failed")
    candidates = []
    for res in meta["result"].get("resources", []):
        url = res.get("url", "")
        years = re.findall(r"20[12]\d", url.rsplit("/", 1)[-1])
        if url.lower().endswith(".xlsx") and years:
            candidates.append((max(years), url))
    if not candidates:
        raise RuntimeError("no .xlsx resource listed for major projects")
    return max(candidates)


def parse(blob: bytes, vintage: str):
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(blob), read_only=True, data_only=True)
    out = {}
    for ws in wb.worksheets:
        cols = None
        for row in ws.iter_rows(values_only=True):
            cells = [str(c).strip() if c is not None else "" for c in row]
            if cols is None:
                found = {}
                for field, patterns in COLUMNS.items():
                    for pattern in patterns:
                        i = next((i for i, c in enumerate(cells)
                                  if re.search(pattern, c, re.I) and i not in found.values()), None)
                        if i is not None:
                            found[field] = i
                            break
                if "project" in found and ("state" in found or "commodity" in found):
                    cols = found
                continue
            rec = {f: cells[i] if i < len(cells) else "" for f, i in cols.items()}
            if not rec.get("project") or not (rec.get("state") or rec.get("commodity")):
                continue
            pid = re.sub(r"[^a-z0-9]+", "-", f"{ws.title} {rec['project']} {rec.get('state', '')}".lower())
            out[pid] = {**rec, "vintage": vintage, "project_id": pid.strip("-"),
                        "mine_key": mine_key(rec.get("commodity", ""))}
    return list(out.values())


def collect(store, fetch=http_get):
    vintage, url = latest_file(fetch)
    projects = parse(fetch(url, timeout=600), vintage)
    if not projects:
        raise RuntimeError(f"no project table recognised in {url}")
    added, revised = store.upsert("projects", projects)
    return added, revised, [], [f"{len(projects)} projects from the {vintage} list"]
