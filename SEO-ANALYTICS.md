# Public search pages, conversions and revenue

The search pages work independently of the tracking providers. The analytics module covers the conversion funnel and paid outcomes. Broader visitor tracking, product telemetry, session replay and PostHog remain out of scope.

## Public pages

The [Firebase Hosting configuration](https://firebase.google.com/docs/hosting/full-config) serves static HTML with clean URLs. Only `/api/**` goes to Cloud Run. The editor and dashboard still use hash routes on the application root. Public HTML contains only marketing and legal content. Private screens require the existing authentication and access controls. Search directives provide an additional indexing precaution.

| Page | Search intent and example |
| --- | --- |
| `/` | AI video generator and repeated video production |
| `/ai-video-workflow` | Reuse steps for a series, demonstrated with a self-heating mug |
| `/ai-product-video-generator` | Show a product benefit using four shots of a water bottle |
| `/batch-ai-video-generator` | Plan a batch of shots, review prompts and retry individual scenes |
| `/terms`, `/privacy`, `/refunds` | Policies and account questions |

The homepage covers the general generator query. Reuse and automation share the workflow guide. Keep Shorts, faceless videos and templates for a future release with distinct examples and reliable query data. The current choices reflect product fit. No search volume or ranking is assumed.

The Vite build uses the existing React views and local assets. Static homepage actions link to `/#/signin`, `/#/signup` and `/#/showcase` while the app starts. Guides have a separate entry point and load consent and authentication only when tracking is configured on the production domain. `frontend/scripts/generate-seo.mjs` renders the public HTML, social metadata, JSON-LD, sitemap, crawler rules and error page. The homepage describes the organization, site and web application. The guides describe their visible breadcrumbs. We omit unsupported ratings, prices, video dates and sitemap modification dates. Pricing still comes from the API. Validate markup with the [Schema.org validator](https://validator.schema.org/) and [Google Rich Results Test](https://search.google.com/test/rich-results) after publication. Valid markup alone does not guarantee a rich result.

To add a guide, add the slug and link label in `frontend/src/seo/links.ts`, then the example, title, description, steps and answers in `frontend/src/seo/pages.tsx`. Use a unique intent and a real, public example. The footer, related links and sitemap follow the same registry. Build checks read the actual HTML, check links and compare the canonical pages against the sitemap.

## Configuration before release

1. Review the copy, effective date and retention details in `frontend/public/privacy.html`. Have counsel confirm the consent wording, vendor terms, cross-border transfers and retention for the markets served. See the [ICO guidance on storage and access](https://ico.org.uk/for-organisations/direct-marketing-and-privacy-and-electronic-communications/guidance-on-the-use-of-storage-and-access-technologies/) and [Google consent guide](https://developers.google.com/tag-platform/security/guides/consent).
2. In [Search Console](https://search.google.com/search-console), check for an existing verified property. For the domain property `flowui.studio`, verify ownership with Google's DNS TXT record. Alternatively use the URL-prefix property `https://flowui.studio/` and put only the HTML verification token in `VITE_SEARCH_CONSOLE_VERIFICATION` before building. Keep the verification in place. See [verification methods](https://support.google.com/webmasters/answer/9008080).
3. In GA4 Admin, select or create a property and web stream for `https://flowui.studio`. Set the reporting time zone and currency. Turn off Enhanced Measurement, especially automatic page, history and form capture. Leave Google signals, advertising personalization and user-provided data collection off. Set a retention period consistent with the privacy review.
4. Copy the web stream’s measurement ID (`G-…`) to both locations below. The numeric stream ID serves a different purpose. In that stream's Measurement Protocol API secrets, create a dedicated secret. Keep it on the server. Leave these variables empty to disable GA4.
5. Keep the existing Meta Pixel and Conversions API settings if advertising is enabled. Check the stream and pixel independently. Confirm the existing Stripe webhook includes `invoice.paid`, `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `customer.subscription.deleted` and `charge.refunded` alongside the other billing events in [DEPLOY.md](DEPLOY.md).

| Location | Variables |
| --- | --- |
| `frontend/.env.local` | `VITE_GA4_MEASUREMENT_ID=G-…`, optional `VITE_SEARCH_CONSOLE_VERIFICATION`, existing `VITE_META_PIXEL_ID` |
| `deploy/deploy.env` | `GA4_MEASUREMENT_ID=G-…`, existing `META_PIXEL_ID`. Leave `META_TEST_EVENT_CODE` empty for live traffic. |
| `backend/.env` | `GA4_API_SECRET` and existing `META_CAPI_TOKEN`. The deployment uses Secret Manager. Never put secrets in Vite variables. |

## Events and attribution

`frontend/src/analytics/` owns browser consent, attribution, authentication changes and provider calls. `backend/src/canvas_api/analytics/` records server milestones and sends them with [GA4 Measurement Protocol](https://developers.google.com/analytics/devguides/collection/protocol/ga4/sending-events). The existing Meta server client stays in `ads.py`. Application hooks report successful actions to these modules. There is no additional runtime package or dashboard service.

| GA4 event | When it counts | Additional properties |
| --- | --- | --- |
| `landing_view` | Home or guide displayed with consent | `surface` |
| `demo_started`, `demo_opened` | Demo mounted, then ready | `surface` |
| `pricing_viewed`, `signup_started` | Pricing visible, or the signup form opened | `surface` |
| `sign_up` | Firebase identifies a new account and the API accepts it within the first day | Once per profile |
| `first_project_created` | Successful project creation | Once per profile |
| `first_generation`, `first_video_completed` | Successful generation by the initiating user, then first completed video | `media_kind` on first generation |
| `begin_checkout` | Live Stripe Checkout session created | `plan` or top-up selection |
| `purchase` | A confirmed positive payment from a signed live webhook | `transaction_id`, `currency`, `value`, `items`, `plan`, `payment_type` |
| `first_paid_subscription` | First observed positive subscription payment | `plan` |
| `subscription_cancelled` | Subscription ended | Once per subscription |
| `refund` | Increase in cumulative refunded amount for a recorded payment | Same `transaction_id`, currency and positive incremental `value` |

Consent starts measurement. Firsts are the first successful events observed during the consent period. A free invoice and a checkout return URL do not establish payment. Payment types are `new_subscription`, `renewal`, `upgrade` for a paid subscription update, `topup` or `subscription` when the reason is unavailable. Current billing uses USD. The plan comes from the positive invoice line’s billed price. Ambiguous or missing prices use `unknown`. A delayed paid invoice can count after cancellation without granting new credits. A refund arriving before payment can wait for the matching sale when the customer is already known. The dispatcher holds refund events until the corresponding purchase request succeeds. An expired or failed purchase cannot release a refund. Unmatched or unconsented transactions are excluded. Stripe and the billing ledger remain authoritative.

GA4 events include available `first_source`, `first_medium`, `first_campaign` and the corresponding `last_*` values. Use short campaign codes such as `?utm_source=newsletter&utm_medium=email&utm_campaign=spring`. Keep names, phone numbers, email addresses, prompts and other personal data out of campaign codes. Referrals use only the external host. A direct return preserves the last campaign. Account sync joins a browser client ID to a random user ID. Logout or an account change clears the browser association and rotates the browser ID. The account’s stored attribution remains available for server events until withdrawal or account deletion. Only newer campaign arrivals can replace the last campaign. Server events have stable event IDs and hashed transaction references. GA4 receives no project content or customer contact fields.

Advertising consent separately enables Meta PageView, CompleteRegistration and server Purchase. Registration uses a common event ID in the browser and server. Payment claims prevent repeated successful Meta sends for the same payment. A distinct Stripe notification can retry a rejected or interrupted send using the same Meta event ID, up to three attempts. The existing Meta integration uses matching data including hashed contact fields as described in the privacy notice. Advertising tags can travel through an email sign-in link. The receiving browser can hold eligible campaign codes in memory while a choice is pending. An explicit decline discards the pending signup. Never include sensitive information in links.

Both choices default off until granted. The browser waits for sign-in status before enabling either provider. Signed-out visitors use their local choices. For a signed-in account, each provider waits for the server to confirm its own grant on startup, account changes and reconnects. A failed check leaves that provider paused. The server keeps a separate decision and timestamp for each provider, so a passive refresh cannot override a later withdrawal.

Reopen **Cookie settings** in the home footer. Withdrawal removes local identifiers immediately. The browser retains an unsent withdrawal for the specific account and provider across logout and reload, retrying on reconnect or the next sign-in with that account. If storage is blocked, the browser displays a warning and can retry only while that page stays open. A signed-out change applies to the account on sign-in. Once synchronized, withdrawal deletes the relevant stored attribution and queued events. Already delivered events remain subject to provider retention. A legacy pending ad signup requires a matching signed-in user, consent and an account within its first day. Blockers, different devices, consent changes and incomplete sync can cause undercounting.

## Reports

- In Search Console, compare queries and pages by impressions, clicks, CTR and average position over consecutive 28-day periods. Review the indexing report and inspect excluded URLs, rendered HTML and Google's selected canonical.
- In GA4 Admin, register event-scoped dimensions for `first_source`, `first_medium`, `first_campaign`, their `last_*` counterparts, `surface`, `media_kind`, `plan` and `payment_type`. Avoid registering unique IDs. Mark `sign_up`, `first_video_completed` and `first_paid_subscription` as key events. Keep the standard purchase event.
- In Explore, build an open funnel with indirect steps for landing, signup start, signup, first project, first generation, first video, checkout and first paid subscription. Show elapsed time. Compare a demo segment with a direct signup segment. Also measure signup to first payment directly so people who skip steps count.
- For revenue, use a free-form exploration grouped by first or last source and campaign, with payment type and plan. Compare purchasers, purchases, purchase revenue and refunds. Filter purchases to renewals for returning subscribers. Use Stripe Billing for recurring revenue and churn. Reconcile gross payments and refunds by currency against Stripe before using any channel totals.

## Release and verification checklist

- [ ] Run `npm test`, `npm run build` and `FLOWUI_INDEX_SITE=1 npm run build` in `frontend/` and run the backend suite against disposable test data. Plain builds and local development use noindex. Keep the index flag off for previews.
- [ ] Verify both consent choices, decline, withdrawal, sign-in, logout and account switching using mocks or a separate test property. Check [Google's validation endpoint](https://developers.google.com/analytics/devguides/collection/protocol/ga4/validating-events) with synthetic payloads and a test secret. A successful HTTP response alone does not verify ingestion. Use [Stripe test events](https://docs.stripe.com/webhooks) with a test database. Never send fake production events.
- [ ] After approval, use the existing [deployment procedure](DEPLOY.md). If secrets changed, review all values before running `deploy/push-secrets.sh` because it versions other configured secrets too. Deploy the backend, then the frontend. The frontend script enables indexing. API startup creates the additional analytics tables under the migration lock with row-level security. A consented payment receipt and the Stripe event marker commit together. The dispatcher retries interrupted queue processing. Withdrawal removes pending receipts and reporting payloads. There is no historical import.
- [ ] Verify `/api/health`, public HTML, legal links, mobile and desktop rendering, an unknown path returning HTTP 404, and hashed dashboard and project navigation. Test Google popup and email-link sign-in. The [Firebase popup resolver](https://firebase.google.com/docs/auth/web/custom-dependencies) is requested when Google sign-in is selected.
- [ ] Complete ownership verification and submit [sitemap.xml](https://flowui.studio/sitemap.xml). Check [robots.txt](https://flowui.studio/robots.txt), inspect the homepage and guides, and verify the shared preview image. Recheck real-user Core Web Vitals as data arrives.
- [ ] Monitor genuine consented conversions in GA4 and Meta Events Manager. Confirm a single purchase per payment and check refund deltas. The server retries pending GA4 sends up to eight attempts within 70 hours while running. It clears sent or expired payloads and retains deduplication keys until withdrawal or account deletion. Provider outages may still lose events. To disable GA4, clear both measurement ID settings and redeploy both services. Leave billing data intact.

For low traffic, budget an estimated **$0–5 per month extra** on the existing infrastructure, assuming standard Google services and current hosting allowances. This is a planning estimate. Review actual database, secret storage, network and hosting usage. No paid analytics plan, ad spend or new subscription is required by this code.
