from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

SCORE_COLUMNS = [
    "cf_score",
    "content_score",
    "popularity_score",
    "nutrition_score",
]

RECIPE_COLUMNS = [
    "recipe_id",
    "id",
    "name",
    "minutes",
    "calories",
    "protein",
    "sugar",
    "sodium",
    "total_fat",
    "saturated_fat",
    "carbohydrates",
    "tags",
    "ingredients",
    "description",
    "recipe_text",
]

RECIPE_CHUNK_ROWS = 6_000
GITHUB_BROWSER_LIMIT_MB = 25.0


def find_file(root: Path, name: str) -> Path:
    direct = root / name
    if direct.is_file():
        return direct

    matches = list(root.rglob(name))
    if not matches:
        raise FileNotFoundError(f"Could not find {name} under {root}")

    return matches[0]


def clean_old_recipe_files(destination: Path) -> None:
    patterns = (
        "recipes_model.csv",
        "recipes_model.csv.xz",
        "recipes_model_part_*.csv",
        "recipes_model_part_*.csv.xz",
    )
    for pattern in patterns:
        for path in destination.glob(pattern):
            path.unlink(missing_ok=True)


def write_recipe_parts(
    source_csv: Path,
    destination: Path,
) -> list[Path]:
    header = pd.read_csv(source_csv, nrows=0).columns.tolist()
    selected = [
        column for column in RECIPE_COLUMNS
        if column in header
    ]

    if "recipe_id" not in selected and "id" not in selected:
        raise ValueError(
            "recipes_model.csv must contain recipe_id or id"
        )
    if "name" not in selected:
        raise ValueError(
            "recipes_model.csv must contain name"
        )

    clean_old_recipe_files(destination)

    output_paths: list[Path] = []

    for index, chunk in enumerate(
        pd.read_csv(
            source_csv,
            usecols=selected,
            chunksize=RECIPE_CHUNK_ROWS,
        ),
        start=1,
    ):
        output = (
            destination
            / f"recipes_model_part_{index:03d}.csv"
        )
        chunk.to_csv(output, index=False)
        output_paths.append(output)

    if not output_paths:
        raise RuntimeError("No recipe rows were written")

    oversized = [
        path for path in output_paths
        if path.stat().st_size / 1024 / 1024
        >= GITHUB_BROWSER_LIMIT_MB
    ]
    if oversized:
        names = ", ".join(path.name for path in oversized)
        raise RuntimeError(
            "These recipe parts exceed GitHub's browser upload "
            f"limit: {names}"
        )

    return output_paths


def build_recipe_priors(
    candidates: Path,
    destination: Path,
) -> Path:
    header = pd.read_csv(candidates, nrows=0).columns.tolist()
    required = ["recipe_id", *SCORE_COLUMNS]
    missing = [
        column for column in required
        if column not in header
    ]
    if missing:
        raise ValueError(
            f"Candidate file is missing columns: {missing}"
        )

    totals: dict[int, dict[str, float]] = {}
    counts: dict[int, dict[str, int]] = {}

    for chunk in pd.read_csv(
        candidates,
        usecols=required,
        chunksize=250_000,
    ):
        for score in SCORE_COLUMNS:
            chunk[score] = pd.to_numeric(
                chunk[score],
                errors="coerce",
            )

        grouped_sum = (
            chunk.groupby("recipe_id")[SCORE_COLUMNS]
            .sum(min_count=1)
        )
        grouped_count = (
            chunk.groupby("recipe_id")[SCORE_COLUMNS]
            .count()
        )

        for recipe_id in grouped_sum.index:
            recipe_id = int(recipe_id)
            totals.setdefault(
                recipe_id,
                {score: 0.0 for score in SCORE_COLUMNS},
            )
            counts.setdefault(
                recipe_id,
                {score: 0 for score in SCORE_COLUMNS},
            )

            for score in SCORE_COLUMNS:
                value = grouped_sum.at[recipe_id, score]
                if pd.notna(value):
                    totals[recipe_id][score] += float(value)
                counts[recipe_id][score] += int(
                    grouped_count.at[recipe_id, score]
                )

    rows = []
    for recipe_id in sorted(totals):
        row = {"recipe_id": recipe_id}
        for score in SCORE_COLUMNS:
            count = counts[recipe_id][score]
            row[score] = (
                totals[recipe_id][score] / count
                if count
                else 0.0
            )
        rows.append(row)

    output = destination / "recipe_priors.csv"
    pd.DataFrame(rows).to_csv(output, index=False)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Prepare normal split CSV artifacts for "
            "GitHub and Vercel."
        )
    )
    parser.add_argument("--source", required=True)
    parser.add_argument(
        "--destination",
        default="ui_artifacts",
    )
    args = parser.parse_args()

    source = Path(args.source).expanduser().resolve()
    destination = (
        Path(args.destination).expanduser().resolve()
    )
    destination.mkdir(parents=True, exist_ok=True)

    recipes = find_file(source, "recipes_model.csv")
    manifest = find_file(
        source,
        "final_hybrid_manifest.json",
    )
    candidates = find_file(
        source,
        "final_hybrid_test_candidates.csv",
    )

    recipe_parts = write_recipe_parts(
        recipes,
        destination,
    )

    with manifest.open("r", encoding="utf-8") as handle:
        manifest_data = json.load(handle)

    manifest_data["artifact_mode"] = "project-export"
    manifest_data["deployment_note"] = (
        "Real final-project artifacts using normal "
        "GitHub-safe split CSV recipe files."
    )

    manifest_output = (
        destination / "final_hybrid_manifest.json"
    )
    with manifest_output.open(
        "w",
        encoding="utf-8",
    ) as handle:
        json.dump(manifest_data, handle, indent=2)

    priors_output = build_recipe_priors(
        candidates,
        destination,
    )

    print("\nPrepared real project artifacts:")
    total_rows = 0

    for path in recipe_parts:
        rows = len(pd.read_csv(path, usecols=[0]))
        total_rows += rows
        size_mb = path.stat().st_size / 1024 / 1024
        print(
            f"  {path.name}: "
            f"{rows:,} rows, {size_mb:.2f} MB"
        )

    print(
        f"  {manifest_output.name}: "
        f"{manifest_output.stat().st_size / 1024 / 1024:.2f} MB"
    )
    print(
        f"  {priors_output.name}: "
        f"{priors_output.stat().st_size / 1024 / 1024:.2f} MB"
    )
    print(f"\nTotal recipe rows: {total_rows:,}")
    print("Artifact mode: project-export")
    print("READY FOR GITHUB AND VERCEL")


if __name__ == "__main__":
    main()
