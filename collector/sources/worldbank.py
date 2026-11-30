"""World Bank Commodity Price Data ("Pink Sheet"), monthly workbook (CC BY 4.0)."""
from __future__ import annotations

import io
import re

from common import http_get

PAGE = "https://www.worldbank.org/en/research/commodity-markets"
# Seen on the page on 30 Nov 2026. The folder id changes, so the page is read first.
FALLBACK = ("https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/"
            "related/CMO-Historical-Data-Monthly.xlsx")
START_YEAR = 2010

# normalised column title: (series_id, name, commodity_key, benchmark, note)
WANTED = {
    "coal, australian": ("wb_thermal_coal", "Thermal coal, Australia", "thermal_coal",
                         "Australian thermal coal spot (World Bank definition)", ""),
    "iron ore, cfr spot": ("wb_iron_ore", "Iron ore, CFR China spot", "iron_ore",
                           "Iron ore fines CFR spot (World Bank definition)",
                           "Different basis from DISR (FOB Australia). Do not splice."),
    "gold": ("wb_gold", "Gold", "gold", "London gold price (World Bank definition)", ""),
    "copper": ("wb_copper", "Copper, LME", "copper", "LME copper (World Bank definition)", ""),
    "nickel": ("wb_nickel", "Nickel, LME", "nickel", "LME nickel (World Bank definition)", ""),
    "aluminum": ("wb_aluminium", "Aluminium, LME (reference only)", "bauxite_alumina",
                 "LME aluminium (World Bank definition)",
                 "Aluminium metal is NOT alumina or bauxite. Shown for context only."),
}


def normalise(title) -> str:
    return re.sub(r"\s*\*+\s*$", "", str(title or "").strip()).strip().lower()


def find_url(page_html: str):
    m = re.search(r"https://[^\"'\s<>]+CMO-Historical-Data-Monthly\.xlsx", page_html)
    return m.group(0) if m else None


def parse_workbook(blob: bytes):
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(blob), read_only=True, data_only=True)
    sheet = next((s for s in wb.sheetnames if s.strip().lower() == "monthly prices"), None)
    if not sheet:
        raise ValueError(f"'Monthly Prices' sheet not found in {wb.sheetnames}")
    rows = [list(r) for r in wb[sheet].iter_rows(values_only=True)]
    head = next((i for i, r in enumerate(rows)
                 if {"gold", "copper"} <= {normalise(c) for c in r}), None)
    if head is None:
        raise ValueError("header row with Gold and Copper not found")
    units = rows[head + 1]
    cols = {normalise(c): i for i, c in enumerate(rows[head]) if normalise(c) in WANTED}
    out = {k: {"unit": str(units[i] or "").strip("() "), "obs": {}} for k, i in cols.items()}
    for row in rows[head + 1:]:
        m = re.match(r"^(\d{4})M(\d{2})$", str(row[0] or "").strip()) if row else None
        if not m or int(m.group(1)) < START_YEAR:
            continue
        date = f"{m.group(1)}-{m.group(2)}-01"
        for key, i in cols.items():
            if i < len(row) and isinstance(row[i], (int, float)) and row[i] > 0:
                out[key]["obs"][date] = float(row[i])
    return out


def collect(store, fetch=http_get):
    notes = []
    try:
        url = find_url(fetch(PAGE).decode("utf-8", "replace"))
    except Exception as exc:
        url, notes = None, [f"landing page unreadable ({exc})"]
    if not url:
        url = FALLBACK
        notes.append("used the fallback file address; check it is still the current one")
    parsed = parse_workbook(fetch(url))
    added = revised = 0
    problems = [f"column '{k}' not found" for k in WANTED if k not in parsed]
    for key, data in parsed.items():
        series_id, name, commodity, benchmark, note = WANTED[key]
        unit = data["unit"].replace("$", "US$").replace("/mt", "/t").replace("/toz", "/oz")
        a, r = store.add_observations(
            {"series_id": series_id, "series_name": name,
             "metric": "price_ref" if series_id == "wb_aluminium" else "price_m", "commodity_key": commodity,
             "geography": "Benchmark", "unit": unit, "frequency": "Monthly",
             "source_id": "worldbank", "benchmark": benchmark, "data_note": note},
            [(d, v, "Actual", "") for d, v in data["obs"].items()])
        added, revised = added + a, revised + r
    if not added and not revised and not any(d["obs"] for d in parsed.values()):
        raise RuntimeError("workbook parsed but no observations found")
    return added, revised, problems, notes
