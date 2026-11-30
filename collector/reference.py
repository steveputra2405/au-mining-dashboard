"""Small reference tables written alongside the collected data."""
import csv
import os

COMMODITIES = [
    # key, name, order, trade_key, mine_key, benchmark, unit, monthly series, limitation
    ("thermal_coal", "Thermal coal", 1, "coal", "coal", "FOB Newcastle 6,000 kcal (DISR); Australian coal (World Bank)", "US$/t",
     "wb_thermal_coal", "ABS exports and Geoscience mines do not separate thermal from metallurgical coal."),
    ("met_coal", "Metallurgical coal", 2, "coal", "coal", "Premium hard coking coal, FOB East Coast Australia", "US$/t",
     "", "No free monthly price. Annual figures from DISR. ABS exports are all coal."),
    ("iron_ore", "Iron ore", 3, "iron_ore", "iron_ore", "DISR: 61% Fe FOB Australia. World Bank: CFR China spot", "US$/t",
     "wb_iron_ore", "The two benchmarks differ in delivery point. Do not splice them."),
    ("gold", "Gold", 4, "gold", "gold", "London (LBMA) gold price", "US$/oz", "wb_gold", ""),
    ("lithium", "Lithium", 5, "lithium", "lithium", "6% spodumene concentrate", "US$/t",
     "", "No free monthly price. ABS has no separate lithium export code. Annual figures from DISR."),
    ("copper", "Copper", 6, "copper", "copper", "LME cash", "US$/t", "wb_copper", "ABS exports combine ores and refined metal."),
    ("bauxite_alumina", "Bauxite / alumina", 7, "bauxite_alumina", "bauxite_alumina", "Alumina FOB Australia", "US$/t",
     "", "No free monthly alumina price and no bauxite benchmark. LME aluminium is a different product."),
    ("nickel", "Nickel", 8, "nickel", "nickel", "LME cash", "US$/t", "wb_nickel", "ABS exports combine ores and metal."),
]

SOURCES = [
    ("rba", "RBA statistical tables", "Reserve Bank of Australia", "https://www.rba.gov.au/statistics/tables/", "CC BY 4.0 (see RBA copyright notice)", "Daily / monthly / quarterly"),
    ("worldbank", "Commodity Price Data (Pink Sheet)", "World Bank", "https://www.worldbank.org/en/research/commodity-markets", "CC BY 4.0", "Monthly"),
    ("abs_trade", "Merchandise exports (MERCH_EXP)", "Australian Bureau of Statistics", "https://data.api.abs.gov.au/rest/data/ABS,MERCH_EXP,1.1.0", "CC BY 4.0", "Monthly"),
    ("abs_capex", "Private new capital expenditure (CAPEX)", "Australian Bureau of Statistics", "https://data.api.abs.gov.au/rest/data/ABS,CAPEX", "CC BY 4.0", "Quarterly"),
    ("disr_req", "Resources and Energy Quarterly", "Dept of Industry, Science and Resources", "https://www.industry.gov.au/publications/resources-and-energy-quarterly-september-2026", "CC BY 4.0", "Quarterly"),
    ("disr_projects", "Resources and Energy Major Projects", "Dept of Industry, Science and Resources", "https://data.gov.au/data/dataset/resources-and-energy-major-projects", "CC BY 3.0 AU", "Annual"),
    ("aemo", "Aggregated price and demand", "Australian Energy Market Operator", "https://aemo.com.au/aemo/data/nem/priceanddemand/", "AEMO copyright permissions", "Daily"),
    ("ga_mines", "Australian Operating Mines", "Geoscience Australia", "https://services.ga.gov.au/gis/rest/services/AustralianOperatingMines/MapServer", "CC BY 4.0", "Annual"),
    ("usgs", "Mineral Commodity Summaries data release", "US Geological Survey", "https://doi.org/10.5066/P1WKQ63T", "US public domain", "Annual"),
]

GAPS = [
    ("Metallurgical coal", "Daily or monthly price", "No free source found", "DISR calendar- and financial-year prices"),
    ("Lithium", "Daily or monthly price", "No free source found", "DISR annual spodumene price"),
    ("Bauxite / alumina", "Monthly alumina price; any bauxite price", "No free source found", "DISR annual alumina price; LME aluminium shown as context only"),
    ("All commodities", "Daily benchmark prices", "No free source with clear reuse rights found", "World Bank monthly"),
    ("All commodities", "Production by state", "Not collected: state agencies publish in differing formats", "Mine locations (Geoscience) and exports by state of origin (ABS)"),
    ("Thermal and metallurgical coal", "Separate ABS export series and mine split", "ABS and Geoscience do not split coal here", "DISR annual volume and value by coal type"),
    ("Lithium", "ABS monthly exports by destination", "No separate SITC code", "DISR annual export value"),
    ("Copper, lithium, alumina, nickel", "Australian financial-year production and export volume", "Not in the September 2026 PDF extract; the spreadsheet reader only loads series it can check against a published figure", "USGS calendar-year mine output for Australia, once that source has run"),
    ("Coal", "World production by country", "USGS does not cover coal", "DISR trade by exporter and importer"),
    ("Lithium, copper, nickel, alumina", "Consumption by country and market balance", "No free machine-readable source found", "None"),
    ("Gold", "World Gold Council series", "Not automated: no tested direct download", "DISR gold demand and mine production"),
    ("Macro", "Western Australia electricity price", "AEMO NEM files exclude WA and NT", "None yet"),
    ("Industry", "News on developments, closures and policy", "No verified machine-readable feed", "Major projects list and mine status changes"),
]


def write(data_dir):
    for name, head, rows in (
        ("dim_commodity", ["commodity_key", "commodity", "sort_order", "trade_key", "mine_key", "benchmark",
                           "price_unit", "monthly_series_id", "limitation"], COMMODITIES),
        ("dim_source", ["source_id", "source_name", "publisher", "url", "licence", "expected_frequency"], SOURCES),
        ("gaps", ["commodity", "indicator", "reason", "substitute"], GAPS),
    ):
        with open(os.path.join(data_dir, f"{name}.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(head)
            w.writerows(rows)
