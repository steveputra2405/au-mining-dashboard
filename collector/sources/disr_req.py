"""DISR Resources and Energy Quarterly spreadsheets (historical + forecast data).

The workbook layout was NOT available when this was written, so the reader is generic and
guarded:
  1. every numeric cell is written to data/raw/disr_req_cells.csv;
  2. a row is only mapped to a dashboard series if it agrees with figures already
     published in the PDF (see seed.py). Anything that does not reconcile is reported,
     never loaded.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import os
import re
from urllib.parse import urljoin

import seed
from common import http_get

PAGE = "https://www.industry.gov.au/publications/resources-and-energy-quarterly-{month}-{year}"
MONTHS = [(12, "december"), (9, "september"), (6, "june"), (3, "march")]
MAPPED_METRICS = {"price_fy", "price_cy", "au_production", "au_export_volume",
                  "au_export_value", "au_export_value_real", "au_total_export_value"}
WORDS = {"iron_ore": r"iron", "met_coal": r"metallurgical|coking", "thermal_coal": r"thermal",
         "gold": r"gold", "lithium": r"lithium|spodumene", "copper": r"copper",
         "bauxite_alumina": r"alumina", "nickel": r"nickel", "": r"resource|summary|total"}
METRIC_WORDS = {"price_fy": r"price|us\$|spot|lme|lbma|fob", "price_cy": r"price|us\$|spot|lme|lbma|fob",
                "au_production": r"production|output", "au_export_volume": r"export",
                "au_export_value": r"value|export|a\$", "au_export_value_real": r"value|real|a\$",
                "au_total_export_value": r"total|resources"}


def find_publication(fetch, today=None):
    today = today or dt.date.today()
    tried = 0
    for year in (today.year, today.year - 1):
        for number, month in MONTHS:
            if (year, number) > (today.year, today.month):
                continue
            tried += 1
            url = PAGE.format(month=month, year=year)
            try:
                html = fetch(url).decode("utf-8", "replace")
            except FileNotFoundError:
                continue
            links = {urljoin(url, h) for h in re.findall(r'href="([^"]+\.xlsx)"', html, re.I)}
            if links:
                return f"{year}-{number:02d}", sorted(links)
            if tried >= 6:
                break
    raise RuntimeError("no REQ publication page with .xlsx links found")


def parse_period(cell):
    """Return (iso end date, frequency, data type) or None."""
    if isinstance(cell, (dt.datetime, dt.date)):
        return cell.strftime("%Y-%m-01"), "Period", "Actual"
    if isinstance(cell, (int, float)):
        if float(cell).is_integer() and 1980 <= cell <= 2045:
            return f"{int(cell)}-12-31", "CY", "Actual"
        return None
    text = str(cell or "").strip()
    m = re.match(r"^((?:19|20)\d\d)(?:\s*[–\-/]\s*(\d\d))?\s*([fzsaer]?)$", text, re.I)
    if not m:
        return None
    year, second, flag = int(m.group(1)), m.group(2), m.group(3).lower()
    kind = {"f": "Forecast", "z": "Projection", "s": "Estimate", "e": "Estimate"}.get(flag, "Actual")
    if second:
        if int(second) != (year + 1) % 100:
            return None
        return f"{year + 1}-06-30", "FY", kind
    return f"{year}-12-31", "CY", kind


def extract_cells(blob: bytes):
    """Generic reader for 'periods across the top' and 'dates down the side' sheets."""
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(blob), read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        header, title, section = {}, "", ""
        side_dates = sum(1 for r in rows if r and parse_period(r[0])) >= 6
        if side_dates:
            names = {}
            for r in rows:
                period = parse_period(r[0]) if r else None
                if not period:
                    for i, c in enumerate(r[1:], 1):
                        if isinstance(c, str) and c.strip():
                            names.setdefault(i, []).append(c.strip())
                    continue
                for i, c in enumerate(r[1:], 1):
                    if isinstance(c, (int, float)):
                        out.append((ws.title, "", " | ".join(names.get(i, [])), "", period, float(c)))
            continue
        for r in rows:
            periods = {i: p for i, c in enumerate(r) if (p := parse_period(c))}
            if len(periods) >= 3:
                header = periods
                continue
            texts = [str(c).strip() for c in r if isinstance(c, str) and c.strip()]
            numbers = [i for i in header if i < len(r) and isinstance(r[i], (int, float))]
            if not numbers:
                if texts:
                    if re.match(r"^table\b", texts[0], re.I):
                        title, section, header = texts[0], "", {}
                    else:
                        section = texts[0]
                continue
            first = min(header)
            labels = [str(c).strip() for c in r[:first] if isinstance(c, str) and c.strip()]
            if not labels:
                continue
            unit = labels[-1] if len(labels) > 1 else ""
            label = " ".join(labels[:-1]) if unit else labels[0]
            for i in numbers:
                out.append((ws.title, f"{title} {section}".strip(), label, unit, header[i], float(r[i])))
    return out


def anchors():
    out = {}
    for series_id, name, metric, commodity, geography, unit, benchmark, table, obs in seed.rows:
        if metric not in MAPPED_METRICS:
            continue
        actual = {seed.period_end(p): v for p, (v, t) in obs.items() if t == "Actual"}
        if actual:
            meta = {"series_id": series_id, "series_name": name, "metric": metric,
                    "commodity_key": commodity, "geography": geography, "unit": unit,
                    "frequency": "Financial year" if "-" in next(iter(obs)) else "Calendar year",
                    "source_id": "disr_req", "benchmark": benchmark, "data_note": f"{table}; REQ spreadsheet."}
            out[series_id] = (meta, actual)
    return out


def agrees(candidate: dict, published: dict) -> bool:
    shared = [d for d in published if d in candidate]
    if not shared:
        return False
    # one shared year is weak evidence, so demand a much closer match
    rel = 0.03 if len(shared) >= 2 else 0.006
    return all(abs(candidate[d][0] - published[d]) <= max(rel * abs(published[d]), 0.5) for d in shared)


def map_series(cells):
    groups = {}
    for sheet, title, label, unit, (date, freq, kind), value in cells:
        groups.setdefault((sheet, title, label, unit), {})[date] = (value, kind, freq)
    mapped, unmatched = [], []
    for series_id, (meta, published) in anchors().items():
        want_freq = "FY" if meta["frequency"] == "Financial year" else "CY"
        found = []
        for (sheet, title, label, unit), obs in groups.items():
            context = f"{sheet} {title} {label} {unit}".lower()
            if not re.search(WORDS[meta["commodity_key"]], context) or \
               not re.search(METRIC_WORDS[meta["metric"]], context):
                continue
            series = {d: (v, k) for d, (v, k, f) in obs.items() if f == want_freq}
            if agrees(series, published):
                found.append((len(series), series, f"{sheet} / {label}"))
        distinct = {tuple(sorted((d, round(v, 0)) for d, (v, _) in s.items() if d in published)) for _, s, _ in found}
        if found and len(distinct) == 1:
            _, series, where = max(found, key=lambda x: x[0])
            mapped.append((meta, series, where))
        else:
            unmatched.append(series_id)
    return mapped, unmatched


def tidy(series, vintage):
    """Drop years before the Power BI calendar, and never call a period that had not
    finished when the report came out 'Actual', even if the sheet leaves it unflagged."""
    published = f"{vintage}-01"
    return {d: (v, "Forecast" if k == "Actual" and d >= published else k)
            for d, (v, k) in series.items() if d >= "2000-01-01"}


def collect(store, fetch=http_get, today=None):
    vintage, links = find_publication(fetch, today)
    raw_dir = os.path.join(store.dir, "raw")
    os.makedirs(os.path.join(raw_dir, "disr"), exist_ok=True)
    cells, notes = [], [f"publication {vintage}"]
    for url in links:
        kind = "historical" if "historical" in url.lower() else "forecast" if "forecast" in url.lower() else None
        if not kind:
            continue
        path = os.path.join(raw_dir, "disr", f"{vintage}-{kind}.xlsx")
        blob = fetch(url, timeout=600)
        with open(path, "wb") as fh:  # keep every vintage of the original file
            fh.write(blob)
        cells += extract_cells(blob)
    if not cells:
        raise RuntimeError(f"no numeric tables read from {links}")
    with open(os.path.join(raw_dir, "disr_req_cells.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["vintage", "sheet", "title", "label", "unit", "date", "frequency", "data_type", "value"])
        for sheet, title, label, unit, (date, freq, kind), value in cells:
            w.writerow([vintage, sheet, title, label, unit, date, freq, kind, value])
    mapped, unmatched = map_series(cells)
    added = revised = 0
    for meta, series, _ in mapped:
        a, r = store.add_observations(meta, [(d, v, k, vintage) for d, (v, k) in tidy(series, vintage).items()])
        added, revised = added + a, revised + r
    notes.append(f"{len(mapped)} series reconciled with published figures")
    problems = [f"{len(unmatched)} series not mapped: {', '.join(unmatched[:6])}..."] if unmatched else []
    return added, revised, problems, notes
