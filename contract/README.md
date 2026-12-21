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
optional, unique per project ignoring case, letters/digits/`_`/`-`. A prompt
mentions a node by containing its ID -- no "@" (longest existing ID wins;
Latin IDs only as whole words; Chinese needs no spaces). For every
generating node, links exist **exactly** when the prompt mentions the
source: the backend re-syncs links after every prompt, ID, delete or restore
change, and when a node gets its first output;
creating such a link appends the ID to the target's prompt and deleting one
removes the mentions.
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

**Language** (`/settings`, `language`: `en` or `zh`, default `en`): the
app's language. The backend words every prompt it writes in it: workflow
step instructions and headings, AI edit framing, plain text nodes' system
prompt, and how OpenAI prompts name reference images
("image 1" / "图片1"); each job records it (`job.input.language`). Workflow
definitions carry their labels, help and step prompts in every language
(`Localized`: `{"en": …, "zh": …}`); readers fall back to English.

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

`runStep` runs a step with a `prompt` (optional), a `count` and an optional
`text_model` (AI edits take one too). With the
instructions, what earlier steps carry and the nodes the prompt mentions
(text quoted, images sent to the model), a text model writes exactly that
many items (strict JSON schema, one retry): a text step's nodes' takes (each
node's prompt being what would make it), or an image or video step's
prompts, each referring to the mentioned nodes it uses. Image and video
nodes are only filled in; `generateStep` queues them (all, or with
`mode: "empty"` those with no result yet). `completeStep` fills a
step with results of your own.

A step's count is how many nodes it has. A step with a default `count`
starts with that many empty nodes (no ID, prompt or result), placed when the
project is first opened. `setStepCount` adds empty nodes or removes the last
empty ones, never one with something in it (409 `workflow_blocked`).
`runStep` with `mode: "empty"` fills only the empty ones (its `count` is
ignored; the model is shown what the others hold); `mode: "all"`, the
default, replaces the step's nodes. `graph.runs` keeps each step's last
prompt and count. A workflow node can be deleted like any other, but not
retyped (409 `workflow_locked`).

Deleting a node or edge is soft: it disappears from every response but is
kept (with its takes and files) so `restore` can undo it. Anything deleted
more than a day ago is erased when the API starts.

## Endpoints (all under `/api`)

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | liveness |
| GET | `/models` | the models you can pick, with their prices in credits |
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

Video references into text or image nodes fail with `unsupported_ref`.
