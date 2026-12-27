import assert from "node:assert/strict";
import { Readable, Writable } from "node:stream";
import test from "node:test";
import { createServer } from "vite";

// Exercise the real development middleware without starting a network listener.
function request(server, url) {
  return new Promise((resolve, reject) => {
    const req = Object.assign(Readable.from([]), {
      url, method: "GET", headers: { accept: "text/html", host: "localhost" }, socket: {},
    });
    let html = "";
    const res = Object.assign(new Writable({
      write(chunk, _, done) { html += chunk.toString(); done(); },
    }), {
      setHeader(key, value) { this[key] = value; },
      getHeader(key) { return this[key]; },
      removeHeader(key) { delete this[key]; },
      writeHead(code) { this.statusCode = code; return this; },
    });
    res.on("finish", () => resolve(html));
    server.middlewares(req, res, error => reject(error ?? Error(url)));
  });
}

test("Vite serves the actual policies at clean URLs", async () => {
  const server = await createServer({
    envDir: false, cacheDir: "node_modules/.vite-policy-tests",
    server: { middlewareMode: true, watch: null, ws: false, hmr: false, preTransformRequests: false },
    optimizeDeps: { noDiscovery: true, include: [] },
  });
  try {
    for (const slug of ["privacy", "terms", "refunds"]) {
      const html = await request(server, "/" + slug);
      assert.match(html, /<h1/);
      assert.equal(html, await request(server, "/" + slug + ".html"));
    }
  } finally {
    await server.close();
  }
});
