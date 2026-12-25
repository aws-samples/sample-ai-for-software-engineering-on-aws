#!/usr/bin/env node
// Checks an Android build against a store's rule pack, before anything is submitted to the store.
//
//   node check.mjs --rules rules/google-play.json --artifact <apk|aab> --project <app folder> --out report.json [--url <server>]
//
// A rule passes only on evidence read from the build output, the source or the server. When the evidence
// cannot be read, the rule fails. Exit code: 0 all passed, 1 at least one rule did not, 2 bad arguments or
// rule pack, 3 internal error.
//
// The rule pack holds what the store requires. What is specific to the app (screen files, routes, page text)
// is in <app folder>/release/project.json; see project.example.json.

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

let ROOT = process.cwd();
const KINDS = ['auto', 'material'];

// ---------- arguments ----------

function parseArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (!a.startsWith('--')) throw new Error(`unknown argument: ${a}`);
    const key = a.slice(2);
    const val = argv[i + 1];
    if (val === undefined || val.startsWith('--')) throw new Error(`--${key} needs a value`);
    args[key] = val;
    i++;
  }
  for (const k of ['rules', 'artifact', 'project', 'out']) {
    if (!args[k]) throw new Error(`--${k} is required`);
  }
  return args;
}

// ---------- external commands ----------

function run(cmd, cmdArgs, opts = {}) {
  try {
    return execFileSync(cmd, cmdArgs, {
      encoding: opts.buffer ? 'buffer' : 'utf8',
      maxBuffer: 512 * 1024 * 1024,
      timeout: 180000,
      stdio: ['ignore', 'pipe', 'pipe'],
    });
  } catch (e) {
    const err = e.stderr ? e.stderr.toString().trim() : '';
    const why = e.code === 'ENOENT' ? `command not found: ${cmd}` : err || e.message;
    throw new Error(`${path.basename(cmd)} failed: ${why.split('\n').slice(0, 3).join(' | ')}`);
  }
}

function toolPath(envName) {
  const v = process.env[envName];
  if (!v) throw new Error(`environment variable ${envName} is not set`);
  return v;
}

const globEscape = (s) => s.replace(/[\\*?[\]]/g, '\\$&');

// ---------- ELF ----------

// Returns p_align of every LOAD segment (32 and 64 bit, either byte order).
function elfLoadAligns(buf) {
  if (buf.length < 64 || buf.readUInt32BE(0) !== 0x7f454c46) throw new Error('not an ELF file');
  const is64 = buf[4] === 2;
  const le = buf[5] === 1;
  if (buf[4] !== 1 && buf[4] !== 2) throw new Error('unknown ELF class');
  const u16 = (o) => (le ? buf.readUInt16LE(o) : buf.readUInt16BE(o));
  const u32 = (o) => (le ? buf.readUInt32LE(o) : buf.readUInt32BE(o));
  const u64 = (o) => Number(le ? buf.readBigUInt64LE(o) : buf.readBigUInt64BE(o));
  const phoff = is64 ? u64(0x20) : u32(0x1c);
  const phentsize = is64 ? u16(0x36) : u16(0x2a);
  const phnum = is64 ? u16(0x38) : u16(0x2c);
  if (!phnum || phoff + phnum * phentsize > buf.length) throw new Error('program header table is outside the file');
  const aligns = [];
  for (let i = 0; i < phnum; i++) {
    const o = phoff + i * phentsize;
    if (u32(o) === 1) aligns.push(is64 ? u64(o + 0x30) : u32(o + 0x1c));
  }
  return aligns;
}

// ---------- the build output, each part read once ----------

function createArtifact(file) {
  const cache = {};
  const memo = (name, fn) => () => {
    if (!(name in cache)) {
      try {
        cache[name] = { v: fn() };
      } catch (e) {
        cache[name] = { e };
      }
    }
    if (cache[name].e) throw cache[name].e;
    return cache[name].v;
  };

  const ext = path.extname(file).toLowerCase();
  const entries = memo('entries', () => {
    if (!fs.existsSync(file)) throw new Error(`artifact does not exist: ${file}`);
    if (!fs.statSync(file).isFile()) throw new Error(`artifact is not a file: ${file}`);
    return run('unzip', ['-Z1', file]).split('\n').filter(Boolean);
  });

  const format = memo('format', () => {
    const list = entries();
    if (ext === '.aab') {
      if (!list.includes('BundleConfig.pb')) throw new Error('named .aab but contains no BundleConfig.pb');
      return 'aab';
    }
    if (ext === '.apk') {
      if (!list.includes('AndroidManifest.xml')) throw new Error('named .apk but contains no AndroidManifest.xml');
      return 'apk';
    }
    throw new Error(`extension ${ext || '(none)'} is neither .apk nor .aab`);
  });

  // The same shape for both formats: { packageName, targetSdk, permissions }.
  const manifest = memo('manifest', () => {
    const fmt = format();
    if (fmt === 'apk') {
      const out = run(toolPath('AAPT2'), ['dump', 'badging', file]);
      const pkg = /^package: name='([^']+)'/m.exec(out);
      const sdk = /^targetSdkVersion:'([^']+)'/m.exec(out);
      const perms = [...out.matchAll(/^uses-permission(?:-sdk-23)?: name='([^']+)'/gm)].map((m) => m[1]);
      return { packageName: pkg?.[1] ?? null, targetSdk: sdk?.[1] ?? null, permissions: [...new Set(perms)] };
    }
    const out = run('java', ['-jar', toolPath('BUNDLETOOL_JAR'), 'dump', 'manifest', `--bundle=${file}`]);
    const pkg = /<manifest\b[^>]*?\bpackage="([^"]+)"/s.exec(out);
    const sdk = /android:targetSdkVersion(?:\([^)]*\))?="([^"]+)"/.exec(out);
    const perms = [
      ...out.matchAll(/<uses-permission(?:-sdk-23)?\b[^>]*?android:name(?:\([^)]*\))?="([^"]+)"/gs),
    ].map((m) => m[1]);
    return { packageName: pkg?.[1] ?? null, targetSdk: sdk?.[1] ?? null, permissions: [...new Set(perms)] };
  });

  // Distinguished names of the signing certificates.
  const signers = memo('signers', () => {
    const fmt = format();
    let dns;
    if (fmt === 'apk') {
      const out = run(toolPath('APKSIGNER'), ['verify', '--print-certs', file]);
      dns = [...out.matchAll(/certificate DN:\s*(.+)/g)].map((m) => m[1].trim());
    } else {
      const out = run('keytool', ['-J-Duser.language=en', '-printcert', '-jarfile', file]);
      dns = [...out.matchAll(/^Owner:\s*(.+)$/gm)].map((m) => m[1].trim());
    }
    if (!dns.length) throw new Error('no signing certificate found (the artifact may be unsigned)');
    return dns;
  });

  const soFiles = memo('soFiles', () => entries().filter((e) => /(^|\/)lib\/[^/]+\/[^/]+\.so$/.test(e)));

  const readEntry = (name) => run('unzip', ['-p', file, globEscape(name)], { buffer: true });

  return { file, format, manifest, signers, soFiles, readEntry };
}

// ---------- source and server ----------

const abs = (rel) => path.join(ROOT, rel);

function readText(rel) {
  const p = abs(rel);
  if (!fs.existsSync(p)) throw new Error(`file does not exist: ${rel}`);
  return fs.readFileSync(p, 'utf8');
}

function walk(relDir) {
  const base = abs(relDir);
  if (!fs.existsSync(base)) throw new Error(`folder does not exist: ${relDir}`);
  const out = [];
  const rec = (d) => {
    for (const ent of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, ent.name);
      if (ent.isDirectory()) rec(p);
      else if (/\.(tsx?|jsx?)$/.test(ent.name)) out.push(p);
    }
  };
  rec(base);
  return out;
}

async function fetchPage(baseUrl, pagePath) {
  if (!baseUrl) throw new Error('no --url given, so the page cannot be checked');
  const url = baseUrl.replace(/\/+$/, '') + pagePath;
  const res = await fetch(url, { signal: AbortSignal.timeout(15000), redirect: 'follow' });
  const body = await res.text();
  return { url, status: res.status, body };
}

const ok = (actual) => ({ status: 'pass', actual });
const bad = (actual) => ({ status: 'fail', actual });

// ---------- checks ----------

async function checkPackageName(art, p) {
  const { packageName } = art.manifest();
  if (!packageName) return bad('no package name in the manifest');
  return packageName.startsWith(p.forbiddenPrefix)
    ? bad(`package name ${packageName} starts with ${p.forbiddenPrefix}`)
    : ok(`package name ${packageName}`);
}

async function checkSigning(art, p) {
  const dns = art.signers();
  const debug = dns.filter((d) => d.toLowerCase().includes(p.forbiddenSigner.toLowerCase()));
  return debug.length ? bad(`signed with the ${p.forbiddenSigner} certificate: ${debug[0]}`) : ok(`signing certificate ${dns.join('; ')}`);
}

const checks = {
  async 'target-sdk'(art, p) {
    const { targetSdk } = art.manifest();
    if (targetSdk == null) return bad('no targetSdkVersion in the manifest');
    const n = Number(targetSdk);
    if (!Number.isInteger(n)) return bad(`targetSdk is not a number: ${targetSdk}`);
    return n >= p.min ? ok(`targetSdk=${n}`) : bad(`targetSdk=${n}, below ${p.min}`);
  },

  async 'page-size'(art, p) {
    const abiRe = new RegExp(`(^|/)lib/(${p.abis.join('|')})/[^/]+\\.so$`);
    const libs = art.soFiles().filter((e) => abiRe.test(e));
    if (!libs.length) return ok(`no .so files for ${p.abis.join(', ')}`);
    const bads = [];
    for (const lib of libs) {
      try {
        const aligns = elfLoadAligns(art.readEntry(lib));
        if (!aligns.length) bads.push(`${lib} (no LOAD segment)`);
        else if (aligns.some((a) => a < p.alignBytes || a % p.alignBytes !== 0)) {
          bads.push(`${lib} (p_align=${[...new Set(aligns)].join(',')})`);
        }
      } catch (e) {
        bads.push(`${lib} (cannot be parsed: ${e.message})`);
      }
    }
    return bads.length
      ? bad(`${bads.length} of ${libs.length} .so files are not aligned to ${p.alignBytes} bytes: ${bads.slice(0, 5).join('; ')}${bads.length > 5 ? '; ...' : ''}`)
      : ok(`all LOAD segments of ${libs.length} .so files are aligned to ${p.alignBytes} bytes`);
  },

  async 'permissions-explained'(art, p) {
    const { permissions } = art.manifest();
    const mine = permissions.filter((x) => x.startsWith(p.prefix));
    let doc;
    try {
      doc = JSON.parse(readText(p.file));
    } catch (e) {
      return bad(`cannot read ${p.file}: ${e.message} (the artifact requests ${mine.length} permissions: ${mine.join(', ')})`);
    }
    if (!doc || typeof doc !== 'object' || Array.isArray(doc)) return bad(`${p.file} is not an object of {permission: purpose}`);
    const missing = mine.filter((x) => typeof doc[x] !== 'string' || !doc[x].trim());
    return missing.length
      ? bad(`${missing.length} permissions have no stated purpose: ${missing.join(', ')}`)
      : ok(`all ${mine.length} permissions have a stated purpose`);
  },

  'package-name': checkPackageName,
  signing: checkSigning,

  async 'package-and-signing'(art, p) {
    const a = await checkPackageName(art, p);
    const b = await checkSigning(art, p);
    return { status: a.status === 'pass' && b.status === 'pass' ? 'pass' : 'fail', actual: `${a.actual}; ${b.actual}` };
  },

  async 'artifact-format'(art, p) {
    const fmt = art.format();
    return fmt === p.format ? ok(`the artifact is an ${fmt.toUpperCase()}`) : bad(`the artifact is an ${fmt.toUpperCase()}, but an ${p.format.toUpperCase()} is required`);
  },

  async 'account-deletion'(_art, p, ctx) {
    const hits = walk(p.srcDir).filter((f) => fs.readFileSync(f, 'utf8').includes(p.apiPath));
    const app = hits.length
      ? `${path.relative(ROOT, hits[0])} calls ${p.apiPath}`
      : `no screen under ${p.srcDir} calls ${p.apiPath}`;
    let web;
    let webOk = false;
    try {
      const r = await fetchPage(ctx.url, p.pagePath);
      webOk = r.status === 200 && r.body.includes(p.pageText);
      web = `${r.url} returned ${r.status} ${r.body.includes(p.pageText) ? 'with' : 'without'} the text "${p.pageText}"`;
    } catch (e) {
      web = `web page not reachable: ${e.message}`;
    }
    return { status: hits.length && webOk ? 'pass' : 'fail', actual: `${app}; ${web}` };
  },

  async 'privacy-policy'(_art, p, ctx) {
    const hasScreen = fs.existsSync(abs(p.screenFile));
    let linked = false;
    let linkNote;
    try {
      linked = readText(p.homeFile).includes(p.linkText);
      linkNote = linked ? `${p.homeFile} links to ${p.linkText}` : `${p.homeFile} has no link to ${p.linkText}`;
    } catch (e) {
      linkNote = e.message;
    }
    let web;
    let webOk = false;
    try {
      const r = await fetchPage(ctx.url, p.pagePath);
      webOk = r.status === 200 && r.body.trim().length > 0;
      web = `${r.url} returned ${r.status} with ${r.body.length} characters`;
    } catch (e) {
      web = `web page not reachable: ${e.message}`;
    }
    return {
      status: hasScreen && linked && webOk ? 'pass' : 'fail',
      actual: `${p.screenFile} ${hasScreen ? 'exists' : 'does not exist'}; ${linkNote}; ${web}`,
    };
  },

  async 'privacy-consent'(_art, p) {
    const defRe = new RegExp(`(function|const|class)\\s+${p.component}\\b|export\\s+default\\s+function\\s+${p.component}\\b`);
    const defs = walk(p.srcDir).filter((f) => defRe.test(fs.readFileSync(f, 'utf8')) || path.basename(f).startsWith(p.component + '.'));
    let used = false;
    let note;
    try {
      used = new RegExp(`<${p.component}\\b`).test(readText(p.layoutFile));
      note = used ? `${p.layoutFile} uses <${p.component}>` : `${p.layoutFile} does not use <${p.component}>`;
    } catch (e) {
      note = e.message;
    }
    return {
      status: defs.length && used ? 'pass' : 'fail',
      actual: `${defs.length ? `${p.component} is defined in ${path.relative(ROOT, defs[0])}` : `no ${p.component} component under ${p.srcDir}`}; ${note}`,
    };
  },

  async 'real-name'(_art, p) {
    const src = readText(p.serverFile);
    const route = (r) => new RegExp(`\\.(get|post|put|patch|delete|all|use)\\(\\s*['"\`]${r.replace(/\//g, '\\/')}(['"\`/:?]|$)`).test(src);
    const hasReal = route(p.requiredRoute);
    const hasGuest = route(p.forbiddenRoute);
    return {
      status: hasReal && !hasGuest ? 'pass' : 'fail',
      actual: `${p.serverFile} ${hasReal ? 'has' : 'has no'} ${p.requiredRoute} route and ${hasGuest ? 'still has' : 'has no'} ${p.forbiddenRoute} route`,
    };
  },

  async material(_art, p) {
    const p0 = abs(p.file);
    if (!fs.existsSync(p0)) return { status: 'missing-material', actual: `${p.file} does not exist` };
    let doc;
    try {
      doc = JSON.parse(fs.readFileSync(p0, 'utf8'));
    } catch (e) {
      return bad(`${p.file} is not valid JSON: ${e.message}`);
    }
    const v = doc?.[p.key];
    if (v == null || (typeof v === 'string' && !v.trim())) return { status: 'missing-material', actual: `no number is recorded for ${p.key}` };
    if (typeof v !== 'string') return bad(`the value of ${p.key} is not a string`);
    return ok(`${p.key}: ${v.trim()}`);
  },
};

// ---------- rule pack ----------

function loadRules(file) {
  const doc = JSON.parse(fs.readFileSync(file, 'utf8'));
  if (!doc || typeof doc.name !== 'string' || !Array.isArray(doc.rules)) throw new Error('a rule pack needs a name and a rules array');
  const seen = new Set();
  for (const r of doc.rules) {
    for (const k of ['id', 'title', 'kind', 'source', 'fix']) {
      if (typeof r?.[k] !== 'string' || !r[k]) throw new Error(`rule ${JSON.stringify(r?.id ?? r)} has no ${k}`);
    }
    if (!KINDS.includes(r.kind)) throw new Error(`rule ${r.id}: kind must be auto or material`);
    if (!r.check || typeof r.check.type !== 'string') throw new Error(`rule ${r.id} has no check.type`);
    if (seen.has(r.id)) throw new Error(`duplicate rule id: ${r.id}`);
    seen.add(r.id);
  }
  return doc;
}

// ---------- main ----------

async function main() {
  let args;
  let pack;
  let project;
  try {
    args = parseArgs(process.argv.slice(2));
    pack = loadRules(args.rules);
    ROOT = path.resolve(args.project);
    project = JSON.parse(readText('release/project.json'));
  } catch (e) {
    console.error(`bad arguments or configuration: ${e.message}`);
    console.error('usage: node check.mjs --rules <pack.json> --artifact <apk|aab> --project <app folder> --out <report.json> [--url <server>]');
    process.exit(2);
  }

  const art = createArtifact(args.artifact);
  const ctx = { url: args.url };
  const label = { pass: 'PASS', fail: 'FAIL', 'missing-material': 'MISSING' };
  console.log(`Rule pack: ${pack.name}   Artifact: ${path.basename(args.artifact)}`);

  const results = [];
  for (const rule of pack.rules) {
    let r;
    try {
      const fn = checks[rule.check.type];
      if (!fn) throw new Error(`unknown check type ${rule.check.type}`);
      const own = rule.check.project ? project[rule.check.project] : {};
      if (!own) throw new Error(`release/project.json has no "${rule.check.project}" section`);
      r = await fn(art, { ...own, ...rule.check }, ctx);
      if (!['pass', 'fail', 'missing-material'].includes(r?.status) || !r.actual) throw new Error('the check gave no clear result');
    } catch (e) {
      r = { status: 'fail', actual: `no evidence: ${e.message}` };
    }
    results.push({ id: rule.id, title: rule.title, status: r.status, actual: r.actual, fix: rule.fix, source: rule.source });
    console.log(`[${label[r.status]}] ${rule.id}: ${rule.title}\n        found: ${r.actual}`);
    if (r.status !== 'pass') console.log(`        fix:   ${rule.fix}`);
  }

  const report = {
    rules: pack.name,
    artifact: path.basename(args.artifact),
    time: new Date().toISOString(),
    results,
  };
  fs.mkdirSync(path.dirname(path.resolve(args.out)), { recursive: true });
  fs.writeFileSync(args.out, JSON.stringify(report, null, 2) + '\n');

  const notPass = results.filter((x) => x.status !== 'pass').length;
  console.log(`\n${results.length} rules: ${results.length - notPass} passed, ${notPass} did not. Report: ${args.out}`);
  process.exit(notPass ? 1 : 0);
}

main().catch((e) => {
  console.error(`internal error: ${e.stack || e.message}`);
  process.exit(3);
});
