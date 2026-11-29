// A pretend API for the guided demo. It plays back a published demo (a
// finished project's snapshot, from the API) in the browser: it answers the
// requests the canvas makes while running the workflow -- opening the
// project, running and generating steps, following jobs, saving prompts and
// positions. A run reveals that step's nodes (a text step's with their
// text), and generating reveals their images or videos, after a short wait,
// so the real canvas shows the real flow. Anything else gets no answer
// (null): the caller asks the visitor to sign up.
import type { Job, Node, Output, ProjectGraph, StepRun, WorkflowStep } from "../api/types";

export const DEMO_PROJECT_ID = "prj_demo";

const RUN_MS = 1800;
// A pretend generation takes between these.
const JOB_MIN_MS = 2200;
const JOB_MAX_MS = 4200;

const now = () => new Date().toISOString();
let serial = 0;
const newId = (prefix: string) => `${prefix}_demo${(serial += 1)}`;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export function createDemoServer(finished: ProjectGraph) {
  const source: ProjectGraph = structuredClone(finished);
  const own = <T extends { project_id: string }>(item: T): T => ({
    ...item,
    project_id: DEMO_PROJECT_ID,
  });
  const takeOf = (node: Node): Output | undefined =>
    source.outputs.find((o) => o.id === node.selected_output_id);
  // It starts with what was uploaded: the workflow's nodes come with its runs.
  const uploads = source.nodes.filter((n) => n.source === "upload" && !n.workflow_step);
  const graph: ProjectGraph = {
    project: { ...source.project, id: DEMO_PROJECT_ID },
    nodes: uploads.map(own),
    edges: [],
    outputs: uploads.flatMap((n) => takeOf(n) ?? []),
    active_jobs: [],
    runs: [],
  };
  const steps = graph.project.workflow.steps;
  const jobs = new Map<string, Job>();

  const node = (id: string) => graph.nodes.find((n) => n.id === id);
  const snapshot = (): ProjectGraph => structuredClone(graph);

  /** The links among the nodes there are. */
  function link() {
    const present = new Set(graph.nodes.map((n) => n.id));
    graph.edges = source.edges
      .filter((e) => present.has(e.source_node_id) && present.has(e.target_node_id))
      .map(own);
  }

  function setRun(key: string, status: StepRun["status"], count: number, prompt = "") {
    const run: StepRun = {
      step: key,
      prompt,
      count,
      status,
      error: null,
      updated_at: now(),
      manual: false,
    };
    graph.runs = [...graph.runs.filter((r) => r.step !== key), run];
  }

  /** Replace a step's nodes with the finished ones: a text step's with their
      text, an image or video step's still to be generated. */
  function fill(step: WorkflowStep) {
    const old = new Set(graph.nodes.filter((n) => n.workflow_step === step.key).map((n) => n.id));
    graph.nodes = graph.nodes.filter((n) => !old.has(n.id));
    graph.outputs = graph.outputs.filter((o) => !old.has(o.node_id));
    for (const made of source.nodes.filter((n) => n.workflow_step === step.key)) {
      const text = step.kind === "text" ? takeOf(made) : undefined;
      graph.nodes.push({
        ...own(made),
        selected_output_id: text?.id ?? null,
        edited: false,
        updated_at: now(),
      });
      if (text) graph.outputs.push(text);
    }
    link();
  }

  function run(key: string, count: number, prompt: string): Response | null {
    const step = steps.find((s) => s.key === key);
    if (!step) return null;
    setRun(key, "running", count, prompt);
    setTimeout(() => {
      fill(step);
      setRun(key, "done", count, prompt);
    }, RUN_MS);
    return json(snapshot(), 202);
  }

  /** Start a job for each of the step's nodes; each "finishes" a little
      later with the finished image or video. */
  function generate(key: string): Response | null {
    const step = steps.find((s) => s.key === key);
    if (!step || step.kind === "text") return null;
    const started: Job[] = [];
    for (const target of graph.nodes.filter((n) => n.workflow_step === key)) {
      const job: Job = {
        id: newId("job"),
        project_id: DEMO_PROJECT_ID,
        node_id: target.id,
        status: "running",
        provider: step.kind === "video" ? "seedance" : "openai",
        operation: step.kind === "video" ? "video_generate" : "image_generate",
        input: { prompt: target.prompt, params: target.params, refs: [], system: "", language: "en" },
        progress: null,
        error: null,
        output_id: null,
        provider_task_id: null,
        provider_seed: null,
        created_at: now(),
        started_at: now(),
        finished_at: null,
      };
      jobs.set(job.id, job);
      started.push(job);
      const wait = JOB_MIN_MS + Math.random() * (JOB_MAX_MS - JOB_MIN_MS);
      setTimeout(() => finish(job), wait);
    }
    return json({ ...snapshot(), active_jobs: started });
  }

  function finish(job: Job) {
    const made = source.nodes.find((n) => n.id === job.node_id);
    const take = made && takeOf(made);
    const current = node(job.node_id);
    if (!take || !current) return;
    graph.outputs = graph.outputs.filter((o) => o.id !== take.id);
    graph.outputs.push({ ...take, job_id: job.id, created_at: now() });
    current.selected_output_id = take.id;
    jobs.set(job.id, {
      ...job,
      status: "succeeded",
      progress: 1,
      output_id: take.id,
      finished_at: now(),
    });
  }

  /** Answer a request, or null when the demo doesn't do that. */
  async function handle(method: string, url: URL, body: unknown): Promise<Response | null> {
    const path = url.pathname;
    const parts = path.split("/").filter(Boolean); // ["api", ...]
    const b = (body ?? {}) as Record<string, unknown>;
    if (path === `/api/projects/${DEMO_PROJECT_ID}`) {
      if (method === "GET") return json(snapshot());
      if (method === "PATCH") {
        Object.assign(graph.project, b);
        return json(graph.project);
      }
    }
    if (path === `/api/projects/${DEMO_PROJECT_ID}/materials` && method === "GET") return json([]);
    // The Assets panel lists the collection's too: the demo has none.
    if (parts[1] === "collections" && parts[3] === "assets" && method === "GET") return json([]);
    if (path === `/api/projects/${DEMO_PROJECT_ID}/lock`) {
      if (method === "DELETE") return new Response(null, { status: 204 });
      return json({
        project_id: DEMO_PROJECT_ID,
        held: true,
        holder_email: null,
        holder_is_you: true,
        expires_at: new Date(Date.now() + 60_000).toISOString(),
      });
    }
    if (path === `/api/projects/${DEMO_PROJECT_ID}/positions` && method === "PATCH") {
      const moves = (b.moves ?? []) as { node_id: string; position: Node["position"] }[];
      const moved: Node[] = [];
      for (const move of moves) {
        const target = node(move.node_id);
        if (target) {
          target.position = move.position;
          moved.push(target);
        }
      }
      return json(moved);
    }
    // /api/projects/<id>/workflow/steps/<key>/(run|generate)
    if (parts[1] === "projects" && parts[3] === "workflow" && method === "POST") {
      const key = decodeURIComponent(parts[5] ?? "");
      if (parts[6] === "run") return run(key, Number(b.count) || 1, String(b.prompt ?? ""));
      if (parts[6] === "generate") return generate(key);
      return null;
    }
    if (parts[1] === "jobs" && parts.length === 3 && method === "GET") {
      const job = jobs.get(parts[2]!);
      return job ? json(job) : null;
    }
    if (parts[1] === "nodes" && parts[2]) {
      const target = node(parts[2]);
      if (!target) return null;
      if (parts.length === 3 && method === "PATCH") {
        Object.assign(target, b, { updated_at: now() });
        return json(target);
      }
      if (parts[3] === "outputs" && method === "GET") {
        return json(graph.outputs.filter((o) => o.node_id === target.id));
      }
    }
    return null;
  }

  return { handle };
}
