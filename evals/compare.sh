#!/usr/bin/env bash
# Run the full eval once per model against the Docker Compose backend, then build the report.
# backend/.env must point LLM_BASE_URL/LLM_API_KEY at OpenRouter and set EVAL_JUDGE_MODEL.
#   evals/compare.sh                       # the three free models, 3 repeats
#   REPEATS=1 IDS=1-10 evals/compare.sh z-ai/glm-5.3:free
set -euo pipefail
cd "$(dirname "$0")/.."

MODELS=("$@")
if [ ${#MODELS[@]} -eq 0 ]; then
  MODELS=("z-ai/glm-5.3:free" "google/gemma-4-31b-it:free" "nvidia/nemotron-3-ultra-550b-a55b:free")
fi

for model in "${MODELS[@]}"; do
  echo "=== $model"
  LLM_MODEL="$model" docker compose up -d --wait --force-recreate backend
  (cd backend && uv run python ../evals/run.py --repeats "${REPEATS:-3}" --ids "${IDS:-1-40}" ${EVAL_ARGS:-})
done

(cd backend && uv run python ../evals/report.py)
