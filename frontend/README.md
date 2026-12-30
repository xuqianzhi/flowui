# frontend/

The canvas UI: React + React Flow (`@xyflow/react` 12) + Zustand, built with
Vite. Runs as a dev server on http://127.0.0.1:5180 that proxies `/api` to
the backend on 8788, and opens in a chromeless Chrome window.

## Run

From the repo root:

```bash
./flowui            # start API + UI, open the window
./flowui --fake     # same, with offline placeholder images and videos (no API calls)
./flowui --stop     # close the window, stop both
./flowui --status
./flowui --install  # optional: a `flowui` command on PATH
```

Or by hand: `cd backend && docker compose up -d api`, then
`cd frontend && npm install && npm run dev`, and open http://127.0.0.1:5180.

## Using it

- **Signed out:** visitors get a landing page. "See how it works" and
  "Explore the example" open a guided demo that plays back a published
  project in the browser (nothing is generated or paid for): it opens on the
  finished ad over the collection's Workflows page, goes through the project
  in the basic view, and ends on the canvas. "Start free" and the demo's
  sign-up buttons open sign-up (Google, or a link emailed to you, with no
  password; locally, typing an email). Signing in is the same, or with the
  password set on **Account** (`PasswordRow.tsx`).
  The landing page lists the prices. These pages are English only.
- **Deleting an account** is at the bottom of `#/billing` (`DeleteAccount.tsx`).
- **Admins** (`CANVAS_ALLOWED_EMAILS`, local work included) have the
  Creator plan free: 4,000 credits each calendar month (UTC, expiring at its
  end) and a button on `#/billing` that adds 4,000 more.
- **Shared collections:** its owner pays, so editors see prices without their
  own free uses, and running short tells them to ask the owner.
- **Billing** (also linked from **Account**): your credits are in the header and lead to
  `#/billing` (plan, top-ups, history, Stripe's billing page; for an
  account once made by phone number, adding an email). Nodes and the text-model picker show each use's price, and a
  refused generation offers credits. Models and resolutions the payer's plan
  lacks are listed as locked, with an upgrade link; a refusal by the plan
  (also a collection or project too many) offers the plans.
- **Landing page:** "Start free" is the main button and "See how it works" opens the example.
  The signed-in app and the example load only when needed (`SignedInApp.tsx`, `showcase/LazyShowcase.tsx`).
- **Signed in:** the app opens at your collections. "FlowUI" at the top left
  goes back to the landing page (`#/home`), where "Dashboard" returns.
- **Browser errors** are sent to the server log (`src/reportErrors.ts`).
- **SEO and conversions.** The public build renders the landing page and guides at build time.
  The site's Cookie settings dialog asks separately about analytics and advertising.
  The guide entry point skips the main application and loads consent code only when configured.
  In development Vite resolves the three clean policy URLs to their public HTML files.
  Only configured providers with consent load on the production domain. See
  [SEO and conversions](../SEO-ANALYTICS.md) for setup, event definitions and verification.
- **Legal pages:** `/terms`, `/refunds` and `/privacy`, plain pages in `public/`,
  linked from the landing page, the sign-in page and the account page.
- **Language:** **English / 中文** under **Account**, at the bottom of the home page's left menu.
  It switches the UI. Generated text follows your brief. Reference labels
  such as `image 1` and `图片1` follow the prompt's script. The
  choice is remembered (on the backend, cached in the browser) until you
  change it. Most strings live in `src/i18n.ts`. [Custom error messages](#custom-error-messages)
  in `src/customErrors.ts` take precedence over general API translations.
- **Home pages** (signed in): a menu down the left edge (like the one inside a
  project) switches between full-height pages, each scrolling on its own.
  The address follows the page.
  - **Collections** (`#/`): every collection you own or edit, with
    **Invitations** to accept or decline on top, and **+ New collection**.
  - Inside a collection (`#/c/<id>`), its menu items:
    - **Projects**: its projects, newest first, with a cover, counts, and
      who is editing each right now. **+ New project** creates one; the
      owner can hover a card for **Delete**, or **Delete collection** (type
      its name to confirm).
    - **Assets** (`/assets`): named images and videos that every
      project in the collection gets, as uploaded nodes down the left side of
      its canvas (oldest first): projects already made get it when they're next
      opened. One deleted from a canvas stays deleted. **Upload** or drop files on the
      page: each is added at once, named after its file (with "_2", "_3"… if
      that name is taken). Names are required and unique in the collection
      (ignoring case) and become the node's ID; click one to rename it, or
      hover a card for ×. Renaming or deleting one leaves the projects' nodes
      as they are.
    - **Instruction** (`/instruction`): plain text every project in the
      collection shares (the AI follows it; projects show it read-only).
      Saved as you type; if someone else saved in between, it says so and
      offers **Reload**.
    - **Workflows** (`/workflows`): the collection's workflows; one is
      **Active** and every project runs on it. **Make active** switches all
      projects (steps the new one lacks are hidden, not deleted);
      **Copy from another collection…** brings one in.
    - **Settings** (`/settings`): the collection's name (saved on leaving the
      field), and what new nodes in the collection start with, however they're made: the **model** for text, image and video
      nodes, image size and quality, and video ratio (9:16 unless changed),
      length, resolution and sound. Both Seedream 5 models show image ratio.
      Lite makes 2K images. Seedream 5.5 offers 1K, 1.5K and 2K and charges
      one extra credit per image reference before discounts. New collections start with GPT-6 Luna,
      GPT Image 2.6 Sunburst and Seedance 2.0 when the owner's plan and
      server offer them. After a downgrade, new nodes use plan defaults
      for unavailable models. A workflow run's own video lengths win.
      Changing a default **model** also switches the nodes already in every
      project of the collection; their other settings stay (except ones the
      new video model can't make), and nodes with a white model stay on
      theirs if the new one takes none. Other changes leave existing nodes
      alone. **White model reference** (on for new collections) adds that tile
      to the projects' video nodes.
    - **Share** (`/share`): the people (owner and editors, with what each
      generated today), inviting an editor by email with daily limits
      (blank: no limit; the owner pays), pending invites, removing an
      editor, or leaving.
  - **Account** (`#/settings`): language, sign out, and today's usage by
    collection and person.
- **Two views**, switched by **Basic | Canvas** in a project's header
  (remembered in this browser). Both show the same project:
  - **Basic** (the default): one page per workflow step, with the step's
    form and its nodes as cards (click a card's ID to rename it). Under each step in the workflow bar, its
    results are listed with their IDs (click one to copy it).
  - **Canvas** shows every node. The open step appears in a panel on the
    right or below the canvas on screens 760 px wide or narrower. Use the
    canvas to add and link nodes, select them and move the view.
- Inside a project, **← Projects** goes back to its collection, and the
  name in the header can be edited in place.
- **One editor at a time:** opening a project takes its lock (renewed every
  20 s, released on leaving; see `src/store/lock.ts`). If someone else (or
  your other tab) holds it, the project opens **view only**: a banner says
  who, every control is off, and the view refreshes every 5 s; once they
  leave, **Start editing**. Your own other tab can be taken over.
- **Menu (down the left, under the header, both views):**
  - **Assets** — the project's uploaded images (PNG, JPEG, WebP) and
    videos (MP4, MOV). **Upload**, or drop files on the panel. Drag one onto
    the canvas to make it an *uploaded node*. Dropping files from Finder
    straight onto the canvas uploads and places them in one go. Basic has
    nothing to drag onto: **Add to project** under an asset makes the same
    node, left of the workflow's on the canvas. An asset with a node in the
    project (one a step was given included) shows **Added** and can't be
    added or dragged again until that node is deleted.
  - **Canvas** (**Nodes** in Basic) — every node by name, uploaded files
    first, and on the canvas a switch to show or hide links. Rename here,
    or click a row to go to the node: the canvas selects it and brings it to the middle; Basic opens its
    step and scrolls to its card. Nodes outside the workflow have no card,
    so Basic lists them faded.
  - **Instruction** — the collection's instruction (read-only here) and
    **Describe this video**, the project's own description. Editing it
    (saved as you type) changes only this project.
- **IDs:** optional, shown above each node; click to edit (Enter saves,
  Escape cancels). Unique in the canvas (ignoring case), and made of letters
  (any script), digits, `_` and `-`. A node needs an ID before anything can
  use its output: without one its output handle is a grey circle (hover it
  for why). Uploaded nodes start out with an ID made from the file name,
  and prompts that already contain it are linked to them.
- **Using another node's output** — type `@` and select a node. In a video
  step's instruction, `@{name}` gives the prompt writer that text as context.
  In a video node, each `@{name}` keeps the name in **Scene Instructions**.
  The selected text appears once per linked node in **Reference Context**
  to guide appearance and continuity. Write the actions and dialogue you
  want in the scene itself. Ordinary words in video prompts stay literal
  even if a text node has the same name. Other references use bare IDs.
  Latin IDs match as whole words and Chinese needs no spaces.
  Write `\{name}` in a video prompt to mention media without attaching it.
  This also lets generated prompts exclude characters by name.
  The eye button waits for the prompt and referenced text edits to save,
  then previews the resolved video prompt at no charge. Check the media
  labels, reference context and any white model directions here.
  Deleting the ID from the text removes the link: a node's inputs are
  exactly the IDs its prompt contains. Every new link -- dragged onto a
  node, or made from the drag-to-create menu -- adds the source's ID to the
  target's prompt; deleting a link removes it from there. Renaming an ID
  updates every prompt that contains it; removing an ID disconnects
  everything that used it. An ID that would make a loop stays unlinked
  (shown in red and struck through, with a warning on the node).
- **Uploaded nodes** hold a file: no prompt, no inputs, no Generate. Connect
  their output into an image or video node to use the file there.
- **Layout:** each workflow step's nodes are a column, left to right in the
  workflow's order; running a step pushes later steps' columns right of it.
  **Clean up** (in the header) lays the steps out that way again, then lines
  every other node up on the nearest free spot of the grid.
- **Add a node:** double-click empty canvas. The tabs on a node switch it
  between **Image · Video · Text**. There are no node subtypes: what a node
  is for comes from its prompt (and, for workflow nodes, their step).
- **Add a connected node:** drag from a node's handle and let go on empty
  canvas, then pick Image, Video or Text. Dragged from an output (right),
  the new node uses it; from an input (left), the new node feeds it.
- **Connect existing nodes:** drag from one node's right handle to another's
  left handle. Loops are refused.
- **Generate:** type a prompt, pick a model (its price shows beside it) and
  press **Generate** at the bottom of the node (or ⌘↵). An image or video
  waits 3 seconds before it is sent: until then **Cancel** refunds it, and a
  step has **Cancel N** for all its waiting ones. Every node is the same size; images and videos keep their shape
  inside the preview.
- **Inputs** show over the preview as ID thumbnails, in the order the
  prompt first mentions them, which is the order they are sent to the model
  (the backend turns each ID in the prompt into the name the model expects).
- **White model reference** (the first tile of a video node's inputs, where
  the collection's settings turn it on): another video of the project whose
  camera and motion to copy. The tile, larger than the others, is a cube until
  one is picked; then it shows that video, outlined and marked with a cube, and
  only there, even if the prompt mentions it too. Clicking it changes or removes
  it. Picking one moves the node to a model that takes one, at that video's
  length and shape (node/whiteModel.ts), and the model picker then lists only
  such models.
- **Video settings:** model, ratio, length (4-15s), resolution (480p by
  default) and audio, limited to what the model makes (changing the model
  adjusts them). Seedance 2.0 Beijing (admins only) is 480p. Videos take a few
  minutes; the node shows a running timer.
- **Hand and Select tools** (H / V, or the buttons bottom left): with the
  hand, dragging empty canvas moves the view; with select, dragging draws a
  selection box (what it touches), and holding Space moves the view.
  ⌘/Ctrl/Shift-click adds to the selection; ⌘A / Ctrl+A selects every node,
  Esc clears. The wheel and the +/- buttons zoom; dragging in the map in
  the corner moves the view.
- **Delete:** the trash icon in a node's header or in its row of the menu's
  list of nodes (both views), or Backspace on the canvas. Connections
  touching a deleted node go with it, and so do its jobs: one already sent
  to the model is still charged.
- **Undo / redo:** ⌘Z / ⌘⇧Z (Ctrl+Z / Ctrl+Y), or the arrows in the header.
  Covers adding (also from materials), deleting (takes included),
  connecting, moving, renaming, kind and settings changes, and prompt edits
  (one step per pause in typing). Inside
  a text box, ⌘Z is the box's own text undo. The history lasts while the
  project is open; deleted items are erased for good a day later.
- Everything saves automatically (prompts after a short pause, and on
  leaving a project).

Images and standalone text nodes cannot take video inputs. Workflow text
can use a video's prompt or an upload label. It never receives video frames.

## The workflow

A **workflow** belongs to a collection (**Workflows** in its menu); every
project in it runs on the active one. Creating a collection in the web app
starts it with **General Video**. To reuse another collection's workflow,
open **Workflows** afterward, copy the workflow and activate the copy.
Existing collections keep their saved workflows.
After **Describe this video**, the four steps are
**Script** (text) → **Visual references** (images) →
**Storyboard** (text) → **Video generation** (video).

Script and Storyboard start with one text node each. Set the number of
reference images you need. You can select any step in the workflow bar.
When you reopen a project it resumes at the first unfinished step.
Script, Visual references and Storyboard
automatically share their results with later steps. Video generation follows
the current storyboard scene unless you explicitly direct otherwise. Without
a storyboard it uses the script or project description. Set the count to one
clip per scene, up to 20 clips per step. Split longer stories across projects.
Review each prompt before rendering.

- **Designing**: a workflow is a name and a list of steps; each step has a
  name, what it makes (text, image, video), a description (sent to the AI,
  shown read-only in projects), a default count, and its **context for later
  steps**: *Automatic* (every later step is given its results) or *Only when
  @* (a later step sees one only if its prompt mentions it). Names are your
  own text and are never translated. Changes save automatically after a short
  pause or when you leave a field. Switching workflows or opening a project
  waits for pending changes. A failed save keeps your draft open. After a
  conflict, reload the saved version or duplicate a valid draft to keep both.
  After changing a step's type, remove and recreate any old empty nodes in
  that step before filling them.
- **A step's count** is the number of nodes it has: **+** adds an empty one,
  **−** removes one. It can't go below the nodes that hold a prompt or a
  result; delete those on their cards. A step with a default count starts
  with that many empty nodes.
- **Running a step**: write an instruction for it (optional). The collection's instruction, the project's description
  and the nodes it mentions (their text; images are shown to the model) go
  to the text model:
  - In a text step **Generate** fills empty nodes. **Regenerate all** plans
    fresh IDs and prompts, then writes each result with the same context as
    its individual arrow. The batch costs one text generation. If it fails,
    existing results and the last successful instruction stay in place.
  - an image or video step has two rows of buttons. **1 Fill in prompts**
    writes into the empty nodes (referring to the mentioned nodes each uses;
    check or edit them), and **Refill all** replaces every node. Then **2
    Generate** makes the nodes without a result, and **Regenerate all** a new
    version of every node (videos ask first: each is a paid job).
  New video drafts and full rewrites follow your scene and timing. With
  audio enabled, they keep dialogue and effects and request no background
  music unless you ask for music. Silent clips stay silent. Review the
  prompt before rendering. The renderer does not add these writing rules.
  The button for all appears once there is something to replace or redo.
  Or **Provide my own**: type the texts, or upload the files, yourself (this
  replaces the step's nodes).
- **Each node**: flip through versions; click a text result to type over it
  (saved as a new version when you click away); change its prompt (or a
  step's text result) with **Edit prompt with AI** (say what to change, or
  nothing to have it written anew from the context); generate it again. A
  step's node selector moves the view to a node. While the AI writes a
  step, its nodes' **Generate**, **Edit prompt with AI** and delete wait
  until it's done.
- **Step 0, Describe this video:** every project's workflow starts with it,
  before the steps designed in the collection (it isn't listed there). Its
  page is the same as the menu's **Instruction** panel, so what's typed in
  one shows in the other. It's optional, ✓ once there's a description, and
  where a project with nothing described or made yet opens.
- **The workflow bar** shows each step (✓ once every node has an output,
  with how many are made). Workflow nodes show their step and number, can be
  deleted (and undone), and can't be switched to another kind.

## Custom error messages

Add a rule to `src/customErrors.ts` with a match condition and English and
Chinese guidance. Prefer a structured API code and reason when available.
Saved jobs and workflow runs have only a message, so match the provider and
the specific failure. The first match wins. `errorText` uses the existing
fallback for other errors and leaves the raw job record intact. Include a
matching and a nonmatching case in `tests/customErrors.test.mjs`.

## Layout

```
src/
  api/        schema.d.ts (generated), types.ts, client.ts (typed fetch)
  auth.ts     sign-in (Firebase: Google, emailed link, password; dev sign-in on `npm run dev`)
  i18n.ts     English/Chinese strings, the language setting, useT()
  router.ts   hash routes: #/ (collections), #/settings, #/billing,
              #/c/<id>[/<section>], #/project/<id>
  projectView.ts  which view a project is shown in
  showcase/   the guided demo for signed-out visitors: Showcase.tsx, Guide.tsx
              (its tour, written for the air-conditioner ad demo; it opens on
              ac-ad.mp4, the finished ad), demoModels.ts (the models
              its pickers offer, copied from the backend), demoServer.ts (a
              pretend API in the browser that plays back a published demo,
              GET /api/demos/{slug}; publishing: see DEPLOY.md)
  landing/    the landing page's styles (landing.css) and animated parts
              (HeroDemo.tsx, Compare.tsx, Pricing.tsx, Steps.tsx with MiniWorkflow.tsx).
              Illustrations and example media live in assets/landing/.
              Shared fonts and licenses live in public/fonts/.
  pages/      HomePage.tsx (collections and projects), CollectionAssets.tsx,
              CollectionInstruction.tsx, WorkflowDesigner.tsx, Share.tsx,
              CollectionSettings.tsx, Settings.tsx, DeleteAccount.tsx,
              LegalLinks.tsx, authMessage.ts, SignIn.tsx (sign-in page and the gate in front
              of the app; EmailForm.tsx, GoogleButton.tsx), PasswordRow.tsx, Landing.tsx,
              Billing.tsx, Plans.tsx, OutOfCredits.tsx, AccountContacts.tsx,
              SiteHeader.tsx (the header, with Logo.tsx and assets/logo.svg)
  reportErrors.ts  sends browser errors to the server log
  analytics/  consent, attribution, GA4, Meta and account sync via /api/track/*
  seo/        public page definitions, guide content and private route indexing rules
  SignedInApp.tsx  the signed-in app, loaded after sign-in (App.tsx is the sign-in gate)
  store/      billing.ts (models, balance, who pays), credits.ts (cost per node),
              and the open project's
              state and every API call:
              canvas.ts (useCanvas: composes the parts), types.ts (the state's
              shape), core.ts (shared helpers: saving, polling, history),
              actions/ (project, graph, media, generation, workflow, ai)
  node/       a node, shared by both views: NodeParts.tsx (which parts a
              node shows, and when), NodePreview.tsx (its output), TextResult.tsx (typed straight into), NodeBody.tsx
              (prompt card), ModelSelect.tsx (and its price), NodeSettings.tsx, Takes.tsx (versions),
              UploadInfo.tsx, MediaThumb.tsx
  project/    Instruction.tsx (the collection instruction and "Describe this
              video", shown by the menu and by step 0)
  canvas/     the canvas view: Canvas.tsx, GenNode.tsx, Sidebar.tsx (the menu,
              in both views),
              NodeName.tsx, ProjectBar.tsx (with the Basic | Canvas switch),
              inputs.ts
  basic/      the basic view (the default): BasicView.tsx, one page per
              workflow step with its nodes as cards; StepResults.tsx, each
              step's results under the workflow bar
  workflow/   status.ts (step states, from runs and nodes, and step 0),
              StepRun.tsx (running a step, shared by both views),
              WorkflowBar.tsx, StepPanel.tsx,
              ManualForm.tsx (Provide my own), confirm.ts
  theme.css   Porcelain colors for the library, editors and landing page
  styles.css  layout and components
  consent.css shared cookie settings dialog for app and guide pages
public/porcelain.css shared palette and typefaces from public/fonts/
public/              terms.html, refunds.html and privacy.html (with legal.css)
                     receive metadata during the SEO build
bin/flowui           the launcher
```

From `frontend/`, run `npm test` (Node 22.6+), `npm run typecheck` and
`npm run build`. After contract changes, `make contract` in `backend/` runs
`npm run gen:api` to refresh the TypeScript types.
