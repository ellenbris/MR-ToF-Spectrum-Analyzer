# MR-ToF Spectrum Analysis
## Features

- Fast LST experimental data loading
- Interactive time-of-flight spectra
- Multiple experimental spectrum overlays
- Adjustable histogram bin width
- Raw and normalised count displays
- Time-of-flight calibration
- AME 2003, 2013, 2016, 2020 and 2026 mass catalogues
- Atomic and molecular species identification
- FAST MCA acquisition delay calculations
- Species prediction overlays
- Detection efficiency calculations
- Calibration and experimental session saving and restoration

## System requirements

- Windows
- Python 3.9 for the original development environment
- Sufficient memory for the experimental LST files being loaded

PyCharm is optional.

## Installation — Windows

1. Extract the complete MRToF_Analysis project folder.
2. Install a compatible version of Python and ensure Python is available on PATH.
3. Double-click `install.bat`.
4. The required Python packages will be installed in a local virtual environment.
5. Double-click `run.bat` to launch the application.

Installation is only required once unless the dependencies change.

## Manual installation

Open a terminal in the project directory and execute:

```bash
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
venv\Scripts\python.exe main.py
```

## Running from PyCharm

1. Open the MRToF_Analysis folder as a project.
2. Configure the Python interpreter using the project's virtual environment.
3. Install the packages specified in requirements.txt.
4. Run main.py.

## Experimental spectra

Use Open LST File to load the primary experimental spectrum.

Use Add LST to overlay additional experimental spectra acquired at the same number of revolutions.

Use Manage spectra to modify colours, visibility and normalisation, or remove comparison spectra.

Experimental flight times are not shifted or corrected automatically.

## Calibration

Select the appropriate AME version, reference ions, reference flight times and number of revolutions.

Apply the calibration to calculate predicted species flight times.

The user is responsible for selecting calibration parameters appropriate to the experimental data.

## Saving sessions

Use Save session to preserve calibration parameters, experimental file references, spectrum appearance, species overlays and plot settings.

Use Load session to restore a previously saved session.

Session JSON files contain references to experimental LST files, not copies of the experimental data. The original LST files must remain available.

## Database

The data directory contains the mass evaluation source files, calibration workbook and persistent SQLite database.

