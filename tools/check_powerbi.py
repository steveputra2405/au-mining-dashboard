#!/usr/bin/env python3
"""Static checks on the generated Power BI project (no Power BI needed).

Checks: JSON parses; CSV headers match model columns; relationships, DAX and visual
references all point at columns or measures that exist; visuals fit their page and do
not overlap. It cannot prove that Power BI Desktop will open or evaluate the project.
"""
from __future__ import annotations

import csv
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PBI = os.path.join(ROOT, "powerbi")
NAME = "AustralianMiningDashboard"
errors: list[str] = []


def err(msg):
    errors.append(msg)


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def unquote(name):
    return name[1:-1].replace("''", "'") if name.startswith("'") else name


def load_model():
    columns, measures = {}, {}
    for path in glob.glob(os.path.join(PBI, f"{NAME}.SemanticModel", "definition", "tables", "*.tmdl")):
        lines = read(path).splitlines()
        table = unquote(lines[0].split(" ", 1)[1])
        columns[table] = set()
        i = 0
        while i < len(lines):
            line = lines[i]
            m = re.match(r"^\tcolumn ('(?:[^']|'')+'|\S+)", line)
            if m:
                columns[table].add(unquote(m.group(1)))
            m = re.match(r"^\tmeasure ('(?:[^']|'')+'|\S+) =\s*(.*)$", line)
            if m:
                name, body = unquote(m.group(1)), [m.group(2)]
                while i + 1 < len(lines) and lines[i + 1].startswith("\t\t\t"):
                    i += 1
                    body.append(lines[i])
                if name in measures:
                    err(f"duplicate measure {name}")
                measures[name] = "\n".join(body)
            i += 1
    return columns, measures


def check_dax(columns, measures):
    all_columns = {c for cols in columns.values() for c in cols}
    taken = {t.lower() for t in columns} | {c.lower() for c in all_columns}
    for name in measures:
        if name.lower() in taken:
            err(f"measure {name}: same name as a table or column")
    for name, body in measures.items():
        if body.count("(") != body.count(")"):
            err(f"measure {name}: unbalanced brackets")
        if body.count('"') % 2:
            err(f"measure {name}: unbalanced quotes")
        code = re.sub(r'"[^"]*"', '""', body)
        for table, col in re.findall(r"\b([A-Za-z_]\w*)\[([^\]]+)\]", code):
            if table not in columns or col not in columns[table]:
                err(f"measure {name}: unknown column {table}[{col}]")
        for ref in re.findall(r"(?<![\w\]])\[([^\]]+)\]", code):
            if ref not in measures and not ref.startswith("@") and ref not in all_columns:
                err(f"measure {name}: unknown measure [{ref}]")
        declared = set(re.findall(r"\bVAR\s+(\w+)", code))
        reserved = {"product", "first", "last", "date", "value", "year", "month", "min", "max", "sum", "lower", "upper"}
        if bad := declared & reserved:
            err(f"measure {name}: variable name clashes with a DAX word: {bad}")
    for a, b in dependencies(measures):
        if a == b:
            err(f"measure {a} refers to itself")


def dependencies(measures):
    for name, body in measures.items():
        for ref in re.findall(r"(?<![\w\]])\[([^\]]+)\]", re.sub(r'"[^"]*"', '""', body)):
            if ref in measures:
                yield name, ref


def check_relationships(columns):
    text = read(os.path.join(PBI, f"{NAME}.SemanticModel", "definition", "relationships.tmdl"))
    for t, c in re.findall(r"(?:fromColumn|toColumn): (\w+)\.(\w+)", text):
        if c not in columns.get(t, ()):
            err(f"relationship: unknown column {t}.{c}")


def check_csv(columns):
    # one-side keys of relationships must be unique and non-blank
    for table, key in (("dim_commodity", "commodity_key"), ("dim_source", "source_id"), ("dim_series", "series_id")):
        with open(os.path.join(ROOT, "data", f"{table}.csv"), encoding="utf-8", newline="") as fh:
            keys = [r[key] for r in csv.DictReader(fh)]
        if len(keys) != len(set(keys)) or "" in keys:
            err(f"{table}.{key} is not a unique, non-blank key")
    for table, cols in columns.items():
        if table in ("_Measures", "dim_date", "usgs_product"):
            continue
        path = os.path.join(ROOT, "data", f"{table}.csv")
        if not os.path.exists(path):
            err(f"missing data/{table}.csv")
            continue
        with open(path, encoding="utf-8", newline="") as fh:
            header = next(csv.reader(fh))
        if set(header) != cols:
            err(f"{table}: CSV columns {header} differ from model {sorted(cols)}")


def check_report(columns, measures):
    path = os.path.join(PBI, f"{NAME}.Report", "report.json")
    report = json.loads(read(path))
    json.loads(report["config"])
    count = 0

    def exists(entity, prop, kind, where):
        ok = prop in measures if kind == "Measure" else prop in columns.get(entity, ())
        if kind == "Measure" and entity != "_Measures":
            ok = False
        if not ok:
            err(f"{where}: unknown {kind.lower()} {entity}[{prop}]")

    def walk(node, aliases, where):
        if isinstance(node, dict):
            for kind in ("Column", "Measure"):
                if kind in node and "Property" in node[kind]:
                    ref = node[kind]["Expression"]["SourceRef"]
                    entity = ref.get("Entity") or aliases.get(ref.get("Source"))
                    exists(entity, node[kind]["Property"], kind, where)
            inner = dict(aliases)
            for source in node.get("From", []) if isinstance(node.get("From"), list) else []:
                inner[source["Name"]] = source["Entity"]
            for value in node.values():
                walk(value, inner, where)
        elif isinstance(node, list):
            for value in node:
                walk(value, aliases, where)

    for section in report["sections"]:
        boxes = []
        for container in section["visualContainers"]:
            count += 1
            config = json.loads(container["config"])
            filters = json.loads(container["filters"])
            single = config["singleVisual"]
            where = f"{section['displayName']} / {single['visualType']} at ({container['x']},{container['y']})"
            walk(single, {}, where)
            walk(filters, {}, where)
            selected = {s["Name"] for s in single.get("prototypeQuery", {}).get("Select", [])}
            for role in single.get("projections", {}).values():
                for item in role:
                    if item["queryRef"] not in selected:
                        err(f"{where}: projection {item['queryRef']} not in query")
            x, y, w, h = (container[k] for k in ("x", "y", "width", "height"))
            if x < 0 or y < 0 or x + w > section["width"] or y + h > section["height"]:
                err(f"{where}: outside the page")
            for bx, by, bw, bh, other in boxes:
                if x < bx + bw and bx < x + w and y < by + bh and by < y + h:
                    err(f"{where}: overlaps {other}")
            boxes.append((x, y, w, h, where))
    return len(report["sections"]), count


def main():
    for path in glob.glob(os.path.join(PBI, "**", "*"), recursive=True):
        if path.endswith((".json", ".pbip", ".pbir", ".pbism")):
            try:
                json.loads(read(path))
            except ValueError as exc:
                err(f"{os.path.relpath(path, PBI)}: invalid JSON ({exc})")
    columns, measures = load_model()
    check_dax(columns, measures)
    check_relationships(columns)
    check_csv(columns)
    pages, visuals = check_report(columns, measures)
    print(f"checked {len(columns)} tables, {len(measures)} measures, {pages} pages, {visuals} visuals")
    for e in errors:
        print("ERROR:", e)
    print("OK" if not errors else f"{len(errors)} problem(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
