# -*- coding: utf-8 -*-
import sys
import openpyxl

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
wb = openpyxl.load_workbook(r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server\_gl_rebuild\recipes.xlsx", read_only=True, data_only=True)
print("sheets:", wb.sheetnames)
for sn in wb.sheetnames:
    ws = wb[sn]
    print("==", sn, "dims:", ws.max_row, "x", ws.max_column)
    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i >= 6:
            break
        print(i, [str(c)[:40] if c is not None else "" for c in row])