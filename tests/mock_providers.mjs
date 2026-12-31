// A local TLS server that stands in for both providers, reached through a proxy.
// The browser sends real preflights, real headers and follows real redirect rules.
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer as createProxy } from "node:http";
import { createServer as createSecure } from "node:https";
import { connect } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";

export const GOOGLE_HOST = "generativelanguage.googleapis.com";
export const ELEVENLABS_HOST = "api.elevenlabs.io";

function certificate() {
  const folder = mkdtempSync(join(tmpdir(), "openprosody-tls-"));
  try {
    execFileSync("openssl", ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=openprosody-test",
      "-addext", `subjectAltName=DNS:${GOOGLE_HOST},DNS:${ELEVENLABS_HOST}`, "-keyout", join(folder, "key"), "-out", join(folder, "cert")], { stdio: "ignore" });
    return { key: readFileSync(join(folder, "key")), cert: readFileSync(join(folder, "cert")) };
  } finally {
    rmSync(folder, { recursive: true });
  }
}

const listen = server => new Promise(resolve => server.listen(0, "127.0.0.1", () => resolve(server.address().port)));

export async function startProviders() {
  const state = { requests: [], preflights: [], otherHosts: [], reply: null };
  const secure = createSecure(certificate(), async (request, response) => {
    const chunks = [];
    for await (const chunk of request) chunks.push(chunk);
    const entry = { method: request.method, host: request.headers.host, path: request.url, headers: request.headers, body: Buffer.concat(chunks).toString() };
    const cors = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "content-type,x-goog-api-key,xi-api-key", "Access-Control-Allow-Methods": "POST" };
    if (request.method === "OPTIONS") {
      state.preflights.push(entry);
      response.writeHead(204, cors).end();
      return;
    }
    state.requests.push(entry);
    const { status = 200, headers = {}, type = "application/json", body = {} } = await state.reply(entry);
    response.writeHead(status, { ...cors, "Content-Type": type, ...headers });
    response.end(Buffer.isBuffer(body) || typeof body === "string" ? body : JSON.stringify(body));
  });
  const port = await listen(secure);
  const proxy = createProxy((request, response) => { state.otherHosts.push(request.url); response.writeHead(403).end(); });
  const sockets = new Set();
  proxy.on("connect", (request, socket) => {
    const [host] = request.url.split(":");
    if (![GOOGLE_HOST, ELEVENLABS_HOST].includes(host)) {
      state.otherHosts.push(host);
      socket.end("HTTP/1.1 403 Forbidden\r\n\r\n");
      return;
    }
    const upstream = connect(port, "127.0.0.1", () => {
      socket.write("HTTP/1.1 200 Connection Established\r\n\r\n");
      upstream.pipe(socket);
      socket.pipe(upstream);
    });
    for (const end of [socket, upstream]) { sockets.add(end); end.on("error", () => end.destroy()); }
  });
  const proxyPort = await listen(proxy);
  return {
    state,
    proxy: { server: `http://127.0.0.1:${proxyPort}`, bypass: "127.0.0.1" },
    reset(reply) { state.requests.length = 0; state.preflights.length = 0; state.otherHosts.length = 0; state.reply = reply; },
    async close() {
      for (const socket of sockets) socket.destroy();
      secure.closeAllConnections();
      await Promise.all([secure, proxy].map(server => new Promise(resolve => server.close(resolve))));
    },
  };
}
