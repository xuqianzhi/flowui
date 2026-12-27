import { renameSync, writeFileSync } from "node:fs";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

// The browser talks only to this server; /api (HTTP and WebSocket) is
// proxied to the backend container, so there is no CORS to configure.
const API_TARGET = process.env.CANVAS_API_URL ?? "http://127.0.0.1:8788";

// Local development only: the launcher's window reports its position and
// size (src/devWindow.ts); they're kept in FLOWUI_WINDOW_FILE, which the
// launcher (bin/flowui) sets and reads to reopen the window there.
function windowPlacement(): Plugin {
  const file = process.env.FLOWUI_WINDOW_FILE;
  return {
    name: "flowui-window-placement",
    apply: "serve",
    configureServer(server) {
      if (!file) return;
      server.middlewares.use("/__flowui/window", (req, res) => {
        if (req.method !== "POST") {
          res.statusCode = 405;
          res.end();
          return;
        }
        let body = "";
        req.on("data", (chunk) => {
          body += chunk;
          if (body.length > 1000) req.destroy();
        });
        req.on("end", () => {
          try {
            const { x, y, width, height } = JSON.parse(body);
            if (![x, y, width, height].every(Number.isInteger) || width < 200 || height < 200) {
              throw new Error("bad placement");
            }
            writeFileSync(`${file}.tmp`, JSON.stringify({ x, y, width, height }));
            renameSync(`${file}.tmp`, file);
            res.statusCode = 204;
          } catch {
            res.statusCode = 400;
          }
          res.end();
        });
      });
    },
  };
}

// Match Firebase cleanUrls for policies under public/ in development.
function policyLinks(): Plugin {
  return {
    name: "flowui-policy-links",
    apply: "serve",
    configureServer(server) {
      server.middlewares.use((req, _res, next) => {
        if (req.url) req.url = req.url.replace(/^\/(terms|refunds|privacy)(?=\?|$)/, "/$1.html");
        next();
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), windowPlacement(), policyLinks()],
  // A local app: one bundle is fine (the warning's 500 kB default is for sites).
  build: {
    assetsInlineLimit: 0, manifest: true, chunkSizeWarningLimit: 1000,
    rolldownOptions: { input: { index: "index.html", guide: "src/seo/guide.ts" } },
  },
  server: {
    host: "127.0.0.1",
    port: 5180,
    strictPort: true,
    proxy: {
      "/api": { target: API_TARGET, ws: true, changeOrigin: false },
    },
  },
});
