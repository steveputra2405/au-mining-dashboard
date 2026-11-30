"""Values from DISR Resources and Energy Quarterly, September 2026 (published 2 Oct 2026).

https://www.industry.gov.au/sites/default/files/2026-10/resources-and-energy-quarterly-september-2026.pdf
(Commonwealth of Australia)

HOW THESE WERE OBTAINED: read from the PDF with an automated page reader on 30 Nov 2026,
not from the spreadsheet. Check them against the PDF before relying on them in a paper.
Flags: A actual, F forecast, Z projection (as printed in the column headers).
Only rows that were returned complete are included.
"""
from __future__ import annotations

VINTAGE = "2026-09"
NOTE = "Transcribed from the REQ Sep 2026 PDF; verify against the original."
FY = ["2024-25", "2025-26", "2026-27", "2027-28", "2028-29", "2029-30", "2030-31"]
CY = ["2025", "2026", "2027", "2028", "2029", "2030", "2031"]
CY8 = ["2024"] + CY
T12 = ["2025-26", "2026-27", "2030-31"]
FLAGS = {"FY": "AAFFZZZ", "T12": "AFZ", "CY_Z28": "AFFZZZZ", "CY_Z29": "AFFFZZZ", "CY8": "AAFFFZZZ"}
PERIODS = {"FY": FY, "T12": T12, "CY_Z28": CY, "CY_Z29": CY, "CY8": CY8}
DATA_TYPE = {"A": "Actual", "F": "Forecast", "Z": "Projection"}

rows = []  # (series_id, name, metric, commodity, geography, unit, benchmark, table, {period: (value, type)})


def add(series_id, name, metric, commodity, geography, unit, shape, values, table, benchmark=""):
    values = [None if v == "-" else float(v) for v in values.split()]
    assert len(values) == len(PERIODS[shape]), series_id
    obs = {p: (v, DATA_TYPE[f]) for p, v, f in zip(PERIODS[shape], values, FLAGS[shape]) if v is not None}
    rows.append((series_id, name, metric, commodity, geography, unit, benchmark, table, obs))


# ---- Table 1.2: financial-year benchmark prices (nominal) --------------------------
for key, label, unit, values, bench in [
    ("iron_ore", "Iron ore", "US$/t", "92 83 72", "61% Fe FOB Australia (netback WA to Qingdao)"),
    ("met_coal", "Metallurgical coal", "US$/t", "213 233 225", "Premium hard coking coal, FOB East Coast Australia"),
    ("thermal_coal", "Thermal coal", "US$/t", "117 128 121", "FOB Newcastle 6,000 kcal"),
    ("gold", "Gold", "US$/oz", "4268 4534 4149", "LBMA PM"),
    ("lithium", "Lithium", "US$/t", "1532 2499 1684", "6% spodumene concentrate"),
    ("copper", "Copper", "US$/t", "11767 13754 12786", "LME cash"),
    ("bauxite_alumina", "Alumina", "US$/t", "318 351 403", "Alumina FOB Australia"),
    ("nickel", "Nickel", "US$/t", "16348 17226 18473", "LME cash"),
]:
    add(f"disr_price_fy_{key}", f"{label} price (financial year)", "price_fy", key, "Benchmark",
        unit, "T12", values, "Table 1.2", bench)

# ---- Table 1.2: real export values, rounded to A$ billion, for commodities without detail
for key, label, values in [("copper", "Copper", "14 16 19"), ("lithium", "Lithium", "10 17 14"),
                           ("bauxite_alumina", "Alumina", "7.2 6.6 7.8"), ("nickel", "Nickel", "1.4 1.2 1.6")]:
    add(f"disr_au_export_value_real_{key}", f"{label} export value, real 2026-27 A$", "au_export_value_real",
        key, "Australia", "A$ m", "T12", " ".join(str(float(v) * 1000) for v in values.split()),
        "Table 1.2 (rounded to A$bn)")

# ---- Detail tables: Australia, financial years ------------------------------------
detail = [
    # key, label, table, production(unit, values), export vol(unit, values), nominal, real
    ("iron_ore", "Iron ore", "Table 3.3", ("Mt (wet)", "949 969 996 1002 986 978 958"),
     ("Mt (dry)", "900 944 948 951 935 926 912"),
     "116326 118727 106674 97935 93805 90023 86852", "125024 122768 106674 95604 89339 83646 78731"),
    ("met_coal", "Metallurgical coal", "Table 4.2", ("Mt", "151 155 165 166 169 165 163"),
     ("Mt", "147 151 161 161 164 160 158"),
     "39314 37709 43589 39262 40463 39678 39737", "42253 38993 43589 38327 38536 36868 36022"),
    ("thermal_coal", "Thermal coal", "Table 5.2", ("Mt", "256 246 245 235 227 218 212"),
     ("Mt", "205 215 209 202 201 201 199"),
     "31993 29624 30680 26803 26348 26501 26858", "34385 30632 30680 26165 25094 24623 24347"),
    ("gold", "Gold", "Table 9.1", ("t", "293 340 337 350 363 375 382"),
     ("t", "239 216 287 298 309 319 325"),
     "46895 69658 68068 68020 67851 67808 67736", "50402 72030 68068 66401 64621 63005 61403"),
]
for key, label, table, prod, vol, nominal, real in detail:
    add(f"disr_au_production_{key}", f"{label} production", "au_production", key, "Australia", prod[0], "FY", prod[1], table)
    add(f"disr_au_export_volume_{key}", f"{label} export volume", "au_export_volume", key, "Australia", vol[0], "FY", vol[1], table)
    add(f"disr_au_export_value_{key}", f"{label} export value, nominal", "au_export_value", key, "Australia", "A$ m", "FY", nominal, table)
    add(f"disr_au_export_value_real_{key}", f"{label} export value, real 2026-27 A$", "au_export_value_real", key, "Australia", "A$ m", "FY", real, table)

add("disr_au_export_value_copper", "Copper export value, nominal", "au_export_value", "copper", "Australia",
    "A$ m", "FY", "12510 - - - - - 21082", "Table 11.1 (selected years)")
add("disr_au_export_value_lithium", "Lithium export value, nominal", "au_export_value", "lithium", "Australia",
    "A$ m", "FY", "- - - - - - 14984", "Table 14.1 (selected year)")

# ---- Whole sector (nominal) ---------------------------------------------------------
rows.append(("disr_au_total_export_value", "Total resources and energy export earnings, nominal",
             "au_total_export_value", "", "Australia", "A$ m", "", "Summary table",
             {"2025-26": (403149, "Actual"), "2026-27": (422336, "Forecast"), "2027-28": (391185, "Forecast")}))

# ---- World, calendar years ----------------------------------------------------------
for key, label, bench, unit, shape, values, table in [
    ("iron_ore", "Iron ore", "Spot, FOB Australia (2025: 62% Fe; later: 61% Fe)", "US$/t", "CY_Z28", "87 88 82 79 76 73 70", "Table 3.3"),
    ("met_coal", "Metallurgical coal", "Hard coking coal spot, FOB Australia East Coast", "US$/t", "CY_Z29", "187 241 216 217 221 223 226", "Table 4.2"),
    ("thermal_coal", "Thermal coal", "Spot, FOB Newcastle 6,000 kcal NAR", "US$/t", "CY_Z29", "105 130 119 116 117 120 123", "Table 5.2"),
    ("gold", "Gold", "LBMA", "US$/oz", "CY_Z28", "3435 4613 4567 4395 4306 4151 4147", "Table 9.1"),
]:
    add(f"disr_price_cy_{key}", f"{label} price (calendar year)", "price_cy", key, "Benchmark", unit, shape, values, table, bench)


def world(series_id, name, metric, key, geography, unit, shape, values, table):
    add(series_id, name, metric, key, geography, unit, shape, values, table)


for geo, values in [("China", "832 812 815 818 823 825 821"), ("India", "163 174 187 196 206 217 228"),
                    ("European Union", "142 142 145 148 150 151 152"), ("Other Asia", "121 129 136 142 147 151 155"),
                    ("United States", "100 101 102 104 106 108 109"), ("Middle East", "65 55 61 66 71 74 76"),
                    ("Japan", "54 54 54 53 53 53 52"), ("South Korea", "47 46 46 46 46 45 45"),
                    ("World", "1814 1804 1846 1883 1915 1944 1965")]:
    world(f"disr_steel_consumption_{geo.lower().replace(' ', '_')}", f"Crude steel consumption, {geo}",
          "steel_demand_world" if geo == "World" else "steel_demand", "iron_ore", geo, "Mt crude steel", "CY_Z28", values, "Table 3.1")

trade = [
    ("iron_ore", "Iron ore", "CY_Z28", "Table 3.2",
     {"China": "1260 1247 1246 1225 1189 1157 1152", "European Union": "100 102 108 111 113 113 115",
      "Japan": "96 92 90 87 86 86 83", "South Korea": "69 65 64 63 63 64 64",
      "Rest of Asia": "68 73 76 78 83 90 98", "India": "10 16 26 34 41 48 55"},
     {"Australia": "923 937 946 950 935 915 905", "Brazil": "413 426 437 451 462 467 470",
      "Canada": "62 63 64 65 65 66 66", "South Africa": "61 61 60 59 59 58 58",
      "Other Africa": "34 54 84 114 134 154 159", "India": "24 20 18 17 16 15 14"},
     "1744 1766 1792 1828 1871 1857 1838"),
    ("met_coal", "Metallurgical coal", "CY8", "Table 4.1",
     {"China": "122 119 115 106 102 100 99 98", "India": "77 86 90 94 98 102 106 111",
      "Japan": "38 36 36 35 34 33 33 32", "European Union": "28 31 28 28 27 27 26 26",
      "Other Asia": "34 40 43 46 49 53 57 61"}, {}, "350 340 353 365 370 367 367 364"),
    ("thermal_coal", "Thermal coal", "CY8", "Table 5.1",
     {"China": "421 372 345 341 338 335 323 312", "India": "186 180 173 171 170 169 169 167",
      "Japan": "125 125 122 115 112 109 106 102", "South Korea": "91 86 90 85 82 80 76 72"},
     {"Indonesia": "557 517 480 475 473 470 468 465", "Australia": "209 209 208 204 202 201 201 199",
      "Russia": "132 145 142 139 136 134 131 128", "Colombia": "56 39 42 39 37 35 32 30",
      "South Africa": "68 69 69 69 69 68 67 67", "United States": "47 39 39 40 40 39 39 38"},
     "1222 1169 1109 1076 1063 1056 1037 1017"),
]
for key, label, shape, table, imports, exports, total in trade:
    for metric, word, data in (("imports_country", "imports", imports), ("exports_country", "exports", exports)):
        for geo, values in data.items():
            world(f"disr_{word}_{key}_{geo.lower().replace(' ', '_')}", f"{label} {word}, {geo}", metric,
                  key, geo, "Mt", shape, values, table)
    world(f"disr_world_trade_{key}", f"{label} world trade", "world_trade", key, "World", "Mt", shape, total, table)

world("disr_gold_total_demand", "Gold total demand", "world_demand", "gold", "World", "t", "CY_Z28",
      "5028 3982 4032 4013 3975 4067 4200", "Table 9.1")
world("disr_gold_fabrication", "Gold fabrication consumption", "world_consumption", "gold", "World", "t", "CY_Z28",
      "1971 1671 1678 1771 1951 2055 2156", "Table 9.1")
world("disr_gold_mine_production", "Gold world mine production", "world_supply", "gold", "World", "t", "CY_Z28",
      "3823 3813 4012 4040 4020 4012 4028", "Table 9.1")
world("disr_copper_mine_production", "Copper world mine production", "world_supply", "copper", "World", "kt", "CY_Z28",
      "23654 - - - - - 27082", "Table 11.1 (selected years)")
world("disr_nickel_mine_production", "Nickel world mine production", "world_supply", "nickel", "World", "kt", "CY_Z28",
      "4049 - - - - - 4770", "Table 12.1 (selected years)")


def period_end(period: str) -> str:
    if "-" in period:  # Australian financial year, ends 30 June
        return f"{int(period[:4]) + 1}-06-30"
    return f"{period}-12-31"


def load(store) -> tuple[int, int]:
    added = revised = 0
    for series_id, name, metric, commodity, geography, unit, benchmark, table, obs in rows:
        a, r = store.add_observations(
            {"series_id": series_id, "series_name": name, "metric": metric, "commodity_key": commodity,
             "geography": geography, "unit": unit,
             "frequency": "Financial year" if "-" in next(iter(obs)) else "Calendar year",
             "source_id": "disr_req", "benchmark": benchmark, "data_note": f"{table}. {NOTE}"},
            [(period_end(p), v, t, VINTAGE) for p, (v, t) in obs.items()])
        added, revised = added + a, revised + r
    return added, revised
