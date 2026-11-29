// "Clean up". First the workflow's nodes are laid out: each step a column, in
// the workflow's order from left to right, its results from the top down. Then,
// as the Finder does, every other node goes to the nearest cell of the canvas
// grid that is still free. The grid is the workflow's own layout (backend
// domain/workflow.py: columns 560 apart, the first step's at x = 680 and the
// assets' one column before it at 120; rows 600 apart from y = 60).

export const GRID = { x0: 120, y0: 60, dx: 560, dy: 600 } as const;

interface Placed {
  id: string;
  position: { x: number; y: number };
  workflow_step?: string | null;
  workflow_item?: number | null;
}

export interface Move {
  id: string;
  from: { x: number; y: number };
  to: { x: number; y: number };
}

const key = (col: number, row: number) => `${col},${row}`;

/** Where each node goes (see above). `steps`: the workflow's step keys, in
    order. Of the other nodes, those nearest their own cell claim it first, so
    one already in place never moves; the rest take the closest cell still
    free, searching outwards ring by ring. Only nodes that actually move are
    returned. */
export function cleanUpMoves(nodes: Placed[], steps: readonly string[], grid = GRID): Move[] {
  const taken = new Set<string>();
  const moves: Move[] = [];
  const put = (node: Placed, col: number, row: number) => {
    taken.add(key(col, row));
    const to = { x: grid.x0 + col * grid.dx, y: grid.y0 + row * grid.dy };
    if (to.x !== node.position.x || to.y !== node.position.y) {
      moves.push({ id: node.id, from: node.position, to });
    }
  };

  const inWorkflow = new Set<string>();
  steps.forEach((step, index) => {
    nodes
      .filter((n) => n.workflow_step === step)
      .sort((a, b) => (a.workflow_item ?? 0) - (b.workflow_item ?? 0))
        .forEach((node, row) => {
        inWorkflow.add(node.id);
        // Column 0 is the assets'.
        put(node, index + 1, row);
      });
  });

  nodes
    .filter((n) => !inWorkflow.has(n.id))
    .map((node) => {
      const col = (node.position.x - grid.x0) / grid.dx;
      const row = (node.position.y - grid.y0) / grid.dy;
      return { node, col, row, off: Math.hypot(col - Math.round(col), row - Math.round(row)) };
    })
    .sort((a, b) => a.off - b.off || a.row - b.row || a.col - b.col)
    .forEach(({ node, col, row }) => {
      const cell = nearestFree(col, row, taken);
      put(node, cell.col, cell.row);
    });
  return moves;
}

/** The free cell closest to (col, row), in cell units. Cells left of the
    first column or above the first row are allowed too: nothing forces
    the canvas to start at the origin. */
function nearestFree(col: number, row: number, taken: Set<string>) {
  const c0 = Math.round(col);
  const r0 = Math.round(row);
  if (!taken.has(key(c0, r0))) return { col: c0, row: r0 };
  for (let ring = 1; ; ring += 1) {
    let best: { col: number; row: number; d: number } | null = null;
    for (let c = c0 - ring; c <= c0 + ring; c += 1) {
      for (let r = r0 - ring; r <= r0 + ring; r += 1) {
        // Only the ring's edge: the inside was searched already.
        if (Math.max(Math.abs(c - c0), Math.abs(r - r0)) !== ring) continue;
        if (taken.has(key(c, r))) continue;
        const d = Math.hypot(c - col, r - row);
        if (!best || d < best.d) best = { col: c, row: r, d };
      }
    }
    if (best) return { col: best.col, row: best.row };
  }
}
