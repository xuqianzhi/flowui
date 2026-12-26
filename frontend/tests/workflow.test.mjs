import assert from "node:assert/strict";
import test from "node:test";
import { routeGuard } from "../src/routeGuard.ts";
import { canCopy, workflowSaves } from "../src/pages/workflowSaves.ts";

const draft = (name, version = 3) => ({ name, version, steps: [{ name: "Step" }] });
const response = (definition) => ({ id: "one", definition });
const tick = () => new Promise((resolve) => setImmediate(resolve));

function editor(put) {
  const state = {};
  state.saves = workflowSaves(put, () => {}, (d) => { state.draft = d; },
    (problem) => { state.problem = problem; }, (e) => ({ message: e.message, conflict: true }));
  state.saves.open(response(draft("Initial")));
  return state;
}

test("a newer draft waits for its own delay and uses the acknowledged version", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const first = Promise.withResolvers();
  const writes = [];
  const state = editor(async (_, next) => {
    writes.push(next);
    if (writes.length === 1) await first.promise;
    return response({ ...next, version: next.version + 1 });
  });
  state.saves.change(draft("One"));
  t.mock.timers.tick(600);
  state.saves.change(draft("Two"));
  first.resolve();
  await tick();
  assert.equal(state.draft.name, "Two");
  t.mock.timers.tick(599);
  assert.equal(writes.length, 1);
  t.mock.timers.tick(1);
  await tick();
  assert.deepEqual(writes, [draft("One"), draft("Two", 4)]);
  assert.equal(state.saves.dirty(), false);
});

test("switching workflows waits for edits typed during an in-flight save", async () => {
  const first = Promise.withResolvers();
  const writes = [];
  const state = editor(async (_, next) => {
    writes.push(next.name);
    if (writes.length === 1) await first.promise;
    return response({ ...next, version: next.version + 1 });
  });
  state.saves.change(draft("A"));
  const blur = state.saves.flush();
  state.saves.change(draft("B"));
  const leave = state.saves.flush();
  assert.equal(blur, leave);
  first.resolve();
  assert.ok(await leave);
  state.saves.open({ id: "two", definition: draft("Different") });
  assert.deepEqual(writes, ["A", "B"]);
  assert.equal(state.draft.name, "Different");
});

test("conflicting edits survive and can be copied without another PUT", async () => {
  let attempts = 0;
  const state = editor(async () => { attempts++; throw new Error("Conflict"); });
  state.saves.change(draft("Mine"));
  assert.equal(await state.saves.flush(), false);
  assert.equal(canCopy(state.draft, state.problem), true);
  state.saves.change(draft(""));
  assert.equal(canCopy(state.draft, state.problem), false);
  state.saves.change(draft("My copy"));
  assert.ok(canCopy(state.draft, state.problem));
  assert.equal(await state.saves.flush(), false);
  assert.equal(attempts, 1);
  state.saves.open(response(draft("Reloaded", 5)));
  assert.equal(state.problem, null);
  assert.equal(state.saves.dirty(), false);
});

test("canceling Back restores the original history entry and preserves the destination", async () => {
  const history = ["#/projects", "#/workflows"];
  let index = 1;
  let leave = false;
  const routes = routeGuard(() => ({ hash: history[index], index }), (n) => { index += n; }, () => {});
  routes.before(async () => leave);
  index--;
  await routes.changed();
  assert.equal(index, 1);
  assert.equal(routes.guardedHash(), "#/workflows");
  await routes.changed();
  leave = true;
  index--;
  await routes.changed();
  assert.equal(routes.guardedHash(), undefined);
  assert.equal(history[index], "#/projects");
});

test("rapid navigation shares one pending decision", async () => {
  const answer = Promise.withResolvers();
  let index = 2, calls = 0;
  const routes = routeGuard(() => ({ index, hash: "#" + index }), (n) => { index += n; }, () => {});
  routes.before(() => { calls++; return answer.promise; });
  index = 1;
  const a = routes.changed();
  index = 0;
  const b = routes.changed();
  answer.resolve(false);
  await Promise.all([a, b]);
  assert.equal(calls, 1);
  assert.equal(index, 2);
});
