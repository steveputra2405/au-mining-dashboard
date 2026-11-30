"""ABS Data API: merchandise exports (MERCH_EXP) and private capital expenditure (CAPEX).

MERCH_EXP dimensions (checked 30 Nov 2026):
    COMMODITY_SITC . COUNTRY_DEST . STATE_ORIGIN . FREQ
ABS does not split thermal from metallurgical coal at this level (SITC 321 = all coal)
and has no separate lithium code.
"""
from __future__ import annotations

import csv
import io
import re

from common import fmt_value, http_get

BASE = "https://data.api.abs.gov.au/rest/data/"
SITC = {  # code: trade_key
    "281": "iron_ore", "321": "coal", "971": "gold", "283": "copper", "682": "copper",
    "285": "bauxite_alumina", "284": "nickel", "683": "nickel",
}
START = "2016-01"


def read_sdmx_csv(blob: bytes):
    """ABS 'csvfilewithlabels' puts codes and labels either in one cell ('281: Iron ore')
    or in paired columns. Return rows as {DIMENSION_ID: (code, label)}."""
    rows = list(csv.reader(io.StringIO(blob.decode("utf-8-sig"))))
    if len(rows) < 2:
        raise ValueError("empty CSV from ABS")
    head = rows[0]
    ids = [h.split(":")[0].strip() for h in head]
    out = []
    for row in rows[1:]:
        rec, i = {}, 0
        while i < len(head):
            name, cell = ids[i], row[i] if i < len(row) else ""
            paired = (i + 1 < len(head) and head[i].isupper() and not head[i + 1].isupper()
                      and ":" not in head[i + 1] and name not in ("TIME_PERIOD", "OBS_VALUE"))
            if paired:
                rec[name] = (cell.strip(), row[i + 1].strip() if i + 1 < len(row) else "")
                i += 2
                continue
            code, sep, label = cell.partition(": ")
            rec[name] = (code.strip(), label.strip() if sep else code.strip())
            i += 1
        out.append(rec)
    return out


def _value(rec):
    text = rec.get("OBS_VALUE", ("", ""))[0]
    if text == "":
        return None
    value = float(text)
    mult = rec.get("UNIT_MULT", ("0", ""))[0] or "0"
    return value * (10 ** int(float(mult)))


def _is_total(pair):
    code, label = pair
    return code.upper() in ("TOT", "TOTAL") or bool(re.match(r"^(total|all )", label.strip(), re.I))


def summarise_trade(records):
    """Collapse the commodity x country x state cube into two tables without double counting."""
    data = []
    for r in records:
        try:
            sitc = r["COMMODITY_SITC"][0]
            value = _value(r)
            period = r["TIME_PERIOD"][0]
        except KeyError as exc:
            raise ValueError(f"unexpected ABS columns, missing {exc}") from None
        if sitc in SITC and value is not None and re.match(r"^\d{4}-\d{2}$", period):
            data.append((f"{period}-01", sitc, r["COUNTRY_DEST"], r["STATE_ORIGIN"], value))
    has_state_total = any(_is_total(s) for _, _, _, s, _ in data)
    has_country_total = any(_is_total(c) for _, _, c, _, _ in data)
    by_country, by_state = {}, {}
    for date, sitc, country, state, value in data:
        if not _is_total(country) and (_is_total(state) if has_state_total else True):
            k = (date, sitc, country[1])
            by_country[k] = by_country.get(k, 0) + value
        if not _is_total(state) and (_is_total(country) if has_country_total else True):
            k = (date, sitc, state[1])
            by_state[k] = by_state.get(k, 0) + value
    return by_country, by_state


def check_scale(by_country):
    """Refuse to store data if the units look wrong: Australia's yearly iron ore exports
    are of the order of A$100 billion, so anything outside A$20bn to A$1,000bn is suspect."""
    months = sorted({d for d, s, _ in by_country if s == "281"})[-12:]
    if len(months) < 12:
        return
    total = sum(v for (d, s, _), v in by_country.items() if s == "281" and d in months)
    if not 2e10 <= total <= 1e12:
        raise RuntimeError(f"unit scale check failed: 12-month iron ore exports = A${total:,.0f}. "
                           "Nothing stored; check UNIT_MULT in the ABS response.")


def collect_trade(store, fetch=http_get):
    key = "+".join(SITC) + "...M"
    url = f"{BASE}ABS,MERCH_EXP,1.1.0/{key}?startPeriod={START}&format=csvfilewithlabels"
    by_country, by_state = summarise_trade(read_sdmx_csv(fetch(url, timeout=600)))
    if not by_country:
        raise RuntimeError("ABS returned no usable export rows")
    check_scale(by_country)
    added = revised = 0
    for table, column, data in (("fact_trade_country", "country", by_country),
                                ("fact_trade_state", "state", by_state)):
        a, r = store.upsert(table, [
            {"date": d, "trade_key": SITC[s], "sitc": s, column: name,
             "value_aud": fmt_value(v), "retrieved_at": store.run_time}
            for (d, s, name), v in data.items()])
        added, revised = added + a, revised + r
    missing = sorted(set(SITC) - {s for _, s, _ in by_country})
    problems = [f"no rows for SITC {', '.join(missing)}"] if missing else []
    return added, revised, problems, []


def pick_capex(records):
    """Choose one Mining-industry series: actual, current price, seasonally adjusted, total."""
    groups = {}
    for r in records:
        labels = [v[1] for k, v in r.items() if k not in ("TIME_PERIOD", "OBS_VALUE", "DATAFLOW", "OBS_STATUS", "OBS_COMMENT")]
        if not any(l.strip().lower() == "mining" for l in labels):
            continue
        sig = tuple(sorted((k, v[1]) for k, v in r.items()
                           if k not in ("TIME_PERIOD", "OBS_VALUE", "OBS_STATUS", "OBS_COMMENT", "DATAFLOW")))
        value, period = _value(r), r["TIME_PERIOD"][0]
        m = re.match(r"^(\d{4})-Q([1-4])$", period)
        if value is None or not m:
            continue
        groups.setdefault(sig, {})[f"{m.group(1)}-{int(m.group(2)) * 3:02d}-01"] = value
    if not groups:
        raise ValueError("no quarterly 'Mining' series found in CAPEX")

    def score(sig):
        text = " | ".join(v for _, v in sig).lower()
        rules = [("actual", 8), ("current", 4), ("seasonally adjusted", 3), ("original", 1),
                 ("total", 2), ("australia", 2)]
        penalty = 10 if re.search(r"expect|chain volume|percentage|change", text) else 0
        return sum(w for word, w in rules if word in text) - penalty

    best = max(sorted(groups), key=lambda s: (score(s), len(groups[s])))
    return " | ".join(v for _, v in best), groups[best]


def collect_capex(store, fetch=http_get):
    url = f"{BASE}ABS,CAPEX/all?startPeriod=2016-Q1&format=csvfilewithlabels"
    description, obs = pick_capex(read_sdmx_csv(fetch(url, timeout=600)))
    unit = "A$" if max(obs.values()) > 1e7 else "A$ m"
    a, r = store.add_observations(
        {"series_id": "abs_capex_mining", "series_name": "Mining private new capital expenditure",
         "metric": "capex", "commodity_key": "", "geography": "Australia", "unit": unit,
         "frequency": "Quarterly", "source_id": "abs_capex", "data_note": description[:300]},
        [(d, v, "Actual", "") for d, v in obs.items()])
    return a, r, [], [f"series chosen: {description[:200]}"]
