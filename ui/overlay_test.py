from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.widgets import CheckButtons

from core.species_database import SpeciesDatabase
from core.calibration import ToFCalibration
from core.species_predictor import predict_species
from core.species_search import search_species


# Load species catalogue
project_dir = Path(__file__).resolve().parents[1]
excel_path = next(
    (project_dir / "data").glob("*.xlsm")
)

database = SpeciesDatabase(excel_path)
species = database.load()


# Validated calibration configuration
calibration = ToFCalibration(
    mq1=84.91124115613057,
    mq2=132.90490338,
    tof1=44375.8436,
    tof2=55517.9956,
    outside_mq1=38.963157904910574,
    outside_mq2=84.91124115613057,
    outside_tof1=23.923962,
    outside_tof2=35.166135,
    calibration_revolutions=2000
)

ioi = "Cs-127"
revolutions = 2000
check_tof_ns = 54250771

selected = database.find_species(ioi).iloc[0]
selected_mq = selected["excel_mq"]


# Calculate predicted flight times
predictions = predict_species(
    species_table=species,
    calibration=calibration,
    selected_mq=selected_mq,
    revolutions=revolutions,
    check_tof_ns=check_tof_ns
)


# Find nearby species
matches = search_species(
    predictions=predictions,
    check_tof_ns=check_tof_ns,
    tolerance_ns=150
)


# Create plotting window
fig, ax = plt.subplots(figsize=(12, 6))

fig.subplots_adjust(
    left=0.25,
    right=0.95,
    bottom=0.15
)

ax.set_title("Predicted species positions")
ax.set_xlabel("Time of flight (ns)")
ax.set_ylabel("Illustrative line height")

ax.set_xlim(
    check_tof_ns - 250,
    check_tof_ns + 250
)

ax.set_ylim(0, 1.2)

ax.ticklabel_format(
    axis="x",
    style="plain",
    useOffset=False
)

ax.grid(alpha=0.2)


# Display selected check ToF
ax.axvline(
    check_tof_ns,
    color="black",
    linestyle="--",
    label="Check ToF"
)


# Create species overlays
lines = {}
labels = {}
checkbox_names = []

colors = plt.get_cmap("tab10")

for i, (_, row) in enumerate(matches.iterrows()):

    name = row["species"]
    tof = row["total_tof_ns"]
    color = colors(i % 10)

    # Unique name, including original catalogue row
    key = f"{name} [{row['excel_row']}]"

    line = ax.axvline(
        tof,
        color=color,
        linewidth=1.5
    )

    label = ax.text(
        tof,
        1.05,
        name,
        rotation=90,
        color=color,
        horizontalalignment="center",
        verticalalignment="top"
    )

    lines[key] = line
    labels[key] = label
    checkbox_names.append(key)


# Create species checkboxes
checkbox_ax = fig.add_axes(
    [0.02, 0.4, 0.20, 0.25]
)

checkbox_ax.set_title("Species overlays")

checkbox = CheckButtons(
    checkbox_ax,
    checkbox_names,
    [True] * len(checkbox_names)
)


# Toggle species visibility
def toggle_species(name):

    visible = not lines[name].get_visible()

    lines[name].set_visible(visible)
    labels[name].set_visible(visible)

    fig.canvas.draw_idle()


checkbox.on_clicked(toggle_species)

plt.show()