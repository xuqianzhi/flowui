#!/usr/bin/env bash
# Build and deploy the API to Cloud Run, from backend/ (Cloud Build builds
# the Dockerfile; backend/.gcloudignore keeps .env out of the upload).
#
# One instance at most (the job worker lives inside it), none when idle unless
# MIN_INSTANCES=1: the server requests itself while it has work, so jobs finish
# (keep_awake.py). CPU stays on while an instance is up, so jobs keep running
# between requests ("instance-based billing").
. "$(dirname "$0")/common.sh"

# Settings are separated by "|" (emails contain "@" and lists contain ",").

ENV_VARS="^|^FIREBASE_PROJECT_ID=${PROJECT}"
ENV_VARS+="|CANVAS_STORAGE=gcs|CANVAS_BUCKET=${BUCKET}"
ENV_VARS+="|CANVAS_ALLOWED_EMAILS=${ALLOWED_EMAILS:-}"
ENV_VARS+="|CANVAS_LIMIT_TEXT_PER_DAY=${LIMIT_TEXT_PER_DAY:-200}"
ENV_VARS+="|CANVAS_TEXT_PROVIDER_PER_MINUTE=${TEXT_PROVIDER_PER_MINUTE:-60}"
ENV_VARS+="|CANVAS_LIMIT_IMAGES_PER_DAY=${LIMIT_IMAGES_PER_DAY:-50}"
ENV_VARS+="|CANVAS_LIMIT_VIDEOS_PER_DAY=${LIMIT_VIDEOS_PER_DAY:-10}"
ENV_VARS+="|CANVAS_GENERATION_OFF=${GENERATION_OFF:-0}"
ENV_VARS+="|CANVAS_NEW_FREE_PER_DAY=${NEW_FREE_PER_DAY:-50}"
ENV_VARS+="|CANVAS_WORKER_CONCURRENCY=${WORKER_CONCURRENCY:-4}"
ENV_VARS+="|META_PIXEL_ID=${META_PIXEL_ID:-1109153375489235}"
ENV_VARS+="|META_TEST_EVENT_CODE=${META_TEST_EVENT_CODE:-}"
ENV_VARS+="|CANVAS_STRIPE_TAX=${STRIPE_TAX:-1}|CANVAS_APP_URL=${APP_URL:-https://flowui.studio}"

SECRETS="OPENAI_API_KEY=openai-api-key:latest,ARK_API_KEY=ark-api-key:latest"
SECRETS+=",DATABASE_URL=database-url:latest,CANVAS_URL_SECRET=canvas-url-secret:latest"
SECRETS+=",OPEN_ROUTER_KEY=openrouter-api-key:latest"
# Payments, once the live Stripe secrets have been pushed. Until then people
# have their trial and granted credits, and can't buy more.
has_secret() { gcloud secrets describe "$1" --project "$PROJECT" >/dev/null 2>&1; }
if has_secret stripe-secret-key && has_secret stripe-webhook-secret; then
  SECRETS+=",STRIPE_SECRET_KEY=stripe-secret-key:latest"
  SECRETS+=",STRIPE_WEBHOOK_SECRET=stripe-webhook-secret:latest"
else
  echo "Note: no live Stripe secrets yet: nobody can buy credits."
fi
# Meta's Conversions API: signups and purchases reported from the server, for
# people who accepted the ad cookies (backend/src/canvas_api/ads.py).
if has_secret meta-capi-token; then
  SECRETS+=",META_CAPI_TOKEN=meta-capi-token:latest"
else
  echo "Note: no meta-capi-token secret yet: nothing is sent to Meta from the server."
fi

# Only a configured production property receives signed, consented conversions.
if [ -n "${GA4_MEASUREMENT_ID:-}" ]; then
  if ! has_secret ga4-api-secret; then
    echo "Set ga4-api-secret before enabling GA4 on the API." >&2
    exit 1
  fi
  ENV_VARS+="|GA4_MEASUREMENT_ID=$GA4_MEASUREMENT_ID"
  SECRETS+=",GA4_API_SECRET=ga4-api-secret:latest"
fi

gcloud run deploy "$SERVICE" \
  --project "$PROJECT" --region "$REGION" \
  --source "$ROOT/backend" \
  --service-account "$SA" \
  --allow-unauthenticated \
  --min-instances "${MIN_INSTANCES:-0}" --max-instances 1 \
  --no-cpu-throttling --cpu 1 --memory 1Gi \
  --concurrency 80 --timeout 300 \
  --set-secrets "$SECRETS" \
  --set-env-vars "$ENV_VARS" \
  --quiet

echo "Health check:"
URL="$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format 'value(status.url)')"
curl -fsS "$URL/api/health" && echo
