"""Regenerate the XLSX test fixture."""

from pathlib import Path

from openpyxl import Workbook

workbook = Workbook()
sheet = workbook.active
for row in [
    ["city", "score", "score", "group", "mixed"],
    ["Oslo", 3, 6, "north", 1],
    ["Oslo", 3, 6, "north", 1],
    ["Lima", 9, None, "south", "nine"],
]:
    sheet.append(row)
workbook.save(Path(__file__).parent / "fixtures" / "sample.xlsx")
