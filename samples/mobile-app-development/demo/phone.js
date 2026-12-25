// The left side of the page: the phone's live picture, and the touches that go back to it.

const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const hex = (n) => n.toString(16).padStart(2, '0');

// The codec string comes from the SPS: profile, constraint flags and level.
function codecOf(data) {
  for (let i = 0; i + 7 < data.length; i++) {
    if (data[i] === 0 && data[i + 1] === 0 && data[i + 2] === 1 && (data[i + 3] & 0x1f) === 7) {
      return 'avc1.' + hex(data[i + 4]) + hex(data[i + 5]) + hex(data[i + 6]);
    }
  }
  return null;
}

function build(dev) {
  const slot = $('phone');
  slot.innerHTML = `
    <div class="phone"><div class="screen"><canvas></canvas><div class="camera"></div><div class="touch-dot"></div>
      <div class="overlay">正在连接 Device Farm 上的真机…</div></div></div>
    <div class="label"><span class="model"></span><span class="pill"><span class="dot"></span><span class="fps">实时画面</span></span></div>`;
  const phone = slot.querySelector('.phone');
  const screen = slot.querySelector('.screen');
  const canvas = slot.querySelector('canvas');
  const overlay = slot.querySelector('.overlay');
  const model = slot.querySelector('.model');
  const dot = slot.querySelector('.touch-dot');
  const ctx = canvas.getContext('2d');
  const view = { dev, frames: 0 };

  function resize() {
    const d = view.dev;
    const crop = d.width ? d.navBar / d.width : 0; // the navigation bar is cut off on the right
    const aspect = d.width ? (d.width * (1 - crop)) / d.height : 2.1;
    // As large as the left column allows: the phone's height is w / aspect plus a bezel above and below.
    const availW = $('stage').clientWidth;
    const availH = $('stage').clientHeight - $('caption').offsetHeight - 60;
    let w = Math.min(availW * 0.96, (availH * 0.97) / (1 / aspect + 0.032));
    const bezel = Math.max(7, w * 0.016);
    w = Math.min(w, availW - bezel * 2);
    phone.style.setProperty('--bezel', bezel + 'px');
    phone.style.setProperty('--radius', bezel * 3.4 + 'px');
    screen.style.width = w + 'px';
    screen.style.height = w / aspect + 'px';
  }
  window.addEventListener('resize', resize);
  resize();

  // ---- video ----
  let decoder = null;
  let codec = '';
  let ts = 0;
  let needKey = true; // after an error, wait for a whole key frame before drawing again
  function draw(frame) {
    const d = view.dev;
    const navV = d.width ? Math.round((d.navBar * frame.displayWidth) / d.width) : 0;
    const w = frame.displayWidth - navV;
    if (canvas.width !== w || canvas.height !== frame.displayHeight) {
      canvas.width = w;
      canvas.height = frame.displayHeight;
    }
    ctx.drawImage(frame, 0, 0, w, frame.displayHeight, 0, 0, w, frame.displayHeight);
    frame.close();
    view.frames++;
    overlay.hidden = true;
  }
  function decode(key, data) {
    if (key) {
      const c = codecOf(data);
      if (c && (c !== codec || !decoder || decoder.state === 'closed')) {
        try { decoder?.close(); } catch {}
        decoder = new VideoDecoder({ output: draw, error: (e) => { console.warn(e); codec = ''; needKey = true; } });
        decoder.configure({ codec: c, optimizeForLatency: true });
        codec = c;
      }
      if (decoder && decoder.state === 'configured') needKey = false;
    }
    if (needKey || !decoder || decoder.state !== 'configured') return;
    ts += 33333;
    decoder.decode(new EncodedVideoChunk({ type: key ? 'key' : 'delta', timestamp: ts, data }));
  }
  async function stream() {
    for (;;) {
      try {
        const res = await fetch('/video', { cache: 'no-store' });
        const reader = res.body.getReader();
        let buf = new Uint8Array(0);
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          const next = new Uint8Array(buf.length + value.length);
          next.set(buf); next.set(value, buf.length); buf = next;
          let off = 0;
          while (buf.length - off >= 5) {
            const len = new DataView(buf.buffer, buf.byteOffset + off).getUint32(0);
            if (buf.length - off - 4 < len) break;
            decode(buf[off + 4] === 1, buf.slice(off + 5, off + 4 + len));
            off += 4 + len;
          }
          buf = buf.slice(off);
        }
      } catch (e) {
        console.warn(e);
      }
      overlay.hidden = false;
      overlay.textContent = '和真机的连接断开了，正在重新连接…';
      codec = '';
      needKey = true;
      await sleep(1500);
    }
  }
  stream();

  // ---- touch: sent in order, with moves merged so a slow link never builds a backlog ----
  const queue = [];
  let sending = false;
  async function pump() {
    if (sending) return;
    sending = true;
    while (queue.length) {
      const batch = queue.splice(0, queue.length);
      try {
        await fetch('/input', { method: 'POST', body: JSON.stringify(batch) });
      } catch {}
      await sleep(30);
    }
    sending = false;
  }
  function push(type, e) {
    const r = canvas.getBoundingClientRect();
    const d = view.dev;
    const crop = d.width ? d.navBar / d.width : 0;
    const x = ((e.clientX - r.left) / r.width) * (1 - crop);
    const y = (e.clientY - r.top) / r.height;
    dot.style.left = e.clientX - r.left + 'px';
    dot.style.top = e.clientY - r.top + 'px';
    const last = queue[queue.length - 1];
    if (type === 'move' && last && last.type === 'move') queue[queue.length - 1] = { type, x, y };
    else queue.push({ type, x, y });
    pump();
  }
  let pressed = false;
  canvas.addEventListener('pointerdown', (e) => { pressed = true; dot.classList.add('on'); canvas.setPointerCapture(e.pointerId); push('down', e); });
  canvas.addEventListener('pointermove', (e) => { if (pressed) push('move', e); });
  const release = (e) => { if (!pressed) return; pressed = false; dot.classList.remove('on'); push('up', e); };
  canvas.addEventListener('pointerup', release);
  canvas.addEventListener('pointercancel', release);

  view.update = (d) => {
    const changed = d.width !== view.dev.width || d.navBar !== view.dev.navBar;
    view.dev = d;
    model.textContent = d.model ? `${d.model} 真机` : '';
    if (d.state !== 'live') {
      overlay.hidden = false;
      overlay.textContent = d.state === 'offline'
        ? '还没有连上真机。请确认 start.sh 还在运行，Device Farm 会话没有结束。'
        : '正在连接 Device Farm 上的真机…';
    }
    if (changed) resize();
  };
  view.showFps = (text) => (slot.querySelector('.fps').textContent = text);
  return view;
}

(async () => {
  if (!('VideoDecoder' in window)) {
    $('phone').textContent = '这个浏览器不能播放真机画面，请用最新版 Chrome 或 Edge 打开。';
    return;
  }
  let view;
  for (;;) {
    try {
      const dev = await (await fetch('/phone', { cache: 'no-store' })).json();
      view ??= build(dev);
      view.update(dev);
      view.showFps(`每秒 ${view.frames} 帧`);
      view.frames = 0;
    } catch {}
    await sleep(1000);
  }
})();
