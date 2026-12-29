// node --test check.test.mjs     Needs only Node.js, zip and unzip: the Android tools are replaced by stubs.
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));

/** A 64-bit little-endian ELF file with one LOAD segment. */
function elf(align) {
  const b = Buffer.alloc(120);
  b.writeUInt32BE(0x7f454c46, 0);
  b[4] = 2; b[5] = 1;
  b.writeBigUInt64LE(64n, 0x20);
  b.writeUInt16LE(56, 0x36);
  b.writeUInt16LE(1, 0x38);
  b.writeUInt32LE(1, 64);
  b.writeBigUInt64LE(BigInt(align), 64 + 0x30);
  return b;
}

/** An app folder, an APK and stub tools. `good` decides whether the build meets the requirements. */
function fixture(good) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'store-check-'));
  const put = (rel, data, mode) => {
    fs.mkdirSync(path.dirname(path.join(dir, rel)), { recursive: true });
    fs.writeFileSync(path.join(dir, rel), data, { mode });
  };
  put('apk/AndroidManifest.xml', 'x');
  put('apk/lib/arm64-v8a/liba.so', elf(good ? 16384 : 4096));
  execFileSync('zip', ['-qr', '../app.apk', '.'], { cwd: path.join(dir, 'apk') });
  put('bin/aapt2', `#!/bin/sh
echo "package: name='${good ? 'org.anycompany.game' : 'com.example.game'}' versionCode='1'"
echo "targetSdkVersion:'${good ? 36 : 34}'"
echo "uses-permission: name='android.permission.INTERNET'"
`, 0o755);
  put('bin/apksigner', `#!/bin/sh
echo "Signer #1 certificate DN: ${good ? 'CN=AnyCompany Upload Key' : 'CN=Android Debug, O=Android'}"
`, 0o755);
  fs.cpSync(path.join(here, 'project.example.json'), path.join(dir, 'app/release/project.json'));
  fs.cpSync(path.join(here, 'materials.example.json'), path.join(dir, 'app/release/materials.json'));
  put('app/src/app/index.tsx', good ? "router.push('/privacy')" : '');
  put('app/src/app/_layout.tsx', '');
  put('app/server/index.ts', "app.post('/api/guest', guest)");
  if (good) {
    put('app/src/app/privacy.tsx', '');
    put('app/src/app/delete-account.tsx', "api('/api/account/delete')");
    put('app/release/permissions.json', '{"android.permission.INTERNET":"Connects to the game server."}');
  }
  return dir;
}

async function run(dir, pack, { artifact = 'app.apk', url } = {}) {
  const { spawn } = await import('node:child_process');
  const args = [path.join(here, 'check.mjs'), '--rules', path.join(here, 'rules', pack), '--artifact', path.join(dir, artifact),
    '--project', path.join(dir, 'app'), '--out', path.join(dir, 'report.json'), ...(url ? ['--url', url] : [])];
  const env = { ...process.env, AAPT2: path.join(dir, 'bin/aapt2'), APKSIGNER: path.join(dir, 'bin/apksigner') };
  const code = await new Promise((res) => spawn(process.execPath, args, { env, stdio: 'ignore' }).on('close', res));
  const { results } = JSON.parse(fs.readFileSync(path.join(dir, 'report.json'), 'utf8'));
  return { code, status: Object.fromEntries(results.map((r) => [r.id, r.status])) };
}

async function withServer(fn) {
  const server = http.createServer((q, s) => s.end(q.url.includes('delete-account') ? 'Delete your account' : 'Privacy policy'));
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  try { return await fn(`http://127.0.0.1:${server.address().port}`); } finally { server.close(); }
}

test('a build that meets the requirements passes; only the format differs between the stores', () => withServer(async (url) => {
  const dir = fixture(true);
  const google = await run(dir, 'google-play.json', { url });
  assert.deepEqual(Object.entries(google.status).filter(([, s]) => s !== 'pass'), [['app-bundle', 'fail']]);
  assert.equal(google.code, 1);
  const cn = await run(dir, 'cn-stores.json', { url });
  assert.deepEqual(cn.status, {
    'package-and-signing': 'pass', 'account-deletion': 'pass', 'privacy-policy': 'pass', 'apk-format': 'pass', 'privacy-consent': 'fail',
    'real-name': 'fail', 'license-number': 'missing-material', 'software-copyright': 'missing-material', 'app-filing': 'missing-material',
  });
}));

test('a build that misses every requirement passes nothing', async () => {
  const { code, status } = await run(fixture(false), 'google-play.json');
  assert.equal(code, 1);
  assert.ok(Object.values(status).every((s) => s === 'fail'), JSON.stringify(status));
});

test('without evidence nothing passes: missing artifact, unreachable server', async () => {
  const dir = fixture(true);
  const missing = await run(dir, 'google-play.json', { artifact: 'none.apk', url: 'http://127.0.0.1:9' });
  assert.ok(Object.values(missing.status).every((s) => s === 'fail'), JSON.stringify(missing.status));
});

test('bad arguments exit with 2', () => {
  assert.equal(spawnSync(process.execPath, [path.join(here, 'check.mjs'), '--rules', 'none.json']).status, 2);
});
