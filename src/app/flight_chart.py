"""«Відкрити графік» (owner, 2026-12-08): the flight recorder's timeline as one local HTML page, ``Графік.html`` in
the flight's folder. Small multiples sharing one time axis (one measure per lane, so no lane needs a second scale),
the outages (no video) marked red and the held pictures («⏸ втрати») amber across every lane, the events as ticks
with their text, a crosshair that shows every lane's value at the pointed second, and the events as a table below.
No internet, no libraries: the data and the drawing code are inside the page."""

from __future__ import annotations

import html
import json
from pathlib import Path

import flight_recorder

MAX_POINTS = 1500  # per lane: min and max of each bucket are kept, so a short spike never disappears

# (field, lane title, unit)
LANES = (
    ("fps", "Відео, кадрів за секунду", "кадр/с"),
    ("lossPct", "Втрати пакетів відео", "%"),
    ("kbps", "Бітрейт відео", "кбіт/с"),
    ("pingMs", "Затримка зв’язку з камерою", "мс"),
    ("ctrlAgeMs", "Керування: вік останнього кадру на камері", "мс"),
    ("ctrlLossPct", "Керування: втрачені кадри", "%"),
    ("radioAgeMs", "Пульт: вік каналів на станції", "мс"),
    ("decodeMs", "Декодування кадру на ПК", "мс"),
    ("vbat", "Батарея", "В"),
    ("lq", "Якість радіоканалу (LQ)", "%"),
    ("rssi", "RSSI", ""),
    ("camTempC", "Температура камери", "°C"),
    ("camCpu", "Процесор камери", "%"),
    ("cpuPct", "Процесор станції (ядро)", "%"),
    ("pcCpuPct", "Процесор усього ПК", "%"),
    ("pcFreeMb", "Вільна пам’ять ПК", "МБ"),
    ("guiLagMs", "Затримка екрана станції", "мс"),
)

EVENT_WORDS = {
    "camera-action": "Дія станції на камері",
    "error": "Помилка станції",
    "video-target": "Куди камера шле відео",
    "video-port": "Порт відео на цьому ПК",
    "pc-network": "Мережа ПК змінилась",
    "meet": "uh-meet",
    "camera-lost": "Камера зникла",
    "camera-back": "Камера повернулась",
    "gui-stall": "Екран станції стояв",
    "gui-small-stalls": "Дрібні затримки екрана",
}


def _bands(rows, key):
    """[start, end] seconds where rows[key] is truthy."""
    out, start, last_t = [], None, None
    for row in rows:
        flight_recorder.breathe()
        t = row.get("t")
        on = bool(row.get(key))
        if on and start is None:
            start = t
        elif not on and start is not None:
            out.append([start, t])
            start = None
        last_t = t
    if start is not None:
        out.append([start, last_t])
    return out


def _series(rows, key):
    points = [(row["t"], row[key]) for row in rows if isinstance(row.get(key), (int, float))]
    if len(points) <= MAX_POINTS:
        return points
    size = len(points) / (MAX_POINTS / 2)
    out, i = [], 0.0
    while int(i) < len(points):
        flight_recorder.breathe()
        bucket = points[int(i) : max(int(i) + 1, int(i + size))]
        lo = min(bucket, key=lambda p: p[1])
        hi = max(bucket, key=lambda p: p[1])
        out += sorted({lo, hi})
        i += size
    return out


def build(path) -> str:
    """The page for one recorder file ('' when there is nothing to draw)."""
    header, rows, events = flight_recorder.load(path)
    if not header or not rows:
        return ""
    lanes = []
    for key, title, unit in LANES:
        flight_recorder.breathe()
        points = _series(rows, key)
        if points and any(v for _, v in points):
            lanes.append(
                {"key": key, "title": title, "unit": unit, "t": [p[0] for p in points], "v": [p[1] for p in points]}
            )
    flight = header.get("flight") or {}
    marks = [
        {
            "t": e.get("t", 0),
            "kind": EVENT_WORDS.get(e.get("ev", ""), e.get("ev", "")),
            "text": str(e.get("text") or e.get("action") or "")[:200],
        }
        for e in sorted(events, key=lambda e: e.get("t") or 0)
        if e.get("ev") not in ("dropped",)
    ][:2000]
    data = {
        "title": f"Політ {flight.get('started', '')} · {flight.get('camera', '')}".strip(" ·"),
        "link": flight.get("link", ""),
        "end": rows[-1].get("t", 0),
        "lanes": lanes,
        "outages": _bands(rows, "lost"),
        "held": _bands(rows, "held"),
        "events": marks,
    }
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return PAGE.replace("__TITLE__", html.escape(data["title"] or "Політ")).replace("__DATA__", payload)


def write(folder) -> bool:
    folder = Path(folder)
    page = build(folder / flight_recorder.FILE)
    if not page:
        return False
    (folder / flight_recorder.CHART).write_text(page, encoding="utf-8")
    return True


PAGE = r"""<!DOCTYPE html>
<html lang="uk"><head><meta charset="utf-8"><title>__TITLE__</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{--surface:#ffffff;--plane:#f9f9f9;--ink:#191919;--ink2:#666666;--grid:#e6e6e6;--series:#257de0;
--critical:#dc3c3d;--warning:#fbb315;--event:#6a4ce2}
@media (prefers-color-scheme: dark){:root{--surface:#191919;--plane:#0b0b0b;--ink:#efefef;--ink2:#9c9c9c;
--grid:#2c2c2c;--series:#338ced;--critical:#dc3c3d;--warning:#fbb315;--event:#9887ef}}
*{box-sizing:border-box}body{margin:0;background:var(--plane);color:var(--ink);
font:14px/1.4 "Segoe UI",system-ui,sans-serif}
header{padding:16px 24px 8px}h1{font-size:18px;margin:0 0 4px}.sub{color:var(--ink2)}
.key{display:flex;gap:18px;flex-wrap:wrap;margin-top:8px;color:var(--ink2)}
.sw{display:inline-block;width:14px;height:10px;border-radius:2px;margin-right:6px;vertical-align:middle}
#chart{position:relative;margin:0 24px;background:var(--surface);border-radius:8px;padding:8px 0}
svg{display:block;width:100%}.lt{fill:var(--ink);font-size:12px;font-weight:600}.ax{fill:var(--ink2);font-size:11px}
#tip{position:fixed;pointer-events:none;background:var(--surface);color:var(--ink);border:1px solid var(--grid);
border-radius:6px;padding:8px 10px;font-size:12px;box-shadow:0 2px 8px rgba(0,0,0,.25);display:none;max-width:360px;z-index:2}
#tip b{font-weight:600}#tip .r{display:flex;justify-content:space-between;gap:16px}#tip .m{color:var(--ink2)}
table{border-collapse:collapse;margin:16px 24px 32px;background:var(--surface);border-radius:8px;overflow:hidden}
td,th{padding:4px 12px;text-align:left;border-bottom:1px solid var(--grid);font-size:12px;vertical-align:top}
th{color:var(--ink2);font-weight:600}h2{font-size:15px;margin:20px 24px 0}
</style></head><body>
<header><h1 id="title"></h1><div class="sub" id="sub"></div>
<div class="key"><span><span class="sw" style="background:var(--critical);opacity:.35"></span>⛔ без відео</span>
<span><span class="sw" style="background:var(--warning);opacity:.45"></span>⏸ картинку затримано (втрати)</span>
<span><span class="sw" style="background:var(--event)"></span>│ подія (наведіть)</span></div></header>
<div id="chart"><svg id="svg"></svg></div><div id="tip"></div>
<h2>Події</h2><table id="ev"><thead><tr><th>Час</th><th>Що</th><th>Подробиці</th></tr></thead><tbody></tbody></table>
<script>
const D = __DATA__;
const NS = "http://www.w3.org/2000/svg";
const LANE = 64, GAP = 18, TOP = 34, LEFT = 64, RIGHT = 24;
const svg = document.getElementById("svg"), tip = document.getElementById("tip");
document.getElementById("title").textContent = D.title || "Політ";
document.getElementById("sub").textContent = (D.link ? "Зв’язок: " + D.link + " · " : "") + "тривалість " + clock(D.end);
function clock(s){s=Math.max(0,Math.round(s));const m=Math.floor(s/60),r=s%60;return m+":"+String(r).padStart(2,"0")}
function el(name, attrs, parent){const e=document.createElementNS(NS,name);for(const k in attrs)e.setAttribute(k,attrs[k]);(parent||svg).appendChild(e);return e}
function nice(v){if(v<=0)return 1;const p=Math.pow(10,Math.floor(Math.log10(v)));for(const m of [1,2,2.5,5,10])if(m*p>=v)return m*p;return 10*p}
function fmt(v){return Math.abs(v)>=100?Math.round(v).toString():(Math.round(v*10)/10).toString().replace(".",",")}
let W = 0, X = t => 0;
function draw(){
  svg.innerHTML = ""; W = svg.clientWidth || 1000;
  const H = TOP + D.lanes.length*(LANE+GAP) + 24; svg.setAttribute("height", H); svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const end = Math.max(D.end, 1); X = t => LEFT + (W-LEFT-RIGHT)*t/end;
  const step = nice(end/10);
  for (let t=0; t<=end; t+=step){ const x=X(t); el("line",{x1:x,x2:x,y1:TOP-6,y2:H-24,stroke:"var(--grid)","stroke-width":1});
    const l=el("text",{x:x,y:H-8,"text-anchor":"middle",class:"ax"}); l.textContent=clock(t); }
  for (const [a,b] of D.held) el("rect",{x:X(a),y:TOP-6,width:Math.max(2,X(b)-X(a)),height:H-TOP-18,fill:"var(--warning)",opacity:.3});
  for (const [a,b] of D.outages) el("rect",{x:X(a),y:TOP-6,width:Math.max(2,X(b)-X(a)),height:H-TOP-18,fill:"var(--critical)",opacity:.35});
  for (const e of D.events) el("line",{x1:X(e.t),x2:X(e.t),y1:4,y2:TOP-10,stroke:"var(--event)","stroke-width":2});
  D.lanes.forEach((lane,i) => {
    const y0 = TOP + i*(LANE+GAP) + 14, y1 = y0 + LANE - 14;
    const t = el("text",{x:LEFT,y:y0-4,class:"lt"}); t.textContent = lane.title + (lane.unit ? ", " + lane.unit : "");
    let lo = Math.min(0, ...lane.v), hi = Math.max(...lane.v); if (lane.key==="vbat") lo = Math.min(...lane.v);
    if (hi === lo) hi = lo + 1; hi = lane.key==="vbat" ? hi : nice(hi);
    const Y = v => y1 - (y1-y0)*(v-lo)/(hi-lo); lane.Y = Y;
    el("line",{x1:LEFT,x2:W-RIGHT,y1:y1,y2:y1,stroke:"var(--grid)","stroke-width":1});
    for (const v of [lo,hi]){ const a=el("text",{x:LEFT-6,y:Y(v)+4,"text-anchor":"end",class:"ax"}); a.textContent=fmt(v); }
    let d = "", prev = null;
    lane.t.forEach((tt,j) => { const gap = prev!==null && tt-prev > 3; d += (j===0||gap?"M":"L") + X(tt).toFixed(1) + " " + Y(lane.v[j]).toFixed(1); prev = tt; });
    el("path",{d:d,fill:"none",stroke:"var(--series)","stroke-width":2,"stroke-linejoin":"round","stroke-linecap":"round"});
  });
  el("line",{id:"cross",x1:0,x2:0,y1:4,y2:H-24,stroke:"var(--ink2)","stroke-width":1,visibility:"hidden"});
}
function at(lane, t){ let lo=0, hi=lane.t.length-1; if (hi<0) return null;
  while (hi-lo>1){ const m=(lo+hi)>>1; if (lane.t[m]<=t) lo=m; else hi=m; }
  const j = Math.abs(lane.t[hi]-t) < Math.abs(lane.t[lo]-t) ? hi : lo; return Math.abs(lane.t[j]-t) <= 2 ? lane.v[j] : null; }
svg.addEventListener("mousemove", ev => {
  const r = svg.getBoundingClientRect(), x = ev.clientX - r.left; if (x < LEFT || x > W-RIGHT) { tip.style.display="none"; return; }
  const t = (x-LEFT)/(W-LEFT-RIGHT)*Math.max(D.end,1); const c = document.getElementById("cross");
  c.setAttribute("x1",x); c.setAttribute("x2",x); c.setAttribute("visibility","visible");
  let h = `<b>${clock(t)}</b>`;
  if (D.outages.some(([a,b]) => t>=a && t<=b)) h += `<div>⛔ без відео</div>`;
  if (D.held.some(([a,b]) => t>=a && t<=b)) h += `<div>⏸ картинку затримано</div>`;
  for (const lane of D.lanes){ const v = at(lane,t); if (v!==null) h += `<div class="r"><span class="m">${lane.title}</span><span>${fmt(v)} ${lane.unit}</span></div>`; }
  const near = D.events.filter(e => Math.abs(X(e.t)-x) < 4).slice(0,4);
  for (const e of near) h += `<div>│ ${esc(e.kind)}: ${esc(e.text)}</div>`;
  tip.innerHTML = h; tip.style.display = "block";
  tip.style.left = Math.min(ev.clientX+14, innerWidth-380) + "px"; tip.style.top = (ev.clientY+14) + "px";
});
svg.addEventListener("mouseleave", () => { tip.style.display="none"; const c=document.getElementById("cross"); if(c) c.setAttribute("visibility","hidden"); });
function esc(s){return String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]))}
const body = document.querySelector("#ev tbody");
for (const e of D.events){ const tr=document.createElement("tr"); for (const v of [clock(e.t), e.kind, e.text]){ const td=document.createElement("td"); td.textContent=v; tr.appendChild(td);} body.appendChild(tr); }
if (!D.events.length) body.innerHTML = "<tr><td colspan=3>Подій не було</td></tr>";
draw(); addEventListener("resize", draw);
</script></body></html>
"""
