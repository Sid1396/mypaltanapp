// MyPaltan live push: every screen watching an auction (app, web dashboard, big screen, stream overlay) keeps one
// Server-Sent Events connection open and gets each change the moment it is saved. No dependencies: plain Node.js.
//
//   GET  /live/auction/:id/stream   public stream (Traefik routes /live/* from n8n.sippzy.com). Last-Event-ID or
//                                   ?since=SEQ replays what the screen missed while it was reconnecting.
//   GET  /live/health               ok + connection counts
//   POST /publish                   {room, seq, data} from n8n over the internal Docker network only (not routed).
//
// Messages are kept per room (last 300) so a screen that drops for a moment catches up without reloading.

const http = require('http');

const PORT = Number(process.env.PORT || 8080);
const KEEP = 300;            // messages kept per room for catch-up
const MAX_CLIENTS = 5000;    // whole service
const PING_MS = 20000;       // keeps proxies and phones from closing idle connections
const ROOM_RE = /^auction:\d{1,9}$/;

const rooms = new Map();     // room → { clients: Set<res>, log: [{seq, text}] }
let clients = 0;

function room(name) {
  let r = rooms.get(name);
  if (!r) rooms.set(name, (r = { clients: new Set(), log: [] }));
  return r;
}

function frame(seq, data) {
  return `id: ${seq}\nevent: update\ndata: ${JSON.stringify(data)}\n\n`;
}

function publish(name, seq, data) {
  const r = room(name);
  const text = frame(seq, data);
  r.log.push({ seq, text });
  if (r.log.length > KEEP) r.log.splice(0, r.log.length - KEEP);
  for (const res of r.clients) res.write(text);
  return r.clients.size;
}

function subscribe(req, res, name, since) {
  if (clients >= MAX_CLIENTS) {
    res.writeHead(503, { 'Content-Type': 'text/plain' });
    return res.end('busy');
  }
  res.writeHead(200, {
    'Content-Type': 'text/event-stream; charset=utf-8',
    'Cache-Control': 'no-cache, no-transform',
    Connection: 'keep-alive',
    'X-Accel-Buffering': 'no',
    'Access-Control-Allow-Origin': '*',
  });
  res.write('retry: 2000\n\n');
  const r = room(name);
  // Catch up: everything after the last change this screen saw. If that is older than what we keep, tell it to reload.
  if (Number.isInteger(since) && since >= 0) {
    const first = r.log.length ? r.log[0].seq : null;
    if (first !== null && since < first - 1) res.write('event: reload\ndata: {}\n\n');
    else for (const m of r.log) if (m.seq > since) res.write(m.text);
  }
  r.clients.add(res);
  clients++;
  const ping = setInterval(() => res.write(': ping\n\n'), PING_MS);
  req.on('close', () => {
    clearInterval(ping);
    r.clients.delete(res);
    clients--;
    if (!r.clients.size && !r.log.length) rooms.delete(name);
  });
}

function readBody(req, limit = 512 * 1024) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    req.on('data', c => {
      size += c.length;
      if (size > limit) { reject(new Error('too large')); req.destroy(); } else chunks.push(c);
    });
    req.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')));
    req.on('error', reject);
  });
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://x');
  const stream = url.pathname.match(/^\/live\/auction\/(\d{1,9})\/stream$/);
  if (req.method === 'GET' && stream) {
    const since = Number(req.headers['last-event-id'] ?? url.searchParams.get('since'));
    return subscribe(req, res, `auction:${stream[1]}`, Number.isFinite(since) ? Math.trunc(since) : NaN);
  }
  if (req.method === 'GET' && url.pathname === '/live/health') {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    return res.end(JSON.stringify({ ok: true, clients, rooms: rooms.size }));
  }
  if (req.method === 'OPTIONS' && url.pathname.startsWith('/live/')) {
    res.writeHead(204, { 'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': 'Last-Event-ID', 'Access-Control-Allow-Methods': 'GET' });
    return res.end();
  }
  if (req.method === 'POST' && url.pathname === '/publish') {
    try {
      const { room: name, seq, data } = JSON.parse(await readBody(req));
      if (!ROOM_RE.test(String(name)) || !Number.isInteger(seq) || seq < 0) throw new Error('bad message');
      const sent = publish(name, seq, data ?? {});
      res.writeHead(200, { 'Content-Type': 'application/json' });
      return res.end(JSON.stringify({ ok: true, sent }));
    } catch (e) {
      res.writeHead(400, { 'Content-Type': 'application/json' });
      return res.end(JSON.stringify({ ok: false, error: e.message }));
    }
  }
  res.writeHead(404, { 'Content-Type': 'text/plain' });
  res.end('not found');
});

server.keepAliveTimeout = 0;
server.requestTimeout = 0;
server.listen(PORT, () => console.log(`mypaltan-live on :${PORT}`));
