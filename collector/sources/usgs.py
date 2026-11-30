"""USGS Mineral Commodity Summaries data release: world production and reserves by country.

Annual (released about February). USGS covers non-fuel minerals only, so there is no coal.
The ScienceBase item id changes every year: update ITEM and YEAR in
collector/config/settings.json when a new edition appears.
"""
from __future__ import annotations

import csv
import io
import json
import re

from common import http_get

ITEM_URL = "https://www.sciencebase.gov/catalog/item/{item}?format=json"
COMMODITIES = [("iron_ore", r"^iron ore"), ("gold", r"^gold"), ("lithium", r"^lithium"),
               ("copper", r"^copper"), ("bauxite_alumina", r"^bauxite|^alumina"),
               ("nickel", r"^nickel")]


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def number(text):
    text = (text or "").replace(",", "").strip()
    try:
        return float(text)
    except ValueError:
        return None  # withheld (W), not available (NA), "more than" etc. are left out


def parse_world_csv(blob: bytes, edition_year: int):
    try:
        text = blob.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = blob.decode("cp1252")
    reader = csv.DictReader(io.StringIO(text))
    fields = {f.strip().upper(): f for f in reader.fieldnames or []}
    col = lambda *names: next((fields[n] for n in names if n in fields), None)
    c_com, c_cty = col("COMMODITY"), col("COUNTRY")
    c_type, c_unit = col("TYPE"), col("UNIT_MEAS", "UNIT")
    if not (c_com and c_cty):
        raise ValueError(f"not a world-data table, columns: {list(fields)[:12]}")
    values = []
    for up, original in fields.items():
        m = re.match(r"^(PROD|RESERVES?)\D*?(20\d\d)?$", up)
        if m:
            kind = "production" if m.group(1) == "PROD" else "reserves"
            year = int(m.group(2) or edition_year - 1)
            values.append((original, kind, year, "EST" in up))
    if not values:
        raise ValueError(f"no PROD_/RESERVES_ columns, columns: {list(fields)[:15]}")
    out = []
    for row in reader:
        commodity = (row[c_com] or "").strip()
        key = next((k for k, p in COMMODITIES if re.search(p, commodity, re.I)), None)
        country = (row[c_cty] or "").strip()
        if not key or not country:
            continue
        for original, kind, year, estimate in values:
            value = number(row[original])
            if value is None:
                continue
            out.append({"commodity_key": key, "commodity": commodity,
                        "type": (row.get(c_type) or "").strip() if c_type else "",
                        "unit": (row.get(c_unit) or "").strip() if c_unit else "",
                        "country": country, "kind": kind, "year": year,
                        "data_type": "Estimate" if estimate else "Actual", "value": value})
    return out


def collect(store, fetch=http_get, settings=None):
    cfg = (settings or {}).get("usgs", {})
    item, edition = cfg.get("item"), int(cfg.get("edition", 2026))
    meta = json.loads(fetch(ITEM_URL.format(item=item)))
    files = [f for f in meta.get("files", []) if f.get("name", "").lower().endswith(".csv")]
    files.sort(key=lambda f: "world" not in f["name"].lower())
    records, errors = [], []
    for f in files:
        try:
            records = parse_world_csv(fetch(f.get("url") or f.get("downloadUri")), edition)
        except ValueError as exc:
            errors.append(f"{f['name']}: {exc}")
            continue
        if records:
            break
    if not records:
        raise RuntimeError("no usable CSV in the data release. " + "; ".join(errors)[:600])
    added = revised = 0
    series = {}
    for r in records:
        series.setdefault((r["commodity_key"], r["commodity"], r["type"], r["unit"],
                           r["kind"], r["country"]), []).append(r)
    for (key, commodity, typ, unit, kind, country), rows in series.items():
        label = commodity + (f", {typ}" if typ else "")
        world = country.lower().startswith("world")
        a, r = store.add_observations(
            {"series_id": slug(f"usgs {kind} {commodity} {typ} {country}"),
             "series_name": f"{label}: {kind}, {country}",
             "metric": "reserves" if kind == "reserves" else ("world_total" if world else "world_production"),
             "commodity_key": key, "geography": "World" if world else country, "unit": unit,
             "frequency": "Annual", "source_id": "usgs", "benchmark": label,
             "data_note": "USGS estimates are rounded."},
            [(f"{x['year']}-12-31", x["value"], x["data_type"], f"{edition}-02") for x in rows])
        added, revised = added + a, revised + r
    if kind_missing := sorted({k for k, _ in COMMODITIES} - {r["commodity_key"] for r in records}):
        return added, revised, [f"no USGS rows for {', '.join(kind_missing)}"], []
    return added, revised, [], []
