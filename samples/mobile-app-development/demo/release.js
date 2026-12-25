// The six chapters about how the check-in feature was released. The results are from a real run in December 2026.

const CHECKS = [
  ['适配 Android 16（API 36）', '实际是 API 36'],
  ['原生库支持 16 KB 内存页', '26 个库全部符合'],
  ['说明每项手机权限的用途', '申请了 5 个权限，没有说明用途', 1],
  ['使用公司的正式包名', '现在是 com.example.cloudtomato', 1],
  ['安装包是 AAB 格式', '现在是 APK 格式', 1],
  ['使用正式签名', '用的是调试证书', 1],
  ['用户可以注销账号', 'App 和网页都没有入口', 1],
  ['提供隐私政策', 'App 和网页都没有', 1],
];
const FIXES = [
  ['手机权限', '申请 5 个权限，没有说明用途', '去掉用不到的 3 个，其余 2 个写明用途'],
  ['包名', 'com.example.cloudtomato', '改为公司的正式包名'],
  ['安装包格式', '只生成 APK', '同时生成 AAB 和 APK'],
  ['签名', '用的是调试证书', '从 AWS Secrets Manager 读取正式密钥'],
  ['注销账号', '没有注销入口', '新增注销页面，删除账号和玩家数据'],
  ['隐私政策', '没有隐私政策', '新增隐私政策页面，草稿待法务确认'],
];

// Each replay gets a number; an older one stops as soon as a newer one starts.
let run = 0;
async function replay(steps) {
  const mine = ++run;
  for (const [ms, step] of steps) {
    await sleep(ms);
    if (mine !== run) return;
    step();
  }
}
function result(id, text, kind = '') {
  $(id).className = 'result ' + kind;
  $(id).textContent = text;
}

/* 2: the first check */
function playChecks() {
  $('checks').innerHTML = CHECKS.map(([name]) => `<div class="check"><i>…</i>${name}<small>等待检查</small></div>`).join('');
  result('checkResult', '正在逐项检查…');
  const cards = [...$('checks').children];
  replay([
    ...CHECKS.map(([, found, bad], i) => [i ? 350 : 700, () => {
      cards[i].classList.add(bad ? 'no' : 'ok');
      cards[i].querySelector('i').textContent = bad ? '✕' : '✓';
      cards[i].querySelector('small').textContent = found;
    }]),
    [500, () => result('checkResult', '2 项通过，6 项没有通过，这个版本停止发布', 'bad')],
  ]);
}
$('checkBtn').onclick = playChecks;

/* 3: the fixes */
function showFixClip(on) {
  $('fixClip').hidden = !on;
  $('fixTable').hidden = on;
  $('fixClipBtn').textContent = on ? '返回修复结果' : '看 Kiro 修复时的录像';
  const video = $('fixClip').querySelector('video');
  if (on) video.play().catch(() => {});
  else video.pause();
}
function playFixes() {
  showFixClip(false);
  $('fixes').innerHTML = FIXES.map(([name, was, now]) =>
    `<div class="fixrow"><b>${name}</b><span class="was">${was}</span><span class="arrow">→</span><span class="now">${now}</span><span class="state">没有通过</span></div>`).join('');
  result('fixResult', '这 6 项全部修复之前，新版本不能提交审批');
  const rows = [...$('fixes').children];
  replay([
    ...rows.map((row, i) => [i ? 450 : 900, () => row.classList.add('fixed')]),
    [700, () => result('fixResult', '正在重新检查全部 8 项，包括上次已经通过的 2 项…')],
    ...rows.map((row, i) => [i ? 250 : 900, () => {
      row.classList.add('passed');
      row.querySelector('.state').textContent = '通过';
    }]),
    [500, () => result('fixResult', '8 项全部通过，可以提交给负责人审批', 'ok')],
  ]);
}
$('fixBtn').onclick = playFixes;
$('fixClipBtn').onclick = () => showFixClip($('fixClip').hidden);

/* 4: the approval. The button only plays an animation; the real approval is in CodePipeline. */
let approved = false;
function drawGate(on) {
  approved = on;
  $('gateWait').className = 'box3 ' + (on ? 'ok' : 'wait');
  $('gateWait').firstChild.textContent = on ? '已批准' : '等待批准';
  $('gateLink').className = 'link3' + (on ? ' go' : '');
  $('gateStore').className = 'box3' + (on ? ' ok' : '');
  $('approveBtn').textContent = on ? '重新演示' : '演示批准';
  $('gateText').textContent = on
    ? '批准之后，流水线把签名后的安装包和检查报告存入 S3：AAB 用于 Google Play，APK 用于国内商店。'
    : '现在安装包停在审批环节。上面的按钮只是示意动画，真正的批准要在 CodePipeline 控制台里操作。';
}
$('approveBtn').onclick = () => drawGate(!approved);
fetch('/config').then((r) => r.json()).then(({ pipelineUrl }) => {
  if (!pipelineUrl) return;
  $('pipelineLink').href = pipelineUrl;
  $('pipelineLink').hidden = false;
}).catch(() => {});

/* 5: trying it on the phone. A step is ticked when the server reports the request. */
const TRY_CHAPTER = 9;
function tickTryList(event) {
  if (event.status >= 400) return;
  const steps = [...$('tryList').children];
  const at = steps.findIndex((li) => event.route.startsWith(li.dataset.route));
  // A later step needs the earlier ones, which may have happened before the page was opened.
  steps.slice(0, at + 1).forEach((li) => li.classList.add('done'));
}

// What happens when each release chapter opens.
const RELEASE = [() => {}, playChecks, playFixes, () => drawGate(false), () => {}, () => {}];
