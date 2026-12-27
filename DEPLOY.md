# Deploying FlowUI

| Part | Where |
|---|---|
| Frontend (static build) | Firebase Hosting: `https://flowui.studio` (`www` redirects to it; also `flowui-studio.web.app`) |
| API (FastAPI + job worker) | Cloud Run service `flowui-api`, region `us-west1` |
| Sign-in | Firebase Auth (Google, emailed link, optional password) |
| Images and videos | Cloud Storage for Firebase, bucket `flowui-studio.firebasestorage.app` |
| Database | Supabase Postgres (session pooler) |
| Secrets | Secret Manager: `openai-api-key`, `ark-api-key`, `database-url`, `canvas-url-secret`, `openrouter-api-key`; optional `stripe-secret-key`, `stripe-webhook-secret`, `meta-capi-token` and `ga4-api-secret` once pushed |

Firebase Hosting forwards `/api/**` to Cloud Run, so the app and the API share
one address (no CORS). The API runs as **at most one instance**. With
`MIN_INSTANCES=0` it shuts down a while after the last request, unless it has
jobs or step runs to finish (it then requests itself to stay up); with 1 it
stays up all the time.

## Upgrading video references

Before the first release with explicit video text references, follow the
[reference upgrade plan](contract/README.md#upgrading-video-text-references).
It includes a review of existing prompts, a backup and a rollback plan.
Deployment does not convert saved prompts automatically.

A workflow text action plans the batch and writes each result separately.
In `deploy/deploy.env`, `TEXT_PROVIDER_PER_MINUTE` sets
`CANVAS_TEXT_PROVIDER_PER_MINUTE` (default 60) for each API process. It
queues excess OpenAI text calls over a rolling minute. Set it to 0 to
disable this limit. Account limits and credit prices still apply per action.

## First deploy

Run everything from the repo root, on your Mac, signed in to `gcloud` and
`firebase` with the account that owns the project.

1. **Settings.** Copy the template and fill in the admins. **Anyone can sign up
   and sign in** to a deployed app, on the free plan:

   ```bash
   cp deploy/deploy.env.example deploy/deploy.env
   ```

   `deploy/deploy.env` is gitignored. Check `BUCKET` matches Firebase console →
   Storage.

2. **One-time Google Cloud setup.** Turns on the APIs, creates the API's
   service account and gives it the bucket, the secrets and link signing:

   ```bash
   deploy/setup.sh
   ```

3. **Secrets.** Copies `OPENAI_API_KEY`, `ARK_API_KEY`, `OPEN_ROUTER_KEY`,
   `DATABASE_URL` and, when set, both `STRIPE_LIVE_*` values, `META_CAPI_TOKEN` and `GA4_API_SECRET` from
   `backend/.env` into Secret Manager without printing them, and creates the
   media-link signing secret. **Both `ARK_API_KEY` and `OPEN_ROUTER_KEY` must be
   set:**
   the API deploy attaches both.

   ```bash
   deploy/push-secrets.sh
   ```

4. **API.** Builds the image with Cloud Build and deploys it. The first start
   creates the tables in Supabase.

   ```bash
   deploy/backend.sh
   ```

   It ends with a health check (`"status": "ok"`).

5. **Frontend.** Builds with `frontend/.env.local` and publishes Hosting and the Storage rules.
   This script enables public indexing. A plain `npm run build` produces a non-indexable preview.
   See [SEO and conversions](SEO-ANALYTICS.md) for Search Console verification, optional GA4 and
   Meta IDs, privacy review and post-release checks.

   ```bash
   deploy/frontend.sh
   ```

6. **Sign-in methods** (once). Firebase console → Authentication → Sign-in
   method: turn on **Google** and **Email/Password**, and within the latter
   **Email link (passwordless sign-in)**. Under Authentication → Settings →
   Authorized domains, the app's domain must be listed (the sign-in link
   returns to it). Leave **Phone** off.

7. **Try it.** Open `https://flowui.studio`, sign in with Google (a
   verified account), create a project, run a step, generate an image.
   Sign up with an emailed link too, using another address.
   Close the tab while a video generates, come back later, and check it
   finishes.

8. **Domain** (once). Firebase console → Hosting → Add custom domain:
   `flowui.studio`, and `www.flowui.studio` redirecting to it. Add the records
   it shows at the domain's registrar (Squarespace), removing the registrar's
   default ones. Then add `flowui.studio` under Authentication → Settings →
   Authorized domains, or sign-in is refused there.

## Later

- **Code changes:** `deploy/backend.sh` for the API, `deploy/frontend.sh` for
  the app.
- **Demos** (what signed-out visitors play through) live in the database,
  with their media in the same storage as everything else. Publish one from a
  finished project, after the API that reads it is deployed; everything in the
  project becomes public. Publishing the same name again replaces it. The
  commands are at the top of `backend/src/canvas_api/publish_demo.py`. The
  site's tour shows the demo named `ac-ad`. Until it's published, the
  demo shows an error, so the first time: `deploy/backend.sh`, then publish,
  then `deploy/frontend.sh`.
- **Admins or limits:** edit `deploy/deploy.env`, then `deploy/backend.sh`.
- **Rotating a key:** put the new key in `backend/.env`, then
  `deploy/push-secrets.sh` and `deploy/backend.sh` (a new revision reads the
  latest secrets).
- **Turn generation off right now** (e.g. if costs look wrong):

  ```bash
  gcloud run services update flowui-api --project flowui-studio --region us-west1 --update-env-vars CANVAS_GENERATION_OFF=1
  ```

  Set `GENERATION_OFF=1` in `deploy/deploy.env` too, so the next deploy keeps
  it off.
- **Logs and errors:** Cloud Run → `flowui-api` → Logs; exceptions are
  grouped in Error Reporting (turn on its email notifications there). The app
  logs failed generations, step runs, AI edits, browser errors and payment
  events there.
- **Your old local data:** `python -m canvas_api.copy_local_data` copies the
  old local app's global assets, instruction and workflow templates into a
  new collection of yours (see the help at the top of
  `backend/src/canvas_api/copy_local_data.py`). The importer enables white
  model reference and leaves model selections automatic because it cannot
  see which providers the destination API has configured.
- **Sharing:** whoever creates a collection owns it and pays for what's
  generated in it; they invite editors from its Share page.

## OpenRouter and payments

**Every deploy is open to sign-up and charges credits.** Anyone can create an
account on the free plan, and each such account can cost you up to about $4
every month (at most `NEW_FREE_PER_DAY` new ones a day). Publish the terms and
privacy changes (step 5) and set the daily limits before deploying. Admins
(`ALLOWED_EMAILS`) have the Creator plan free: 4,000 credits each month, and a
button on their billing page for 4,000 more. To give any other account credits,
with `DATABASE_URL` set to the live database:
`python -m canvas_api.grant_credits <email> <credits>`.

Do these in order.

1. **OpenRouter.** The deploy needs `OPEN_ROUTER_KEY` in `backend/.env`, pushed
   with `deploy/push-secrets.sh`. Try each model locally first (each try is
   billed); reference videos need the test bucket (`deploy/dev-bucket.sh`).
   New collections use GPT Image 2.6 Sunburst when the owner's plan allows it.
   With OpenRouter, a blank image setting falls back to FLUX.2 Klein 4B.
   Admins (`ALLOWED_EMAILS`) can also pick Seedance 2.0 Beijing (480p).
   OpenRouter is prepaid. When its credits or
   the key's limit run out, every model on it fails. Running videos hold some of
   the balance too. A `fal-api-key` secret from before is no longer used: delete
   it once you won't go back to an older API.
2. **Stripe in test mode, locally.** In `backend/.env`: `STRIPE_SECRET_KEY`
   (test). Create the products and prices, from `backend/`:

   ```bash
   docker run --rm --env-file .env -v "$PWD/src:/app/src:ro" flowui/backend:test python -m canvas_api.setup_stripe
   ```

   Forward webhooks with the Stripe CLI, and put the `whsec_…` it prints in
   `STRIPE_WEBHOOK_SECRET`:

   ```bash
   stripe listen --forward-to localhost:8788/api/stripe/webhook
   ```

   In the Stripe dashboard, set up Stripe Tax (or `CANVAS_STRIPE_TAX=0`
   locally) and the **customer portal**: allow plan changes between the three
   paid plans, prorated and invoiced at once for upgrades, at period end for
   downgrades and cancellations. List each plan's current price only: remove a
   replaced one, such as Studio's old $129.
   A plan whose price changes gets a new lookup key in `billing/plans.py`, and
   its old key stays listed there: subscribers on the old price are known by
   it, and keep paying it until you move them.
3. **Try it** with Stripe's test cards and test clocks: subscribe, renew, a
   failed card, upgrade, cancel, a top-up, a refund. Create a test promotion
   code in Stripe for 100% off the first subscription invoice. With a new
   customer, check that Checkout still requires a card when the total is
   zero. Check that a credit top-up has no promotion code field.
   **Replacing a price:** create the new one before deploying, but change the
   live portal only **after**: the app that is live until then doesn't know the
   new price's key, and would give no credits for it. For the same reason,
   don't roll the app back past such a deploy once someone has bought at the new
   price; fix forward.
4. **Live.** In Stripe live mode: run `setup_stripe --live` (the live key needs
   write access to Products and Prices for this), set up the portal and tax
   again, and add a webhook to `https://flowui.studio/api/stripe/webhook` with
   the events `checkout.session.completed`,
   `checkout.session.async_payment_succeeded`, `invoice.paid`,
   `invoice.payment_failed`, `customer.subscription.created`,
   `customer.subscription.updated`, `customer.subscription.deleted`,
   `charge.refunded`, `charge.dispute.created`. Put its secret in
   `STRIPE_LIVE_WEBHOOK_SECRET`. The restricted live key needs write access to
   Checkout Sessions, Customers, the customer portal and Subscriptions (deleting
   an account cancels them), and read access to Invoices, Invoice Payments, Prices, Products and Charges.
5. **Before deploying:** set the effective date in `terms.html`, `refunds.html`
   and `privacy.html` (in `frontend/public/`) to the day of the deploy, check
   the privacy policy still matches (it names OpenRouter, Stripe, Meta and the sign-in methods),
   and set the daily limits above 0.
6. **Turn it on:** `deploy/push-secrets.sh`, then `deploy/backend.sh` (it
   attaches the Stripe secrets once both exist) and `deploy/frontend.sh`.

**Google Analytics (optional).** Use the web stream’s `G-…` measurement ID for
`VITE_GA4_MEASUREMENT_ID` in `frontend/.env.local` and `GA4_MEASUREMENT_ID` in
`deploy/deploy.env`. Keep the matching Measurement Protocol secret in
`backend/.env` as `GA4_API_SECRET`. The backend deployment requires
`ga4-api-secret` in Secret Manager when the measurement ID is set. Review all
configured secrets before running `deploy/push-secrets.sh`, which versions
every populated secret. Leave both IDs empty to disable GA4.

**Meta Conversions API (optional).** Reports signups and purchases to Meta from
the server, for people who accepted the ad cookies (the frontend also needs
`VITE_META_PIXEL_ID`, see step 5). In Events Manager → the pixel → Settings →
Conversions API, generate an access token and put it in `backend/.env` as
`META_CAPI_TOKEN`; then `deploy/push-secrets.sh` and `deploy/backend.sh`.
Without the secret nothing is sent from the server. To see events in Events
Manager → Test events first, put that tab's code in `deploy/deploy.env` as
`META_TEST_EVENT_CODE` before deploying, and empty it (and deploy again) when done.

Jobs only advance while the instance is up. With `MIN_INSTANCES=0` it stops
when idle and the next request starts it (after a few seconds); while it has
jobs or step runs it requests `CANVAS_APP_URL/api/health` every minute, so
they finish after their tab is closed. `MIN_INSTANCES=1` (about $54 a month)
keeps it always up, so nobody waits for a start.

## Settings the deploy uses

`deploy/backend.sh` sets these on the service (everything else has a default):

| Variable | From |
|---|---|
| `OPENAI_API_KEY`, `ARK_API_KEY`, `DATABASE_URL`, `CANVAS_URL_SECRET` | Secret Manager |
| `FIREBASE_PROJECT_ID` | `PROJECT` |
| `CANVAS_STORAGE=gcs`, `CANVAS_BUCKET` | `BUCKET` |
| `CANVAS_ALLOWED_EMAILS` | `ALLOWED_EMAILS` |
| `CANVAS_NEW_FREE_PER_DAY` | `NEW_FREE_PER_DAY` |
| `CANVAS_WORKER_CONCURRENCY` | `WORKER_CONCURRENCY` |
| `--min-instances` | `MIN_INSTANCES` |
| `CANVAS_STRIPE_TAX`, `CANVAS_APP_URL` | `STRIPE_TAX`, `APP_URL` |
| `OPEN_ROUTER_KEY` | Secret Manager |
| `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` | Secret Manager, once both are pushed |
| `META_PIXEL_ID`, `META_TEST_EVENT_CODE` | the same names (default pixel: Flow UI Pixel; no test code) |
| `META_CAPI_TOKEN` | Secret Manager, once pushed |
| `GA4_MEASUREMENT_ID`, `GA4_API_SECRET` | Optional `G-…` measurement ID from `deploy/deploy.env` and matching `ga4-api-secret` from Secret Manager |
| `CANVAS_LIMIT_*_PER_DAY`, `CANVAS_GENERATION_OFF` | `LIMIT_*`, `GENERATION_OFF` |

Service shape: `--max-instances 1 --no-cpu-throttling` (CPU stays on while an
instance is up, so the job worker runs between requests), 1 CPU, 1 GiB, 300 s
request timeout. `MIN_INSTANCES` and `WORKER_CONCURRENCY` come from
`deploy/deploy.env`.

## If something fails

- **Build permission errors** in step 4: rerun `deploy/setup.sh` (it gives the
  build account `roles/run.builder`); new projects can take a minute to apply.
- **401 after signing in:** `FIREBASE_PROJECT_ID` must be `flowui-studio`, and
  the sign-in must come from `flowui.studio` (or another domain listed in
  Firebase Auth → Settings → Authorized domains).
- **"Verify your email":** the person hasn't clicked the link Firebase sent.
- **Images don't load (403 from storage.googleapis.com):** the service
  account needs Service Account Token Creator on itself; rerun
  `deploy/setup.sh`.
- **Database errors at start:** check `DATABASE_URL` is the *session pooler*
  string (port 5432, host `…pooler.supabase.com`) with the right password,
  then `deploy/push-secrets.sh` and `deploy/backend.sh`.
