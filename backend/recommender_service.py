from __future__ import annotations

import ast
import json
import math
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np
import pandas as pd

DEFAULT_BLEND_WEIGHTS = {
    "cf_score": 0.1545,
    "content_score": 0.3843,
    "popularity_score": 0.4329,
    "nutrition_score": 0.0283,
}

MEAT_TERMS = {
    "chicken", "beef", "pork", "lamb", "turkey", "bacon", "ham", "sausage",
    "veal", "duck", "venison", "prosciutto", "salami", "pepperoni", "gelatin",
}
FISH_TERMS = {
    "fish", "salmon", "tuna", "cod", "sardine", "anchovy", "prawn", "shrimp",
    "crab", "lobster", "mussel", "oyster", "trout", "tilapia", "seafood",
}
DAIRY_EGG_TERMS = {
    "milk", "cheese", "butter", "cream", "yogurt", "yoghurt", "egg", "eggs",
    "mayonnaise", "whey", "casein", "honey",
}
GLUTEN_TERMS = {
    "wheat", "flour", "bread", "pasta", "barley", "rye", "couscous",
    "breadcrumbs", "cracker", "tortilla", "noodle", "seitan",
}


def _safe_literal_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value]
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return []
    text = str(value)
    try:
        parsed = ast.literal_eval(text)
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
    except Exception:
        pass
    return [part.strip() for part in text.strip("[]").replace("'", "").split(",") if part.strip()]


def _normalise_array(values: Sequence[float]) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    if arr.size == 0:
        return arr
    finite = np.isfinite(arr)
    if not finite.any():
        return np.zeros_like(arr)
    lo = np.nanmin(arr[finite])
    hi = np.nanmax(arr[finite])
    result = np.zeros_like(arr, dtype=float)
    if hi - lo < 1e-12:
        result[finite] = 0.5
        return result
    result[finite] = (arr[finite] - lo) / (hi - lo)
    return np.clip(result, 0.0, 1.0)


def _percentile(values: pd.Series, higher_is_better: bool = True) -> np.ndarray:
    numeric = pd.to_numeric(values, errors="coerce")
    numeric = numeric.fillna(numeric.median() if numeric.notna().any() else 0.0)
    ranked = numeric.rank(method="average", pct=True).to_numpy(dtype=float)
    return ranked if higher_is_better else 1.0 - ranked


class RecipeRecommenderService:
    """Lightweight Vercel inference service using the final hybrid blend weights."""

    def __init__(self, artifact_root: str | Path) -> None:
        self.root = Path(artifact_root).expanduser().resolve()
        self.manifest_path = self.root / "final_hybrid_manifest.json"
        self.priors_path = self.root / "recipe_priors.csv"

        plain_parts = sorted(self.root.glob("recipes_model_part_*.csv"))
        compressed_parts = sorted(self.root.glob("recipes_model_part_*.csv.xz"))

        if plain_parts:
            self.recipe_paths = plain_parts
        elif compressed_parts:
            self.recipe_paths = compressed_parts
        else:
            self.recipe_paths = [
                path
                for path in (
                    self.root / "recipes_model.csv",
                    self.root / "recipes_model.csv.xz",
                )
                if path.is_file()
            ]

        if not self.recipe_paths:
            raise FileNotFoundError(
                "Required recipe catalogue not found. Expected "
                "recipes_model_part_*.csv or recipes_model.csv."
            )
        for path in (self.manifest_path, self.priors_path):
            if not path.is_file():
                raise FileNotFoundError(f"Required artifact not found: {path.name}")

        self.recipes = self._load_recipes(self.recipe_paths)
        with self.manifest_path.open("r", encoding="utf-8") as handle:
            self.manifest = json.load(handle)
        self.weights = self._resolve_weights(self.manifest)
        self.selected_model = str(self.manifest.get("selected_model", "weighted_blending"))
        self.artifact_mode = str(self.manifest.get("artifact_mode", "project-export"))
        self.prior_table = self._load_priors(self.priors_path)
        self._build_goal_scores()

    @staticmethod
    def _resolve_weights(manifest: dict[str, Any]) -> dict[str, float]:
        raw = manifest.get("blend_weights", {}) if isinstance(manifest, dict) else {}
        weights = {name: float(raw.get(name, DEFAULT_BLEND_WEIGHTS[name])) for name in DEFAULT_BLEND_WEIGHTS}
        total = sum(max(0.0, value) for value in weights.values())
        if total <= 0:
            return DEFAULT_BLEND_WEIGHTS.copy()
        return {name: max(0.0, value) / total for name, value in weights.items()}

    @staticmethod
    def _load_recipes(paths: Sequence[Path]) -> pd.DataFrame:
        frames = [pd.read_csv(path, compression="infer") for path in paths]
        recipes = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]
        if "id" in recipes.columns and "recipe_id" not in recipes.columns:
            recipes = recipes.rename(columns={"id": "recipe_id"})
        missing = {"recipe_id", "name"} - set(recipes.columns)
        if missing:
            raise ValueError(f"recipes_model.csv is missing columns: {sorted(missing)}")

        numeric_columns = [
            "minutes", "calories", "protein", "sugar", "sodium", "total_fat",
            "saturated_fat", "carbohydrates",
        ]
        for column in numeric_columns:
            if column not in recipes.columns:
                recipes[column] = np.nan
            recipes[column] = pd.to_numeric(recipes[column], errors="coerce")

        for column in ["name", "tags", "ingredients", "description", "recipe_text"]:
            if column not in recipes.columns:
                recipes[column] = ""
            recipes[column] = recipes[column].fillna("").astype(str)

        missing_text = recipes["recipe_text"].str.strip().eq("")
        recipes.loc[missing_text, "recipe_text"] = (
            recipes.loc[missing_text, "name"] + " "
            + recipes.loc[missing_text, "tags"] + " "
            + recipes.loc[missing_text, "ingredients"] + " "
            + recipes.loc[missing_text, "description"]
        )
        recipes["search_text"] = recipes["recipe_text"].str.lower()
        recipes["recipe_id"] = pd.to_numeric(recipes["recipe_id"], errors="coerce")
        recipes = recipes.dropna(subset=["recipe_id"]).drop_duplicates("recipe_id").copy()
        recipes["recipe_id"] = recipes["recipe_id"].astype(int)
        return recipes.reset_index(drop=True)

    def _load_priors(self, path: Path) -> pd.DataFrame:
        priors = pd.read_csv(path)
        required = {"recipe_id", "cf_score", "content_score", "popularity_score", "nutrition_score"}
        missing = required - set(priors.columns)
        if missing:
            raise ValueError(f"recipe_priors.csv is missing columns: {sorted(missing)}")
        priors["recipe_id"] = pd.to_numeric(priors["recipe_id"], errors="coerce")
        priors = priors.dropna(subset=["recipe_id"]).copy()
        priors["recipe_id"] = priors["recipe_id"].astype(int)
        priors = priors.groupby("recipe_id", as_index=False)[
            ["cf_score", "content_score", "popularity_score", "nutrition_score"]
        ].mean()
        table = self.recipes[["recipe_id"]].merge(priors, on="recipe_id", how="left")
        for column in ["cf_score", "content_score", "popularity_score", "nutrition_score"]:
            values = pd.to_numeric(table[column], errors="coerce")
            median = values.median() if values.notna().any() else 0.5
            table[column] = _normalise_array(values.fillna(median).to_numpy())
        return table

    def _build_goal_scores(self) -> None:
        low_cal = _percentile(self.recipes["calories"], higher_is_better=False)
        low_fat = _percentile(self.recipes["total_fat"], higher_is_better=False)
        low_sugar = _percentile(self.recipes["sugar"], higher_is_better=False)
        low_sodium = _percentile(self.recipes["sodium"], higher_is_better=False)
        high_protein = _percentile(self.recipes["protein"], higher_is_better=True)
        low_satfat = _percentile(self.recipes["saturated_fat"], higher_is_better=False)
        low_carbs = _percentile(self.recipes["carbohydrates"], higher_is_better=False)
        self.goal_scores = {
            "balanced": np.mean(np.vstack([low_cal, low_fat, low_sugar, low_sodium, high_protein, low_satfat, low_carbs]), axis=0),
            "weight loss": 0.40 * low_cal + 0.25 * high_protein + 0.20 * low_sugar + 0.15 * low_fat,
            "high protein": 0.55 * high_protein + 0.15 * low_cal + 0.15 * low_sugar + 0.15 * low_carbs,
            "low sugar": 0.60 * low_sugar + 0.20 * low_cal + 0.20 * high_protein,
            "low sodium": 0.65 * low_sodium + 0.20 * low_satfat + 0.15 * high_protein,
            "heart healthy": 0.35 * low_satfat + 0.30 * low_sodium + 0.20 * low_fat + 0.15 * high_protein,
            "low carb": 0.65 * low_carbs + 0.20 * high_protein + 0.15 * low_sugar,
        }

    @staticmethod
    def _contains_any(text: str, terms: Iterable[str]) -> bool:
        lowered = text.lower()
        return any(term in lowered for term in terms)

    def _diet_mask(self, diet: str) -> np.ndarray:
        diet_key = (diet or "No restriction").strip().lower()
        text = self.recipes["search_text"]
        mask = np.ones(len(self.recipes), dtype=bool)
        if diet_key == "vegetarian":
            mask = ~text.apply(lambda value: self._contains_any(value, MEAT_TERMS | FISH_TERMS)).to_numpy()
        elif diet_key == "vegan":
            mask = ~text.apply(lambda value: self._contains_any(value, MEAT_TERMS | FISH_TERMS | DAIRY_EGG_TERMS)).to_numpy()
        elif diet_key == "pescatarian":
            mask = ~text.apply(lambda value: self._contains_any(value, MEAT_TERMS)).to_numpy()
        elif diet_key == "gluten-free":
            mask = ~text.apply(lambda value: self._contains_any(value, GLUTEN_TERMS)).to_numpy()
        return mask

    @staticmethod
    def _clean_terms(profile: dict[str, Any], feedback_texts: list[str]) -> list[str]:
        terms: list[str] = []
        for value in profile.get("cuisines", []):
            terms.append(str(value).strip().lower())
        for value in profile.get("preferred_ingredients", []):
            terms.append(str(value).strip().lower())
        for key in ("diet", "health_goal", "spice_level", "cooking_skill"):
            value = str(profile.get(key, "")).strip().lower()
            if value and value not in {"no restriction", "balanced", "intermediate"}:
                terms.append(value)
        terms.extend(feedback_texts)
        seen: set[str] = set()
        return [term for term in terms if term and not (term in seen or seen.add(term))][:30]

    def _profile_match_score(self, profile: dict[str, Any], feedback: list[dict[str, Any]]) -> np.ndarray:
        positive_ids = {
            int(item["recipe_id"])
            for item in feedback
            if item.get("action") in {"like", "save", "cooked"} and "recipe_id" in item
        }
        feedback_terms: list[str] = []
        if positive_ids:
            liked = self.recipes[self.recipes["recipe_id"].isin(positive_ids)]
            for text in liked["search_text"].head(8):
                feedback_terms.extend(str(text).split()[:8])
        terms = self._clean_terms(profile, feedback_terms)
        if not terms:
            return np.full(len(self.recipes), 0.5, dtype=float)
        scores = np.zeros(len(self.recipes), dtype=float)
        search = self.recipes["search_text"]
        for term in terms:
            scores += search.str.contains(term, regex=False, na=False).to_numpy(dtype=float)
        return np.clip(scores / max(1, len(terms)), 0.0, 1.0)

    def _reason(self, row: pd.Series, profile: dict[str, Any]) -> str:
        reasons: list[str] = []
        preferred = [str(term).lower() for term in profile.get("preferred_ingredients", [])]
        text = str(row.get("search_text", "")).lower()
        matches = [term for term in preferred if term and term in text]
        if matches:
            reasons.append("matches " + ", ".join(matches[:2]))
        if float(row.get("goal_nutrition_score", 0.0)) >= 0.70:
            reasons.append(f"fits your {profile.get('health_goal', 'health')} goal")
        if pd.notna(row.get("minutes")) and float(row.get("minutes", 9999)) <= float(profile.get("max_minutes", 45)):
            reasons.append("fits your cooking-time limit")
        if float(row.get("popularity_score", 0.0)) >= 0.70:
            reasons.append("strong community signal")
        if float(row.get("profile_content_score", 0.0)) >= 0.35:
            reasons.append("close to your taste profile")
        return "; ".join(reasons[:3]) or "balanced match across taste, popularity and nutrition"

    @staticmethod
    def _ingredient_preview(value: Any, limit: int = 7) -> str:
        items = _safe_literal_list(value)
        return ", ".join(items[:limit]) if items else str(value)[:180]

    def recommend(
        self,
        app_user_id: int,
        profile: dict[str, Any],
        feedback: list[dict[str, Any]],
        top_k: int = 10,
    ) -> dict[str, Any]:
        top_k = int(np.clip(top_k, 1, 10))
        frame = self.prior_table.merge(self.recipes, on="recipe_id", how="inner")
        frame["profile_content_score"] = self._profile_match_score(profile, feedback)
        goal_key = str(profile.get("health_goal", "Balanced")).strip().lower()
        frame["goal_nutrition_score"] = self.goal_scores.get(goal_key, self.goal_scores["balanced"])

        allowed_lookup = dict(zip(self.recipes["recipe_id"], self._diet_mask(profile.get("diet", "No restriction"))))
        frame = frame[frame["recipe_id"].map(allowed_lookup).fillna(False)].copy()

        max_minutes = int(profile.get("max_minutes", 45))
        within_time = frame["minutes"].isna() | frame["minutes"].le(max_minutes)
        time_filtered = frame[within_time].copy()
        if len(time_filtered) >= top_k:
            frame = time_filtered

        avoided = [str(term).lower().strip() for term in profile.get("avoided_ingredients", []) if str(term).strip()]
        if avoided:
            blocked = frame["search_text"].apply(lambda text: any(term in str(text).lower() for term in avoided))
            frame = frame[~blocked].copy()

        feedback_map: dict[int, set[str]] = {}
        for item in feedback:
            if "recipe_id" not in item:
                continue
            feedback_map.setdefault(int(item["recipe_id"]), set()).add(str(item.get("action", "")))
        blocked_ids = {
            recipe_id for recipe_id, actions in feedback_map.items()
            if "dislike" in actions or "cooked" in actions
        }
        frame = frame[~frame["recipe_id"].isin(blocked_ids)].copy()
        if frame.empty:
            raise RuntimeError("No recipes remain after applying the selected restrictions.")

        frame["hybrid_model_score"] = sum(
            frame[column].to_numpy(dtype=float) * weight
            for column, weight in self.weights.items()
        )
        frame["hybrid_model_score"] = _normalise_array(frame["hybrid_model_score"])

        health_priority = float(profile.get("health_priority", 35)) / 100.0
        health_weight = min(0.35, max(0.0, health_priority))
        taste_weight = 0.18
        base_weight = max(0.45, 1.0 - health_weight - taste_weight)
        total = base_weight + health_weight + taste_weight
        base_weight, health_weight, taste_weight = [v / total for v in (base_weight, health_weight, taste_weight)]

        frame["final_score"] = (
            base_weight * frame["hybrid_model_score"]
            + health_weight * frame["goal_nutrition_score"]
            + taste_weight * frame["profile_content_score"]
        )
        frame = frame.sort_values("final_score", ascending=False).head(top_k).copy()
        frame["rank"] = np.arange(1, len(frame) + 1)

        output: list[dict[str, Any]] = []
        for _, row in frame.iterrows():
            output.append({
                "rank": int(row["rank"]),
                "recipe_id": int(row["recipe_id"]),
                "name": str(row.get("name", "Recipe")).title(),
                "minutes": None if pd.isna(row.get("minutes")) else int(round(float(row["minutes"]))),
                "calories": None if pd.isna(row.get("calories")) else round(float(row["calories"]), 1),
                "protein": None if pd.isna(row.get("protein")) else round(float(row["protein"]), 1),
                "sugar": None if pd.isna(row.get("sugar")) else round(float(row["sugar"]), 1),
                "sodium": None if pd.isna(row.get("sodium")) else round(float(row["sodium"]), 1),
                "ingredients": self._ingredient_preview(row.get("ingredients", "")),
                "tags": ", ".join(_safe_literal_list(row.get("tags", ""))[:5]),
                "score": round(float(row["final_score"]), 4),
                "reason": self._reason(row, profile),
                "score_breakdown": {
                    "final_hybrid": round(float(row["hybrid_model_score"]), 4),
                    "content": round(float(row["content_score"]), 4),
                    "collaborative_prior": round(float(row["cf_score"]), 4),
                    "popularity": round(float(row["popularity_score"]), 4),
                    "goal_nutrition": round(float(row["goal_nutrition_score"]), 4),
                },
            })

        notes = [
            "Cold-start mode: onboarding answers and browser feedback personalise the ranking.",
            "The validation-selected hybrid weights are applied to precomputed recipe-level component scores.",
            "Diet and allergy filters are keyword-based demonstration safeguards, not medical guarantees.",
        ]
        if self.artifact_mode == "demo":
            notes.insert(0, "Demo artifact mode is active. Replace the three files in ui_artifacts with your project exports.")

        return {
            "user_id": int(app_user_id),
            "model_name": f"{self.selected_model} + cold-start reranking",
            "artifact_mode": self.artifact_mode,
            "cold_start": True,
            "count": len(output),
            "recommendations": output,
            "notes": notes,
        }

    def saved_recipes(self, feedback: list[dict[str, Any]]) -> list[dict[str, Any]]:
        saved_ids = [int(item["recipe_id"]) for item in feedback if item.get("action") == "save" and "recipe_id" in item]
        if not saved_ids:
            return []
        frame = self.recipes[self.recipes["recipe_id"].isin(saved_ids)].copy()
        order = {recipe_id: index for index, recipe_id in enumerate(saved_ids)}
        frame["_order"] = frame["recipe_id"].map(order)
        frame = frame.sort_values("_order")
        rows: list[dict[str, Any]] = []
        for _, row in frame.iterrows():
            rows.append({
                "recipe_id": int(row["recipe_id"]),
                "name": str(row["name"]).title(),
                "minutes": None if pd.isna(row["minutes"]) else int(round(float(row["minutes"]))),
                "calories": None if pd.isna(row["calories"]) else round(float(row["calories"]), 1),
                "protein": None if pd.isna(row["protein"]) else round(float(row["protein"]), 1),
                "ingredients": self._ingredient_preview(row["ingredients"]),
            })
        return rows
