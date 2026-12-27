// Check the actual static files served by Firebase. No application JavaScript runs here.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
const read = file => readFileSync("dist/" + file, "utf8");
const live = process.env.FLOWUI_INDEX_SITE === "1";
const sitemap = read("sitemap.xml");
const pages = new Set(["/", "/terms", "/privacy", "/refunds"]);
const origin = "https://flowui.studio";
for (const [,path] of read("index.html").matchAll(/href="(\/[a-z-]+)"/g)) pages.add(path);
assert.ok(pages.size >= 7);
assert.ok(existsSync("dist/flowui-preview.png"), "missing social preview image");
const actions = new Set(["/#/signup","/#/signin","/#/showcase","/#/cookies","/#/","/#/home"]);
const titles = new Set(), descriptions = new Set();
for (const route of pages) {
  const html = read(route === "/" ? "index.html" : route.slice(1) + ".html");
  for (const [, href] of html.matchAll(/href="(\/?#\/[^"]*)"/g)) {
    assert.ok(actions.has(href.startsWith("/") ? href : "/" + href), route + " links to " + href);
  }
  if (route === "/") {
    for (const target of ["signin", "signup", "showcase"]) {
      assert.ok(html.includes('href="/#/' + target + '"'), "missing static action " + target);
    }
  }
  const title = html.match(/<title>(.+?)<\/title>/)?.[1];
  const description = html.match(/<meta name="description" content="([^"]+)"/)?.[1];
  assert.ok(title && description, route);
  titles.add(title);
  descriptions.add(description);
  assert.equal(html.match(/<h1[ >]/g)?.length,1,route);
  assert.equal(html.includes('content="noindex,nofollow"'), !live);
  assert.ok(html.includes('rel="canonical" href="' + origin + route + '"'));
  assert.ok(html.includes('property="og:image" content="' + origin + '/flowui-preview.png"'));
  assert.ok(html.includes('name="twitter:card" content="summary_large_image"'));
  const json = JSON.parse(html.match(/<script type="application\/ld\+json">(.+?)<\/script>/)[1]);
  assert.equal(json["@context"],"https://schema.org");
  assert.ok(json["@graph"].length);
  for (const [,resource] of html.matchAll(/(?:href|src|poster)="(\/[^"#?]+)"/g)) {
    assert.ok(pages.has(resource) || existsSync("dist" + resource),route + " links to " + resource);
  }
}
assert.equal(titles.size, pages.size);
assert.equal(descriptions.size, pages.size);
assert.deepEqual(new Set([...sitemap.matchAll(/<loc>([^<]+)<\/loc>/g)].map(m => m[1])),
  new Set(live ? [...pages].map(route => origin + route) : []));
assert.ok(read("404.html").includes("noindex"));
const directives = read("robots.txt").trim().split(/\r?\n/);
assert.ok(directives.includes("User-agent: *"));
assert.equal(directives.includes("Disallow: /"), !live);
if (live) {
  assert.ok(directives.includes("Sitemap: " + origin + "/sitemap.xml"));
  assert.ok(directives.includes("Disallow: /api/"));
}
const {hosting} = JSON.parse(readFileSync("../firebase.json","utf8"));
assert.ok(hosting.rewrites.some(rule => rule.source === "/api/**" && rule.run));
assert.ok(!hosting.rewrites.some(rule => rule.source === "**"));
console.log("SEO checks passed for", pages.size, live ? "indexable" : "non-indexable", "pages");
