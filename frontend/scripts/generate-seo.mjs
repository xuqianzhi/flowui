// Vite resolves the same React views as the client. Only public data goes into HTML.
import { readFileSync, writeFileSync } from "node:fs";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer, loadEnv } from "vite";

const site = "https://flowui.studio";
const indexable = process.env.FLOWUI_INDEX_SITE === "1";
const verification = loadEnv("production", process.cwd()).VITE_SEARCH_CONSOLE_VERIFICATION;
const read = file => readFileSync("dist/" + file, "utf8");
const save = (file, text) => writeFileSync("dist/" + file, text);
const template = read("index.html");
const manifest = JSON.parse(read(".vite/manifest.json"));
const server = await createServer({
  configFile: false,
  appType: "custom",
  server: { middlewareMode: true, ws: false, hmr: false, watch: null },
  optimizeDeps: { noDiscovery: true },
});
const { home, pages, legal, Home, GuidePage } = await server.ssrLoadModule("/src/seo/pages.tsx")
  .finally(() => server.close());
const asset = path => {
  if (!manifest[path]) throw new Error("No built asset for " + path);
  return "/" + manifest[path].file;
};
const render = element => renderToStaticMarkup(element)
  .replace(/\/src\/assets\/[\w./-]+/g, match => asset(match.slice(1)));
const escape = value => value.replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll('"',"&quot;");
const organization = { "@type": "Organization", name: "FlowUI", url: site + "/", logo: site + "/apple-touch-icon.png" };
const website = { "@type": "WebSite", name: "FlowUI", url: site + "/" };
const urls = [];
function metadata(html, slug, title, description, label) {
  const url = site + "/" + slug;
  urls.push(url);
  const graph = slug in legal ? [{
    "@type": "WebPage", name: title, url, description,
  }] : slug ? [{
    "@type": "BreadcrumbList",
    itemListElement: ["FlowUI", label].map((name,i) => ({
      "@type": "ListItem", position: i+1, name, item: i ? url : site + "/",
    })),
  }] : [organization, website, {
    "@type": "WebApplication", name: "FlowUI", url, description,
    applicationCategory: "MultimediaApplication", operatingSystem: "Web",
  }];
  const fields = {
    "og:type": "website", "og:site_name": "FlowUI", "og:url": url,
    "og:title": title, "og:description": description, "og:image": site + "/flowui-preview.png",
    "og:image:width": "1200", "og:image:height": "630",
    "og:image:alt": "FlowUI’s reusable workflow for scripts, images and clips",
    "twitter:card": "summary_large_image", "twitter:title": title, "twitter:description": description,
    "twitter:image": site + "/flowui-preview.png",
  };
  const tags = Object.entries(fields).map(([name, value]) =>
    '<meta ' + (name.startsWith("og:") ? "property" : "name") + '="' + name + '" content="' + escape(value) + '" />');
  if (!indexable) tags.push('<meta name="robots" content="noindex,nofollow" />');
  if (!slug && indexable && verification && /^[\w-]+$/.test(verification))
    tags.push('<meta name="google-site-verification" content="' + verification + '" />');
  if (!slug) {
    const hero = asset("src/assets/landing/porcelain-cinema.webp");
    const mobile = asset("src/assets/landing/porcelain-cinema-mobile.webp");
    // Hash routes share one document. Avoid downloading the landing art for a private entry.
    tags.push(`<script>
      if ((!location.hash || ["#/", "#/home"].includes(location.hash)) &&
          !new URLSearchParams(location.search).has("oobCode")) {
        const preload = document.createElement("link");
        preload.rel = "preload";
        preload.as = "image";
        preload.fetchPriority = "high";
        preload.href = matchMedia("(max-width: 680px)").matches ? "${mobile}" : "${hero}";
        document.head.append(preload);
      } else document.documentElement.classList.add("private-entry");
    </script><style>.private-entry #root > .landing[data-preview] { display:none }</style>`);
  }
  const ld = JSON.stringify({"@context":"https://schema.org","@graph":graph}).replaceAll("<","\\u003c");
  return html.replace(/<meta name="robots"[^>]*>/g,"").replace(/<title>.*?<\/title>/, () =>
    `<title>${escape(title)}</title>
    <meta name="description" content="${escape(description)}" />
    <link rel="canonical" href="${url}" />
    <link rel="icon" href="/favicon.svg" type="image/svg+xml" />
    <link rel="apple-touch-icon" href="/apple-touch-icon.png" />
    ${tags.join("\n    ")}
    <script type="application/ld+json">${ld}</script>`);
}

const root = '<div id="root"></div>';
save("index.html", metadata(template, "", home.title, home.description)
  .replace(root, () => '<div id="root">' + render(createElement(Home)).replace('class="landing"', 'class="landing" data-preview') + '</div>'));
// Guides are static documents. Only the consent entry point is needed here.
const guideTemplate = `<!doctype html><html lang="en"><head>
  <meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
  <title>FlowUI</title><link rel="stylesheet" href="/porcelain.css">
  <script type="module" src="${asset("src/seo/guide.ts")}"></script>
</head><body>${root}</body></html>`;
for (const page of pages) {
  const html = metadata(guideTemplate, page.slug, page.title, page.description, page.label);
  save(page.slug + ".html", html.replace("</head>",'<link rel="stylesheet" href="/guides.css" /></head>')
    .replace(root, () => render(createElement(GuidePage, {page})) + root));
}
for (const [slug,[title,description]] of Object.entries(legal)) {
  const html = read(slug+".html");
  save(slug+".html",metadata(html,slug,title,description));
}
save("404.html", '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>Page not found | FlowUI</title><link rel="stylesheet" href="/porcelain.css"><link rel="stylesheet" href="/legal.css"><main><h1>Page not found</h1><p>This address doesn’t match a FlowUI page.</p><a href="/">Go to FlowUI</a></main></html>');
save("sitemap.xml", '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' +
  (indexable ? urls.map(url => "  <url><loc>" + escape(url) + "</loc></url>\n").join("") : "") + "</urlset>\n");
save("robots.txt",indexable ? "User-agent: *\nDisallow: /api/\nSitemap: "+site+"/sitemap.xml\n" : "User-agent: *\nDisallow: /\n");
