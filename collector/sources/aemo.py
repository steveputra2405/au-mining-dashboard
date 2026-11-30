"""AEMO aggregated price and demand files (National Electricity Market, 5-minute data).

Stored as one daily average spot price per region. The NEM does not cover Western
Australia or the Northern Territory.
"""
from __future__ import annotations

import csv
import datetime as dt
import io

from common import http_get

URL = "https://aemo.com.au/aemo/data/nem/priceanddemand/PRICE_AND_DEMAND_{ym}_{region}.csv"
REGIONS = {"NSW1": "New South Wales", "QLD1": "Queensland", "SA1": "South Australia",
           "TAS1": "Tasmania", "VIC1": "Victoria"}
BACKFILL_FROM = (2021, 1)
MIN_INTERVALS = {"5min": 280, "30min": 46}  # a day with fewer is partial and skipped


def months(start, end):
    y, m = start
    while (y, m) <= end:
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def daily_average(blob: bytes) -> dict:
    reader = csv.DictReader(io.StringIO(blob.decode("utf-8-sig")))
    if not {"SETTLEMENTDATE", "RRP"} <= set(reader.fieldnames or []):
        raise ValueError(f"unexpected AEMO header {reader.fieldnames}")
    stamps = []
    for row in reader:
        t = dt.datetime.strptime(row["SETTLEMENTDATE"], "%Y/%m/%d %H:%M:%S")
        stamps.append((t, float(row["RRP"])))
    if not stamps:
        return {}
    stamps.sort()
    step = min((b[0] - a[0] for a, b in zip(stamps, stamps[1:]) if b[0] > a[0]),
               default=dt.timedelta(minutes=5))
    need = MIN_INTERVALS["5min" if step <= dt.timedelta(minutes=5) else "30min"]
    days = {}
    for t, price in stamps:
        # timestamps mark the END of an interval: 00:00 belongs to the day before
        days.setdefault((t - dt.timedelta(minutes=1)).date(), []).append(price)
    return {d.isoformat(): sum(v) / len(v) for d, v in days.items() if len(v) >= need}


def collect(store, fetch=http_get, today=None):
    today = today or dt.date.today()
    prev = today.replace(day=1) - dt.timedelta(days=1)
    always = {(today.year, today.month), (prev.year, prev.month)}
    stored = {}
    for r in store.rows("fact_series"):
        if r["series_id"].startswith("aemo_"):
            k = (r["series_id"], r["date"][:7])
            stored[k] = stored.get(k, 0) + 1
    have = {k for k, days in stored.items() if days >= 27}  # part-filled months are refetched
    added = revised = ok = 0
    problems = []
    for region, name in REGIONS.items():
        series_id = f"aemo_rrp_{region.lower()}"
        obs, failures = {}, 0
        for y, m in months(BACKFILL_FROM, (today.year, today.month)):
            if (y, m) not in always and (series_id, f"{y}-{m:02d}") in have:
                continue
            try:
                obs.update(daily_average(fetch(URL.format(ym=f"{y}{m:02d}", region=region))))
                ok += 1
                failures = 0
            except FileNotFoundError:
                if (y, m) != (today.year, today.month):
                    problems.append(f"{region} {y}-{m:02d}: file missing")
            except Exception as exc:
                problems.append(f"{region} {y}-{m:02d}: {exc}")
                failures += 1
                if failures >= 3:  # the site is refusing us; stop hammering it
                    break
        if obs:
            a, r = store.add_observations(
                {"series_id": series_id, "series_name": f"Wholesale electricity price, {name}",
                 "metric": "electricity", "commodity_key": "", "geography": name,
                 "unit": "A$/MWh", "frequency": "Daily", "source_id": "aemo",
                 "data_note": "Simple average of interval spot prices (not demand weighted)."},
                [(d, v, "Actual", "") for d, v in obs.items()])
            added, revised = added + a, revised + r
        if not ok and failures >= 3:  # nothing has worked: skip the other regions
            break
    if not ok:
        raise RuntimeError("; ".join(problems[:5]) or "no AEMO files downloaded")
    return added, revised, problems[:10], []
