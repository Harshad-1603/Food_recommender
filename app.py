from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.recommender_service import RecipeRecommenderService

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
LOGGER = logging.getLogger("nourishmatch_vercel")

ROOT = Path(__file__).resolve().parent
ARTIFACT_DIR = ROOT / "ui_artifacts"
REQUIRED_ARTIFACTS = (
    "final_hybrid_manifest.json",
    "recipe_priors.csv",
)

app = FastAPI(
    title="NourishMatch API",
    version="4.0.0",
    description="Vercel API for the health-aware hybrid recipe recommender.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


class RecommendationRequest(BaseModel):
    user_id: int = Field(default=1, ge=1)
    profile: dict[str, Any]
    feedback: list[dict[str, Any]] = Field(default_factory=list)
    top_k: int = Field(default=10, ge=1, le=10)


class SavedRequest(BaseModel):
    feedback: list[dict[str, Any]] = Field(default_factory=list)


def _find_recipe_files() -> list[Path]:
    """Return the deployed recipe catalogue files in deterministic order."""
    patterns = (
        "recipes_model_part_*.csv",
        "recipes_model_part_*.csv.xz",
    )
    for pattern in patterns:
        matches = sorted(ARTIFACT_DIR.glob(pattern))
        if matches:
            return matches

    for candidate in (
        ARTIFACT_DIR / "recipes_model.csv",
        ARTIFACT_DIR / "recipes_model.csv.xz",
    ):
        if candidate.is_file():
            return [candidate]

    return []


def quick_artifact_check() -> dict[str, Any]:
    missing = [
        name for name in REQUIRED_ARTIFACTS
        if not (ARTIFACT_DIR / name).is_file()
    ]
    recipe_files = _find_recipe_files()

    if not recipe_files:
        missing.append("recipe catalogue")

    if missing:
        return {
            "status": "degraded",
            "error": "Missing deployment artifact(s): " + ", ".join(missing),
            "artifact_dir": str(ARTIFACT_DIR),
            "missing": missing,
        }

    try:
        with (ARTIFACT_DIR / "final_hybrid_manifest.json").open(
            "r",
            encoding="utf-8",
        ) as handle:
            manifest = json.load(handle)

        required_recipe_columns = {"recipe_id", "name"}
        required_prior_columns = {
            "recipe_id",
            "cf_score",
            "content_score",
            "popularity_score",
            "nutrition_score",
        }

        # Keep health checks lightweight. Full file validation is performed
        # locally by tools/check_artifacts.py before deployment.
        for recipe_file in recipe_files:
            if recipe_file.stat().st_size <= 0:
                return {
                    "status": "degraded",
                    "error": f"{recipe_file.name} is empty.",
                }
            recipe_header = pd.read_csv(
                recipe_file,
                nrows=1,
                compression="infer",
            )
            missing_columns = sorted(
                required_recipe_columns - set(recipe_header.columns)
            )
            if missing_columns:
                return {
                    "status": "degraded",
                    "error": f"{recipe_file.name} has incomplete columns.",
                    "missing_recipe_columns": missing_columns,
                }

        prior_header = pd.read_csv(
            ARTIFACT_DIR / "recipe_priors.csv",
            nrows=1,
        )
        missing_prior_columns = sorted(
            required_prior_columns - set(prior_header.columns)
        )
        if missing_prior_columns:
            return {
                "status": "degraded",
                "error": "recipe_priors.csv has incomplete columns.",
                "missing_prior_columns": missing_prior_columns,
            }

        return {
            "status": "ok",
            "deployment": "vercel",
            "storage": "browser-local profiles",
            "artifact_mode": manifest.get(
                "artifact_mode",
                "project-export",
            ),
            "selected_model": manifest.get(
                "selected_model",
                "weighted_blending",
            ),
            "blend_weights": manifest.get("blend_weights", {}),
            "recipe_parts": len(recipe_files),
            "artifacts_present": [
                *list(REQUIRED_ARTIFACTS),
                *[path.name for path in recipe_files],
            ],
            "service_loaded": get_service.cache_info().currsize > 0,
        }
    except Exception as exc:
        LOGGER.exception("Artifact validation failed")
        return {
            "status": "degraded",
            "error": str(exc),
            "artifact_dir": str(ARTIFACT_DIR),
        }


@lru_cache(maxsize=1)
def get_service() -> RecipeRecommenderService:
    # Heavy catalogue loading is delayed until recommendations are actually requested.
    return RecipeRecommenderService(ARTIFACT_DIR)


@app.get("/api")
def api_root() -> dict[str, str]:
    return {"message": "NourishMatch API is running"}


@app.get("/api/health")
def health() -> dict[str, Any]:
    return quick_artifact_check()


@app.post("/api/recommendations")
def recommendations(payload: RecommendationRequest) -> dict[str, Any]:
    try:
        return get_service().recommend(
            app_user_id=payload.user_id,
            profile=payload.profile,
            feedback=payload.feedback,
            top_k=payload.top_k,
        )
    except Exception as exc:
        LOGGER.exception("Recommendation generation failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/saved")
def saved(payload: SavedRequest) -> dict[str, Any]:
    try:
        recipes = get_service().saved_recipes(payload.feedback)
        return {"count": len(recipes), "recipes": recipes}
    except Exception as exc:
        LOGGER.exception("Saved recipe lookup failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc
