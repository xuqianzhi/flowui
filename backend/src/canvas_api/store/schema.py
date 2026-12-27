"""Postgres schema. The numbered migrations use ISO-8601 text timestamps.
The independent analytics schema runs idempotently under the same lock and
uses TIMESTAMPTZ for scheduling. JSON values are stored as text.
"""

# Each entry runs once, in order, in one transaction. Never edit an entry
# that has shipped: add a new one.
MIGRATIONS: list[str] = [
    # 1: the first Postgres schema.
    """
CREATE TABLE users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);
CREATE TABLE user_settings (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);
CREATE TABLE usage (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    amount INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX usage_user_time ON usage(user_id, created_at);
CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    viewport TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    instruction TEXT NOT NULL DEFAULT '',
    workflow TEXT NOT NULL DEFAULT ''
);
CREATE INDEX projects_owner ON projects(owner_id);
CREATE TABLE nodes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    position TEXT NOT NULL,
    size TEXT,
    prompt TEXT NOT NULL,
    params TEXT NOT NULL,
    selected_output_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    source TEXT NOT NULL DEFAULT 'generate',
    workflow_step TEXT,
    workflow_item INTEGER
);
CREATE INDEX nodes_project ON nodes(project_id);
CREATE INDEX nodes_workflow ON nodes(project_id, workflow_step);
CREATE TABLE edges (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source_node_id TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    target_node_id TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    deleted_at TEXT,
    target_handle TEXT NOT NULL DEFAULT '',
    UNIQUE (source_node_id, target_node_id, target_handle)
);
CREATE INDEX edges_project ON edges(project_id);
CREATE TABLE assets (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    mime TEXT NOT NULL,
    filename TEXT NOT NULL,
    bytes BIGINT NOT NULL,
    width INTEGER,
    height INTEGER,
    duration_s DOUBLE PRECISION,
    created_at TEXT NOT NULL
);
CREATE INDEX assets_project ON assets(project_id);
CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    node_id TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    provider TEXT NOT NULL,
    operation TEXT NOT NULL,
    input TEXT NOT NULL,
    progress DOUBLE PRECISION,
    error TEXT,
    output_id TEXT,
    provider_task_id TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
CREATE INDEX jobs_node ON jobs(node_id);
CREATE INDEX jobs_status ON jobs(status);
CREATE INDEX jobs_project ON jobs(project_id);
CREATE TABLE outputs (
    seq BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    node_id TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    job_id TEXT,
    kind TEXT NOT NULL,
    text TEXT,
    asset_id TEXT REFERENCES assets(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);
CREATE INDEX outputs_node ON outputs(node_id);
CREATE TABLE workflow_templates (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    definition TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX workflow_templates_owner ON workflow_templates(owner_id);
CREATE TABLE step_runs (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    step TEXT NOT NULL,
    prompt TEXT NOT NULL,
    count INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'done',
    error TEXT,
    PRIMARY KEY (project_id, step)
);
CREATE TABLE messages (
    seq BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    node_id TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    proposal TEXT,
    applied_output_id TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX messages_node ON messages(node_id);
CREATE TABLE materials (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX materials_project ON materials(project_id);
CREATE TABLE global_assets (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    mime TEXT NOT NULL,
    filename TEXT NOT NULL,
    bytes BIGINT NOT NULL,
    width INTEGER,
    height INTEGER,
    duration_s DOUBLE PRECISION,
    created_at TEXT NOT NULL
);
CREATE INDEX global_assets_owner ON global_assets(owner_id);
""",
    # 2: collections (shared, each with its workflows, instruction and
    # assets) replace per-user projects, templates and global assets; project
    # locks; usage records who generated and who pays. Written for a
    # database with no projects or global assets yet (it refuses otherwise).
    """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM projects) OR EXISTS (SELECT 1 FROM global_assets) THEN
        RAISE EXCEPTION 'migration 2 expects no projects or global assets yet';
    END IF;
END $$;
DROP TABLE workflow_templates;
DROP TABLE global_assets;
DELETE FROM user_settings WHERE key IN ('instruction', 'default_workflow');
CREATE TABLE collections (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    instruction TEXT NOT NULL DEFAULT '',
    active_workflow_id TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    updated_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX collections_owner ON collections(owner_id);
CREATE TABLE collection_workflows (
    id TEXT PRIMARY KEY,
    collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    definition TEXT NOT NULL,
    updated_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX collection_workflows_collection ON collection_workflows(collection_id);
CREATE TABLE collection_members (
    collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    limit_text INTEGER,
    limit_image INTEGER,
    limit_video INTEGER,
    created_at TEXT NOT NULL,
    PRIMARY KEY (collection_id, user_id)
);
CREATE INDEX collection_members_user ON collection_members(user_id);
CREATE TABLE collection_invites (
    id TEXT PRIMARY KEY,
    collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    invited_by TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    limit_text INTEGER,
    limit_image INTEGER,
    limit_video INTEGER,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    UNIQUE (collection_id, email)
);
CREATE INDEX collection_invites_email ON collection_invites(email);
CREATE TABLE collection_assets (
    id TEXT PRIMARY KEY,
    collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    mime TEXT NOT NULL,
    filename TEXT NOT NULL,
    bytes BIGINT NOT NULL,
    width INTEGER,
    height INTEGER,
    duration_s DOUBLE PRECISION,
    created_at TEXT NOT NULL
);
CREATE INDEX collection_assets_collection ON collection_assets(collection_id);
DROP INDEX projects_owner;
ALTER TABLE projects DROP COLUMN owner_id;
ALTER TABLE projects DROP COLUMN workflow;
ALTER TABLE projects ADD COLUMN collection_id TEXT NOT NULL
    REFERENCES collections(id) ON DELETE CASCADE;
CREATE INDEX projects_collection ON projects(collection_id);
CREATE TABLE project_locks (
    project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    session_id TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
DROP INDEX usage_user_time;
ALTER TABLE usage RENAME COLUMN user_id TO payer_id;
ALTER TABLE usage ADD COLUMN actor_id TEXT REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE usage ADD COLUMN collection_id TEXT REFERENCES collections(id) ON DELETE SET NULL;
CREATE INDEX usage_payer_time ON usage(payer_id, created_at);
CREATE INDEX usage_collection_actor_time ON usage(collection_id, actor_id, created_at);
""",
    # 3: steps completed by hand.
    """
ALTER TABLE step_runs ADD COLUMN manual BOOLEAN NOT NULL DEFAULT FALSE;
""",
    # 4: projects no longer copy their collection's instruction (it applies
    # to them anyway): a project instruction that is still that copy goes.
    """
UPDATE projects SET instruction = ''
FROM collections c
WHERE c.id = projects.collection_id AND projects.instruction = c.instruction;
""",
    # 5: a node is taller now (an output square over a prompt card), so a
    # step's rows are 600 apart, not 500. Workflow nodes still exactly where
    # the old layout put them move to the new rows; moved ones stay put.
    """
UPDATE nodes SET position = jsonb_build_object(
    'x', (position::jsonb->>'x')::float8,
    'y', (60 + ((position::jsonb->>'y')::numeric - 60) / 500 * 600)::float8
)::text
WHERE workflow_step IS NOT NULL
  AND (position::jsonb->>'x')::numeric >= 560
  AND mod((position::jsonb->>'x')::numeric - 560, 400) = 0
  AND (position::jsonb->>'y')::numeric > 60
  AND mod((position::jsonb->>'y')::numeric - 60, 500) = 0;
""",
    # 6: nodes are wider (480: the prompt card is wider than the output), so
    # steps' columns start at 680 and are 560 apart, not 560 and 400.
    # Workflow nodes still in an old column move to the new one.
    """
UPDATE nodes SET position = jsonb_build_object(
    'x', (680 + ((position::jsonb->>'x')::numeric - 560) / 400 * 560)::float8,
    'y', (position::jsonb->>'y')::float8
)::text
WHERE workflow_step IS NOT NULL
  AND (position::jsonb->>'x')::numeric >= 560
  AND mod((position::jsonb->>'x')::numeric - 560, 400) = 0;
""",
    # 7: a video job's seed and send time, saved before its create request
    # goes out, so a backend restarted mid-send can find the task Ark may
    # have made (and billed) instead of failing the job.
    """
ALTER TABLE jobs ADD COLUMN provider_seed BIGINT;
ALTER TABLE jobs ADD COLUMN sent_at DOUBLE PRECISION;
""",
    # 8: steps no longer feed the next one one-to-one (the prompts a run
    # writes say which earlier result each node uses). Steps lose their
    # `output` setting; ones that fed one-to-one carried nothing forward and
    # now carry everything. Their nodes had no ID: each gets "<step>_<n>"
    # (unless a node has that ID already). Their workflow links stay.
    """
UPDATE collection_workflows SET definition = jsonb_set(
    definition::jsonb,
    '{steps}',
    (SELECT jsonb_agg(
         CASE WHEN step->>'output' = 'one_to_one'
              THEN (step - 'output') || '{"carry": "all"}'::jsonb
              ELSE step - 'output' END
         ORDER BY n)
     FROM jsonb_array_elements(definition::jsonb->'steps') WITH ORDINALITY AS t(step, n))
)::text
WHERE jsonb_path_exists(definition::jsonb, '$.steps[*].output');
UPDATE nodes SET title = workflow_step || '_' || workflow_item
WHERE workflow_step IS NOT NULL AND workflow_item IS NOT NULL
  AND COALESCE(title, '') = '' AND deleted_at IS NULL
  AND NOT EXISTS (
      SELECT 1 FROM nodes other
      WHERE other.project_id = nodes.project_id AND other.deleted_at IS NULL
        AND other.title = nodes.workflow_step || '_' || nodes.workflow_item);
""",
    # 9: per collection, whether running an image or video step generates
    # its nodes right away instead of stopping to let the prompts be checked.
    """
ALTER TABLE collections ADD COLUMN direct_image BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE collections ADD COLUMN direct_video BOOLEAN NOT NULL DEFAULT FALSE;
""",
    # 10: collections an admin exempted from their owner's daily limits.
    """
ALTER TABLE collections ADD COLUMN no_daily_limit BOOLEAN NOT NULL DEFAULT FALSE;
""",
    # 11: workflow nodes changed by hand (or with AI) after their run, so
    # running the step again can say what it would lose.
    """
ALTER TABLE nodes ADD COLUMN edited BOOLEAN NOT NULL DEFAULT FALSE;
""",
    # 12: the "only the ones used" carry is gone: such steps now pass nothing
    # unless mentioned. A step saved without a carry kept everything; it says
    # so now, since a missing carry means "none" from here on.
    """
UPDATE collection_workflows SET definition = jsonb_set(
    definition::jsonb,
    '{steps}',
    (SELECT jsonb_agg(
         CASE WHEN step->>'carry' = 'used' THEN step || '{"carry": "none"}'::jsonb
              WHEN step->'carry' IS NULL THEN step || '{"carry": "all"}'::jsonb
              ELSE step END
         ORDER BY n)
     FROM jsonb_array_elements(definition::jsonb->'steps') WITH ORDINALITY AS t(step, n))
)::text
WHERE jsonb_path_exists(
    definition::jsonb, '$.steps[*] ? (@.carry == "used" || !exists(@.carry))'
);
""",
    # 13: a project's instruction is its description ("Describe this video").
    """
ALTER TABLE projects RENAME COLUMN instruction TO description;
""",
    # 14: drop what removed features left behind: node chat's messages, and
    # a collection's "generate directly" switches.
    """
DROP TABLE messages;
ALTER TABLE collections DROP COLUMN direct_image, DROP COLUMN direct_video;
""",
    # 15: the ratio a collection's new video nodes start with.
    """
ALTER TABLE collections ADD COLUMN default_video_ratio TEXT NOT NULL DEFAULT '9:16';
""",
    # 16: published demos and their media (see publish_demo.py).
    """
CREATE TABLE demos (
    slug TEXT PRIMARY KEY,
    graph TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE demo_assets (
    id TEXT PRIMARY KEY,
    demo_slug TEXT NOT NULL REFERENCES demos(slug) ON DELETE CASCADE,
    mime TEXT NOT NULL,
    filename TEXT NOT NULL
);
CREATE INDEX demo_assets_demo ON demo_assets(demo_slug);
""",
    # 17: billing (credits, subscriptions, free use) and phone sign-up.
    """
ALTER TABLE users ADD COLUMN phone TEXT NOT NULL DEFAULT '';
CREATE TABLE billing_customers (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    stripe_customer_id TEXT NOT NULL UNIQUE,
    -- Set by a payment dispute, for a person to look at.
    flagged BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE subscriptions (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    stripe_subscription_id TEXT NOT NULL UNIQUE,
    plan TEXT NOT NULL,
    status TEXT NOT NULL,
    period_end TEXT,
    cancel_at_period_end BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TEXT NOT NULL
);
CREATE TABLE credit_grants (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    amount INTEGER NOT NULL,
    remaining INTEGER NOT NULL,
    expires_at TEXT NOT NULL,
    -- What granted it (a Stripe invoice or session): never granted twice.
    ref TEXT UNIQUE,
    payment_ref TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX credit_grants_user ON credit_grants(user_id, expires_at);
-- One generation or text call that was paid for, with credits or free use.
CREATE TABLE charges (
    id TEXT PRIMARY KEY,
    payer_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    actor_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    kind TEXT NOT NULL,
    model TEXT NOT NULL,
    credits INTEGER NOT NULL,
    free BOOLEAN NOT NULL,
    refunded BOOLEAN NOT NULL DEFAULT FALSE,
    job_id TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX charges_job ON charges(job_id);
CREATE INDEX charges_payer ON charges(payer_id, created_at);
CREATE TABLE credit_ledger (
    seq BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    delta INTEGER NOT NULL,
    reason TEXT NOT NULL,
    grant_id TEXT,
    charge_id TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX credit_ledger_user ON credit_ledger(user_id, seq);
CREATE TABLE stripe_events (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL
);
-- Who has had the free trial; kept if the account is deleted.
CREATE TABLE trial_claims (
    identity TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
""",
    # 18: what each use cost at the provider (see billing/costs.py).
    """
ALTER TABLE charges ADD COLUMN cost_usd DOUBLE PRECISION;
ALTER TABLE charges ADD COLUMN input_tokens INTEGER NOT NULL DEFAULT 0;
ALTER TABLE charges ADD COLUMN output_tokens INTEGER NOT NULL DEFAULT 0;
""",
    # 19: the settings a collection's new nodes start with ('{}': the app's).
    """
ALTER TABLE collections ADD COLUMN node_defaults TEXT NOT NULL DEFAULT '{}';
""",
    # 20: which charge a counted use is, so a refund uncounts it.
    """
ALTER TABLE usage ADD COLUMN charge_id TEXT;
CREATE INDEX usage_charge ON usage(charge_id);
""",
    # 21: a refund looks its charge's ledger lines up.
    """
CREATE INDEX credit_ledger_charge ON credit_ledger(charge_id);
""",
    # 22: who has had a month's free credits (UTC "2026-12"); kept if the
    # account is deleted. trial_claims now means who has the free plan.
    """
CREATE TABLE free_months (
    identity TEXT NOT NULL,
    month TEXT NOT NULL,
    user_id TEXT NOT NULL,
    PRIMARY KEY (identity, month)
);
""",
    # 23: what ads need about a visitor who accepted the ad cookies: that they
    # did (nothing goes to Meta without it), the browser's Meta cookies, the
    # campaign tags of the link they came by (JSON), and whether their signup
    # was already reported.
    """
ALTER TABLE users ADD COLUMN ad_consent BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE users ADD COLUMN ad_fbp TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN ad_fbc TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN ad_source TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN ad_signup_sent BOOLEAN NOT NULL DEFAULT FALSE;
""",
    # 24: which collection assets each project has been given as nodes, so one
    # deleted from a canvas isn't added again.
    """
CREATE TABLE collection_asset_nodes (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    asset_id TEXT NOT NULL REFERENCES collection_assets(id) ON DELETE CASCADE,
    PRIMARY KEY (project_id, asset_id)
);
""",
    # 25: the material a node was made from, so it isn't added twice. Nodes
    # made before are matched by their file's size and type.
    """
ALTER TABLE nodes ADD COLUMN material_id TEXT REFERENCES materials(id) ON DELETE SET NULL;
CREATE INDEX nodes_material ON nodes(material_id) WHERE material_id IS NOT NULL;
UPDATE nodes n SET material_id = m.id
    FROM materials m, assets ms, outputs o, assets a
    WHERE o.node_id = n.id AND o.job_id IS NULL AND a.id = o.asset_id
    AND m.project_id = n.project_id AND ms.id = m.asset_id
    AND a.bytes = ms.bytes AND a.mime = ms.mime;
""",
    # 26: white model references: the setting, and each node's.
    """
ALTER TABLE collections ADD COLUMN white_model_reference BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE nodes ADD COLUMN white_model_id TEXT REFERENCES nodes(id) ON DELETE SET NULL;
CREATE INDEX nodes_white_model ON nodes(white_model_id) WHERE white_model_id IS NOT NULL;
""",
    # 27: models no longer offered give way to the default. MAGI-2's only
    # resolution, 1080p, costs far more on it: back to 480p.
    """
UPDATE nodes SET params = (params::jsonb || '{"model": ""}')::text
    WHERE params::jsonb ->> 'model' = 'flux-2-flash';
UPDATE nodes SET params = (params::jsonb || '{"model": "", "resolution": "480p"}')::text
    WHERE params::jsonb ->> 'model' = 'magi-2';
UPDATE collections SET node_defaults =
    jsonb_set(node_defaults::jsonb, '{image,model}', '""')::text
    WHERE node_defaults::jsonb #>> '{image,model}' = 'flux-2-flash';
UPDATE collections SET node_defaults = jsonb_set(node_defaults::jsonb, '{video}',
    (node_defaults::jsonb -> 'video') || '{"model": "", "resolution": "480p"}')::text
    WHERE node_defaults::jsonb #>> '{video,model}' = 'magi-2';
""",
]

# This independent feature also runs on databases with other application
# migrations. Never claim a version from the main migration sequence.
ANALYTICS_SCHEMA = """
CREATE TABLE IF NOT EXISTS ad_purchase_claims (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    payment_key TEXT PRIMARY KEY
);
ALTER TABLE ad_purchase_claims ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 1;
ALTER TABLE ad_purchase_claims ADD COLUMN IF NOT EXISTS retry_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS ad_claims_by_user ON ad_purchase_claims(user_id);
CREATE TABLE IF NOT EXISTS tracking_choices (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    decided_at BIGINT NOT NULL,
    granted BOOLEAN NOT NULL,
    PRIMARY KEY (user_id, provider)
);
CREATE TABLE IF NOT EXISTS analytics_profiles (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    public_id TEXT NOT NULL UNIQUE,
    client_id TEXT NOT NULL,
    first_touch TEXT NOT NULL,
    last_touch TEXT NOT NULL
);
ALTER TABLE analytics_profiles ADD COLUMN IF NOT EXISTS last_touch_at BIGINT NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS analytics_receipts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES analytics_profiles(user_id) ON DELETE CASCADE,
    data TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    retry_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS analytics_refunds (
    user_id TEXT NOT NULL REFERENCES analytics_profiles(user_id) ON DELETE CASCADE,
    transaction_id TEXT NOT NULL,
    total_cents BIGINT NOT NULL,
    reported_cents BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, transaction_id)
);
CREATE TABLE IF NOT EXISTS analytics_events (
    user_id TEXT NOT NULL REFERENCES analytics_profiles(user_id) ON DELETE CASCADE,
    event_key TEXT NOT NULL,
    name TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    retry_at TIMESTAMPTZ DEFAULT now(),
    attempts INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(user_id, event_key)
);
ALTER TABLE analytics_events ADD COLUMN IF NOT EXISTS outcome TEXT;
ALTER TABLE analytics_events ADD COLUMN IF NOT EXISTS requires_sale TEXT;
CREATE INDEX IF NOT EXISTS analytics_pending ON analytics_events(retry_at)
    WHERE retry_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS analytics_event_key ON analytics_events(event_key);
"""

# Row-level security with no policies on every table: Supabase's public Data
# API (if ever turned on) can't read or write anything. The API connects as
# the tables' owner, which RLS doesn't apply to.
TABLES = [
    "users",
    "user_settings",
    "usage",
    "projects",
    "nodes",
    "edges",
    "assets",
    "jobs",
    "outputs",
    "step_runs",
    "materials",
    "collections",
    "collection_workflows",
    "collection_members",
    "collection_invites",
    "collection_assets",
    "project_locks",
    "demos",
    "demo_assets",
    "billing_customers",
    "subscriptions",
    "credit_grants",
    "charges",
    "credit_ledger",
    "stripe_events",
    "trial_claims",
    "free_months",
    "collection_asset_nodes",
    "ad_purchase_claims",
    "tracking_choices",
    "analytics_receipts",
    "analytics_profiles",
    "analytics_refunds",
    "analytics_events",
]
