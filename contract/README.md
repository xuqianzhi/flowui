# contract/

`openapi.json` is the API contract between the backend and the frontend.
**It is generated — do not edit it by hand.**

```
backend/src/canvas_api/contract/*.py   (Pydantic models: the source of truth)
        │  make contract
        ▼
contract/openapi.json                  (committed, reviewed in diffs)
        │  npm run gen:api   (also run by make contract)
        ▼
frontend/src/api/schema.d.ts           (TypeScript types)
```

`backend/tests/test_api.py` fails if `openapi.json` is out of date with the
models, so a model change without `make contract` is caught by `make test`.

## Model in one paragraph

A **project** is one canvas. A **node** has a `kind` (`text | image | video`),
a prompt and kind-specific `params`. An **edge** `source → target` means the
target *references* the source. Generating a node creates a **job**; the
backend picks the provider and operation from the node's kind and its
references' kinds, and each reference resolves to the source node's
`selected_output_id`. A successful job produces an **output** (one "take"),
and image/video outputs point at a stored **asset**.

A node's `name` is its **ID** (the UI's word; `id` is the internal key):
optional, unique per project ignoring case, letters/digits/`_`/`-`. Video
steps and video node prompts reference text nodes explicitly with `@{name}`.
Step references inform the writer. In a video node, every explicit text
mention keeps its name in the scene. Preview and rendering include each
linked node's selected text once in a separate reference section, in order
of first mention. These descriptions guide appearance and continuity.
The scene supplies the actions and dialogue. Videos without text links
have no extra sections. Standalone text and image nodes still inline every
text occurrence.

Media references use bare IDs. In videos, `\{name}` keeps the word literal
without attaching the media. The preview and renderer remove those escape
characters.
Generated video drafts use the writer's list of selected media to protect
names in exclusions. Latin IDs match whole words, Chinese needs no spaces,
and the longest eligible ID wins.

The backend syncs links after prompt and ID changes, deletes, restores and
first outputs. Adding a link inserts a reference and removing it deletes
the mentions. Renames also update saved prompts of active workflow steps.

Nothing links out of a node without an ID (`no_id`); a mention that would
make a loop stays unlinked. So does a mention of a node of the same workflow
step that has no output yet: it is linked once that node has one, and until
then it is only text and doesn't hold up generating.
A video node's **white model** (`white_model_id`) is linked to it too, with or
without a mention, an ID or an output; deleting that link removes it.

A node may have a `name`: optional, unique in its project ignoring case and
spacing (`duplicate_name` otherwise). A node's `source` is `generate` (a
prompt and a model) or `upload` (a file placed from the project's
materials; it cannot generate, and its take has no job). A node given a
material's file, placed or uploaded into a step, carries its `material_id`;
that material can't be placed again (409 `already_added`) until the node is
deleted.

Nodes have no subtypes: a node is text, image or video, and its prompt says
what it is for. (Older "character" nodes became image nodes whose prompt
keeps their description and traits, the trait images as IDs.)

The UI calls a project's materials **Assets**. **Collection assets** belong to
a collection: each has a required name, unique in it, and every project has each
one as an uploaded node (named after it, with its own copy of the file), down the
left side of its canvas. The node is added when the project is next loaded
(`getProject`); one deleted from a canvas is not added again.

**Instructions** are plain text (up to 20,000 characters): a collection's
`instruction`, shared by every project in it, and each project's own
`description` (`updateProject`). Workflow steps and AI edits tell the model
both.

**Language** (`/settings`, `en` or `zh`, default `en`) controls the UI.
Workflow writers receive English framing and follow the language and
script of the user's brief. Workflow names and descriptions are user text.
Media labels such as “image 1” and “图片1” follow the prompt. For video,
the scene determines the language of labels and white model directions.
Linked background text can be in another language. The Beijing provider
always uses Chinese media labels. Old jobs can still include `job.input.language`.

**Workflows** (`contract/workflow.py`): each collection has some
(`/collections/{id}/workflows`), one active, which its projects run on. A
workflow is a name and a list of steps, each a `key`, a `name` (the user's
text, never translated), a node `kind`, a `description`, a default `count`
and a `carry`: `all` (every later step is given its results) or `none`
(only the ones a prompt mentions).

A node's `params.model` picks its model ("" is the default). A collection's
`node_defaults` and `default_video_ratio` are what new nodes start with.
New collections prefer GPT-6 Luna, GPT Image 2.6 Sunburst and Seedance 2.0.
An unavailable model stays blank to use the plan default. New nodes also
fall back to the owner's current plan when an inherited model becomes
unavailable. Explicit model choices and existing nodes are preserved.
`white_model_reference` starts enabled and lets the collection's video nodes
set a `white_model_id`.

A `runStep` request takes a prompt, count and optional `text_model`. A
text step first plans IDs and individual prompts in a structured response,
then writes one plain-text result per assignment. A batch of N results
normally takes N + 1 provider calls and counts as one text generation.
If one writer fails, queued writers stop, in-flight calls finish and the
batch is refunded. The existing nodes and last successful step instruction
remain available for individual runs.

Individual text generation uses the same context as the batch. It reads
the current collection instruction, project description, step definition,
last successful step prompt, carried outputs and node assignment. Mentioned
step inputs come before additional node inputs, once per source. At most
ten images are attached. Queued text jobs freeze the order, selected
outputs and image names (`job.input.text_image_names`, empty for older
jobs). Workflow writers get a description for a video, never its bytes.

Image and video steps only fill prompts. `generateStep` queues all eligible
nodes or, with `mode: "empty"`, those without a result. `completeStep`
accepts manual results. Video drafts and full rewrites follow the user's
scene and timing. Unless music is requested, audio-enabled prompts retain
dialogue and effects and ask for no background music. Silence is respected.
These are writer directions. The free video preview resolves the saved
prompt and inputs through the render planner without starting a job.

A step's count is how many nodes it has. A step with a default `count`
starts with that many empty nodes (no ID, prompt or result), placed when the
project is first opened. `setStepCount` adds empty nodes or removes the last
empty ones, never one with something in it (409 `workflow_blocked`).
`runStep` with `mode: "empty"` fills only the empty ones (its `count` is
ignored; the model is shown what the others hold); `mode: "all"`, the
default, replaces the step's nodes. Filling an old empty node whose type
differs from the step returns 409 `workflow_blocked` (`reason: slot_kind`).
Remove and recreate those empty nodes. `graph.runs` keeps the last
successful prompt and the latest attempt's count and status. A workflow node can be deleted like any other, but not
retyped (409 `workflow_locked`).

Deleting a node or edge is soft: it disappears from every response but is
kept (with its takes and files) so `restore` can undo it. Anything deleted
more than a day ago is erased when the API starts.

## Endpoints (all under `/api`)

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | liveness |
| GET | `/models` | original catalog for clients without per-image input pricing |
| GET | `/models/v2` | full catalog with image ratios, resolutions and quote requirements |
| GET | `/prices` | plans and top-ups; no sign-in |
| GET | `/me` | who you are, today's use and limits |
| DELETE | `/me` | delete the account (`{"confirm":"DELETE"}`, a recent sign-in) |
| GET | `/billing` | balance, plan and free uses |
| GET | `/billing/ledger` | changes to the balance, newest first |
| POST | `/billing/checkout` | a Stripe page to subscribe or top up |
| POST | `/billing/portal` | Stripe's page to change or cancel |
| POST | `/billing/refill` | admins: add the admin plan's credits again |
| POST | `/stripe/webhook` | Stripe's signed events |
| POST | `/client-errors` | a browser error for the server log; no sign-in |
| GET | `/demos/{slug}` | a published demo, as a project graph; no sign-in |
| GET | `/demo-assets/{id}/content` | a demo's media (signed link) |
| GET, POST | `/projects` | list / create |
| GET, PATCH, DELETE | `/projects/{id}` | whole graph / rename, viewport, description / delete |
| POST | `/projects/{id}/nodes` | create node |
| PATCH, DELETE | `/nodes/{id}` | edit / delete node |
| GET | `/nodes/{id}/outputs` | takes, newest first |
| POST | `/nodes/{id}/generate` | queue a job (202) |
| POST | `/projects/{id}/edges` | add reference (409 on cycle) |
| DELETE | `/edges/{id}` | remove reference |
| POST | `/projects/{id}/restore` | undo deletes (nodes with their takes, edges) |
| GET, POST | `/projects/{id}/materials` | list / upload (multipart `file`) materials |
| DELETE | `/materials/{id}` | remove from the library (placed nodes keep a copy) |
| POST | `/materials/{id}/place` | put a material on the canvas as an uploaded node, once until it is deleted |
| GET, POST | `/collections/{id}/assets` | list / upload (multipart `file` + `name`) a collection's assets |
| PATCH, DELETE | `/collection-assets/{id}` | rename / delete a collection asset |
| GET | `/collection-assets/{id}/content` | the file |
| GET, PUT | `/settings` | the app's language (`en`, `zh`) |
| GET, POST | `/collections/{id}/workflows` | a collection's workflows / add one |
| PUT, DELETE | `/workflows/{id}` | replace (version + 1) / delete (not the active one) |
| POST | `/workflows/{id}/activate` | make it the one the collection's projects run on |
| POST | `/projects/{id}/workflow/steps/{key}/run` | run a step with a prompt, into its empty nodes or in place of all (returns the graph) |
| PUT | `/projects/{id}/workflow/steps/{key}/count` | add or remove a step's empty nodes (returns the graph) |
| POST | `/projects/{id}/workflow/steps/{key}/generate` | generate an image or video step's nodes, all or those with no result (returns the graph) |
| POST | `/nodes/{id}/ai-edit` | suggest a changed or new prompt (or text result); nothing is saved |
| GET | `/nodes/{id}/video-prompt` | preview the resolved video prompt without creating a job |
| POST | `/nodes/{id}/takes` | a hand-written text take |
| GET | `/jobs/{id}` | job status |
| POST | `/jobs/{id}/cancel` | cancel while still waiting (409 `job_sent` once sent) |
| GET | `/assets/{id}/content` | media bytes |
| WS | `/projects/{id}/events` | `job.updated`, `output.created` |

Every error is `{"error": {"code", "message", "context"}}`; see `ErrorCode`.
Generating, running a step and AI edits answer 402 `insufficient_credits` when
the collection's owner can't pay. With billing on, they answer 403 `plan_limit`
for a model or video resolution the owner's plan lacks, and so does creating a
collection or project past the owner's limit. `GET /collections/{id}/plan` says
what the owner's plan allows there.

## Routing (what generate calls)

| Node kind | References | Operation |
|---|---|---|
| text | text inlined, images as vision input | `text_generate` |
| image | no image refs | `image_generate` |
| image | 1–10 image refs | `image_edit` |
| video | 0–9 image refs, 0–3 video refs | `video_generate` |

The node's model (see `listModels`) decides who runs it (`openai`,
`openrouter` or `seedance`; `fal` on past jobs), and may take fewer inputs
(FLUX.2 Klein 4B: 4 images; Veo 3.1: 3 images, no video). Admins are also
offered `seedance-2.0-beijing`; anyone else generating a node set to it gets
`seedance-2.0`.

Video inputs to standalone text and image nodes fail with `unsupported_ref`.
Workflow text nodes receive the video's prompt or an upload label.

For images, `aspect_ratio_by_size` maps stored sizes to ratio labels and
`resolution_by_quality` maps stored quality values to output
resolutions when the picker offers them. `auto` uses `medium`. Add
`credits_per_input_image` for each image in the job's references before
applying the plan discount to the output and inputs together.

For a model with `requires_quote`, send `quote` with the model ID in `model`
and the displayed discounted ceiling in `credits`. For step generation send
`quotes` keyed by node ID. The API prices the saved inputs independently.
Missing quotes, model mismatches or increased costs return 409 before any
charge or job. Refresh the catalog for `refresh_catalog` and check the
updated price before resubmitting for `quote_changed`.

## Upgrading video text references

Send `X-FlowUI-References: 2` when creating or updating nodes and running
video steps. With a missing header or version 1, the server converts bare
text IDs on these writes to explicit links for old clients. Refresh old
tabs after rollout. Their pickers cannot distinguish a literal name from
a reference. Reads use explicit video text references. An old implicit
link disappears from the graph and can be retired on the next link sync.

For the first upgrade, allow a maintenance window. No table change is
required. Review stored prompts before switching readers.

1. Rehearse on a restored copy. Pause edits, drain jobs and step runs,
   and take a private PostgreSQL backup including nodes, step runs, edges
   and jobs. Verify the backup by restoring it into a separate database.
   Count active text-to-video links and check for older invalid settings.

   ```sql
   SELECT e.project_id, count(*) FROM edges e
   JOIN nodes a ON a.id = e.source_node_id
   JOIN nodes b ON b.id = e.target_node_id
   WHERE e.deleted_at IS NULL AND a.deleted_at IS NULL AND b.deleted_at IS NULL
     AND a.kind = 'text' AND b.kind = 'video' GROUP BY e.project_id;

   SELECT project_id, count(*) FROM nodes
   WHERE kind IS DISTINCT FROM (params::jsonb ->> 'kind') GROUP BY project_id;
   ```

   Inspect any mismatches separately before opening affected projects.
   A graph link count misses unlinked names and step instructions.
2. Using the new backend package with `DATABASE_URL` set to the database
   under review, run the read-only export per project. Each report counts
   affected live video prompts and saved steps of the active workflow.
   Keep it private. Review inactive steps before reactivating them, and
   restored nodes before generating.

   ```sh
   python3 -m canvas_api.video_links export PROJECT_ID /secure/review.json
   ```

3. Check the source ID and context at each occurrence. Set only `link` to
   `true` to keep a reference or `false` for ordinary prose. Use a distinct
   file per project. Apply each reviewed file once while writes remain
   paused. A stale or incomplete review aborts the project transaction.

   ```sh
   python3 -m canvas_api.video_links apply PROJECT_ID /secure/review.json
   ```

4. Start the new API, then publish the matching web client. Compare links
   and free previews with the review, including intentionally unlinked
   names, repeated IDs and image order. Check saved step instructions.
   Reopen writes only after verification.
5. Before applying, discard the report to cancel. After applying but
   before reopening writes, restore the backup into a clean database and
   point the previous API and web release at that database. After new
   writes, preserve a fresh backup and prefer a forward fix. Older readers
   cannot interpret the new prompt syntax or the optional stored
   `jobs.input` key `text_image_names`. A downgrade requires reconciling
   new edits, removing that key from job input JSON on a restored copy,
   reviewing explicit and escaped references, and rebuilding links for
   the old reader. Restoring the original backup alone loses later edits.
