// Serves web/ with the exact headers that web/vercel.json gives in production.
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize, sep } from "node:path";
import { fileURLToPath } from "node:url";

export const WEB = fileURLToPath(new URL("../web/", import.meta.url));
const TYPES = {
  ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8", ".yaml": "text/yaml; charset=utf-8", ".svg": "image/svg+xml",
  ".wav": "audio/wav", ".mp3": "audio/mpeg",
};

export async function deliveredHeaders() {
  const config = JSON.parse(await readFile(join(WEB, "vercel.json"), "utf8"));
  if (config.headers.length !== 1 || config.headers[0].source !== "/(.*)") {
    throw new Error("Expected one catch-all header rule in web/vercel.json");
  }
  return Object.fromEntries(config.headers[0].headers.map(({ key, value }) => [key, value]));
}

export async function serve() {
  const headers = await deliveredHeaders();
  const server = createServer(async (request, response) => {
    const path = decodeURIComponent(new URL(request.url, "http://localhost").pathname);
    const file = normalize(join(WEB, path === "/" ? "index.html" : path));
    try {
      // Vercel does not publish its own configuration file.
      if (!file.startsWith(WEB) || file.endsWith(`${sep}vercel.json`)) throw new Error("not found");
      const data = await readFile(file);
      const range = /^bytes=(\d+)-(\d*)$/.exec(request.headers.range ?? "");
      const type = { "Content-Type": TYPES[extname(file)] ?? "application/octet-stream", "Accept-Ranges": "bytes" };
      if (range) {
        const start = Number(range[1]);
        const end = range[2] ? Math.min(Number(range[2]), data.length - 1) : data.length - 1;
        response.writeHead(206, { ...headers, ...type, "Content-Range": `bytes ${start}-${end}/${data.length}` });
        response.end(data.subarray(start, end + 1));
      } else {
        response.writeHead(200, { ...headers, ...type });
        response.end(data);
      }
    } catch {
      response.writeHead(404, { ...headers, "Content-Type": "text/plain" });
      response.end("Not found");
    }
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  return { origin: `http://127.0.0.1:${server.address().port}`, close: () => new Promise(resolve => server.close(resolve)) };
}
