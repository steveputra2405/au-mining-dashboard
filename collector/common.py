"""Shared storage, de-duplication and download helpers.

Rules the whole collector follows:
  * Rows are never deleted. If a source drops history, the old rows stay.
  * Every table has a primary key, so running twice never duplicates a row.
  * A changed value overwrites the row AND is recorded in revisions.csv.
  * A failed source keeps its previous data and is marked FAILED.
"""
from __future__ import annotations

import csv
import datetime as dt
import os
import tempfile
import time

TABLES = {
    # name: (columns, primary key)
    "fact_series": (["series_id", "date", "value", "data_type", "vintage", "is_latest", "retrieved_at"],
                    ["series_id", "date", "vintage"]),
    "dim_series": (["series_id", "series_name", "metric", "commodity_key", "geography", "unit",
                    "frequency", "source_id", "benchmark", "data_note"], ["series_id"]),
    "fact_trade_country": (["date", "trade_key", "sitc", "country", "value_aud", "retrieved_at"],
                           ["date", "sitc", "country"]),
    "fact_trade_state": (["date", "trade_key", "sitc", "state", "value_aud", "retrieved_at"],
                         ["date", "sitc", "state"]),
    "mines": (["mine_id", "name", "state", "latitude", "longitude", "status", "commodity_group",
               "mine_key", "first_seen", "last_seen", "in_latest"], ["mine_id"]),
    "mine_changes": (["detected_date", "mine_id", "name", "state", "commodity_group", "mine_key",
                      "change", "old_status", "new_status"], ["detected_date", "mine_id", "change"]),
    "projects": (["vintage", "project_id", "project", "company", "state", "commodity", "status",
                  "estimated_cost", "start", "mine_key"], ["vintage", "project_id"]),
    "source_status": (["source_id", "last_attempt_utc", "last_success_utc", "status",
                       "latest_observation", "rows_total", "rows_added", "rows_revised", "message"],
                      ["source_id"]),
    "run_log": (["run_utc", "source_id", "status", "rows_added", "rows_revised", "message"],
                ["run_utc", "source_id"]),
    "revisions": (["detected_at", "table", "key", "column", "old_value", "new_value"],
                  ["detected_at", "table", "key", "column"]),
}

# Columns that change on every fetch and must not count as a "revision".
_VOLATILE = {"retrieved_at", "first_seen", "last_seen", "is_latest"}
USER_AGENT = "au-mining-dashboard/1.0 (research data collector; runs once daily)"


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def http_get(url: str, *, retries: int = 3, timeout: int = 120, params=None) -> bytes:
    """Download a URL. Raises on any non-200 so a bad page is never parsed as data."""
    import requests

    last = None
    for attempt in range(retries):
        try:
            r = requests.get(url, params=params, timeout=timeout,
                             headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
            if r.status_code == 404:
                raise FileNotFoundError(f"404 Not Found: {url}")
            r.raise_for_status()
            if not r.content:
                raise ValueError(f"empty response: {url}")
            return r.content
        except FileNotFoundError:
            raise
        except Exception as exc:  # network errors are retried
            last = exc
            if attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"download failed after {retries} tries: {url} ({last})")


def fmt_value(v) -> str:
    """Stable text form for numbers so unchanged values do not look revised."""
    if v is None or v == "":
        return ""
    f = float(v)
    if f != f or f in (float("inf"), float("-inf")):
        raise ValueError(f"not a finite number: {v}")
    text = f"{f:.6f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


class Store:
    """CSV-backed tables with upsert semantics."""

    def __init__(self, data_dir: str):
        self.dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self.tables: dict[str, dict[tuple, dict]] = {}
        self.run_time = utc_now()
        for name in TABLES:
            self.tables[name] = self._read(name)

    def path(self, name: str) -> str:
        return os.path.join(self.dir, f"{name}.csv")

    def _key(self, name: str, row: dict) -> tuple:
        return tuple(str(row.get(c, "")) for c in TABLES[name][1])

    def _read(self, name: str) -> dict:
        out = {}
        if os.path.exists(self.path(name)):
            with open(self.path(name), newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    out[self._key(name, row)] = row
        return out

    def rows(self, name: str) -> list[dict]:
        return list(self.tables[name].values())

    def upsert(self, name: str, rows, *, track_revisions: bool = True) -> tuple[int, int]:
        cols, _ = TABLES[name]
        table = self.tables[name]
        added = revised = 0
        for raw in rows:
            row = {c: str(raw.get(c, "") if raw.get(c, "") is not None else "") for c in cols}
            key = self._key(name, row)
            old = table.get(key)
            if old is None:
                table[key] = row
                added += 1
                continue
            changed = [c for c in cols if c not in _VOLATILE and old.get(c, "") != row[c]]
            if not changed:
                if "last_seen" in cols:
                    old["last_seen"] = row["last_seen"]
                    old["in_latest"] = row.get("in_latest", old.get("in_latest", ""))
                continue
            revised += 1
            if track_revisions and name != "revisions":
                for c in changed:
                    rev = {"detected_at": self.run_time, "table": name, "key": "|".join(key),
                           "column": c, "old_value": old.get(c, ""), "new_value": row[c]}
                    self.tables["revisions"][self._key("revisions", rev)] = rev
            if "first_seen" in cols:
                row["first_seen"] = old.get("first_seen") or row["first_seen"]
            table[key] = row
        return added, revised

    def add_observations(self, series_meta: dict, observations) -> tuple[int, int]:
        """series_meta: dim_series row. observations: iterable of (date, value, data_type, vintage)."""
        meta = dict(series_meta)
        meta.setdefault("data_note", "")
        meta.setdefault("benchmark", "")
        self.upsert("dim_series", [meta], track_revisions=False)
        rows = []
        for date, value, data_type, vintage in observations:
            dt.date.fromisoformat(date)  # fail loudly on a bad date
            rows.append({"series_id": meta["series_id"], "date": date, "value": fmt_value(value),
                         "data_type": data_type, "vintage": vintage, "is_latest": "1",
                         "retrieved_at": self.run_time})
        return self.upsert("fact_series", rows)

    def _flag_latest(self) -> None:
        newest: dict[tuple, str] = {}
        for r in self.tables["fact_series"].values():
            k = (r["series_id"], r["date"])
            newest[k] = max(newest.get(k, ""), r["vintage"])
        for r in self.tables["fact_series"].values():
            r["is_latest"] = "1" if r["vintage"] == newest[(r["series_id"], r["date"])] else "0"

    def save(self) -> None:
        self._flag_latest()
        log = sorted(self.tables["run_log"].items())[-3000:]
        self.tables["run_log"] = dict(log)
        for name, (cols, _) in TABLES.items():
            fd, tmp = tempfile.mkstemp(dir=self.dir, suffix=".tmp")
            with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
                w.writeheader()
                for key in sorted(self.tables[name]):
                    w.writerow(self.tables[name][key])
            os.chmod(tmp, 0o644)
            os.replace(tmp, self.path(name))
