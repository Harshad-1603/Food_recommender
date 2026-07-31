from pathlib import Path
import json

import pandas as pd

root = Path(__file__).resolve().parents[1]
artifacts = root / "ui_artifacts"

required = [
    "final_hybrid_manifest.json",
    "recipe_priors.csv",
]

missing = [
    name for name in required
    if not (artifacts / name).is_file()
]

recipe_files = sorted(
    artifacts.glob("recipes_model_part_*.csv")
)
if not recipe_files:
    missing.append("recipes_model_part_*.csv")

if missing:
    raise SystemExit(
        "Missing: " + ", ".join(missing)
    )

with (
    artifacts / "final_hybrid_manifest.json"
).open("r", encoding="utf-8") as handle:
    manifest = json.load(handle)

if manifest.get("artifact_mode") != "project-export":
    raise SystemExit(
        "Manifest artifact_mode is not project-export"
    )

total_rows = 0
for path in recipe_files:
    frame = pd.read_csv(path)
    if "recipe_id" not in frame.columns and "id" not in frame.columns:
        raise SystemExit(
            f"{path.name} has no recipe ID column"
        )
    if "name" not in frame.columns:
        raise SystemExit(
            f"{path.name} has no name column"
        )

    total_rows += len(frame)
    size_mb = path.stat().st_size / 1024 / 1024
    if size_mb >= 25:
        raise SystemExit(
            f"{path.name} is too large: {size_mb:.2f} MB"
        )
    print(
        f"{path.name}: "
        f"{len(frame):,} rows, {size_mb:.2f} MB"
    )

priors = pd.read_csv(
    artifacts / "recipe_priors.csv"
)
required_prior_columns = {
    "recipe_id",
    "cf_score",
    "content_score",
    "popularity_score",
    "nutrition_score",
}
missing_prior = (
    required_prior_columns - set(priors.columns)
)
if missing_prior:
    raise SystemExit(
        "recipe_priors.csv is missing: "
        + ", ".join(sorted(missing_prior))
    )

print("\nArtifact mode:", manifest["artifact_mode"])
print("Selected model:", manifest.get("selected_model"))
print("Recipe rows:", total_rows)
print("Prior rows:", len(priors))
print("READY")
