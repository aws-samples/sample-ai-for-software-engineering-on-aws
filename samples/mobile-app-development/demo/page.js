// The right side of the page: the chapters, the navigation between them, and live data from the game's backend.
// $ and sleep come from phone.js; RELEASE, TRY_CHAPTER and tickTryList come from release.js.

/* ======================= chapters ======================= */
const tabs = [...document.querySelectorAll('.tab')];
const chapters = [...document.querySelectorAll('.chapter')];
let current = 0, lastTouch = 0;
const ROTATE_MS = 30000, IDLE_MS = 45000;
let rotateStart = performance.now();
function show(i, byUser) {
  current = i;
  tabs.forEach((t, k) => t.classList.toggle('on', k === i));
  const group = tabs[i].parentElement.dataset.group;
  document.querySelectorAll('.tabs').forEach((n) => (n.hidden = n.dataset.group !== group));
  document.querySelectorAll('.group').forEach((g) => g.classList.toggle('on', g.dataset.group === group));
  document.querySelector('.story').classList.toggle('release', group === '1');
  document.querySelectorAll('.clip video').forEach((v) => (chapters[i].contains(v) && !v.closest('[hidden]') ? v.play().catch(() => {}) : v.pause()));
  chapters.forEach((c, k) => c.classList.toggle('on', k === i));
  $('card').scrollTop = 0;
  rotateStart = performance.now();
  if (byUser) lastTouch = performance.now();
  enter[i]?.();
}
tabs.forEach((t, i) => t.addEventListener('click', () => show(i, true)));
document.querySelectorAll('.group').forEach((g) => g.addEventListener('click', () => show(tabs.findIndex((t) => t.parentElement.dataset.group === g.dataset.group), true)));
for (const type of ['pointerdown', 'pointermove', 'wheel']) document.querySelector('.story').addEventListener(type, () => (lastTouch = performance.now()), { passive: true });
// With no mouse on the right side for a while, move to the next chapter every 30 s. Step 5 of the
// release asks the visitor to use the phone, so it stays.
(function rotate() {
  const now = performance.now();
  const idle = now - lastTouch > IDLE_MS;
  const p = Math.min(1, (now - rotateStart) / ROTATE_MS);
  tabs.forEach((t, k) => (t.querySelector('.bar').style.width = k === current && idle ? p * 100 + '%' : '0'));
  if (idle && p >= 1 && current !== TRY_CHAPTER) show((current + 1) % chapters.length, false);
  requestAnimationFrame(rotate);
})();

/* 01: architecture */
const NODES = {
  app: ['手机 App', '用 Expo 和 React Native 编写，同一份代码打包成这台手机上的安卓 App，也发布成网页版。App 通过 Amplify 提供的客户端库（backend-client-js）登录，并直接查询属于自己的数据。'],
  api: ['游戏服务器接口（/api）', '匹配对手、计算每一次投掷、结算天梯积分的代码都写在项目的 server/index.ts 里。Amplify 部署时把它打包成一个 Node.js 服务，挂在网址的 /api 路径下，团队不用自己准备和维护服务器。'],
  auth: ['登录认证（Auth）', '在配置文件里打开邮箱加密码登录以后，注册、登录和登录令牌的校验就都由 Amplify 提供。服务器每收到一次请求，先用令牌确认是哪位玩家，再决定让不让他操作这局对战。'],
  db: ['Postgres 数据库', '玩家、对局和每一次投掷都存在 Postgres 里。表结构写在 migrations 目录下的 SQL 文件里，就像代码一样跟着版本走。每次部署，Amplify 只执行还没执行过的文件。'],
  host: ['托管与环境', '网页版和 /api 一起发布到同一个网址，自带 HTTPS。项目定义了测试环境（preview）和正式环境（production），新功能先在测试环境验证，再发布到正式环境，两套环境的数据互相隔离。'],
};
const nodeEls = [...document.querySelectorAll('.node')];
let archKey = 'app', archTimer = 0;
function pickNode(k) {
  archKey = k;
  nodeEls.forEach((n) => n.classList.toggle('on', n.dataset.k === k));
  document.querySelectorAll('.flow').forEach((f) => f.classList.toggle('dim', !(k === 'app' ? ['api', 'auth'].includes(f.dataset.to) : f.dataset.to === k || (k === 'api' && f.dataset.to === 'db'))));
  const [t, d] = NODES[k];
  const el = $('detail');
  el.style.animation = 'none'; el.offsetHeight; el.style.animation = '';
  el.innerHTML = `<h3>${t}</h3><p>${d}</p>`;
}
nodeEls.forEach((n) => n.addEventListener('click', () => { pickNode(n.dataset.k); lastTouch = performance.now(); }));
function enterArch() {
  pickNode('app');
  clearInterval(archTimer);
  const order = Object.keys(NODES);
  archTimer = setInterval(() => {
    if (current !== 0 || performance.now() - lastTouch < IDLE_MS) return;
    pickNode(order[(order.indexOf(archKey) + 1) % order.length]);
  }, 5500);
}

/* 02: sequence */
const STEPS = [
  [0, 1, 'POST /api/guest', '访客点「开始游戏」，App 把随机生成的昵称发给游戏服务器的 /api/guest 接口。'],
  [1, 2, '创建账号', '服务器调用 Amplify 的认证服务，用随机邮箱和随机密码创建一个已经验证过的账号。访客自己不需要知道这组邮箱和密码。'],
  [1, 3, '写入玩家资料', '服务器在数据库的 profiles 表里写入这位玩家的昵称，天梯积分从 1000 分起步。'],
  [0, 2, '登录，拿到令牌', 'App 用这组邮箱和密码登录，拿到访问令牌（token）并保存在手机上。下次打开 App 会自动登录，不用重新创建账号。'],
  [0, 3, '查询自己的资料', 'App 带着令牌直接查询 profiles 表。数据库的访问规则只返回本人的那一行，所以首页能显示自己的积分，却看不到别人的资料。'],
];
const seq = $('seq');
const rows = STEPS.map(([a, b, lbl]) => {
  const row = document.createElement('div');
  row.className = 'row';
  const L = (i) => ((i + 0.5) * 25) + '%';
  const lo = Math.min(a, b), hi = Math.max(a, b);
  row.style.setProperty('--from', L(a));
  row.style.setProperty('--to', L(b));
  row.innerHTML = `<div class="arrow ${b > a ? 'r' : 'l'}" style="left:${L(lo)};width:calc(${(hi - lo) * 25}% )"></div><div class="pkt"></div><div class="lbl" style="left:calc(${L(lo)} + 8px)">${lbl}</div>`;
  seq.appendChild(row);
  return row;
});
let step = -1, seqTimer = 0;
function setStep(i) {
  step = Math.max(-1, Math.min(STEPS.length - 1, i));
  rows.forEach((r, k) => { r.classList.toggle('shown', k <= step); r.classList.toggle('cur', k === step); });
  $('seqText').innerHTML = step < 0 ? '点「下一步」或「从头自动播放」，按顺序看这五件事。' : `<b>第 ${step + 1} 步</b>${STEPS[step][3]}`;
}
function playSeq() {
  clearInterval(seqTimer);
  setStep(0);
  seqTimer = setInterval(() => {
    if (current !== 1) return clearInterval(seqTimer);
    if (step >= STEPS.length - 1) return clearInterval(seqTimer);
    setStep(step + 1);
  }, 4200);
}
$('seqNext').onclick = () => { clearInterval(seqTimer); setStep(step + 1); };
$('seqPrev').onclick = () => { clearInterval(seqTimer); setStep(step - 1); };
$('seqPlay').onclick = playSeq;

/* 03: cheating */
const b3 = { app: $('b3app'), api: $('b3api'), db: $('b3db') };
function reset3() {
  Object.values(b3).forEach((b) => (b.className = 'box3'));
  $('l3a').className = 'link3'; $('l3b').className = 'link3';
  $('bypass').classList.remove('on');
  $('verdict').className = 'verdict';
}
async function fair() {
  reset3();
  $('b3appSub').textContent = '发送：角度 51°，力度 44%，番茄';
  $('verdict').textContent = 'App 把这一次投掷的角度、力度和道具发给服务器…';
  b3.app.classList.add('ok'); $('l3a').classList.add('go'); await sleep(1100);
  b3.api.classList.add('ok');
  $('verdict').textContent = '服务器检查确实轮到这位玩家、道具还有剩余，再用本回合的风力算出飞行轨迹和伤害…';
  $('l3b').classList.add('go'); await sleep(1300);
  b3.db.classList.add('ok');
  $('verdict').className = 'verdict ok';
  $('verdict').innerHTML = '服务器把对手扣掉的血量和投掷轨迹写进数据库，双方手机从数据库读到同一个结果，播放同样的动画。<b>写入数据库的只有服务器。</b>';
}
async function cheat() {
  reset3();
  $('b3appSub').textContent = '直接发送：把对手血量改成 0';
  b3.app.classList.add('bad');
  b3.api.classList.add('ghost');
  $('bypass').classList.add('on');
  $('verdict').textContent = '被篡改的 App 不经过服务器，用自己的登录令牌直接要求数据库修改对局的血量…';
  await sleep(1300);
  b3.db.classList.add('bad');
  $('l3b').classList.add('no');
  $('verdict').className = 'verdict bad';
  $('verdict').innerHTML = '<b>数据库拒绝了这个请求。</b>玩家的账号对对局表只有查询权限，没有修改权限，这是在数据库访问规则（row level security）里定义的。血量、风力和回合只能由服务器修改。';
}
$('fairBtn').onclick = fair;
$('cheatBtn').onclick = cheat;

/* 04: deploy replay, at five times real speed */
let deploying = false;
async function replayDeploy() {
  if (deploying) return;
  deploying = true;
  const phases = [...document.querySelectorAll('.phase')];
  phases.forEach((p) => { p.classList.remove('done'); p.querySelector('.fill').style.width = '0'; p.querySelector('.sec').textContent = '0 秒'; });
  $('deployMsg').textContent = '正在回放部署（五倍速）';
  const start = performance.now();
  let offset = 3; // queued before the first phase, as in the real log
  const total = 50, speed = 5;
  const tick = () => {
    const t = ((performance.now() - start) / 1000) * speed;
    $('deployClock').textContent = Math.min(total, t).toFixed(0) + ' 秒';
    let at = offset;
    for (const p of phases) {
      const s = Number(p.dataset.s);
      const f = Math.max(0, Math.min(1, (t - at) / s));
      p.querySelector('.fill').style.width = f * 100 + '%';
      p.querySelector('.sec').textContent = (f * s).toFixed(1) + ' 秒';
      p.classList.toggle('done', f >= 1);
      at += s;
    }
    if (t < total) requestAnimationFrame(tick);
    else { $('deployMsg').textContent = '部署完成，新版本已经对所有玩家生效。整次部署用时'; deploying = false; }
  };
  requestAnimationFrame(tick);
}
$('deployBtn').onclick = replayDeploy;

/* 05: offline sync simulation */
let online = true, pending = [], won = 0, lost = 0;
function render5() {
  $('netSwitch').classList.toggle('off', !online);
  $('netLabel').textContent = online ? '手机已联网' : '手机已断网（飞行模式）';
  $('net').classList.toggle('off', !online);
  $('netText').textContent = online ? '畅通' : '断开';
  $('qCount').textContent = pending.length ? `${pending.length} 局，等联网后上传` : '0 局';
  $('queue').innerHTML = pending.map((w) => `<span class="chip ${w ? '' : 'lose'}">${w ? '赢了电脑' : '输给电脑'}</span>`).join('');
  $('cloudCount').textContent = `打败电脑 ${won} 次，输给电脑 ${lost} 次`;
}
async function sync() {
  if (!online || !pending.length) return;
  const chips = [...$('queue').children];
  const target = $('cloud').getBoundingClientRect();
  chips.forEach((c, i) => {
    const r = c.getBoundingClientRect();
    const f = c.cloneNode(true);
    f.classList.add('fly'); f.style.left = r.left + 'px'; f.style.top = r.top + 'px';
    document.body.appendChild(f);
    requestAnimationFrame(() => { f.style.transform = `translate(${target.left - r.left + 10 + i * 6}px, ${target.top - r.top}px)`; f.style.opacity = '0.2'; });
    setTimeout(() => f.remove(), 900);
  });
  const batch = pending; pending = [];
  render5();
  await sleep(850);
  for (const w of batch) w ? won++ : lost++;
  $('cloud').insertAdjacentHTML('afterbegin', `<span class="chip">刚同步 ${batch.length} 局</span>`);
  render5();
}
$('netSwitch').onclick = () => { online = !online; render5(); sync(); };
$('playBtn').onclick = async () => {
  const w = Math.random() < 0.6;
  pending.push(w);
  render5();
  if (online) { await sleep(500); sync(); }
};

const enter = [enterArch, () => setStep(-1) || (performance.now() - lastTouch > IDLE_MS && playSeq()), reset3, replayDeploy, render5, ...RELEASE];

/* ======================= live Amplify data ======================= */
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
function setMetric(id, v) {
  const el = $(id);
  if (el.textContent !== String(v)) { el.textContent = v; el.classList.remove('bump'); el.offsetWidth; el.classList.add('bump'); }
}
async function pollAmplify() {
  for (;;) {
    try {
      const r = await fetch('/app/screen', { cache: 'no-store' });
      if (!r.ok) throw new Error();
      const d = await r.json();
      setMetric('mPlayers', d.stats.players);
      setMetric('mToday', d.stats.matchesToday);
      setMetric('mActive', d.stats.active);
      $('webLink').innerHTML = `用电脑浏览器打开<a href="${encodeURI(d.source)}" target="_blank" rel="noopener">网页版游戏</a>，`;
      $('liveSrc').textContent = `来自 ${d.source.replace('https://', '')}，查询用时 ${d.latencyMs} 毫秒`;
      $('board').innerHTML = d.leaderboard.length
        ? '<div>天梯前三</div>' + d.leaderboard.slice(0, 3).map((p, i) => `<div>${i + 1}. <span>${esc(p.nickname)}</span> ${Number(p.rating)} 分</div>`).join('')
        : '天梯榜还是空的，赢下第一局在线对战就能上榜。';
    } catch {
      $('liveSrc').textContent = '暂时读不到 Amplify 后端的数据，稍后自动重试';
    }
    await sleep(5000);
  }
}

// The request log: every request the game server described, newest on top.
const PART_NAME = { api: '服务器', auth: '认证', db: '数据库' };
let lastEvent = 0;
function renderEvent(e, fresh) {
  const row = document.createElement('div');
  row.className = 'ev' + (fresh ? ' new' : '') + (e.status >= 400 ? ' bad' : '');
  const t = new Date(e.at).toLocaleTimeString('zh-CN', { hour12: false });
  const tags = (e.parts || []).map((p) => PART_NAME[p] ? `<span class="tag ${p}">${PART_NAME[p]}</span>` : '').join('');
  row.innerHTML = `<time>${t}</time><span class="tags">${tags}</span><span class="sum" ></span><span class="ms">${Number(e.ms)} 毫秒</span>`;
  row.querySelector('.sum').textContent = e.summary;
  row.querySelector('.sum').title = e.route;
  return row;
}
async function pollEvents() {
  for (;;) {
    try {
      const r = await fetch('/app/events?after=' + lastEvent, { cache: 'no-store' });
      if (r.ok) {
        const { events } = await r.json();
        if (events.length) {
          const log = $('log');
          log.querySelector('.empty')?.remove();
          const first = lastEvent === 0;
          // Oldest first, so the newest ends up on top.
          for (const e of events.slice().reverse()) {
            log.prepend(renderEvent(e, !first));
            if (!first) tickTryList(e);
          }
          while (log.children.length > 5) log.lastElementChild.remove();
          lastEvent = events[0].id;
        }
      }
    } catch {}
    await sleep(1500);
  }
}

// The right side is laid out for a window of about 1800 x 930; in a smaller one it shrinks as a whole.
const fit = () => (document.querySelector('.story').style.zoom = Math.max(0.6, Math.min(1, innerWidth / 1800, innerHeight / 930)));
addEventListener('resize', fit);
fit();
show(0, false);
pollAmplify();
pollEvents();
