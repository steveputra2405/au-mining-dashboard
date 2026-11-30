"""Reserve Bank of Australia statistical tables (CSV).

All RBA tables share one layout: header rows labelled Title / Units / ... / Series ID,
then one row per date. Each wanted series is found by Series ID first, then by title.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re

from common import http_get

BASE = "https://www.rba.gov.au/statistics/tables/csv/{table}-data.csv"

# table, candidate series ids, title regex, series_id, name, commodity_key, unit, frequency
WANTED = [
    ("f11", ["FXRUSD"], r"^A\$1=USD", "rba_audusd_m", "AUD/USD (monthly)", "US$ per A$", "Monthly"),
    ("f11.1", ["FXRUSD"], r"^A\$1=USD", "rba_audusd_d", "AUD/USD (daily)", "US$ per A$", "Daily"),
    ("f1.1", ["FIRMMCRT"], r"^cash rate target", "rba_cash_rate", "RBA cash rate target", "% p.a.", "Monthly"),
    ("f2.1", ["FCMYGBAG10"], r"government 10 year", "rba_bond_10y", "10-year government bond yield", "% p.a.", "Monthly"),
    ("g1", ["GCPIAGYP"], r"year-ended inflation$", "rba_cpi_yoy", "CPI inflation, year-ended", "%", "Quarterly"),
    ("h1", ["GGDPCVGDPY"], r"year-ended real gdp growth", "rba_gdp_yoy", "Real GDP growth, year-ended", "%", "Quarterly"),
    ("h4", ["GWPIYP"], r"year-ended.*wage price|wage price index.*year-ended", "rba_wpi_yoy", "Wage price index growth, year-ended", "%", "Quarterly"),
    ("h5", ["GLFSURSA"], r"^unemployment rate$", "rba_unemployment", "Unemployment rate", "%", "Monthly"),
    ("i2", ["GRCPAIAD"], r"all items.*a\$", "rba_commodity_index", "RBA index of commodity prices (A$)", "index", "Monthly"),
]

START = dt.date(2000, 1, 1)  # the Power BI calendar starts here
DATE_FORMATS = ("%d-%b-%Y", "%d/%m/%Y", "%d-%b-%y", "%b-%Y", "%b-%y", "%Y-%m-%d")


def parse_date(text: str):
    text = text.strip()
    for f in DATE_FORMATS:
        try:
            return dt.datetime.strptime(text, f).date()
        except ValueError:
            pass
    return None


def parse_table(blob: bytes):
    """Return (header dict by label, data rows)."""
    try:
        text = blob.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = blob.decode("cp1252")
    rows = list(csv.reader(io.StringIO(text)))
    header, data = {}, []
    for row in rows:
        if not row or not row[0].strip():
            continue
        if parse_date(row[0]) and "Series ID" in header:
            data.append(row)
        else:
            header[row[0].strip()] = row
    if "Series ID" not in header or "Title" not in header:
        raise ValueError("not an RBA table: 'Title' or 'Series ID' row missing")
    return header, data


def find_column(header, ids, title_regex):
    sid_row, title_row = header["Series ID"], header["Title"]
    for wanted in ids:
        for i, v in enumerate(sid_row):
            if i and v.strip() == wanted:
                return i, "series id"
    for i, v in enumerate(title_row):
        if i and re.search(title_regex, v.strip(), re.I):
            return i, f"title '{v.strip()}'"
    return None, None


def extract(blob: bytes, ids, title_regex, frequency):
    header, data = parse_table(blob)
    col, how = find_column(header, ids, title_regex)
    if col is None:
        raise ValueError(f"series {ids} / /{title_regex}/ not found")
    obs = {}
    for row in data:
        if col >= len(row) or not row[col].strip():
            continue
        try:
            value = float(row[col].replace(",", ""))
        except ValueError:
            continue
        day = parse_date(row[0])
        if day < START:
            continue
        if frequency in ("Monthly", "Quarterly"):
            day = day.replace(day=1)
        obs[day.isoformat()] = value
    if not obs:
        raise ValueError(f"series {ids}: column found but no numbers")
    return obs, how


def collect(store, fetch=http_get):
    cache, problems, notes = {}, [], []
    added = revised = 0
    for table, ids, regex, series_id, name, unit, freq in WANTED:
        try:
            if table not in cache:
                cache[table] = fetch(BASE.format(table=table))
            obs, how = extract(cache[table], ids, regex, freq)
            a, r = store.add_observations(
                {"series_id": series_id, "series_name": name, "metric": "macro", "commodity_key": "",
                 "geography": "Australia", "unit": unit, "frequency": freq, "source_id": "rba"},
                [(d, v, "Actual", "") for d, v in obs.items()])
            added, revised = added + a, revised + r
            if how != "series id":
                notes.append(f"{series_id} matched by {how}")
        except Exception as exc:
            problems.append(f"{series_id}: {exc}")
    if len(problems) == len(WANTED):
        raise RuntimeError("; ".join(problems)[:900])
    return added, revised, problems, notes
