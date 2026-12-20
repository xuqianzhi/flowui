#!/usr/bin/env bash
# One-time Google Cloud setup for local work (safe to run again): a private test
# bucket, and an account that can use only it. Local reference videos are copied
# there so providers can fetch them by web link; files are deleted after a day.
# The live bucket is never touched.
. "$(dirname "$0")/common.sh"
DEV_BUCKET="${DEV_BUCKET:-$PROJECT-dev}"
DEV_SA="flowui-local@$PROJECT.iam.gserviceaccount.com"
KEY_FILE="${KEY_FILE:-$HOME/.config/flowui/flowui-local-key.json}"
[ "$DEV_BUCKET" != "$BUCKET" ] || { echo "DEV_BUCKET must not be the live bucket" >&2; exit 1; }

if ! gcloud storage buckets describe "gs://$DEV_BUCKET" >/dev/null 2>&1; then
  echo "Creating the bucket gs://$DEV_BUCKET…"
  gcloud storage buckets create "gs://$DEV_BUCKET" --project "$PROJECT" --location "$REGION" \
    --uniform-bucket-level-access --public-access-prevention --soft-delete-duration=0
fi
RULES="$(mktemp)"
trap 'rm -f "$RULES"' EXIT
echo '{"rule":[{"action":{"type":"Delete"},"condition":{"age":1}}]}' >"$RULES"
gcloud storage buckets update "gs://$DEV_BUCKET" --lifecycle-file="$RULES"

if ! gcloud iam service-accounts describe "$DEV_SA" --project "$PROJECT" >/dev/null 2>&1; then
  echo "Creating the account $DEV_SA…"
  gcloud iam service-accounts create flowui-local --project "$PROJECT" \
    --display-name "FlowUI local development (test bucket only)"
fi
echo "Letting it use the test bucket…"
for attempt in 1 2 3 4 5 6 7 8 9 10; do # a new account takes a little while
  gcloud storage buckets add-iam-policy-binding "gs://$DEV_BUCKET" \
    --member "serviceAccount:$DEV_SA" --role roles/storage.objectUser >/dev/null && break
  [ "$attempt" = 10 ] && exit 1
  sleep 6
done

if [ ! -e "$KEY_FILE" ]; then
  echo "Creating its key file $KEY_FILE…"
  (umask 077 && mkdir -p "$(dirname "$KEY_FILE")" &&
    gcloud iam service-accounts keys create "$KEY_FILE" --iam-account "$DEV_SA")
fi
echo "Done. In backend/.env, set:"
echo "  CANVAS_LINK_BUCKET=$DEV_BUCKET"
echo "  CANVAS_LINK_KEY_FILE=$KEY_FILE"
