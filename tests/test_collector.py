"""Tests run on SAMPLE inputs that imitate each source's layout (no network).

They prove the logic (parsing, de-duplication, history, failure handling). They do NOT
prove the live files still look like the samples: the first real run does that.
"""
import csv
import datetime as dt
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "collector"))

import openpyxl  # noqa: E402

import run  # noqa: E402
import seed  # noqa: E402
from common import Store, fmt_value  # noqa: E402
from sources import abs_api, aemo, disr_projects, disr_req, ga_mines, rba, usgs, worldbank  # noqa: E402


def xlsx(sheets):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def rba_csv(sid, title, rows):
    lines = ["F11 EXCHANGE RATES", f"Title,{title}", "Units,x", f"Series ID,{sid}"]
    return ("\n".join(lines + [f"{d},{v}" for d, v in rows]) + "\n").encode()


def obs(series_id="s1"):
    return {"series_id": series_id, "series_name": "n", "metric": "macro", "source_id": "rba"}


class TempDir(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)


class StoreTests(TempDir):
    def test_rerun_adds_no_duplicates_and_keeps_history(self):
        s = Store(self.dir)
        s.add_observations(obs(), [("2026-01-01", 1.5, "Actual", ""), ("2026-02-01", 2, "Actual", "")])
        s.save()
        s = Store(self.dir)
        # the source now returns only the newest month plus one new one
        self.assertEqual(s.add_observations(obs(), [("2026-02-01", 2.0, "Actual", ""),
                                                    ("2026-03-01", 3, "Actual", "")]), (1, 0))
        s.save()
        self.assertEqual(len(Store(self.dir).rows("fact_series")), 3)

    def test_revision_is_recorded(self):
        s = Store(self.dir)
        s.add_observations(obs(), [("2026-01-01", 1, "Actual", "")])
        self.assertEqual(s.add_observations(obs(), [("2026-01-01", 1.1, "Actual", "")]), (0, 1))
        rev = [r for r in s.rows("revisions") if r["column"] == "value"][0]
        self.assertEqual((rev["old_value"], rev["new_value"]), ("1", "1.1"))

    def test_new_vintage_is_kept_beside_old_and_flagged_latest(self):
        s = Store(self.dir)
        s.add_observations(obs(), [("2027-06-30", 10, "Forecast", "2026-09")])
        s.add_observations(obs(), [("2027-06-30", 12, "Forecast", "2026-12")])
        s.save()
        flags = {r["vintage"]: r["is_latest"] for r in Store(self.dir).rows("fact_series")}
        self.assertEqual(flags, {"2026-09": "0", "2026-12": "1"})

    def test_bad_numbers_and_dates_are_rejected(self):
        with self.assertRaises(ValueError):
            fmt_value("nan")
        with self.assertRaises(ValueError):
            Store(self.dir).add_observations(obs(), [("2026-13-01", 1, "Actual", "")])


class SeedTests(unittest.TestCase):
    def values(self, series_id):
        return next(r[8] for r in seed.rows if r[0] == series_id)

    def test_deflator_is_identical_across_commodities(self):
        """real / nominal must be the same ratio in a given year for every commodity."""
        for year in seed.FY:
            ratios = []
            for k in ("iron_ore", "met_coal", "thermal_coal", "gold"):
                real = self.values(f"disr_au_export_value_real_{k}")[year][0]
                nominal = self.values(f"disr_au_export_value_{k}")[year][0]
                ratios.append(real / nominal)
            self.assertLess(max(ratios) - min(ratios), 0.0001, f"{year}: {ratios}")

    def test_trade_parts_do_not_exceed_world_total(self):
        for word, key in (("imports", "iron_ore"), ("exports", "iron_ore"), ("imports", "met_coal"),
                          ("imports", "thermal_coal"), ("exports", "thermal_coal")):
            total = self.values(f"disr_world_trade_{key}")
            for year, (world, _) in total.items():
                part = sum(r[8][year][0] for r in seed.rows if r[0].startswith(f"disr_{word}_{key}_"))
                self.assertLessEqual(part, world, f"{word} {key} {year}")


class ParserTests(unittest.TestCase):
    def test_rba(self):
        blob = rba_csv("FXRTWI,FXRUSD", "Trade-weighted Index,A$1=USD",
                       [("30-Sep-2026", "65,0.69"), ("31-Oct-2026", "65,0.70"), ("30-Nov-2026", "65,")])
        got, how = rba.extract(blob, ["FXRUSD"], r"^A\$1=USD", "Monthly")
        self.assertEqual(got, {"2026-09-01": 0.69, "2026-10-01": 0.70})
        self.assertEqual(how, "series id")
        _, how = rba.extract(blob, ["NOPE"], r"^A\$1=USD", "Monthly")
        self.assertIn("title", how)
        with self.assertRaises(ValueError):
            rba.extract(b"<html>blocked</html>", ["FXRUSD"], "x", "Monthly")

    def test_worldbank(self):
        blob = xlsx({"Monthly Prices": [
            ["World Bank Commodity Price Data"], [], [],
            [None, "Coal, Australian", "Iron ore, cfr spot", "Gold", "Copper", "Nickel", "Aluminum"],
            [None, "($/mt)", "($/dmtu)", "($/troy oz)", "($/mt)", "($/mt)", "($/mt)"],
            ["2009M12", 1, 1, 1, 1, 1, 1], ["2026M10", 120.5, "..", 4100, 11000, 16000, 3000]]})
        got = worldbank.parse_workbook(blob)
        self.assertEqual(got["gold"]["obs"], {"2026-10-01": 4100})
        self.assertEqual(got["iron ore, cfr spot"]["obs"], {})

    def test_abs_trade_totals_are_not_double_counted(self):
        head = ("DATAFLOW,COMMODITY_SITC: Commodity,COUNTRY_DEST: Country,STATE_ORIGIN: State,"
                "FREQ: Frequency,TIME_PERIOD: Time,OBS_VALUE,UNIT_MULT: Unit multiplier")
        lines = [head]
        for country, state, value in [("CHIN: China", "5: Western Australia", 10), ("CHIN: China", "TOT: Total", 10),
                                      ("TOT: Total", "5: Western Australia", 10), ("TOT: Total", "TOT: Total", 10)]:
            lines.append(f"x,281: Iron ore,{country},{state},M: Monthly,2026-09,{value},3: Thousands")
        by_country, by_state = abs_api.summarise_trade(abs_api.read_sdmx_csv("\n".join(lines).encode()))
        self.assertEqual(by_country, {("2026-09-01", "281", "China"): 10000})
        self.assertEqual(by_state, {("2026-09-01", "281", "Western Australia"): 10000})

    def test_abs_scale_check_rejects_wrong_units(self):
        months = [f"2025-{m:02d}-01" for m in range(1, 13)]
        abs_api.check_scale({(d, "281", "China"): 9e9 for d in months})  # about A$108bn: accepted
        with self.assertRaises(RuntimeError):
            abs_api.check_scale({(d, "281", "China"): 9e6 for d in months})  # thousands not applied

    def test_disr_future_periods_are_never_actual(self):
        got = disr_req.tidy({"1999-06-30": (1, "Actual"), "2026-06-30": (2, "Actual"),
                             "2027-06-30": (3, "Actual"), "2031-06-30": (4, "Projection")}, "2026-09")
        self.assertEqual(got, {"2026-06-30": (2, "Actual"), "2027-06-30": (3, "Forecast"),
                               "2031-06-30": (4, "Projection")})

    def test_abs_capex_picks_actual_current_price(self):
        head = "MEASURE: Measure,INDUSTRY: Industry,PRICE: Price,TSEST: Type,TIME_PERIOD: Time,OBS_VALUE"
        lines = [head,
                 "1: Actual,B: Mining,C: Current price,20: Seasonally Adjusted,2026-Q2,100",
                 "9: Expected,B: Mining,C: Current price,10: Original,2026-Q2,999",
                 "1: Actual,C: Manufacturing,C: Current price,20: Seasonally Adjusted,2026-Q2,5"]
        _, got = abs_api.pick_capex(abs_api.read_sdmx_csv("\n".join(lines).encode()))
        self.assertEqual(got, {"2026-06-01": 100})

    def test_aemo_interval_end_and_partial_days(self):
        lines = ["REGION,SETTLEMENTDATE,TOTALDEMAND,RRP,PERIODTYPE"]
        t = dt.datetime(2026, 10, 1, 0, 5)
        for _ in range(288 + 10):  # one full day, then a partial one
            lines.append(f"NSW1,{t:%Y/%m/%d %H:%M:%S},7000,100,TRADE")
            t += dt.timedelta(minutes=5)
        self.assertEqual(aemo.daily_average("\n".join(lines).encode()), {"2026-10-01": 100})

    def test_usgs(self):
        text = ("SOURCE,COMMODITY,COUNTRY,TYPE,UNIT_MEAS,PROD_2024,PROD_EST_ 2025,RESERVES_2025\n"
                "x,Lithium,Australia,Mine production,metric tons,\"1,000\",1200,W\n"
                "x,Tin,Australia,Mine,t,1,1,1\n")
        got = usgs.parse_world_csv(text.encode(), 2026)
        self.assertEqual([(r["year"], r["value"], r["data_type"]) for r in got],
                         [(2024, 1000, "Actual"), (2025, 1200, "Estimate")])

    def test_projects(self):
        blob = xlsx({"Projects": [["List"], ["Project name", "Company", "State", "Commodity", "Status", "Cost A$m"],
                                  ["Alpha", "Co", "WA", "Lithium", "Committed", "500"], [None] * 6]})
        got = disr_projects.parse(blob, "2025")
        self.assertEqual((got[0]["project"], got[0]["mine_key"], len(got)), ("Alpha", "lithium", 1))

    def test_disr_maps_only_rows_that_match_published_figures(self):
        years = ["2022–23", "2023–24", "2024–25", "2025–26"]
        blob = xlsx({"Iron ore": [
            ["Table 1: iron ore"], ["", "unit", *years],
            ["Exports volume", "Mt", 880, 895, 900.2, 944.1],
            ["Exports volume (other basis)", "Mt", 1, 2, 3, 4]]})
        mapped, unmatched = disr_req.map_series(disr_req.extract_cells(blob))
        found = {m["series_id"]: s for m, s, _ in mapped}
        self.assertEqual(set(found), {"disr_au_export_volume_iron_ore"})
        self.assertEqual(found["disr_au_export_volume_iron_ore"]["2023-06-30"][0], 880)
        self.assertIn("disr_au_production_iron_ore", unmatched)


class GaAndRunTests(TempDir):
    @staticmethod
    def ga(mines):
        def fetch(url, **kw):
            return json.dumps({"features": [{"attributes": {
                "objectid": i, "name": n, "state": "WA", "status": s, "commodity_group": "Nickel",
                "latitude": -30, "longitude": 120}} for i, (n, s) in enumerate(mines)]}).encode()
        return fetch

    def test_mine_status_changes_and_truncation_guard(self):
        base = [(f"M{i}", "Operating") for i in range(10)]
        s = Store(self.dir)
        ga_mines.collect(s, self.ga(base))
        self.assertEqual(s.rows("mine_changes"), [])
        ga_mines.collect(s, self.ga([("M0", "Care and maintenance")] + base[1:]))
        self.assertEqual(s.rows("mine_changes")[0]["new_status"], "Care and maintenance")
        with self.assertRaises(RuntimeError):
            ga_mines.collect(s, self.ga(base[:2]))

    def test_failed_source_keeps_old_data_and_is_flagged(self):
        def good(store):
            return (*store.add_observations(obs("rba_x"), [("2026-01-01", 1, "Actual", "")]), [], [])

        def bad(store):
            store.add_observations(obs("rba_x"), [("2026-02-01", 9, "Actual", "")])
            raise RuntimeError("site down")

        settings = {"enabled": {}}
        self.assertEqual(run.run(self.dir, settings=settings, collectors={"rba": good}), 0)
        self.assertEqual(run.run(self.dir, settings=settings, collectors={"rba": bad}), 1)
        s = Store(self.dir)
        status = s.tables["source_status"][("rba",)]
        self.assertEqual(status["status"], "FAILED")
        self.assertTrue(status["last_success_utc"])
        self.assertEqual([r["date"] for r in s.rows("fact_series") if r["series_id"] == "rba_x"], ["2026-01-01"])

    def test_seed_only_writes_every_table(self):
        run.run(self.dir, seed_only=True, settings={"enabled": {}}, collectors={"disr_req": None})
        for name in ("fact_series", "dim_series", "dim_commodity", "dim_source", "gaps", "source_status",
                     "mines", "fact_trade_country", "projects"):
            with open(os.path.join(self.dir, f"{name}.csv"), encoding="utf-8") as fh:
                self.assertTrue(next(csv.reader(fh)))


if __name__ == "__main__":
    unittest.main()
