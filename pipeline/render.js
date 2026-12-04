// Render carousel slides (1080x1350) from a JSON spec.
// Usage: node render.js spec.json OUT_DIR
// spec: {"handle":"@techindiadaily","slides":[{
//   "tag":"01 · SPACE TECH", "big":"$75M", "mid":"headline", "small":"detail", "foot":"Source: ...",
//   "cover":true|false, "icon":"🚀", "theme":"space|agri|ai|fintech|ev|default|leak",
//   "leak":true -> red "NOT CONFIRMED" badge top-right (leaked / unconfirmed stories),
//   "dense":true -> smaller headline and fact text so a slide can hold 5-6 facts,
//   "prompt":"AI image prompt (used by gen_images.py)", "image":"bg-2.png (optional, relative to OUT_DIR)"}]}
// If OUT_DIR/bg-N.png exists (made by gen_images.py) it is used as the slide's photo background.
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const spec = JSON.parse(fs.readFileSync(process.argv[2]));
const out = process.argv[3];
fs.mkdirSync(out, { recursive: true });
const esc = s => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;');
const THEMES = {
  space:   ['#7c3aed', '#22d3ee', '#0a0620'],
  agri:    ['#16a34a', '#facc15', '#04130a'],
  ai:      ['#ec4899', '#8b5cf6', '#12051a'],
  fintech: ['#0ea5e9', '#22c55e', '#03121c'],
  ev:      ['#22c55e', '#06b6d4', '#03140f'],
  default: ['#ff9933', '#6d28d9', '#0b0b1a'],
  leak:    ['#ef4444', '#f59e0b', '#14070a'],
};
const LOGO_FILE = path.join(__dirname, '..', 'brand', 'logo.svg');
const LOGO = fs.existsSync(LOGO_FILE) ? 'data:image/svg+xml;base64,' + fs.readFileSync(LOGO_FILE).toString('base64') : null;
const img64 = f => 'data:image/png;base64,' + fs.readFileSync(f).toString('base64');

function slideHtml(s, i, n) {
  const [a, b, bg] = THEMES[s.theme] || THEMES.default;
  const imgFile = s.image ? path.join(out, s.image) : path.join(out, `bg-${i + 1}.png`);
  const photo = fs.existsSync(imgFile) ? img64(imgFile) : null;
  const last = i === n - 1;
  const dots = Array.from({ length: n }, (_, k) =>
    `<span style="width:${k === i ? 44 : 14}px;height:14px;border-radius:7px;background:${k === i ? a : 'rgba(255,255,255,.3)'}"></span>`).join('');
  const backdrop = photo
    ? `<div style="position:absolute;inset:0;background:url(${photo}) center/cover"></div>
       <div style="position:absolute;inset:0;background:linear-gradient(180deg,rgba(0,0,0,.55) 0%,rgba(0,0,0,.05) 30%,rgba(0,0,0,.55) 55%,${bg} 88%)"></div>`
    : `<div style="position:absolute;inset:0;background:${bg}"></div>
       <div style="position:absolute;width:900px;height:900px;border-radius:50%;background:${a};filter:blur(160px);opacity:.55;top:-300px;right:-300px"></div>
       <div style="position:absolute;width:700px;height:700px;border-radius:50%;background:${b};filter:blur(170px);opacity:.4;bottom:-250px;left:-250px"></div>
       <div style="position:absolute;inset:0;background-image:radial-gradient(rgba(255,255,255,.12) 2px,transparent 2px);background-size:44px 44px;mask-image:linear-gradient(180deg,#000,transparent 70%);-webkit-mask-image:linear-gradient(180deg,#000,transparent 70%)"></div>
       ${s.icon ? `<div style="position:absolute;top:170px;right:90px;font-size:280px;transform:rotate(-10deg);filter:drop-shadow(0 40px 80px ${a})">${s.icon}</div>` : ''}`;
  const stat = s.cover
    ? `<div style="font-size:${s.dense ? (s.big.length > 28 ? 84 : 96) : s.big.length > 28 ? 104 : 124}px;font-weight:900;line-height:1.0;letter-spacing:-3px;text-shadow:0 8px 40px rgba(0,0,0,.5)">${esc(s.big)}</div>`
    : `<div style="font-size:${s.big.length > 8 ? 140 : s.big.length > 6 ? 170 : 220}px;font-weight:900;line-height:.95;letter-spacing:-6px;background:linear-gradient(90deg,${a},#fff 55%,${b});-webkit-background-clip:text;color:transparent;filter:drop-shadow(0 8px 30px rgba(0,0,0,.45))">${esc(s.big)}</div>`;
  return `<html><head><style>*{box-sizing:border-box}body{margin:0;width:1080px;height:1350px;font-family:Inter,'Noto Sans',sans-serif;color:#fff;position:relative;overflow:hidden}</style></head><body>
${backdrop}
<div style="position:relative;z-index:2;height:100%;display:flex;flex-direction:column;justify-content:space-between;padding:80px 84px">
  <div style="display:flex;justify-content:space-between;align-items:center">
    <div style="display:flex;align-items:center;gap:14px;padding:16px 30px;border-radius:999px;background:rgba(0,0,0,.35);border:2px solid ${a};backdrop-filter:blur(10px);font-size:28px;font-weight:800;letter-spacing:3px">
      <span style="width:14px;height:14px;border-radius:50%;background:${a};box-shadow:0 0 16px ${a}"></span>${esc(s.tag)}</div>
    ${s.leak ? `<div style="font-size:26px;font-weight:900;letter-spacing:2px;color:#fff;padding:16px 26px;border-radius:999px;background:#dc2626;box-shadow:0 8px 30px rgba(220,38,38,.5)">⚠ NOT CONFIRMED</div>`
      : n > 1 ? `<div style="font-size:28px;font-weight:700;color:rgba(255,255,255,.75);padding:14px 24px;border-radius:999px;background:rgba(0,0,0,.35)">${i + 1}/${n}</div>` : ''}
  </div>
  <div style="margin-top:auto;margin-bottom:56px">
    ${stat}
    ${s.mid ? `<div style="font-size:62px;font-weight:800;margin-top:28px;line-height:1.12;text-shadow:0 4px 24px rgba(0,0,0,.5)">${esc(s.mid)}</div>` : ''}
    ${s.small ? `<div style="margin-top:${s.dense ? 30 : 40}px;padding:${s.dense ? '28px 34px' : '34px 40px'};border-radius:32px;background:rgba(10,10,25,${s.dense ? .7 : .55});border:1.5px solid rgba(255,255,255,.18);backdrop-filter:blur(18px);font-size:${s.dense ? 33 : 38}px;line-height:${s.dense ? 1.38 : 1.42};color:#e6e6f5;white-space:pre-line;border-left:8px solid ${a}">${esc(s.small)}</div>` : ''}
  </div>
  <div>
    ${n > 1 ? `<div style="display:flex;gap:10px;margin-bottom:30px">${dots}</div>` : ''}
    <div style="display:flex;justify-content:space-between;align-items:center;font-size:27px;color:rgba(255,255,255,.7)">
      <span style="max-width:520px">${esc(s.foot)}</span>
      <span style="display:flex;align-items:center;gap:18px"><span style="display:flex;align-items:center;gap:12px">${LOGO ? `<img src="${LOGO}" style="height:62px">` : ''}<b style="color:#fff">${esc(spec.handle || '@techindiadaily')}</b></span>${last ? '' : `<span style="padding:12px 24px;border-radius:999px;background:${a};color:#000;font-weight:800;white-space:nowrap">SWIPE →</span>`}</span>
    </div>
  </div>
</div></body></html>`;
}

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1080, height: 1350 } });
  for (let i = 0; i < spec.slides.length; i++) {
    await p.setContent(slideHtml(spec.slides[i], i, spec.slides.length));
    await p.waitForTimeout(150);
    await p.screenshot({ path: `${out}/slide-${i + 1}.png` });
  }
  await b.close();
  console.log(`rendered ${spec.slides.length} slides to ${out}`);
})();
