/** Delay the visible route until the current editor has finished saving. */
export function routeGuard(
  page: () => { hash: string; index: number },
  go: (delta: number) => void,
  notify: () => void,
) {
  type Guard = { hash: string; index: number; leave: () => Promise<boolean>; pending?: Promise<boolean> };
  let guard: Guard | null = null;
  let serial = 0;

  function before(leave: Guard["leave"]) {
    const entry = { ...page(), leave };
    guard = entry;
    return () => {
      if (guard === entry) guard = null;
    };
  }

  async function changed() {
    const revision = ++serial;
    const from = guard;
    const to = page();
    if (from && from.hash !== to.hash) {
      from.pending ??= from.leave().finally(() => { from.pending = undefined; });
      const proceed = await from.pending;
      if (revision !== serial || to.hash !== page().hash) return;
      if (guard === from && !proceed) {
        // Back/Forward already traversed history. Keep both original entries intact.
        const delta = from.index - to.index;
        if (delta) go(delta);
        return;
      }
      if (guard === from) guard = null;
    }
    notify();
  }

  return { before, changed, guardedHash: () => guard?.hash };
}
