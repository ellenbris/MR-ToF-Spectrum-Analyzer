from pathlib import Path

import openpyxl


def load_workbook(file_path, data_only=True):
    """Load the original MR-ToF calibration workbook."""

    return openpyxl.load_workbook(
        file_path,
        data_only=data_only,
        read_only=True
    )


if __name__ == "__main__":

    # Locate the project and data directory
    project_dir = Path(__file__).resolve().parents[1]
    data_dir = project_dir / "data"

    # Find the Excel calibration workbook
    excel_files = list(data_dir.glob("*.xlsm"))

    if len(excel_files) != 1:
        raise ValueError(
            "Expected exactly one .xlsm file in data."
        )

    file_path = excel_files[0]

    print("Workbook:", file_path.name)

    workbook = load_workbook(file_path)

    print("\nAvailable worksheets:")

    for sheet in workbook.worksheets:
        print(
            f"{sheet.title}: "
            f"{sheet.max_row} rows, "
            f"{sheet.max_column} columns"
        )

    # Inspect the atomic mass databases
    ame_sheets = ["AME2020", "AME2013", "AME2003"]

    for sheet_name in ame_sheets:

        sheet = workbook[sheet_name]

        print("\n" + "=" * 70)
        print(sheet_name)
        print("=" * 70)

        # Inspect the first 12 rows of each database
        for row in sheet.iter_rows(
            min_row=1,
            max_row=12
        ):
            entries = []

            for cell in row:
                if cell.value is not None:
                    entries.append(
                        f"{cell.coordinate}: {cell.value}"
                    )

            print(" | ".join(entries))

    workbook.close()

    print("\nWorkbook loaded successfully.")