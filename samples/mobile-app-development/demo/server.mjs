#!/usr/bin/env node
// Shows one AWS Device Farm phone live in a web page, inside a phone frame, and lets the page drive it.
//
// Device Connect (devicefarm-connect) makes the phone of a remote access session appear to the local
// adb. This server runs the phone's own `screenrecord` over adb, which streams H.264, cuts the stream
// into frames, and sends the frames to the page, which decodes them with WebCodecs. Pointer events
// from the page go back to the phone as `input motionevent` commands. Next to the phone, the page
// explains the game and shows live data, which this server fetches from the game's backend.
//
// start.sh runs this for you. To use a phone that is already attached:
//   APP_URL=https://<your app>.amplify.app ADB_PORT=5038 node server.mjs    then open http://localhost:8090
// It has no dependencies beyond Node.js 20 or later and adb.

import http from 'node:http';
import { spawn, execFile } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const PORT = Number(process.env.VIEWER_PORT ?? 8090);
const ADB = process.env.ADB ?? 'adb';
const ADB_PORT = process.env.ADB_PORT ?? '5038'; // port of the Device Connect bridge
const APP_URL = (process.env.APP_URL ?? '').replace(/\/$/, ''); // the game's backend on AWS Amplify
const PIPELINE_URL = process.env.PIPELINE_URL ?? ''; // link to the release pipeline in the AWS console
const BIT_RATE = Number(process.env.BIT_RATE ?? 4_000_000); // bits per second to start with
const MIN_BIT_RATE = 500_000;
const MAX_DELAY_MS = 1500; // when the picture is later than this, lower the bit rate
const RAISE_AFTER_MS = 30_000; // after this much moving picture that arrived on time, raise it again
const CLOCK = Buffer.from('@@clock:'); // see record()
const SCALE = Number(process.env.SCALE ?? 0.5); // stream at half the phone's resolution
const MAX_BACKLOG = 1024 * 1024; // bytes waiting for one slow page before it starts skipping frames
const MAX_INPUT = 64 * 1024; // bytes in one batch of pointer events
const TYPES = { '.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'text/javascript', '.mp4': 'video/mp4' };
const ACTIONS = new Map([['down', 'DOWN'], ['move', 'MOVE'], ['up', 'UP']]);

const adbArgs = (args) => ['-P', ADB_PORT, ...args];
const log = (text) => console.log(`[phone] ${text}`);

function startCode(buf, from) {
  for (let i = from; i + 2 < buf.length; i++) {
    if (buf[i] === 0 && buf[i + 1] === 0 && buf[i + 2] === 1) return i;
  }
  return -1;
}

function adbText(args) {
  return new Promise((resolve, reject) =>
    execFile(ADB, adbArgs(args), { timeout: 20000 }, (e, out) => (e ? reject(e) : resolve(String(out).trim()))),
  );
}

class Phone {
  model = '';
  width = 0; // landscape pixels on the phone
  height = 0;
  density = 0;
  state = 'connecting'; // connecting | live | offline
  clients = new Set();
  config = null; // latest SPS and PPS
  gop = []; // frames since the last key frame, replayed to a page that joins late
  gopBytes = 0;
  buf = Buffer.alloc(0);
  prefix = [];
  quiet = null; // timer that sends the last frame of a still screen
  flushed = false;
  bitRate = BIT_RATE;
  held = Buffer.alloc(0); // the start of a clock mark whose rest has not arrived
  clockOffset = Infinity; // this computer's clock minus the phone's, plus the fastest delivery seen
  late = 0; // clock marks in a row that arrived too late
  received = 0; // bytes since the last clock mark
  lastMark = 0;
  provenMs = 0; // how long the network has carried the current bit rate without falling behind
  raisedAt = 0; // when the bit rate was last raised; 0 after it was lowered
  raiseAfter = RAISE_AFTER_MS;
  lastTouch = 0;
  shell = null;
  proc = null;
  lastRestart = 0;
  quick = false;

  async run() {
    for (;;) {
      // A quick restart (see requestKeyFrame) reuses what is known about the phone and skips the pause.
      const quick = this.quick;
      this.quick = false;
      try {
        if (!quick) await this.probe();
        await this.record();
      } catch (e) {
        this.state = 'offline';
        log(String(e.message ?? e).split('\n')[0]);
      }
      if (!this.quick) await new Promise((r) => setTimeout(r, 3000));
    }
  }

  async probe() {
    this.model = await adbText(['shell', 'getprop', 'ro.product.model']);
    const size = (await adbText(['shell', 'wm', 'size'])).match(/(\d+)x(\d+)\s*$/);
    const density = (await adbText(['shell', 'wm', 'density'])).match(/(\d+)\s*$/);
    if (!size || !density) throw new Error('could not read the screen size');
    // The viewer is for apps locked to landscape, such as the reference game.
    this.width = Math.max(Number(size[1]), Number(size[2]));
    this.height = Math.min(Number(size[1]), Number(size[2]));
    this.density = Number(density[1]);
    this.openShell();
  }

  // screenrecord writes a key frame only every few seconds, and a page can start decoding only from
  // one. Restarting screenrecord makes it write one at once; every page sees about a second's pause.
  requestKeyFrame() {
    if (!this.proc || Date.now() - this.lastRestart < 4000) return false;
    this.lastRestart = Date.now();
    this.quick = true;
    this.proc.kill();
    return true;
  }

  record() {
    return new Promise((resolve, reject) => {
      // Phone video encoders want both sides in multiples of 16 (970 px wide fails on a Pixel 9).
      const w = Math.round((this.width * SCALE) / 16) * 16;
      const h = Math.round((this.height * SCALE) / 16) * 16;
      // On a slow network the video piles up on its way, and the picture falls further and further behind.
      // To notice that, the phone writes its clock into the stream twice a second; see takeClocks().
      const clock = `while printf '${CLOCK}%s@@' "$EPOCHREALTIME"; do sleep 0.5; done`;
      const video = `screenrecord --output-format=h264 --size=${w}x${h} --bit-rate=${this.bitRate} --time-limit=0 -`;
      const p = spawn(ADB, adbArgs(['exec-out', `${clock} & exec ${video}`]));
      this.proc = p;
      this.state = 'live';
      log(`streaming ${this.model} at ${w}x${h}, ${this.bitRate / 1e6} Mbit/s`);
      p.stdout.on('data', (chunk) => {
        this.received += chunk.length;
        const picture = this.takeClocks(chunk);
        if (picture.length) this.feed(picture);
      });
      p.stderr.on('data', (d) => log(`screenrecord: ${String(d).trim()}`));
      p.on('error', reject);
      p.on('close', () => {
        this.proc = null;
        clearTimeout(this.quiet);
        this.flushed = false;
        this.state = 'connecting';
        this.buf = Buffer.alloc(0);
        this.held = Buffer.alloc(0);
        this.prefix = [];
        resolve();
      });
    });
  }

  // Removes the phone's clock marks from the stream, wherever they landed in it, and returns the rest.
  takeClocks(chunk) {
    let data = this.held.length ? Buffer.concat([this.held, chunk]) : chunk;
    this.held = Buffer.alloc(0);
    const picture = [];
    for (;;) {
      const at = data.indexOf(CLOCK);
      if (at < 0) break;
      picture.push(data.subarray(0, at));
      const end = data.indexOf('@@', at + CLOCK.length);
      if (end < 0) {
        this.held = data.subarray(at);
        return Buffer.concat(picture);
      }
      this.checkDelay(Number(data.toString('latin1', at + CLOCK.length, end)) * 1000);
      data = data.subarray(end + 2);
    }
    // The chunk may end in the middle of the mark's first bytes.
    let n = Math.min(CLOCK.length - 1, data.length);
    while (n > 0 && !data.subarray(data.length - n).equals(CLOCK.subarray(0, n))) n--;
    this.held = data.subarray(data.length - n);
    picture.push(data.subarray(0, data.length - n));
    return Buffer.concat(picture);
  }

  checkDelay(phoneTime) {
    if (!(phoneTime > 0)) return;
    const offset = Date.now() - phoneTime;
    this.clockOffset = Math.min(this.clockOffset, offset);
    const delay = offset - this.clockOffset;
    // At the lowest bit rate a restart cannot help for long, so do it less often.
    const limit = this.bitRate > MIN_BIT_RATE ? MAX_DELAY_MS : 2 * MAX_DELAY_MS;
    this.late = delay > limit ? this.late + 1 : 0;
    const now = Date.now();
    const elapsed = Math.min(1000, now - this.lastMark);
    // A still screen sends next to nothing, so it says nothing about the network and does not count.
    const busy = this.received * 8 > (0.4 * this.bitRate * elapsed) / 1000;
    this.lastMark = now;
    this.received = 0;
    if (delay > MAX_DELAY_MS / 2) this.provenMs = 0;
    else if (busy) this.provenMs += elapsed;
    if (this.provenMs >= this.raiseAfter) return this.raiseBitRate();
    // A restart drops everything that has piled up.
    if (this.late < 2 || !this.requestKeyFrame()) return;
    this.late = 0;
    // If the last raise did not last, wait twice as long before the next one: each try interrupts the picture.
    if (this.raisedAt) this.raiseAfter = now - this.raisedAt < 5 * 60_000 ? Math.min(2 * this.raiseAfter, 16 * RAISE_AFTER_MS) : RAISE_AFTER_MS;
    this.raisedAt = 0;
    this.bitRate = Math.max(MIN_BIT_RATE, Math.round(this.bitRate / 2));
    log(`the picture is ${(delay / 1000).toFixed(1)} s late; continuing at ${this.bitRate / 1e6} Mbit/s`);
  }

  // The network may have recovered. The new bit rate needs a restart, so not while someone uses the phone.
  raiseBitRate() {
    const now = Date.now();
    if (this.bitRate >= BIT_RATE || now - this.lastTouch < 5000 || !this.requestKeyFrame()) return;
    this.provenMs = 0;
    this.raisedAt = now;
    this.bitRate = Math.min(BIT_RATE, this.bitRate * 2);
    log(`the network keeps up; continuing at ${this.bitRate / 1e6} Mbit/s`);
  }

  // Splits the Annex B byte stream into NAL units. A unit is complete when the next start code arrives.
  // A still screen has no next frame, so after half a second of silence the last unit goes out as it is.
  // Shorter pauses are normal: one large frame often comes over the Device Connect link in several chunks.
  feed(chunk) {
    clearTimeout(this.quiet);
    if (this.flushed) {
      this.flushed = false;
      // The rest of a frame that was sent too early: that frame is damaged, so start afresh.
      const at = startCode(chunk, 0);
      if (at !== 0 && at !== 1) this.requestKeyFrame();
    }
    this.quiet = setTimeout(() => this.flush(), 500);
    this.buf = this.buf.length ? Buffer.concat([this.buf, chunk]) : chunk;
    let start = startCode(this.buf, 0);
    if (start < 0) return;
    for (;;) {
      const next = startCode(this.buf, start + 3);
      if (next < 0) break;
      this.nal(this.buf.subarray(start, next));
      start = next;
    }
    this.buf = this.buf.subarray(start);
  }

  flush() {
    if (this.buf.length < 5 || startCode(this.buf, 0) !== 0) return;
    this.nal(this.buf);
    this.buf = Buffer.alloc(0);
    this.flushed = true;
  }

  nal(unit) {
    const type = unit[3] & 0x1f;
    if (type !== 1 && type !== 5) {
      if (type === 7) this.prefix = [];
      this.prefix.push(Buffer.from(unit));
      return;
    }
    const key = type === 5;
    const hasConfig = this.prefix.some((u) => (u[3] & 0x1f) === 7);
    if (hasConfig) this.config = Buffer.concat(this.prefix);
    // screenrecord sends SPS and PPS only at the start of the stream; every key frame gets them, so a
    // page that joins later can start decoding from it.
    const frame = key && !hasConfig && this.config ? Buffer.concat([this.config, unit]) : Buffer.concat([...this.prefix, unit]);
    this.prefix = [];
    if (key) {
      this.gop = [];
      this.gopBytes = 0;
    }
    this.gopBytes += frame.length;
    if (this.gop.length < 5000) this.gop.push({ key, data: frame });
    for (const res of this.clients) this.send(res, key, frame);
  }

  // Each frame goes out as a 4-byte length, a 1-byte key-frame flag, and the H.264 data. A page that
  // cannot keep up gets no more frames until its backlog is gone, then resumes at the next key frame.
  send(res, key, data) {
    if (res.writableLength > MAX_BACKLOG) res.waitKey = true;
    if (res.waitKey) {
      if (!key || res.writableLength > 0) return;
      res.waitKey = false;
    }
    const head = Buffer.alloc(5);
    head.writeUInt32BE(data.length + 1, 0);
    head[4] = key ? 1 : 0;
    res.write(Buffer.concat([head, data]));
  }

  addClient(res) {
    // A page that joins mid-stream needs the current key frame and everything after it. When that is
    // more than a quarter megabyte, it is faster to ask for a fresh key frame.
    if (this.gopBytes > 256 * 1024 && this.requestKeyFrame()) res.waitKey = true;
    else for (const f of this.gop) this.send(res, f.key, f.data);
    this.clients.add(res);
    res.on('close', () => this.clients.delete(res));
  }

  openShell() {
    if (this.shell && this.shell.exitCode === null) return;
    const sh = spawn(ADB, adbArgs(['shell']));
    sh.stdout.resume();
    sh.stderr.on('data', (d) => log(`input: ${String(d).trim()}`));
    sh.stdin.on('error', () => {});
    const gone = () => {
      if (this.shell === sh) this.shell = null;
    };
    sh.on('error', gone);
    sh.on('close', gone);
    this.shell = sh;
  }

  // x and y are fractions of the phone screen, in landscape. Only a known action and two integers ever
  // reach the phone's shell.
  touch({ type, x, y }) {
    const action = ACTIONS.get(type);
    if (!action || !Number.isFinite(x) || !Number.isFinite(y) || !this.width) return;
    this.lastTouch = Date.now();
    this.openShell();
    const px = Math.round(Math.min(1, Math.max(0, x)) * (this.width - 1));
    const py = Math.round(Math.min(1, Math.max(0, y)) * (this.height - 1));
    this.shell.stdin.write(`cmd input motionevent ${action} ${px} ${py}\n`);
  }

  info() {
    return {
      model: this.model,
      state: this.state,
      width: this.width,
      height: this.height,
      // Android's 3-button navigation bar is 48 dp; the page crops it out of the picture.
      navBar: this.density ? Math.round((48 * this.density) / 160) : 0,
    };
  }
}

const phone = new Phone();
// The files of the page. Nothing else in the folder is served.
const FILES = new Map(
  ['index.html', 'style.css', 'phone.js', 'release.js', 'page.js', 'media/kiro-review.mp4', 'media/kiro-fix.mp4'].map((name) => [
    name === 'index.html' ? '/' : `/${name}`,
    { type: TYPES[path.extname(name)], body: fs.readFileSync(new URL(name, import.meta.url)) },
  ]),
);

// Browsers ask for parts of a video ("Range: bytes=0-"), and Safari and Chrome need them to loop it.
function sendFile(req, res, { type, body }) {
  const headers = { 'content-type': type, 'cache-control': 'no-store', 'accept-ranges': 'bytes' };
  const range = /^bytes=(\d+)-(\d*)$/.exec(req.headers.range ?? '');
  const from = Number(range?.[1] ?? 0);
  if (!range || from >= body.length) return res.writeHead(200, headers).end(body);
  const to = Math.min(range[2] ? Number(range[2]) : body.length - 1, body.length - 1);
  res.writeHead(206, { ...headers, 'content-range': `bytes ${from}-${to}/${body.length}` }).end(body.subarray(from, to + 1));
}

function sendJson(res, status, value) {
  res.writeHead(status, { 'content-type': 'application/json', 'cache-control': 'no-store' }).end(JSON.stringify(value));
}

// The page cannot read the game's backend from another origin, so this server asks for it.
async function fromApp(res, route, extra = () => ({})) {
  try {
    if (!APP_URL) throw new Error('APP_URL is not set');
    const start = Date.now();
    const r = await fetch(APP_URL + route, { signal: AbortSignal.timeout(8000) });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    sendJson(res, 200, { ...(await r.json()), ...extra(Date.now() - start) });
  } catch (e) {
    sendJson(res, 502, { error: e.message });
  }
}

// The server listens on this computer only. These two checks also keep other web sites open in the
// same browser from watching or touching the phone: a foreign Origin, or a foreign host name that
// resolves to 127.0.0.1, is refused.
const HOSTS = new Set([`localhost:${PORT}`, `127.0.0.1:${PORT}`]);
function allowed(req) {
  if (!HOSTS.has(req.headers.host)) return false;
  const { origin } = req.headers;
  return !origin || HOSTS.has(origin.replace(/^http:\/\//, ''));
}

const server = http.createServer((req, res) => {
  if (!allowed(req)) return res.writeHead(403).end('forbidden');
  const url = new URL(req.url, 'http://localhost');
  const route = `${req.method} ${url.pathname}`;
  const file = req.method === 'GET' && FILES.get(url.pathname);
  if (file) return sendFile(req, res, file);
  if (route === 'GET /phone') return sendJson(res, 200, phone.info());
  if (route === 'GET /config') return sendJson(res, 200, { pipelineUrl: PIPELINE_URL });
  if (route === 'GET /app/screen') return fromApp(res, '/api/screen', (latencyMs) => ({ latencyMs, source: APP_URL }));
  if (route === 'GET /app/events') return fromApp(res, `/api/events?after=${Number(url.searchParams.get('after')) || 0}`);
  if (route === 'GET /video') {
    req.socket.setNoDelay(true);
    res.writeHead(200, { 'content-type': 'application/octet-stream', 'cache-control': 'no-store' });
    res.flushHeaders();
    return phone.addClient(res);
  }
  if (route === 'POST /input') {
    let body = '';
    req.on('data', (d) => {
      body += d;
      if (body.length > MAX_INPUT) req.destroy();
    });
    req.on('end', () => {
      try {
        for (const event of JSON.parse(body)) phone.touch(event);
        res.writeHead(204).end();
      } catch {
        res.writeHead(400).end();
      }
    });
    return;
  }
  res.writeHead(404).end();
});

server.on('error', (e) => {
  console.error(e.code === 'EADDRINUSE' ? `Port ${PORT} is in use. Set VIEWER_PORT to another port.` : e.message);
  process.exit(1);
});
server.listen(PORT, '127.0.0.1', () => {
  console.log(`Phone page: http://localhost:${PORT}`);
  phone.run();
});
