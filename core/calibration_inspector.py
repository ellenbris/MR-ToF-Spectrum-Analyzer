from pathlib import Path

import openpyxl


project_dir = Path(__file__).resolve().parents[1]

excel_path = next(
    (project_dir / "data").glob("*.xlsm")
)

# Open the workbook in both reading modes
formula_book = openpyxl.load_workbook(
    excel_path,
    data_only=False,
    read_only=True
)

value_book = openpyxl.load_workbook(
    excel_path,
    data_only=True,
    read_only=True
)

formula_sheet = formula_book["new tof calibration"]
value_sheet = value_book["new tof calibration"]

# Important calibration parameters and outputs
cells = {
    "D1": "Selected nuclide",
    "F2": "Selected mass-to-charge ratio",
    "G2": "Requested revolutions",
    "H1": "Mass parameter",
    "Q1": "Reference 1 mass",
    "Q2": "Reference 2 mass",
    "S1": "Reference 1 ToF",
    "S2": "Reference 2 ToF",
    "V1": "Calibration coefficient a2",
    "V2": "Calibration coefficient b2",
    "X2": "Calibration revolutions",
    "AB2": "Outside calibration mass 1",
    "AB3": "Outside calibration mass 2",
    "AC2": "Outside ToF 1",
    "AC3": "Outside ToF 2",
    "AE2": "Calibration coefficient a1",
    "AE3": "Calibration coefficient b1",
    "L1": "F1 flight time",
    "L2": "MCP flight time",
    "M2": "Total outside flight time",
    "K5": "Expected ToF",
    "M7": "Check ToF",
    "O6": "FWHM",
    "P6": "Resolving power",
    "D12": "Electron mass"
}

print("CALIBRATION PARAMETERS")
print("=" * 70)

for cell, description in cells.items():

    print(f"\n{cell} - {description}")
    print("  Formula/input:", formula_sheet[cell].value)
    print("  Saved value:  ", value_sheet[cell].value)

# Inspect one complete species calculation
print("\nSPECIES CALCULATION - ROW 14")
print("=" * 70)

formula_row = next(
    formula_sheet.iter_rows(
        min_row=14,
        max_row=14,
        max_col=23
    )
)

value_row = next(
    value_sheet.iter_rows(
        min_row=14,
        max_row=14,
        max_col=23
    )
)

for formula_cell, value_cell in zip(
    formula_row, value_row
):

    if formula_cell.value is not None:

        print(f"\n{formula_cell.coordinate}")
        print("  Formula/input:", formula_cell.value)
        print("  Saved value:  ", value_cell.value)

formula_book.close()
value_book.close()

print("\nInspection complete.")