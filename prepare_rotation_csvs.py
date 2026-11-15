"""Normalize the three supplied Excel reference tables into runtime CSV files.

Run once when the source workbooks change. Runtime inference and model training
read the CSV outputs, so the API does not need an Excel reader installed.
"""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent


def main() -> None:
    rotation = pd.read_excel(ROOT / "Rotation_Practices table 1.xlsx")
    rotation.iloc[:, 0] = rotation.iloc[:, 0].ffill()
    rotation.to_csv(ROOT / "Rotation practice table 1.csv", index=False, encoding="utf-8-sig")

    statistics = pd.read_excel(ROOT / "Soil_Statistics table 3.xlsx", header=None)
    statistics.iloc[1:, 0] = statistics.iloc[1:, 0].ffill()
    statistics.to_csv(ROOT / "Soil statistics table 3.csv", index=False, header=False, encoding="utf-8-sig")

    suitability = pd.read_excel(ROOT / "Soil_Suitability table 2.xlsx")
    suitability.iloc[:, 0] = suitability.iloc[:, 0].ffill()
    suitability.to_csv(ROOT / "Soil suitability table 2.csv", index=False, encoding="utf-8-sig")

    for name in ("Rotation practice table 1.csv", "Soil statistics table 3.csv", "Soil suitability table 2.csv"):
        print(name, "written")


if __name__ == "__main__":
    main()
