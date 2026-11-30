#!/usr/bin/env python3
"""Generate the Power BI Project (PBIP): TMDL semantic model + report.

Edit the definitions here and re-run:  python tools/build_powerbi.py
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "powerbi")
NAME = "AustralianMiningDashboard"
DEFAULT_ROOT = "https://raw.githubusercontent.com/YOUR-GITHUB-NAME/au-mining-dashboard/main/data/"

# =====================================================================  MODEL
T, N, I, D, DT = "string", "double", "int64", "date", "datetime"
M_TYPE = {T: "type text", N: "type number", I: "Int64.Type", D: "type date", DT: "type text"}

TABLES = {
    "dim_commodity": [("commodity_key", T), ("commodity", T), ("sort_order", I), ("trade_key", T), ("mine_key", T),
                      ("benchmark", T), ("price_unit", T), ("monthly_series_id", T), ("limitation", T)],
    "dim_source": [("source_id", T), ("source_name", T), ("publisher", T), ("url", T), ("licence", T),
                   ("expected_frequency", T)],
    "dim_series": [("series_id", T), ("series_name", T), ("metric", T), ("commodity_key", T), ("geography", T),
                   ("unit", T), ("frequency", T), ("source_id", T), ("benchmark", T), ("data_note", T)],
    "fact_series": [("series_id", T), ("date", D), ("value", N), ("data_type", T), ("vintage", T),
                    ("is_latest", I), ("retrieved_at", T)],
    "fact_trade_country": [("date", D), ("trade_key", T), ("sitc", T), ("country", T), ("value_aud", N),
                           ("retrieved_at", T)],
    "fact_trade_state": [("date", D), ("trade_key", T), ("sitc", T), ("state", T), ("value_aud", N),
                         ("retrieved_at", T)],
    "mines": [("mine_id", T), ("name", T), ("state", T), ("latitude", N), ("longitude", N), ("status", T),
              ("commodity_group", T), ("mine_key", T), ("first_seen", D), ("last_seen", D), ("in_latest", I)],
    "mine_changes": [("detected_date", D), ("mine_id", T), ("name", T), ("state", T), ("commodity_group", T),
                     ("mine_key", T), ("change", T), ("old_status", T), ("new_status", T)],
    "projects": [("vintage", T), ("project_id", T), ("project", T), ("company", T), ("state", T),
                 ("commodity", T), ("status", T), ("estimated_cost", T), ("start", T), ("mine_key", T)],
    "source_status": [("source_id", T), ("last_attempt_utc", DT), ("last_success_utc", DT), ("status", T),
                      ("latest_observation", T), ("rows_total", I), ("rows_added", I), ("rows_revised", I),
                      ("message", T)],
    "run_log": [("run_utc", DT), ("source_id", T), ("status", T), ("rows_added", I), ("rows_revised", I),
                ("message", T)],
    "gaps": [("commodity", T), ("indicator", T), ("reason", T), ("substitute", T)],
}

RELATIONSHIPS = [
    ("fact_series.series_id", "dim_series.series_id"),
    ("fact_series.date", "dim_date.Date"),
    ("dim_series.commodity_key", "dim_commodity.commodity_key"),
    ("dim_series.source_id", "dim_source.source_id"),
    ("fact_trade_country.date", "dim_date.Date"),
    ("fact_trade_state.date", "dim_date.Date"),
    ("source_status.source_id", "dim_source.source_id"),
    ("usgs_product.commodity_key", "dim_commodity.commodity_key"),
]

DATE_M = '''let
    Start = #date(2000, 1, 1),
    Stop = #date(2032, 12, 31),
    Days = List.Dates(Start, Duration.Days(Stop - Start) + 1, #duration(1, 0, 0, 0)),
    AsTable = Table.FromList(Days, Splitter.SplitByNothing(), {"Date"}),
    Typed = Table.TransformColumnTypes(AsTable, {{"Date", type date}}),
    Y = Table.AddColumn(Typed, "Year", each Date.Year([Date]), Int64.Type),
    YM = Table.AddColumn(Y, "YearMonth", each Date.ToText([Date], [Format = "yyyy-MM", Culture = "en-US"]), type text),
    YQ = Table.AddColumn(YM, "YearQuarter", each Text.From(Date.Year([Date])) & "-Q" & Text.From(Date.QuarterOfYear([Date])), type text),
    FY = Table.AddColumn(YQ, "FinancialYear", each let s = if Date.Month([Date]) >= 7 then Date.Year([Date]) else Date.Year([Date]) - 1 in Text.From(s) & "-" & Text.End(Text.From(s + 1), 2), type text)
in
    FY'''


def m_source(table):
    cols = TABLES[table]
    types = ", ".join(f'{{"{c}", {M_TYPE[t]}}}' for c, t in cols)
    lines = [
        "let",
        f'    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "{table}.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
        "    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),",
        f'    Typed = Table.TransformColumnTypes(Promoted, {{{types}}}, "en-US")',
    ]
    last = "Typed"
    stamps = [c for c, t in cols if t == DT]
    if stamps:
        lines[-1] += ","
        convert = ", ".join(
            f'{{"{c}", each if _ = null or _ = "" then null else DateTime.FromText(Text.Replace(Text.Start(_, 19), "T", " "), [Culture = "en-US"]), type nullable datetime}}'
            for c in stamps)
        lines.append(f"    Stamped = Table.TransformColumns(Typed, {{{convert}}})")
        last = "Stamped"
    return "\n".join(lines + ["in", f"    {last}"])


# ------------------------------------------------------------------  MEASURES
PCT, NUM, NUM0, NUM4, DATE_F = "0.0%;-0.0%;0.0%", "#,##0.00", "#,##0", "0.0000", "d mmm yyyy"
MEASURES = []  # (name, dax, format, folder)


def measure(name, dax, fmt="", folder=""):
    MEASURES.append((name, dax.strip("\n"), fmt, folder))


ACT = 'fact_series[data_type] IN {"Actual", "Estimate"}'
CUR = "fact_series[is_latest] = 1"

# --- core time series logic
measure("Series Value", f"IF(HASONEVALUE(dim_series[series_id]), CALCULATE(AVERAGE(fact_series[value]), {CUR}))", NUM, "Core")
measure("Latest Date", f"CALCULATE(MAX(fact_series[date]), {ACT}, {CUR})", DATE_F, "Core")
measure("Latest Value", """
VAR d = [Latest Date]
RETURN
    IF(NOT ISBLANK(d) && HASONEVALUE(dim_series[series_id]), CALCULATE([Series Value], dim_date[Date] = d))""", NUM, "Core")
for name, months, window in (("Value 12M Earlier", 12, 2), ("Value Prior Period", 1, 2)):
    measure(name, f"""
VAR d = [Latest Date]
VAR target = IF(NOT ISBLANK(d), EDATE(d, -{months}))
VAR floorDate = IF(NOT ISBLANK(d), EDATE(d, -{months + window}))
VAR p =
    CALCULATE(MAX(fact_series[date]), REMOVEFILTERS(dim_date),
        fact_series[date] <= target, fact_series[date] > floorDate, {CUR})
RETURN
    IF(NOT ISBLANK(d) && NOT ISBLANK(p), CALCULATE([Series Value], REMOVEFILTERS(dim_date), fact_series[date] = p))""", NUM, "Core")
measure("YoY %", """
VAR cur = [Latest Value]
VAR prev = [Value 12M Earlier]
RETURN IF(NOT ISBLANK(cur) && NOT ISBLANK(prev), DIVIDE(cur - prev, prev))""", PCT, "Change")
measure("Change vs Prior Period %", """
VAR cur = [Latest Value]
VAR prev = [Value Prior Period]
RETURN IF(NOT ISBLANK(cur) && NOT ISBLANK(prev), DIVIDE(cur - prev, prev))""", PCT, "Change")
measure("YTD %", f"""
VAR d = [Latest Date]
VAR p =
    CALCULATE(MAX(fact_series[date]), REMOVEFILTERS(dim_date),
        fact_series[date] >= DATE(YEAR(d) - 1, 12, 1), fact_series[date] <= DATE(YEAR(d) - 1, 12, 31), {CUR})
VAR base = IF(NOT ISBLANK(p), CALCULATE([Series Value], REMOVEFILTERS(dim_date), fact_series[date] = p))
RETURN IF(NOT ISBLANK(d) && NOT ISBLANK(base), DIVIDE([Latest Value] - base, base))""", PCT, "Change")
measure("CAGR %", f"""
VAR startDate = CALCULATE(MIN(fact_series[date]), {ACT}, {CUR})
VAR endDate = [Latest Date]
VAR nYears = DIVIDE(DATEDIFF(startDate, endDate, MONTH), 12)
VAR a = CALCULATE([Series Value], dim_date[Date] = startDate)
VAR b = [Latest Value]
RETURN IF(nYears >= 1 && a > 0 && b > 0, POWER(b / a, 1 / nYears) - 1)""", PCT, "Change")
measure("Period High", f"IF(HASONEVALUE(dim_series[series_id]), CALCULATE(MAX(fact_series[value]), {ACT}, {CUR}))", NUM, "Change")
measure("Period Low", f"IF(HASONEVALUE(dim_series[series_id]), CALCULATE(MIN(fact_series[value]), {ACT}, {CUR}))", NUM, "Change")
measure("Volatility 12M %", f"""
VAR d = [Latest Date]
VAR startAt = IF(NOT ISBLANK(d), EDATE(d, -13))
VAR obs =
    CALCULATETABLE(
        ADDCOLUMNS(VALUES(fact_series[date]), "@v", CALCULATE(AVERAGE(fact_series[value]))),
        REMOVEFILTERS(dim_date), fact_series[date] > startAt, fact_series[date] <= d, {CUR})
VAR rets =
    ADDCOLUMNS(
        obs,
        "@r",
            VAR thisDate = fact_series[date]
            VAR thisValue = [@v]
            VAR prevValue = MAXX(FILTER(obs, fact_series[date] = EDATE(thisDate, -1)), [@v])
            RETURN IF(prevValue > 0 && thisValue > 0, LN(thisValue / prevValue)))
VAR usable = FILTER(rets, NOT ISBLANK([@r]))
RETURN
    IF(SELECTEDVALUE(dim_series[frequency]) = "Monthly" && COUNTROWS(usable) >= 6,
        STDEVX.S(usable, [@r]) * SQRT(12))""", PCT, "Change")
measure("Price Index (start = 100)", f"""
VAR firstDate = CALCULATE(MIN(fact_series[date]), ALLSELECTED(dim_date), {CUR})
VAR base = CALCULATE([Series Value], dim_date[Date] = firstDate)
VAR cur = [Series Value]
RETURN IF(NOT ISBLANK(cur), DIVIDE(cur, base) * 100)""", "0.0", "Change")
measure("AUD Value", f"""
VAR u = SELECTEDVALUE(dim_series[unit])
VAR fx =
    CALCULATE(AVERAGE(fact_series[value]),
        REMOVEFILTERS(dim_series), REMOVEFILTERS(dim_commodity), REMOVEFILTERS(dim_source),
        dim_series[series_id] = "rba_audusd_m", {CUR})
RETURN IF(LEFT(u, 3) = "US$", DIVIDE([Series Value], fx))""", NUM, "Core")

# --- monthly (World Bank) price measures
for name, base, fmt in [("Monthly Price", "Latest Value", NUM), ("Monthly Price Date", "Latest Date", "mmm yyyy"),
                        ("Monthly Change %", "Change vs Prior Period %", PCT), ("Monthly YoY %", "YoY %", PCT),
                        ("Monthly YTD %", "YTD %", PCT), ("Monthly High", "Period High", NUM),
                        ("Monthly Low", "Period Low", NUM), ("Monthly Volatility %", "Volatility 12M %", PCT)]:
    measure(name, f'CALCULATE([{base}], dim_series[metric] = "price_m")', fmt, "Prices")
measure("Monthly Price in A$", """
VAR d = [Monthly Price Date]
RETURN IF(NOT ISBLANK(d), CALCULATE([AUD Value], dim_series[metric] = "price_m", dim_date[Date] = d))""", NUM, "Prices")
measure("Financial Year Price", 'CALCULATE([Series Value], dim_series[metric] = "price_fy")', NUM0, "Prices")
measure("Calendar Year Price", 'CALCULATE([Series Value], dim_series[metric] = "price_cy")', NUM0, "Prices")
measure("Headline Price", """
VAR m = [Monthly Price]
RETURN
    IF(HASONEVALUE(dim_commodity[commodity]),
        IF(ISBLANK(m), CALCULATE([Latest Value], dim_series[metric] = "price_fy"), m))""", NUM0, "Prices")
measure("Headline Basis", """
IF(HASONEVALUE(dim_commodity[commodity]),
    IF(ISBLANK([Monthly Price]), "DISR financial-year average", "World Bank monthly average"))""", "", "Prices")
measure("Headline Period", """
IF(HASONEVALUE(dim_commodity[commodity]),
    IF(ISBLANK([Monthly Price]),
        "FY to " & FORMAT(CALCULATE([Latest Date], dim_series[metric] = "price_fy"), "mmm yyyy"),
        FORMAT([Monthly Price Date], "mmm yyyy")))""", "", "Prices")
measure("Headline YoY %", """
IF(HASONEVALUE(dim_commodity[commodity]),
    IF(ISBLANK([Monthly Price]),
        CALCULATE([YoY %], dim_series[metric] = "price_fy"),
        [Monthly YoY %]))""", PCT, "Prices")
measure("Monthly Unit", 'CALCULATE(SELECTEDVALUE(dim_series[unit]), dim_series[metric] = "price_m")', "", "Prices")
measure("Headline Unit", """
IF(HASONEVALUE(dim_commodity[commodity]),
    IF(ISBLANK([Monthly Price]),
        CALCULATE(SELECTEDVALUE(dim_series[unit]), dim_series[metric] = "price_fy"),
        [Monthly Unit]))""", "", "Prices")

# --- table labels: forecasts and projections are marked in the cell itself
measure("Labelled Value", """
VAR v = [Series Value]
VAR kind = CALCULATE(SELECTEDVALUE(fact_series[data_type]), fact_series[is_latest] = 1)
RETURN
    IF(NOT ISBLANK(v),
        FORMAT(v, IF(ABS(v) < 200, "#,##0.0", "#,##0"))
            & SWITCH(kind, "Estimate", " e", "Forecast", " f", "Projection", " p", ""))""", "", "Core")
for name, metric in (("FY Price Label", "price_fy"), ("CY Price Label", "price_cy"), ("Export Value Label", "au_export_value")):
    measure(name, f'CALCULATE([Labelled Value], dim_series[metric] = "{metric}")', "", "Labels")

# --- Australia (DISR)
for name, base, metric, fmt in [
    ("Production (latest FY)", "Latest Value", "au_production", NUM0),
    ("Production Growth %", "YoY %", "au_production", PCT),
    ("Export Volume (latest FY)", "Latest Value", "au_export_volume", NUM0),
    ("Export Value A$m real (latest FY)", "Latest Value", "au_export_value_real", NUM0),
    ("Export Value Growth % (real)", "YoY %", "au_export_value_real", PCT),
]:
    measure(name, f'CALCULATE([{base}], dim_series[metric] = "{metric}")', fmt, "Australia")
for name, metric in [("Production by Year", "au_production"), ("Export Volume by Year", "au_export_volume"),
                     ("Export Value A$m by Year", "au_export_value")]:
    measure(name, f'CALCULATE([Series Value], dim_series[metric] = "{metric}")', NUM0, "Australia")
measure("Production Unit", 'CALCULATE(SELECTEDVALUE(dim_series[unit]), dim_series[metric] = "au_production")', "", "Australia")
TOTAL = 'dim_series[metric] = "au_total_export_value", REMOVEFILTERS(dim_commodity)'
measure("Total Resource & Energy Exports A$bn", f"DIVIDE(CALCULATE([Latest Value], {TOTAL}), 1000)", "#,##0", "Australia")
measure("Total Exports Next FY A$bn (forecast)", f"""
VAR d = CALCULATE([Latest Date], {TOTAL})
RETURN IF(NOT ISBLANK(d), DIVIDE(CALCULATE([Series Value], {TOTAL}, dim_date[Date] = EDATE(d, 12)), 1000))""", "#,##0", "Australia")
measure("Total Exports by Year A$bn", f"DIVIDE(CALCULATE([Series Value], {TOTAL}), 1000)", "#,##0", "Australia")

# --- ABS trade (coal is not split; TREATAS avoids double counting it)
for prefix, table in (("ABS Exports", "fact_trade_country"), ("ABS State Exports", "fact_trade_state")):
    measure(f"{prefix} A$m", f"""
DIVIDE(
    CALCULATE(SUM({table}[value_aud]), TREATAS(VALUES(dim_commodity[trade_key]), {table}[trade_key])),
    1000000)""", NUM0, "ABS trade")
    measure(f"{prefix} 12M A$m", f"""
VAR endDate = CALCULATE(MAX({table}[date]), REMOVEFILTERS(dim_date), REMOVEFILTERS({table}))
RETURN IF(NOT ISBLANK(endDate), CALCULATE([{prefix} A$m], DATESINPERIOD(dim_date[Date], endDate, -12, MONTH)))""", NUM0, "ABS trade")
measure("ABS Exports 12M YoY %", """
VAR endDate = CALCULATE(MAX(fact_trade_country[date]), REMOVEFILTERS(dim_date), REMOVEFILTERS(fact_trade_country))
VAR cur = [ABS Exports 12M A$m]
VAR prev = IF(NOT ISBLANK(endDate), CALCULATE([ABS Exports A$m], DATESINPERIOD(dim_date[Date], EDATE(endDate, -12), -12, MONTH)))
RETURN IF(NOT ISBLANK(prev), DIVIDE(cur - prev, prev))""", PCT, "ABS trade")
measure("Trade Scope Note", """
SWITCH(SELECTEDVALUE(dim_commodity[trade_key]),
    "coal", "ABS figures here are ALL coal (thermal + metallurgical).",
    "lithium", "ABS has no separate lithium export code.",
    "copper", "ABS: copper ores plus copper metal.",
    "nickel", "ABS: nickel ores plus nickel metal.",
    "bauxite_alumina", "ABS: aluminium ores including alumina.",
    "gold", "ABS: non-monetary gold.",
    "iron_ore", "ABS: iron ore and concentrates.",
    "ABS: the commodity groups of this dashboard.")""", "", "ABS trade")

# --- global
measure("USGS Product", "MIN(usgs_product[product])", "", "Global")
for name, metric in (("USGS Output by Country", "world_production"), ("USGS World Total", "world_total")):
    extra = ", REMOVEFILTERS(dim_series[geography])" if metric == "world_total" else ""
    measure(name, f"""
VAR chosen = [USGS Product]
VAR y =
    CALCULATE(MAX(fact_series[date]), REMOVEFILTERS(dim_date), REMOVEFILTERS(dim_series[geography]),
        dim_series[metric] = "world_total", dim_series[benchmark] = chosen)
RETURN
    IF(NOT ISBLANK(chosen),
        CALCULATE(SUM(fact_series[value]), dim_series[metric] = "{metric}",
            KEEPFILTERS(dim_series[benchmark] = chosen), dim_date[Date] = y, {CUR}{extra}))""", NUM0, "Global")
measure("Australia Share of World Production %",
        'DIVIDE(CALCULATE([USGS Output by Country], dim_series[geography] = "Australia"), [USGS World Total])', PCT, "Global")
measure("USGS Reserves by Country", f"""
VAR chosen = [USGS Product]
VAR y =
    CALCULATE(MAX(fact_series[date]), REMOVEFILTERS(dim_date), REMOVEFILTERS(dim_series[geography]),
        dim_series[metric] = "reserves", dim_series[benchmark] = chosen)
RETURN
    IF(SELECTEDVALUE(dim_series[geography]) <> "World" && NOT ISBLANK(y),
        CALCULATE(SUM(fact_series[value]), dim_series[metric] = "reserves",
            KEEPFILTERS(dim_series[benchmark] = chosen), dim_date[Date] = y, {CUR}))""", NUM0, "Global")
measure("Importer Volume Mt", 'CALCULATE([Latest Value], dim_series[metric] = "imports_country")', NUM0, "Global")
measure("Exporter Volume Mt", 'CALCULATE([Latest Value], dim_series[metric] = "exports_country")', NUM0, "Global")
measure("Imports by Year Mt", 'CALCULATE([Series Value], dim_series[metric] = "imports_country")', NUM0, "Global")
measure("Australia Share of World Trade %", """
DIVIDE(
    CALCULATE([Latest Value], dim_series[metric] = "exports_country", dim_series[geography] = "Australia"),
    CALCULATE([Latest Value], dim_series[metric] = "world_trade"))""", PCT, "Global")

# --- macro
for name, series, fmt in [("AUD/USD", "rba_audusd_d", NUM4), ("Cash Rate %", "rba_cash_rate", NUM),
                          ("10Y Bond Yield %", "rba_bond_10y", NUM), ("CPI YoY %", "rba_cpi_yoy", "0.0"),
                          ("GDP YoY %", "rba_gdp_yoy", "0.0"), ("Unemployment %", "rba_unemployment", "0.0"),
                          ("Wage Growth YoY %", "rba_wpi_yoy", "0.0")]:
    measure(name, f'CALCULATE([Latest Value], dim_series[series_id] = "{series}", REMOVEFILTERS(dim_commodity))', fmt, "Macro")
measure("Macro Value", "CALCULATE([Series Value], REMOVEFILTERS(dim_commodity))", NUM, "Macro")

# --- mines and projects
measure("Mine Count", "CALCULATE(COUNTROWS(mines), mines[in_latest] = 1, TREATAS(VALUES(dim_commodity[mine_key]), mines[mine_key]))", NUM0, "Industry")
measure("Mine Changes", "CALCULATE(COUNTROWS(mine_changes), TREATAS(VALUES(dim_commodity[mine_key]), mine_changes[mine_key]))", NUM0, "Industry")
measure("Project Count", """
VAR v = CALCULATE(MAX(projects[vintage]), REMOVEFILTERS(projects))
RETURN CALCULATE(COUNTROWS(projects), KEEPFILTERS(projects[vintage] = v), TREATAS(VALUES(dim_commodity[mine_key]), projects[mine_key]))""", NUM0, "Industry")

# --- text and monitoring
measure("Selected Commodity", 'SELECTEDVALUE(dim_commodity[commodity], "All commodities")', "", "Text")
measure("Benchmark Text", 'SELECTEDVALUE(dim_commodity[benchmark], "Select one commodity")', "", "Text")
measure("Data Limitation", 'SELECTEDVALUE(dim_commodity[limitation], "")', "", "Text")
measure("Last Successful Retrieval", """
VAR x = MAX(source_status[last_success_utc])
RETURN IF(ISBLANK(x), "None yet: starting data only", FORMAT(x, "d mmm yyyy hh:nn") & " UTC")""", "", "Monitor")
measure("Sources OK", 'COUNTROWS(FILTER(source_status, source_status[status] IN {"UPDATED", "NO NEW DATA"})) + 0', NUM0, "Monitor")
measure("Sources Failed or Partial", 'COUNTROWS(FILTER(source_status, source_status[status] IN {"FAILED", "PARTIAL"})) + 0', NUM0, "Monitor")
measure("Sources Not Yet Run", 'COUNTROWS(FILTER(source_status, source_status[status] = "NOT RUN YET")) + 0', NUM0, "Monitor")


# =================================================================  TMDL writer
def q(name):
    return "'" + name.replace("'", "''") + "'" if re.search(r"[^A-Za-z0-9_]", name) else name


def tag(*parts):
    h = hashlib.sha1("|".join(parts).encode()).hexdigest()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"


def column(name, dtype, extra=()):
    dtype_out = {D: "dateTime", DT: "dateTime"}.get(dtype, dtype)
    out = [f"\tcolumn {q(name)}", f"\t\tdataType: {dtype_out}"]
    if dtype == D:
        out.append("\t\tformatString: yyyy-mm-dd")
    if dtype == DT:
        out.append("\t\tformatString: yyyy-mm-dd hh:nn")
    out += [f"\t\t{e}" for e in extra]
    out += ["\t\tsummarizeBy: none", f"\t\tsourceColumn: {name}", ""]
    return out


def partition(table, code):
    return [f"\tpartition {q(table)} = m", "\t\tmode: import", "\t\tsource ="] + \
           ["\t\t\t\t" + line for line in code.split("\n")] + [""]


def table_tmdl(table):
    out = [f"table {table}", ""]
    for name, dtype in TABLES[table]:
        extra = []
        if (table, name) == ("dim_commodity", "commodity"):
            extra.append("sortByColumn: sort_order")
        if (table, name) == ("dim_source", "url"):
            extra.append("dataCategory: WebUrl")
        if name == "latitude":
            extra.append("dataCategory: Latitude")
        if name == "longitude":
            extra.append("dataCategory: Longitude")
        out += column(name, dtype, extra)
    return "\n".join(out + partition(table, m_source(table)))


USGS_PRODUCT_M = '''let
    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "dim_series.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Totals = Table.SelectRows(Promoted, each [metric] = "world_total"),
    Kept = Table.SelectColumns(Totals, {"benchmark", "commodity_key"}),
    Renamed = Table.RenameColumns(Kept, {{"benchmark", "product"}}),
    Unique = Table.Distinct(Renamed),
    Typed = Table.TransformColumnTypes(Unique, {{"product", type text}, {"commodity_key", type text}})
in
    Typed'''


def usgs_product_tmdl():
    out = ["table usgs_product", ""] + column("product", T) + column("commodity_key", T)
    return "\n".join(out + partition("usgs_product", USGS_PRODUCT_M))


def date_tmdl():
    out = ["table dim_date", "\tdataCategory: Time", ""]
    out += column("Date", D, ["isKey"])
    for name, dtype in (("Year", I), ("YearMonth", T), ("YearQuarter", T), ("FinancialYear", T)):
        out += column(name, dtype)
    return "\n".join(out + partition("dim_date", DATE_M))


def measures_tmdl():
    out = ["table _Measures", ""]
    for name, dax, fmt, folder in MEASURES:
        lines = dax.split("\n")
        if len(lines) == 1:
            out.append(f"\tmeasure {q(name)} = {lines[0]}")
        else:
            out.append(f"\tmeasure {q(name)} =")
            out += ["\t\t\t" + l for l in lines]
        if fmt:
            out.append(f"\t\tformatString: {fmt}")
        if folder:
            out.append(f"\t\tdisplayFolder: {folder}")
        out += [f"\t\tlineageTag: {tag('measure', name)}", ""]
    out += ["\tcolumn Placeholder", "\t\tdataType: string", "\t\tisHidden", "\t\tsummarizeBy: none",
            "\t\tsourceColumn: Placeholder", ""]
    return "\n".join(out + partition("_Measures", "#table(type table [Placeholder = text], {})"))


# ===============================================================  REPORT writer
NAVY, BLUE, GREY, INK, ACCENT = "#0B2545", "#4A7BA7", "#8A94A6", "#262B33", "#C8553D"
THEME = {
    "name": "MiningTheme",
    "dataColors": [NAVY, BLUE, "#8DB1D1", GREY, "#13315C", "#B8C4D6", ACCENT, "#B08D57"],
    "background": "#FFFFFF", "foreground": INK, "tableAccent": NAVY,
    "textClasses": {"title": {"color": INK, "fontFace": "Segoe UI Semibold", "fontSize": 11},
                    "callout": {"color": NAVY, "fontFace": "Segoe UI Semibold", "fontSize": 22},
                    "label": {"color": "#5A6270", "fontFace": "Segoe UI", "fontSize": 9}},
    "visualStyles": {
        "page": {"*": {"background": [{"color": {"solid": {"color": "#F3F4F6"}}, "transparency": 0}]}},
        "*": {"*": {"background": [{"show": True, "color": {"solid": {"color": "#FFFFFF"}}, "transparency": 0}],
                    "border": [{"show": True, "color": {"solid": {"color": "#E3E6EB"}}, "radius": 2}],
                    "dropShadow": [{"show": False}]}},
        "textbox": {"*": {"background": [{"show": False}], "border": [{"show": False}]}},
    },
}


def lit(value):
    if isinstance(value, bool):
        return {"expr": {"Literal": {"Value": "true" if value else "false"}}}
    if isinstance(value, (int, float)):
        return {"expr": {"Literal": {"Value": f"{value}D"}}}
    return {"expr": {"Literal": {"Value": "'" + value.replace("'", "''") + "'"}}}


def field(ref, source):
    """'[Measure]' or 'table.column' -> prototype query expression."""
    if ref.startswith("["):
        return {"Measure": {"Expression": {"SourceRef": source}, "Property": ref[1:-1]}}
    return {"Column": {"Expression": {"SourceRef": source}, "Property": ref.split(".", 1)[1]}}


def entity(ref):
    return "_Measures" if ref.startswith("[") else ref.split(".", 1)[0]


def query_ref(ref):
    return f"_Measures.{ref[1:-1]}" if ref.startswith("[") else ref


def in_filter(column_ref, values, exclude=False):
    table = entity(column_ref)
    literals = [[{"Literal": {"Value": "null" if v is None else f"'{v}'"}}] for v in values]
    cond = {"In": {"Expressions": [field(column_ref, {"Source": "f"})], "Values": literals}}
    if exclude:
        cond = {"Not": {"Expression": cond}}
    return {"Version": 2, "From": [{"Name": "f", "Entity": table, "Type": 0}], "Where": [{"Condition": cond}]}


def visual(kind, pos, roles=None, title=None, filters=(), sort=None, objects=None):
    x, y, w, h = pos
    refs = [r for rs in (roles or {}).values() for r in rs]
    entities = list(dict.fromkeys(entity(r) for r in refs))
    alias = {e: f"t{i}" for i, e in enumerate(entities)}
    single = {"visualType": kind, "drillFilterOtherVisuals": True}
    if refs:
        single["projections"] = {role: [{"queryRef": query_ref(r), "active": True} for r in rs]
                                 for role, rs in roles.items()}
        single["prototypeQuery"] = {
            "Version": 2,
            "From": [{"Name": alias[e], "Entity": e, "Type": 0} for e in entities],
            "Select": [{**field(r, {"Source": alias[entity(r)]}), "Name": query_ref(r)}
                       for r in dict.fromkeys(refs)],
        }
        if sort:
            ref, direction = sort
            single["prototypeQuery"]["OrderBy"] = [
                {"Direction": direction, "Expression": field(ref, {"Source": alias[entity(ref)]})}]
    if objects:
        single["objects"] = objects
    if title:
        single["vcObjects"] = {"title": [{"properties": {"show": lit(True), "text": lit(title)}}]}
    out_filters = []
    for i, (column_ref, values, *rest) in enumerate(filters):
        out_filters.append({
            "name": "Filter" + hashlib.sha1(f"{pos}{kind}{column_ref}{i}".encode()).hexdigest()[:16],
            "expression": field(column_ref, {"Entity": entity(column_ref)}),
            "filter": in_filter(column_ref, values, bool(rest and rest[0])),
            "type": "Categorical", "howCreated": 1})
    return {"x": x, "y": y, "w": w, "h": h, "single": single, "filters": out_filters}


def text(pos, value, size="10pt", bold=False, color=INK):
    style = {"fontSize": size, "color": color}
    if bold:
        style["fontWeight"] = "bold"
    return visual("textbox", pos, objects={"general": [{"properties": {"paragraphs": [
        {"textRuns": [{"value": value, "textStyle": style}]}]}}]})


def header(title, subtitle):
    return [text((16, 4, 900, 40), title, "18pt", True, NAVY), text((16, 44, 920, 32), subtitle, "9pt", False, "#5A6270"),
            visual("card", (944, 8, 320, 64), {"Values": ["[Last Successful Retrieval]"]}, "Last data retrieval",
                   objects={"labels": [{"properties": {"fontSize": lit(11)}}],
                            "categoryLabels": [{"properties": {"show": lit(False)}}]})]


def card(pos, ref, title, size=22):
    return visual("card", pos, {"Values": [ref]}, title,
                  objects={"labels": [{"properties": {"fontSize": lit(size), "labelDisplayUnits": lit(1)}}],
                           "categoryLabels": [{"properties": {"show": lit(False)}}],
                           "wordWrap": [{"properties": {"show": lit(True)}}]})


def cards(y, items, h=96):
    width = (1248 - 8 * (len(items) - 1)) // len(items)
    return [card((16 + i * (width + 8), y, width, h), ref, title) for i, (ref, title) in enumerate(items)]


NOT_BLANK = ("dim_commodity.commodity", [None], True)


def commodity_slicer(pos, single=False, default=None):
    objects = {"data": [{"properties": {"mode": lit("Dropdown" if single else "Basic")}}]}
    if single:
        objects["selection"] = [{"properties": {"strictSingleSelect": lit(True)}}]
    if default:
        objects["general"] = [{"properties": {"filter": {"filter": in_filter("dim_commodity.commodity", [default])}}}]
    return visual("slicer", pos, {"Values": ["dim_commodity.commodity"]}, "Commodity", [NOT_BLANK], objects=objects)


def line(pos, x, y, title, legend=None, filters=()):
    roles = {"Category": [x], "Y": y if isinstance(y, list) else [y]}
    if legend:
        roles["Series"] = [legend]
    return visual("lineChart", pos, roles, title, filters, sort=(x, 1))


def columns(pos, x, y, title, legend=None, filters=()):
    roles = {"Category": [x], "Y": [y]}
    if legend:
        roles["Series"] = [legend]
    return visual("columnChart", pos, roles, title, filters, sort=(x, 1))


def bars(pos, x, y, title, filters=()):
    return visual("clusteredBarChart", pos, {"Category": [x], "Y": [y]}, title, filters, sort=(y, 2))


def table(pos, refs, title, filters=(), sort=None):
    return visual("tableEx", pos, {"Values": refs}, title, filters, sort=sort)


def matrix(pos, rows, cols, values, title, filters=()):
    return visual("pivotTable", pos, {"Rows": rows, "Columns": cols, "Values": values}, title, filters)


SERIES = "dim_series.series_name"
FY, YEAR, MONTH, QTR, DAY = ("dim_date.FinancialYear", "dim_date.Year", "dim_date.YearMonth",
                             "dim_date.YearQuarter", "dim_date.Date")
PRICE_M = ("dim_series.metric", ["price_m"])
WORLD_METRICS = ("dim_series.metric", ["world_supply", "world_demand", "world_consumption", "world_trade", "steel_demand_world"])
COMMODITY = "dim_commodity.commodity"


def pages():
    p = []
    # 1 ----------------------------------------------------------------------
    v = header("Australian mining overview", "DISR export figures are Australian financial years. Prices: World Bank monthly where free, otherwise DISR annual.")
    v += cards(80, [("[Total Resource & Energy Exports A$bn]", "Exports A$bn, last FY"),
                    ("[Total Exports Next FY A$bn (forecast)]", "Next FY forecast, A$bn"),
                    ("[AUD/USD]", "AUD/USD"), ("[Cash Rate %]", "RBA cash rate, %"),
                    ("[CPI YoY %]", "CPI inflation, % YoY"), ("[Mine Count]", "Mine records (8 commodities)")])
    v.append(table((16, 184, 1248, 268), [COMMODITY, "[Headline Price]", "[Headline Unit]", "[Headline Period]",
                                          "[Headline Basis]", "[Headline YoY %]", "[Export Value A$m real (latest FY)]",
                                          "[Export Value Growth % (real)]", "[Production (latest FY)]", "[Production Unit]"],
                   "Eight commodities at a glance", [NOT_BLANK]))
    v.append(bars((16, 460, 412, 300), COMMODITY, "[Export Value A$m real (latest FY)]", "Export value by commodity, A$m real, last FY", [NOT_BLANK]))
    v.append(line((436, 460, 412, 300), DAY, "[Price Index (start = 100)]", "Monthly price performance (start = 100)", COMMODITY, [PRICE_M]))
    v.append(columns((856, 460, 408, 300), FY, "[Total Exports by Year A$bn]", "Sector export earnings, A$bn nominal", "fact_series.data_type",
                     [("dim_series.metric", ["au_total_export_value"])]))
    v.append(line((16, 768, 620, 260), MONTH, "[ABS Exports A$m]", "ABS monthly exports, tracked commodity groups, A$m"))
    v.append(columns((644, 768, 620, 260), QTR, "[Macro Value]", "Mining capital expenditure (ABS)", filters=[("dim_series.metric", ["capex"])]))
    p.append(("Overview", v, 1040))
    # 2 ----------------------------------------------------------------------
    v = header("Commodity prices", "Monthly series exist for thermal coal, iron ore, gold, copper and nickel. All eight have DISR annual prices below.")
    v.append(commodity_slicer((16, 80, 200, 210)))
    v.append(visual("slicer", (16, 298, 200, 90), {"Values": [DAY]}, "Date range",
                    objects={"data": [{"properties": {"mode": lit("Between")}}]}))
    v.append(line((224, 80, 520, 308), DAY, "[Series Value]", "Monthly benchmark price (units differ: select one)", SERIES, [PRICE_M]))
    v.append(line((752, 80, 512, 308), DAY, "[Price Index (start = 100)]", "Comparison, rebased to 100", COMMODITY, [PRICE_M]))
    v.append(table((16, 396, 1248, 190), [COMMODITY, "[Monthly Price]", "[Monthly Unit]", "[Monthly Price Date]", "[Monthly Change %]",
                                          "[Monthly YoY %]", "[Monthly YTD %]", "[Monthly High]", "[Monthly Low]",
                                          "[Monthly Volatility %]", "[Monthly Price in A$]"],
                   "Latest monthly price and changes (high/low within the date range)", [NOT_BLANK]))
    v.append(matrix((16, 594, 620, 270), [COMMODITY], [FY], ["[FY Price Label]"],
                    "DISR financial-year price, US$/t, gold US$/oz (f forecast, p projection)", [NOT_BLANK, ("dim_series.metric", ["price_fy"])]))
    v.append(matrix((644, 594, 620, 270), [COMMODITY], [YEAR], ["[CY Price Label]"],
                    "DISR calendar-year price, US$/t, gold US$/oz (f forecast, p projection)", [NOT_BLANK, ("dim_series.metric", ["price_cy"])]))
    p.append(("Prices", v, 876))
    # 3 ----------------------------------------------------------------------
    v = header("Australian production & exports", "Columns are DISR financial years; ABS charts are the latest 12 months. State data is exports by origin and mine records, not production.")
    v.append(commodity_slicer((16, 80, 240, 70), True, "Iron ore"))
    v.append(visual("slicer", (264, 80, 240, 70), {"Values": ["fact_trade_state.state"]}, "State of origin (ABS)",
                    objects={"data": [{"properties": {"mode": lit("Dropdown")}}]}))
    v.append(card((512, 80, 752, 70), "[Trade Scope Note]", "ABS coverage", 11))
    for i, (ref, title) in enumerate([("[Production by Year]", "Production"), ("[Export Volume by Year]", "Export volume"),
                                      ("[Export Value A$m by Year]", "Export value, A$m nominal")]):
        v.append(columns((16 + i * 418, 158, 412, 260), FY, ref, title, "fact_series.data_type"))
    v.append(line((16, 426, 1248, 220), MONTH, "[ABS Exports A$m]", "Monthly export value (ABS), A$m"))
    v.append(bars((16, 654, 412, 300), "fact_trade_state.state", "[ABS State Exports 12M A$m]", "Exports by state of origin, 12 months, A$m"))
    v.append(bars((436, 654, 412, 300), "fact_trade_country.country", "[ABS Exports 12M A$m]", "Export destinations, 12 months, A$m"))
    v.append(bars((856, 654, 408, 300), "mines.state", "[Mine Count]", "Mine records by state (Geoscience Australia)"))
    p.append(("Production & exports", v, 966))
    # 4 ----------------------------------------------------------------------
    v = header("Global supply & demand", "Country production and reserves: USGS (no coal). Trade and demand: DISR, where published. Blank means no free data.")
    v.append(commodity_slicer((16, 80, 240, 96), True, "Iron ore"))
    v.append(visual("slicer", (264, 80, 320, 96), {"Values": ["usgs_product.product"]}, "USGS product",
                    objects={"data": [{"properties": {"mode": lit("Dropdown")}}]}))
    v.append(card((592, 80, 220, 96), "[USGS Product]", "Product shown", 11))
    v.append(card((820, 80, 220, 96), "[Australia Share of World Production %]", "Australia share of world output"))
    v.append(card((1048, 80, 216, 96), "[Australia Share of World Trade %]", "Australia share of world trade"))
    v.append(bars((16, 184, 620, 300), "dim_series.geography", "[USGS Output by Country]", "Production by country, latest year (USGS)"))
    v.append(bars((644, 184, 620, 300), "dim_series.geography", "[USGS Reserves by Country]", "Reserves by country (USGS)"))
    v.append(bars((16, 492, 412, 280), "dim_series.geography", "[Importer Volume Mt]", "Major importers, last actual year, Mt",
                  [("dim_series.metric", ["imports_country"])]))
    v.append(bars((436, 492, 412, 280), "dim_series.geography", "[Exporter Volume Mt]", "Major exporters, last actual year, Mt",
                  [("dim_series.metric", ["exports_country"])]))
    v.append(line((856, 492, 408, 280), YEAR, "[Imports by Year Mt]", "Import outlook by country, Mt", "dim_series.geography",
                  [("dim_series.metric", ["imports_country"])]))
    v.append(matrix((16, 780, 1248, 220), [SERIES, "dim_series.unit"], [YEAR], ["[Labelled Value]"],
                    "World demand, supply and trade, DISR (f forecast, p projection)", [WORLD_METRICS]))
    p.append(("Global market", v, 1012))
    # 5 ----------------------------------------------------------------------
    v = header("Macroeconomic & industry outlook", "RBA, ABS, AEMO, DISR and Geoscience Australia. Electricity covers the eastern market only (not WA or NT).")
    v += cards(80, [("[AUD/USD]", "AUD/USD"), ("[Cash Rate %]", "Cash rate %"), ("[10Y Bond Yield %]", "10Y yield %"),
                    ("[CPI YoY %]", "CPI % YoY"), ("[GDP YoY %]", "GDP % YoY"), ("[Unemployment %]", "Unemployment %"),
                    ("[Wage Growth YoY %]", "Wages % YoY")])
    sid = "dim_series.series_id"
    v.append(line((16, 184, 412, 250), DAY, "[Macro Value]", "AUD/USD, monthly", filters=[(sid, ["rba_audusd_m"])]))
    v.append(line((436, 184, 412, 250), DAY, "[Macro Value]", "Cash rate and 10-year yield, %", SERIES, [(sid, ["rba_cash_rate", "rba_bond_10y"])]))
    v.append(line((856, 184, 408, 250), DAY, "[Macro Value]", "Inflation, GDP and wages, % YoY", SERIES, [(sid, ["rba_cpi_yoy", "rba_gdp_yoy", "rba_wpi_yoy"])]))
    v.append(line((16, 442, 620, 250), MONTH, "[Macro Value]", "Wholesale electricity, monthly average A$/MWh", "dim_series.geography", [("dim_series.metric", ["electricity"])]))
    v.append(columns((644, 442, 620, 250), QTR, "[Macro Value]", "Mining capital expenditure", filters=[("dim_series.metric", ["capex"])]))
    v.append(matrix((16, 700, 620, 270), [COMMODITY], [FY], ["[FY Price Label]"],
                    "DISR price forecasts, US$/t, gold US$/oz (f forecast, p projection)", [NOT_BLANK, ("dim_series.metric", ["price_fy"])]))
    v.append(matrix((644, 700, 620, 270), [COMMODITY], [FY], ["[Export Value Label]"],
                    "Export value outlook, A$m nominal (f forecast, p projection)", [NOT_BLANK, ("dim_series.metric", ["au_export_value"])]))
    v.append(table((16, 978, 760, 300), ["projects.project", "projects.company", "projects.state", "projects.commodity",
                                         "projects.status", "projects.start", "[Project Count]"], "Major projects (DISR list)"))
    v.append(table((784, 978, 480, 300), ["mine_changes.detected_date", "mine_changes.name", "mine_changes.state",
                                          "mine_changes.old_status", "mine_changes.new_status", "[Mine Changes]"],
                   "Mine openings, closures and status changes detected"))
    p.append(("Macro & outlook", v, 1290))
    # 6 ----------------------------------------------------------------------
    v = header("Individual commodity analysis", "Choose one commodity. An empty visual means no free, reliable data for it.")
    v.append(commodity_slicer((16, 80, 220, 90), True, "Iron ore"))
    v.append(card((244, 80, 504, 90), "[Benchmark Text]", "Benchmark", 11))
    v.append(card((756, 80, 508, 90), "[Data Limitation]", "Data limitation", 10))
    v += cards(178, [("[Headline Price]", "Headline price"), ("[Headline Unit]", "Unit"),
                     ("[Headline YoY %]", "Price change YoY"), ("[Export Value A$m real (latest FY)]", "Export value A$m (real)"),
                     ("[Australia Share of World Production %]", "Share of world output"),
                     ("[USGS Product]", "Output share refers to")])
    v.append(line((16, 282, 620, 250), DAY, "[Series Value]", "Monthly price", SERIES, [PRICE_M]))
    v.append(columns((644, 282, 304, 250), FY, "[Financial Year Price]", "Financial-year price (DISR)", "fact_series.data_type"))
    v.append(columns((956, 282, 308, 250), YEAR, "[Calendar Year Price]", "Calendar-year price (DISR)", filters=[("dim_series.metric", ["price_cy"])]))
    for i, (ref, title) in enumerate([("[Production by Year]", "Australian production"), ("[Export Volume by Year]", "Export volume"),
                                      ("[Export Value A$m by Year]", "Export value, A$m")]):
        v.append(columns((16 + i * 418, 540, 412, 240), FY, ref, title, "fact_series.data_type"))
    v.append(bars((16, 788, 412, 280), "fact_trade_country.country", "[ABS Exports 12M A$m]", "Destinations, 12 months, A$m"))
    v.append(bars((436, 788, 412, 280), "dim_series.geography", "[USGS Output by Country]", "World producers (USGS)"))
    v.append(table((856, 788, 408, 280), ["mines.name", "mines.state", "mines.status", "[Mine Count]"], "Mines (Geoscience Australia)"))
    v.append(matrix((16, 1076, 1248, 200), [SERIES, "dim_series.unit"], [YEAR], ["[Labelled Value]"],
                    "Supply and demand, DISR (f forecast, p projection)", [WORLD_METRICS]))
    p.append(("Commodity analysis", v, 1290))
    # 7 ----------------------------------------------------------------------
    v = header("Data update & source monitor", "UPDATED = new or revised rows. NO NEW DATA = checked, nothing changed. PARTIAL or FAILED = read the message; old data is kept.")
    v += cards(80, [("[Sources OK]", "Sources OK"), ("[Sources Failed or Partial]", "Failed or partial"),
                    ("[Sources Not Yet Run]", "Not run yet"), ("[Last Successful Retrieval]", "Last successful retrieval")])
    s = "source_status."
    v.append(table((16, 184, 1248, 290), ["dim_source.source_name", s + "status", s + "latest_observation", s + "last_success_utc",
                                          "dim_source.expected_frequency", s + "rows_total", s + "rows_added", s + "rows_revised", s + "message"],
                   "Retrieval status by source"))
    v.append(table((16, 482, 1248, 240), ["dim_source.source_name", "dim_source.publisher", "dim_source.url", "dim_source.licence"], "Original sources"))
    v.append(table((16, 730, 1248, 300), ["gaps.commodity", "gaps.indicator", "gaps.reason", "gaps.substitute"], "Missing or unavailable datasets"))
    v.append(table((16, 1038, 1248, 240), ["run_log.run_utc", "run_log.source_id", "run_log.status", "run_log.rows_added",
                                           "run_log.rows_revised", "run_log.message"], "Run history", sort=("run_log.run_utc", 2)))
    p.append(("Source monitor", v, 1290))
    return p


def report_json():
    sections = []
    for ordinal, (title, visuals, height) in enumerate(pages()):
        containers = []
        for z, v in enumerate(visuals):
            position = {"x": v["x"], "y": v["y"], "z": z * 100, "width": v["w"], "height": v["h"], "tabOrder": z * 100}
            config = {"name": hashlib.sha1(f"{title}{z}".encode()).hexdigest()[:20],
                      "layouts": [{"id": 0, "position": position}], "singleVisual": v["single"]}
            containers.append({"x": v["x"], "y": v["y"], "z": z * 100, "width": v["w"], "height": v["h"],
                               "config": json.dumps(config), "filters": json.dumps(v["filters"])})
        sections.append({"name": "ReportSection" + hashlib.sha1(title.encode()).hexdigest()[:12], "displayName": title,
                         "displayOption": 2, "width": 1280, "height": height, "ordinal": ordinal, "config": "{}",
                         "filters": "[]", "visualContainers": containers})
    config = {"version": "5.43", "activeSectionIndex": 0, "defaultDrillFilterOtherVisuals": True,
              "themeCollection": {"customTheme": {"name": "MiningTheme.json", "version": "5.43", "type": 1}}}
    return {"config": json.dumps(config), "layoutOptimization": 0,
            "resourcePackages": [{"resourcePackage": {"name": "RegisteredResources", "type": 1, "disabled": False,
                                                      "items": [{"type": 202, "name": "MiningTheme.json", "path": "MiningTheme.json"}]}}],
            "sections": sections}


def write(path, content):
    full = os.path.join(OUT, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write(content if isinstance(content, str) else json.dumps(content, indent=2))


def build():
    opened = any(".pbi" in dirs for _, dirs, _ in os.walk(OUT))  # Power BI Desktop creates this
    if opened and "--force" not in sys.argv:
        sys.exit("powerbi/ has been opened in Power BI Desktop. Rebuilding would discard edits made there. "
                 "Back it up, then run again with --force.")
    shutil.rmtree(OUT, ignore_errors=True)
    model, report = f"{NAME}.SemanticModel", f"{NAME}.Report"
    write(f"{NAME}.pbip", {"version": "1.0", "artifacts": [{"report": {"path": report}}],
                           "settings": {"enableAutoRecovery": True}})
    write(f"{model}/definition.pbism", {"version": "4.0", "settings": {}})
    write(f"{model}/definition/database.tmdl", "database\n\tcompatibilityLevel: 1567\n")
    names = ["_Measures", "dim_date", "usgs_product", *TABLES]
    write(f"{model}/definition/model.tmdl", "\n".join(
        ["model Model", "\tculture: en-US", "\tdefaultPowerBIDataSourceVersion: powerBI_V3", "\tsourceQueryCulture: en-US",
         "", "annotation __PBI_TimeIntelligenceEnabled = 0", "", *[f"ref table {n}" for n in names], ""]))
    write(f"{model}/definition/expressions.tmdl",
          f'expression DataRoot = "{DEFAULT_ROOT}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]\n')
    rels = []
    for source, target in RELATIONSHIPS:
        rels += [f"relationship {tag(source, target)}", f"\tfromColumn: {source}", f"\ttoColumn: {target}", ""]
    write(f"{model}/definition/relationships.tmdl", "\n".join(rels))
    write(f"{model}/definition/tables/_Measures.tmdl", measures_tmdl())
    write(f"{model}/definition/tables/dim_date.tmdl", date_tmdl())
    write(f"{model}/definition/tables/usgs_product.tmdl", usgs_product_tmdl())
    for t in TABLES:
        write(f"{model}/definition/tables/{t}.tmdl", table_tmdl(t))
    write(f"{report}/definition.pbir", {"version": "4.0", "datasetReference": {"byPath": {"path": f"../{model}"}}})
    write(f"{report}/report.json", report_json())
    write(f"{report}/StaticResources/RegisteredResources/MiningTheme.json", THEME)
    write("MiningTheme.json", THEME)
    # readable copies of all DAX and M for review or manual set-up
    write("measures.dax", "\n\n".join(f"-- {folder}\n{name} =\n{dax}" for name, dax, _, folder in MEASURES) + "\n")
    write("power_query.m", f'// Parameter\nDataRoot = "{DEFAULT_ROOT}"\n\n// dim_date\n{DATE_M}\n\n// usgs_product\n{USGS_PRODUCT_M}\n\n' +
          "\n\n".join(f"// {t}\n{m_source(t)}" for t in TABLES) + "\n")
    print(f"{len(names)} tables, {len(MEASURES)} measures, {len(pages())} pages, "
          f"{sum(len(v) for _, v, _ in pages())} visuals")


if __name__ == "__main__":
    build()
