#!/usr/bin/env bash
# Build the image with Cloud Build, store it in Artifact Registry, and deploy it to Cloud Run.
# Usage: ./deploy.sh
# Keys come from .env (loaded into this shell below); never write literal keys in this file.
set -euo pipefail
cd "$(dirname "$0")"

set -a
source .env
set +a

for var in GCP_PROJECT_ID OPENAI_API_KEY MODEL_NAME FALLBACK_MODEL_NAME TAVILY_API_KEY GITHUB_PERSONAL_ACCESS_TOKEN; do
  if [[ -z "${!var:-}" ]]; then
    echo "Missing $var in .env" >&2
    exit 1
  fi
done

REGION="us-west1"
SERVICE="${CLOUD_RUN_SERVICE:-open-source-scout}"
REPOSITORY="${ARTIFACT_REPOSITORY:-open-source-scout}"
IMAGE="${REGION}-docker.pkg.dev/${GCP_PROJECT_ID}/${REPOSITORY}/${SERVICE}"

# Build and push the container image (Cloud Build builds for Cloud Run's x86 machines).
gcloud builds submit --project "$GCP_PROJECT_ID" --tag "$IMAGE"

# Deploy. max-instances 1 keeps every session's in-memory conversation on the same instance.
gcloud run deploy "$SERVICE" \
  --project "$GCP_PROJECT_ID" \
  --image "$IMAGE" \
  --platform managed \
  --region "$REGION" \
  --allow-unauthenticated \
  --memory 512Mi \
  --cpu-boost \
  --min-instances 0 \
  --max-instances 1 \
  --timeout 300 \
  --set-env-vars "OPENAI_API_KEY=${OPENAI_API_KEY},MODEL_NAME=${MODEL_NAME},FALLBACK_MODEL_NAME=${FALLBACK_MODEL_NAME},TAVILY_API_KEY=${TAVILY_API_KEY},GITHUB_PERSONAL_ACCESS_TOKEN=${GITHUB_PERSONAL_ACCESS_TOKEN},MCP_SERVERS_CONFIG=/app/mcp_config.json"

# To change the models on the live service without rebuilding:
#   gcloud run services update SERVICE_NAME --region us-west1 --update-env-vars MODEL_NAME=...,FALLBACK_MODEL_NAME=...
