# NourishMatch — Complete GitHub/Vercel Package

This folder is ready to upload directly to a GitHub repository and import into Vercel.
It already contains the real final-project deployment artifacts.

## Important

- Do **not** run the preparation script again.
- Do **not** add `final_hybrid_test_candidates.csv` or the 101 MB `recipes_model.csv`.
- The large source files have already been converted into deployment-safe files.
- Every file in this package is below 25 MB.

## Real model configuration

- Selected model: `weighted_blending`
- Artifact mode: `project-export`
- Recipe rows: `44,405`
- Candidate rows aggregated: `1,370,664`
- Recipe-level prior rows: `34,093`

The backend applies the validation-selected hybrid weights from
`ui_artifacts/final_hybrid_manifest.json` to the component priors in
`ui_artifacts/recipe_priors.csv`, then performs profile-based health and taste reranking.

## GitHub upload

Upload everything in this folder to the repository root. `app.py` must be visible on the first page.

## Vercel settings

- Application Preset: **FastAPI**
- Root Directory: `./`
- Build Command: leave empty/default
- Output Directory: leave empty
- Install Command: default

## Verify after deployment

- `/api`
- `/api/health`
- `/`

The health response must show `artifact_mode: project-export`.
