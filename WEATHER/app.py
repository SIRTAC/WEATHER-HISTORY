import os
import sqlite3
import threading
from datetime import datetime, timedelta
from flask import Flask, jsonify, render_template_string, request, Response

DB_PATH = "/data/weather.db"
app = Flask(__name__)

DEFAULT_SETTINGS = {
    "station_name": "Weather History",
    "esp_sensor_id": "Outdoor",
    "esp_temp_off": "-1.0",
    "esp_hum_off": "-7.0",
    "esp_pres_off": "0.0",
    "esp_push_sec": "5",
    "elevation_m": "580",
    "wind_kmh": "15",
    "units": "metric",
    "time_format": "24",
    "default_hours": "1",
    "show_cards": "1",
    "show_feels": "1",
    "show_minmax": "1",
    "show_th_graph": "1",
    "show_p_graph": "1",
    "graph_height": "220",
    "col_temp": "#ff7043",
    "col_dew": "#81c784",
    "col_hum": "#4fc3f7",
    "col_pres": "#ba68c8",
    "ylim_t_min": "",
    "ylim_t_max": "",
    "ylim_h_min": "0",
    "ylim_h_max": "100",
    "ylim_p_min": "",
    "ylim_p_max": "",
    "offline_sec": "30",
    "refresh_sec": "5",
    "retention_days": "0",
    "admin_pass": ""
}

def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn

def init_db():
    os.makedirs("/data", exist_ok=True)
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                sensor_id TEXT DEFAULT 'Outdoor',
                temp REAL,
                hum REAL,
                dew REAL,
                pres REAL
            )
        """)
        cols = [r[1] for r in conn.execute("PRAGMA table_info(readings)").fetchall()]
        if "sensor_id" not in cols:
            conn.execute("ALTER TABLE readings ADD COLUMN sensor_id TEXT DEFAULT 'Outdoor'")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ts_sensor ON readings(sensor_id, ts)")
        conn.execute("CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
        for k, v in DEFAULT_SETTINGS.items():
            conn.execute("INSERT OR IGNORE INTO settings (k, v) VALUES (?, ?)", (k, v))

def load_settings():
    with get_db() as conn:
        rows = conn.execute("SELECT k, v FROM settings").fetchall()
    s = dict(DEFAULT_SETTINGS)
    for k, v in rows:
        s[k] = v
    return s

def prune_old_data(days):
    if days <= 0:
        return 0
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    with get_db() as conn:
        cur = conn.execute("DELETE FROM readings WHERE ts < ?", (cutoff,))
        return cur.rowcount

@app.route("/api/ingest", methods=["POST"])
def ingest():
    d = request.get_json(silent=True)
    if not d:
        return jsonify({"error": "Invalid JSON"}), 400
    sid = str(d.get("sensor_id", "Outdoor")).strip() or "Outdoor"
    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_db() as conn:
        conn.execute(
            "INSERT INTO readings (ts, sensor_id, temp, hum, dew, pres) VALUES (?, ?, ?, ?, ?, ?)",
            (now_iso, sid, float(d["temp"]), float(d["hum"]), float(d["dew"]), float(d["pres"]))
        )
    cfg = load_settings()
    if now_iso.endswith(":00:00") or now_iso.endswith(":00:05"):
        ret_days = int(cfg.get("retention_days", "0"))
        if ret_days > 0:
            prune_old_data(ret_days)
    return jsonify({
        "status": "ok",
        "sensor_id": cfg["esp_sensor_id"],
        "temp_off": float(cfg["esp_temp_off"]),
        "hum_off": float(cfg["esp_hum_off"]),
        "pres_off": float(cfg["esp_pres_off"]),
        "push_sec": max(5, int(cfg["esp_push_sec"]))
    }), 200

HTML_INDEX = """<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1.0">
  <title>{{ cfg.station_name }}</title>
  <style>
    body{font-family:sans-serif;background:#121212;color:#fff;margin:0;padding:20px;text-align:center;}
    h1{color:#4fc3f7;margin-bottom:6px;}
    .sub{color:#888;font-size:13px;margin-bottom:14px;}
    .warn{background:#b71c1c;color:#fff;padding:8px 14px;border-radius:8px;max-width:850px;margin:0 auto 14px;font-size:14px;font-weight:bold;display:none;}
    .controls{margin-bottom:16px;}
    a.btn, select.sel{background:#2a2a2a;color:#fff;border:1px solid #444;padding:8px 14px;border-radius:6px;cursor:pointer;text-decoration:none;font-size:14px;margin:2px;display:inline-block;}
    a.btn-set{background:#1b3a4b;border-color:#4fc3f7;color:#4fc3f7;font-weight:bold;}
    .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:12px;max-width:850px;margin:0 auto 14px;}
    .card{background:#1e1e1e;border-radius:10px;padding:14px;}
    .lbl{color:#aaa;font-size:13px;}
    .val{font-size:25px;font-weight:bold;margin-top:4px;}
    .csub{font-size:11px;color:#888;margin-top:4px;}
    .minmax{background:#1a1a1a;border:1px solid #2c2c2c;border-radius:10px;padding:10px 16px;max-width:850px;margin:0 auto 16px;font-size:13px;color:#bbb;display:flex;justify-content:space-around;flex-wrap:wrap;gap:8px;}
    .chart-box{background:#1e1e1e;border-radius:12px;padding:16px;max-width:850px;margin:0 auto 16px;position:relative;}
    canvas{width:100%;height:{{ cfg.graph_height }}px;background:#161616;border-radius:8px;display:block;margin-top:8px;cursor:crosshair;touch-action:none;}
    .leg{font-size:13px;margin-top:8px;color:#ccc;}
    .tip{position:absolute;background:rgba(20,20,20,0.95);border:1px solid #4fc3f7;border-radius:8px;padding:8px 10px;font-size:12px;color:#fff;pointer-events:none;display:none;text-align:left;z-index:10;box-shadow:0 4px 12px rgba(0,0,0,0.5);}
  </style>
</head>
<body>
  <h1>{{ cfg.station_name }}</h1>
  <div class="sub" id="status">Loading data...</div>
  <div class="warn" id="offlineWarn">Sensor Offline</div>

  <div class="controls">
    <select id="sensorSel" class="sel" onchange="changeSensor()">
      {% for s in sensors %}
      <option value="{{ s }}">{{ s }}</option>
      {% endfor %}
    </select>
    <select id="rangeSel" class="sel" onchange="setRange(parseFloat(this.value))">
      <option value="0.5">30 Mins</option>
      <option value="1">1 Hour</option>
      <option value="2">2 Hours</option>
      <option value="4">4 Hours</option>
      <option value="6">6 Hours</option>
      <option value="8">8 Hours</option>
      <option value="10">10 Hours</option>
      <option value="12">12 Hours</option>
      <option value="14">14 Hours</option>
      <option value="16">16 Hours</option>
      <option value="18">18 Hours</option>
      <option value="20">20 Hours</option>
      <option value="24">1 Day</option>
      <option value="72">3 Days</option>
      <option value="168">1 Week</option>
      <option value="504">3 Weeks</option>
      <option value="0">All Time</option>
    </select>
    <a id="csvLink" href="/export.csv" class="btn">Download CSV</a>
    <a href="/settings" class="btn btn-set">&#9881; Settings</a>
  </div>

  {% if cfg.show_cards == '1' %}
  <div class="grid">
    <div class="card"><div class="lbl">Temperature</div><div class="val" id="lt">--</div></div>
    {% if cfg.show_feels == '1' %}
    <div class="card"><div class="lbl" id="flLbl">Feels Like</div><div class="val" id="lfl">--</div><div class="csub" id="flSub">--</div></div>
    {% endif %}
    <div class="card"><div class="lbl">Humidity</div><div class="val" id="lh">--</div></div>
    <div class="card"><div class="lbl">Dew Point</div><div class="val" id="ld">--</div></div>
    <div class="card"><div class="lbl">{{ 'Sea-Level Pres' if (cfg.elevation_m | float) > 0 else 'Station Pres' }}</div><div class="val" id="lp">--</div><div class="csub" id="pTrend">--</div></div>
  </div>
  {% endif %}

  {% if cfg.show_minmax == '1' %}
  <div class="minmax" id="mmBar">
    <span>24h Temp: <b id="mmT">--</b></span>
    <span>24h Humidity: <b id="mmH">--</b></span>
    <span>24h Pressure: <b id="mmP">--</b></span>
  </div>
  {% endif %}

  {% if cfg.show_th_graph == '1' %}
  <div class="chart-box" id="thBox">
    <div class="lbl">Temperature, Dew Point &amp; Humidity (Hover / Touch to Inspect)</div>
    <canvas id="thCanvas" width="820" height="{{ cfg.graph_height }}"></canvas>
    <div class="tip" id="thTip"></div>
    <div class="leg">
      <span style="color:{{ cfg.col_temp }}">&#9632; Temp ({{ '&deg;F' if cfg.units == 'imperial' else '&deg;C' }})</span> &nbsp;
      <span style="color:{{ cfg.col_dew }}">&#9632; Dew Pt</span> &nbsp;
      <span style="color:{{ cfg.col_hum }}">&#9632; Humidity (%)</span>
    </div>
  </div>
  {% endif %}

  {% if cfg.show_p_graph == '1' %}
  <div class="chart-box" id="pBox">
    <div class="lbl">{{ 'Sea-Level' if (cfg.elevation_m | float) > 0 else 'Station' }} Pressure ({{ 'inHg' if cfg.units == 'imperial' else 'hPa' }})</div>
    <canvas id="pCanvas" width="820" height="{{ (cfg.graph_height | int * 0.85) | int }}"></canvas>
    <div class="tip" id="pTip"></div>
  </div>
  {% endif %}

<script>
const IS_IMP = {{ 'true' if cfg.units == 'imperial' else 'false' }};
const IS_12H = {{ 'true' if cfg.time_format == '12' else 'false' }};
const REFRESH_MS = {{ cfg.refresh_sec | int * 1000 }};
const OFFLINE_SEC = {{ cfg.offline_sec | int }};
const ELEV_M = {{ cfg.elevation_m | float }};
const WIND_KMH = {{ cfg.wind_kmh | float }};
const COLS = { temp: "{{ cfg.col_temp }}", dew: "{{ cfg.col_dew }}", hum: "{{ cfg.col_hum }}", pres: "{{ cfg.col_pres }}" };
const YLIM = {
  tMin: "{{ cfg.ylim_t_min }}", tMax: "{{ cfg.ylim_t_max }}",
  hMin: "{{ cfg.ylim_h_min }}", hMax: "{{ cfg.ylim_h_max }}",
  pMin: "{{ cfg.ylim_p_min }}", pMax: "{{ cfg.ylim_p_max }}"
};
let currentHours = {{ cfg.default_hours | float }};
let cachedData = null;

function fmtTs(ts, shortMode = false) {
  if (!IS_12H) {
    if (!shortMode) return ts;
    return (currentHours > 0 && currentHours <= 2) ? ts.slice(11, 19) : ts.slice(5, 16);
  }
  const [dPart, tPart] = ts.split(' ');
  let [hh, mm, ss] = tPart.split(':').map(Number);
  const ampm = hh >= 12 ? 'PM' : 'AM';
  hh = hh % 12 || 12;
  const pad = n => String(n).padStart(2, '0');
  if (!shortMode) return `${dPart} ${hh}:${pad(mm)}:${pad(ss)} ${ampm}`;
  return (currentHours > 0 && currentHours <= 2)
    ? `${hh}:${pad(mm)}:${pad(ss)} ${ampm}`
    : `${dPart.slice(5)} ${hh}:${pad(mm)} ${ampm}`;
}

const toSLP = (pHpa, tC) => {
  if (ELEV_M <= 0) return pHpa;
  const factor = 1 - (0.0065 * ELEV_M) / (tC + 0.0065 * ELEV_M + 273.15);
  return pHpa * Math.pow(factor, -5.257);
};

function calcFeelsLike(tC, dewC, windKmh) {
  if (tC <= 10.0 && windKmh >= 4.8) {
    const vPow = Math.pow(windKmh, 0.16);
    const wc = 13.12 + 0.6215 * tC - 11.37 * vPow + 0.3965 * tC * vPow;
    return { label: "Wind Chill", valC: wc, sub: "At " + windKmh.toFixed(0) + " km/h wind" };
  }
  if (tC >= 20.0) {
    const e = 6.11 * Math.exp(5417.7530 * ((1 / 273.16) - (1 / (273.15 + dewC))));
    const hx = tC + (5 / 9) * (e - 10.0);
    return { label: "Humidex", valC: hx, sub: hx > tC + 1 ? "Humidity index" : "Comfortable" };
  }
  return { label: "Feels Like", valC: tC, sub: "Mild (no chill/humidex)" };
}

const cvtT = c => IS_IMP ? (c * 9/5 + 32) : c;
const cvtP = h => IS_IMP ? (h * 0.02953) : h;

const rSel = document.getElementById('rangeSel');
if (rSel) rSel.value = String(currentHours);

function getSensor() {
  const s = document.getElementById('sensorSel');
  return s ? s.value : 'Outdoor';
}

function changeSensor() {
  document.getElementById('csvLink').href = '/export.csv?sensor_id=' + encodeURIComponent(getSensor());
  loadData();
}

function setRange(hours) {
  currentHours = hours;
  loadData();
}

function drawSeries(ctx, w, h, arr, color, minV, maxV) {
  if (arr.length < 2) return;
  const padL = 52, padR = 16, padT = 16, padB = 26;
  const plotW = w - padL - padR, plotH = h - padT - padB;
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;
  ctx.beginPath();
  arr.forEach((v, i) => {
    const x = padL + (i / (arr.length - 1)) * plotW;
    const y = padT + plotH - ((v - minV) / (maxV - minV || 1)) * plotH;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

function drawGridAndLabels(ctx, w, h, minV, maxV, dec, unit, times) {
  const padL = 52, padR = 16, padT = 16, padB = 26;
  const plotW = w - padL - padR, plotH = h - padT - padB;
  ctx.fillStyle = '#888';
  ctx.font = '11px sans-serif';
  ctx.textAlign = 'right';
  for (let i = 0; i <= 4; i++) {
    const y = padT + (i / 4) * plotH;
    const val = maxV - (i / 4) * (maxV - minV);
    ctx.strokeStyle = '#262626';
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
    ctx.fillText(val.toFixed(dec) + unit, padL - 6, y + 4);
  }
  ctx.textAlign = 'center';
  const ticks = Math.min(6, times.length);
  for (let i = 0; i < ticks; i++) {
    const idx = Math.floor((i / Math.max(1, ticks - 1)) * (times.length - 1));
    const x = padL + (idx / Math.max(1, times.length - 1)) * plotW;
    ctx.fillText(times[idx], x, h - 8);
  }
}

function renderCharts(hoverIdx = -1) {
  if (!cachedData) return;
  const { times, temps, dews, hums, press, rawRows } = cachedData;

  const thCv = document.getElementById('thCanvas');
  if (thCv) {
    const thCtx = thCv.getContext('2d');
    thCtx.clearRect(0, 0, thCv.width, thCv.height);
    const minT = YLIM.tMin !== "" ? parseFloat(YLIM.tMin) : Math.floor(Math.min(...temps, ...dews) - 1);
    const maxT = YLIM.tMax !== "" ? parseFloat(YLIM.tMax) : Math.ceil(Math.max(...temps, ...dews) + 1);
    const minH = YLIM.hMin !== "" ? parseFloat(YLIM.hMin) : 0;
    const maxH = YLIM.hMax !== "" ? parseFloat(YLIM.hMax) : 100;
    drawGridAndLabels(thCtx, thCv.width, thCv.height, minT, maxT, 1, '°', times);
    drawSeries(thCtx, thCv.width, thCv.height, temps, COLS.temp, minT, maxT);
    drawSeries(thCtx, thCv.width, thCv.height, dews,  COLS.dew,  minT, maxT);
    drawSeries(thCtx, thCv.width, thCv.height, hums,  COLS.hum,  minH, maxH);

    if (hoverIdx >= 0 && rawRows.length > 1) {
      const padL = 52, padR = 16, padT = 16, padB = 26;
      const plotW = thCv.width - padL - padR, plotH = thCv.height - padT - padB;
      const x = padL + (hoverIdx / (rawRows.length - 1)) * plotW;
      thCtx.strokeStyle = 'rgba(255,255,255,0.45)';
      thCtx.lineWidth = 1;
      thCtx.beginPath(); thCtx.moveTo(x, padT); thCtx.lineTo(x, padT + plotH); thCtx.stroke();
    }
  }

  const pCv = document.getElementById('pCanvas');
  if (pCv) {
    const pCtx = pCv.getContext('2d');
    pCtx.clearRect(0, 0, pCv.width, pCv.height);
    const pad = IS_IMP ? 0.1 : 1.0;
    const minP = YLIM.pMin !== "" ? parseFloat(YLIM.pMin) : (Math.min(...press) - pad);
    const maxP = YLIM.pMax !== "" ? parseFloat(YLIM.pMax) : (Math.max(...press) + pad);
    drawGridAndLabels(pCtx, pCv.width, pCv.height, minP, maxP, IS_IMP ? 2 : 1, '', times);
    drawSeries(pCtx, pCv.width, pCv.height, press, COLS.pres, minP, maxP);

    if (hoverIdx >= 0 && rawRows.length > 1) {
      const padL = 52, padR = 16, padT = 16, padB = 26;
      const plotW = pCv.width - padL - padR, plotH = pCv.height - padT - padB;
      const x = padL + (hoverIdx / (rawRows.length - 1)) * plotW;
      pCtx.strokeStyle = 'rgba(255,255,255,0.45)';
      pCtx.lineWidth = 1;
      pCtx.beginPath(); pCtx.moveTo(x, padT); pCtx.lineTo(x, padT + plotH); pCtx.stroke();
    }
  }
}

function attachHover(canvasId, tipId, isPressure) {
  const cv = document.getElementById(canvasId);
  const tip = document.getElementById(tipId);
  if (!cv || !tip) return;

  const onMove = (clientX, clientY) => {
    if (!cachedData || cachedData.rawRows.length < 2) return;
    const rect = cv.getBoundingClientRect();
    const scaleX = cv.width / rect.width;
    const cx = (clientX - rect.left) * scaleX;
    const padL = 52, padR = 16, plotW = cv.width - padL - padR;
    const ratio = Math.max(0, Math.min(1, (cx - padL) / plotW));
    const idx = Math.round(ratio * (cachedData.rawRows.length - 1));
    renderCharts(idx);

    const r = cachedData.rawRows[idx];
    const uT = IS_IMP ? ' °F' : ' °C';
    const uP = IS_IMP ? ' inHg' : ' hPa';
    const dP = IS_IMP ? 2 : 1;
    tip.style.display = 'block';
    if (isPressure) {
      tip.innerHTML = '<b>' + fmtTs(r.ts, false) + '</b><br>Pressure: <b>' + cachedData.press[idx].toFixed(dP) + uP + '</b>';
    } else {
      tip.innerHTML = '<b>' + fmtTs(r.ts, false) + '</b><br>' +
        '<span style="color:' + COLS.temp + '">Temp: <b>' + cachedData.temps[idx].toFixed(1) + uT + '</b></span><br>' +
        '<span style="color:' + COLS.dew + '">Dew Pt: <b>' + cachedData.dews[idx].toFixed(1) + uT + '</b></span><br>' +
        '<span style="color:' + COLS.hum + '">Humidity: <b>' + cachedData.hums[idx].toFixed(1) + ' %</b></span>';
    }
    const boxRect = cv.parentElement.getBoundingClientRect();
    let leftPos = clientX - boxRect.left + 14;
    if (leftPos + 185 > boxRect.width) leftPos = clientX - boxRect.left - 190;
    tip.style.left = Math.max(8, leftPos) + 'px';
    tip.style.top = '38px';
  };

  cv.addEventListener('mousemove', e => onMove(e.clientX, e.clientY));
  cv.addEventListener('touchmove', e => { if (e.touches[0]) onMove(e.touches[0].clientX, e.touches[0].clientY); });
  cv.addEventListener('mouseleave', () => { tip.style.display = 'none'; renderCharts(-1); });
  cv.addEventListener('touchend', () => { tip.style.display = 'none'; renderCharts(-1); });
}

attachHover('thCanvas', 'thTip', false);
attachHover('pCanvas', 'pTip', true);

function loadData() {
  const sid = encodeURIComponent(getSensor());
  fetch('/api/history?hours=' + currentHours + '&sensor_id=' + sid).then(r => r.json()).then(res => {
    const rows = res.rows;
    if (!rows.length) {
      document.getElementById('status').textContent = 'No readings in this window for [' + getSensor() + '] (Total stored: ' + res.total.toLocaleString() + ')';
      return;
    }
    const last = rows[rows.length - 1];
    document.getElementById('status').textContent = 'Sensor: ' + getSensor() + ' | Last update: ' + fmtTs(last.ts, false) + ' | Plotting ' + rows.length + ' of ' + res.total.toLocaleString() + ' rows';

    const warnEl = document.getElementById('offlineWarn');
    if (OFFLINE_SEC > 0 && res.age_sec > OFFLINE_SEC) {
      warnEl.style.display = 'block';
      warnEl.textContent = 'Sensor [' + getSensor() + '] Offline: Last packet ' + res.age_sec + 's ago (' + fmtTs(last.ts, false) + ')';
    } else {
      warnEl.style.display = 'none';
    }

    const slpLast = toSLP(last.pres, last.temp);
    if (document.getElementById('lt')) {
      document.getElementById('lt').textContent = cvtT(last.temp).toFixed(1) + (IS_IMP ? ' °F' : ' °C');
      document.getElementById('lh').textContent = last.hum.toFixed(1) + ' %';
      document.getElementById('ld').textContent = cvtT(last.dew).toFixed(1) + (IS_IMP ? ' °F' : ' °C');
      document.getElementById('lp').textContent = cvtP(slpLast).toFixed(IS_IMP ? 2 : 1) + (IS_IMP ? ' inHg' : ' hPa');

      if (res.pres_3h !== null) {
        const diff = last.pres - res.pres_3h;
        let arrow = '→ Steady';
        if (diff >= 1.0) arrow = '↗ Rising (+' + cvtP(diff).toFixed(IS_IMP ? 2 : 1) + ')';
        else if (diff <= -1.0) arrow = '↘ Falling (' + cvtP(diff).toFixed(IS_IMP ? 2 : 1) + ')';
        document.getElementById('pTrend').textContent = '3h Trend: ' + arrow;
      } else {
        document.getElementById('pTrend').textContent = ELEV_M > 0 ? ('Elev: ' + ELEV_M + 'm') : 'Raw Station';
      }
    }

    if (document.getElementById('lfl')) {
      const fl = calcFeelsLike(last.temp, last.dew, WIND_KMH);
      document.getElementById('flLbl').textContent = fl.label;
      document.getElementById('lfl').textContent = cvtT(fl.valC).toFixed(1) + (IS_IMP ? ' °F' : ' °C');
      document.getElementById('flSub').textContent = fl.sub;
    }

    if (document.getElementById('mmBar') && res.mm && res.mm.min_t !== null) {
      const uT = IS_IMP ? '°F' : '°C';
      const uP = IS_IMP ? ' inHg' : ' hPa';
      const dP = IS_IMP ? 2 : 1;
      document.getElementById('mmT').textContent = cvtT(res.mm.min_t).toFixed(1) + uT + ' / ' + cvtT(res.mm.max_t).toFixed(1) + uT;
      document.getElementById('mmH').textContent = res.mm.min_h.toFixed(1) + '% / ' + res.mm.max_h.toFixed(1) + '%';
      const minP24 = toSLP(res.mm.min_p, res.mm.min_t);
      const maxP24 = toSLP(res.mm.max_p, res.mm.max_t);
      document.getElementById('mmP').textContent = cvtP(minP24).toFixed(dP) + ' / ' + cvtP(maxP24).toFixed(dP) + uP;
    }

    cachedData = {
      rawRows: rows,
      times: rows.map(r => fmtTs(r.ts, true)),
      temps: rows.map(r => cvtT(r.temp)),
      dews:  rows.map(r => cvtT(r.dew)),
      hums:  rows.map(r => r.hum),
      press: rows.map(r => cvtP(toSLP(r.pres, r.temp)))
    };
    renderCharts(-1);
  });
}
changeSensor();
setInterval(loadData, REFRESH_MS);
</script>
</body>
</html>"""

HTML_SETTINGS = """<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1.0">
  <title>Server Settings</title>
  <style>
    body{font-family:sans-serif;background:#121212;color:#fff;margin:0;padding:20px;text-align:center;}
    h1{color:#4fc3f7;margin-bottom:16px;}
    h3{color:#4fc3f7;margin:0 0 10px;font-size:15px;border-bottom:1px solid #333;padding-bottom:6px;}
    .card{background:#1e1e1e;border-radius:12px;padding:20px;max-width:480px;margin:0 auto 16px;text-align:left;}
    .lbl{color:#aaa;font-size:13px;margin:10px 0 5px;display:block;}
    select, input[type=number], input[type=text], input[type=password]{width:100%;box-sizing:border-box;padding:9px;border-radius:8px;border:1px solid #444;background:#2a2a2a;color:#fff;font-size:14px;}
    .row2{display:grid;grid-template-columns:1fr 1fr;gap:8px;}
    .row3{display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;}
    .row4{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;}
    input[type=color]{width:100%;height:36px;border:none;border-radius:6px;background:#2a2a2a;cursor:pointer;}
    .chk{display:flex;align-items:center;gap:10px;margin:8px 0;font-size:14px;cursor:pointer;}
    .chk input{width:17px;height:17px;}
    .btn{display:inline-block;background:#4fc3f7;color:#121212;font-weight:bold;padding:11px 18px;border:none;border-radius:8px;font-size:15px;cursor:pointer;text-decoration:none;margin-top:8px;}
    .btn-sec{background:#333;color:#fff;margin-left:8px;}
    .btn-danger{background:#b71c1c;color:#fff;width:100%;margin-top:10px;}
    .msg{background:#1b5e20;color:#fff;padding:10px;border-radius:8px;max-width:480px;margin:0 auto 14px;font-size:14px;}
    .err{background:#b71c1c;color:#fff;padding:10px;border-radius:8px;max-width:480px;margin:0 auto 14px;font-size:14px;}
    .stat{color:#888;font-size:13px;margin-top:6px;}
  </style>
</head>
<body>
  <h1>Server Settings</h1>
  {% if msg %}<div class="msg">{{ msg }}</div>{% endif %}
  {% if err %}<div class="err">{{ err }}</div>{% endif %}

  <form method="POST" action="/settings">
    <div class="card">
      <h3>General, Elevation &amp; Feels-Like</h3>
      <label class="lbl">Station Title</label>
      <input type="text" name="station_name" value="{{ cfg.station_name }}" required>

      <div class="row2">
        <div>
          <label class="lbl">Elevation (Meters, 0 = Raw Pres)</label>
          <input type="number" step="1" min="0" name="elevation_m" value="{{ cfg.elevation_m }}" required>
        </div>
        <div>
          <label class="lbl">Wind Speed for Wind Chill (km/h)</label>
          <input type="number" step="1" min="0" name="wind_kmh" value="{{ cfg.wind_kmh }}" required>
        </div>
      </div>

      <div class="row2">
        <div>
          <label class="lbl">Units</label>
          <select name="units">
            <option value="metric" {{ 'selected' if cfg.units == 'metric' else '' }}>Metric (&deg;C, hPa)</option>
            <option value="imperial" {{ 'selected' if cfg.units == 'imperial' else '' }}>Imperial (&deg;F, inHg)</option>
          </select>
        </div>
        <div>
          <label class="lbl">Time Format</label>
          <select name="time_format">
            <option value="24" {{ 'selected' if cfg.time_format == '24' else '' }}>24-Hour (14:30)</option>
            <option value="12" {{ 'selected' if cfg.time_format == '12' else '' }}>12-Hour (2:30 PM)</option>
          </select>
        </div>
      </div>

      <div class="row2">
        <div>
          <label class="lbl">Default Range</label>
          <select name="default_hours">
            {% for val, lbl in [('0.5','30 Mins'),('1','1 Hour'),('2','2 Hours'),('4','4 Hours'),('6','6 Hours'),('8','8 Hours'),('10','10 Hours'),('12','12 Hours'),('14','14 Hours'),('16','16 Hours'),('18','18 Hours'),('20','20 Hours'),('24','1 Day'),('72','3 Days'),('168','1 Week'),('504','3 Weeks'),('0','All Time')] %}
            <option value="{{ val }}" {{ 'selected' if cfg.default_hours == val else '' }}>{{ lbl }}</option>
            {% endfor %}
          </select>
        </div>
        <div>
          <label class="lbl">Auto-Refresh</label>
          <select name="refresh_sec">
            <option value="5" {{ 'selected' if cfg.refresh_sec == '5' else '' }}>5 Sec</option>
            <option value="15" {{ 'selected' if cfg.refresh_sec == '15' else '' }}>15 Sec</option>
            <option value="30" {{ 'selected' if cfg.refresh_sec == '30' else '' }}>30 Sec</option>
            <option value="60" {{ 'selected' if cfg.refresh_sec == '60' else '' }}>1 Min</option>
          </select>
        </div>
      </div>

      <label class="lbl">Visible Sections</label>
      <label class="chk"><input type="checkbox" name="show_cards" value="1" {{ 'checked' if cfg.show_cards == '1' else '' }}> Live Reading Cards</label>
      <label class="chk"><input type="checkbox" name="show_feels" value="1" {{ 'checked' if cfg.show_feels == '1' else '' }}> Wind Chill / Humidex Card</label>
      <label class="chk"><input type="checkbox" name="show_minmax" value="1" {{ 'checked' if cfg.show_minmax == '1' else '' }}> 24-Hour High / Low Summary Bar</label>
      <label class="chk"><input type="checkbox" name="show_th_graph" value="1" {{ 'checked' if cfg.show_th_graph == '1' else '' }}> Temp / Humidity / Dew Point Graph</label>
      <label class="chk"><input type="checkbox" name="show_p_graph" value="1" {{ 'checked' if cfg.show_p_graph == '1' else '' }}> Barometric Pressure Graph</label>
    </div>

    <div class="card">
      <h3>Remote ESP32 Config (Pushed on Next Packet)</h3>
      <div class="row3">
        <div style="grid-column: span 2;">
          <label class="lbl">Sensor ID / Room Tag</label>
          <input type="text" name="esp_sensor_id" value="{{ cfg.esp_sensor_id }}" required>
        </div>
        <div>
          <label class="lbl">Push Interval (Sec)</label>
          <input type="number" min="5" name="esp_push_sec" value="{{ cfg.esp_push_sec }}" required>
        </div>
      </div>
      <div class="row3">
        <div><label class="lbl">Temp Offset (&deg;C)</label><input type="number" step="0.1" name="esp_temp_off" value="{{ cfg.esp_temp_off }}"></div>
        <div><label class="lbl">Hum Offset (%)</label><input type="number" step="0.1" name="esp_hum_off" value="{{ cfg.esp_hum_off }}"></div>
        <div><label class="lbl">Pres Offset (hPa)</label><input type="number" step="0.1" name="esp_pres_off" value="{{ cfg.esp_pres_off }}"></div>
      </div>
    </div>

    <div class="card">
      <h3>Graph Appearance &amp; High / Low Limits</h3>
      <label class="lbl">Graph Height</label>
      <select name="graph_height">
        <option value="160" {{ 'selected' if cfg.graph_height == '160' else '' }}>Compact (160px)</option>
        <option value="220" {{ 'selected' if cfg.graph_height == '220' else '' }}>Normal (220px)</option>
        <option value="320" {{ 'selected' if cfg.graph_height == '320' else '' }}>Tall (320px)</option>
      </select>

      <label class="lbl">Line Colors</label>
      <div class="row4" style="text-align:center;">
        <div><span class="lbl">Temp</span><input type="color" name="col_temp" value="{{ cfg.col_temp }}"></div>
        <div><span class="lbl">Dew Pt</span><input type="color" name="col_dew" value="{{ cfg.col_dew }}"></div>
        <div><span class="lbl">Humidity</span><input type="color" name="col_hum" value="{{ cfg.col_hum }}"></div>
        <div><span class="lbl">Pressure</span><input type="color" name="col_pres" value="{{ cfg.col_pres }}"></div>
      </div>

      <label class="lbl" style="margin-top:14px;">Y-Axis High / Low Bounds (Blank = Auto)</label>
      <div class="row3">
        <div>
          <span class="lbl">Temp Low / High</span>
          <input type="number" step="any" name="ylim_t_min" placeholder="Auto Low" value="{{ cfg.ylim_t_min }}" style="margin-bottom:6px;">
          <input type="number" step="any" name="ylim_t_max" placeholder="Auto High" value="{{ cfg.ylim_t_max }}">
        </div>
        <div>
          <span class="lbl">Hum Low / High (%)</span>
          <input type="number" step="any" name="ylim_h_min" placeholder="0" value="{{ cfg.ylim_h_min }}" style="margin-bottom:6px;">
          <input type="number" step="any" name="ylim_h_max" placeholder="100" value="{{ cfg.ylim_h_max }}">
        </div>
        <div>
          <span class="lbl">Pres Low / High</span>
          <input type="number" step="any" name="ylim_p_min" placeholder="Auto Low" value="{{ cfg.ylim_p_min }}" style="margin-bottom:6px;">
          <input type="number" step="any" name="ylim_p_max" placeholder="Auto High" value="{{ cfg.ylim_p_max }}">
        </div>
      </div>
    </div>

    <div class="card">
      <h3>Alerts, Retention &amp; Security</h3>
      <label class="lbl">Sensor Offline Alert Threshold (Seconds, 0 = Off)</label>
      <input type="number" min="0" name="offline_sec" value="{{ cfg.offline_sec }}">
      <label class="lbl">Auto-Delete Readings Older Than (Days, 0 = Keep All)</label>
      <input type="number" min="0" name="retention_days" value="{{ cfg.retention_days }}">
      <label class="lbl">Settings Password (Leave blank for no lock)</label>
      <input type="password" name="new_pass" placeholder="Set or change password">
      <label class="chk"><input type="checkbox" name="clear_pass" value="1"> Remove existing password</label>
      {% if cfg.admin_pass %}
      <label class="lbl">Current Password (Required to save changes)</label>
      <input type="password" name="auth_pass" placeholder="Enter current password" required>
      {% endif %}
      <button type="submit" class="btn">Save All Settings</button>
      <a href="/" class="btn btn-sec">Back to Dashboard</a>
    </div>
  </form>

  <div class="card">
    <h3>Manage Sensor Tags</h3>
    {% for s in sensors %}
    <form method="POST" action="/settings/sensor" style="display:flex;gap:6px;margin-top:10px;align-items:center;">
      <input type="hidden" name="old_sid" value="{{ s }}">
      <input type="text" name="new_sid" value="{{ s }}" style="flex:1;" required>
      {% if cfg.admin_pass %}
      <input type="password" name="auth_pass" placeholder="Pass" style="width:85px;" required>
      {% endif %}
      <button type="submit" name="act" value="rename" class="btn" style="margin:0;padding:8px 12px;font-size:13px;">Rename</button>
      <button type="submit" name="act" value="delete" class="btn btn-danger" style="width:auto;margin:0;padding:8px 12px;font-size:13px;" onclick="return confirm('Delete all rows for {{ s }}?');">Del</button>
    </form>
    {% endfor %}
  </div>

  <div class="card">
    <h3>Database Maintenance</h3>
    <div class="stat">Stored Rows: <b>{{ "{:,}".format(stats.rows) }}</b> &bull; DB Size: <b>{{ stats.size_mb }} MB</b></div>
    <form method="POST" action="/settings/prune" onsubmit="return confirm('Delete readings older than your retention setting?');">
      {% if cfg.admin_pass %}
      <input type="password" name="auth_pass" placeholder="Current password required to prune" style="margin-top:10px;" required>
      {% endif %}
      <button type="submit" class="btn btn-danger">Prune Old Data Now</button>
    </form>
  </div>
</body>
</html>"""

def get_db_stats():
    with get_db() as conn:
        row_count = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
    size_mb = round(os.path.getsize(DB_PATH) / (1024 * 1024), 2) if os.path.exists(DB_PATH) else 0.0
    return {"rows": row_count, "size_mb": size_mb}

def get_sensors():
    with get_db() as conn:
        s_rows = conn.execute("SELECT DISTINCT sensor_id FROM readings ORDER BY sensor_id ASC").fetchall()
    return [r[0] for r in s_rows if r[0]] or ["Outdoor"]

@app.route("/")
def index():
    return render_template_string(HTML_INDEX, cfg=load_settings(), sensors=get_sensors())

@app.route("/settings", methods=["GET", "POST"])
def settings():
    msg, err = None, None
    cfg = load_settings()
    if request.method == "POST":
        if cfg["admin_pass"] and request.form.get("auth_pass", "") != cfg["admin_pass"]:
            err = "Incorrect password — settings were not saved."
        else:
            new_pw = request.form.get("new_pass", "").strip()
            final_pw = "" if request.form.get("clear_pass") else (new_pw if new_pw else cfg["admin_pass"])
            updates = {
                "station_name": request.form.get("station_name", "Weather History").strip() or "Weather History",
                "elevation_m": str(max(0.0, float(request.form.get("elevation_m", 0) or 0))),
                "wind_kmh": str(max(0.0, float(request.form.get("wind_kmh", 0) or 0))),
                "esp_sensor_id": request.form.get("esp_sensor_id", "Outdoor").strip() or "Outdoor",
                "esp_push_sec": str(max(5, int(request.form.get("esp_push_sec", 5) or 5))),
                "esp_temp_off": str(float(request.form.get("esp_temp_off", 0) or 0)),
                "esp_hum_off": str(float(request.form.get("esp_hum_off", 0) or 0)),
                "esp_pres_off": str(float(request.form.get("esp_pres_off", 0) or 0)),
                "units": request.form.get("units", "metric"),
                "time_format": request.form.get("time_format", "24"),
                "default_hours": request.form.get("default_hours", "1"),
                "show_cards": "1" if request.form.get("show_cards") else "0",
                "show_feels": "1" if request.form.get("show_feels") else "0",
                "show_minmax": "1" if request.form.get("show_minmax") else "0",
                "show_th_graph": "1" if request.form.get("show_th_graph") else "0",
                "show_p_graph": "1" if request.form.get("show_p_graph") else "0",
                "graph_height": request.form.get("graph_height", "220"),
                "col_temp": request.form.get("col_temp", "#ff7043"),
                "col_dew": request.form.get("col_dew", "#81c784"),
                "col_hum": request.form.get("col_hum", "#4fc3f7"),
                "col_pres": request.form.get("col_pres", "#ba68c8"),
                "ylim_t_min": request.form.get("ylim_t_min", "").strip(),
                "ylim_t_max": request.form.get("ylim_t_max", "").strip(),
                "ylim_h_min": request.form.get("ylim_h_min", "").strip(),
                "ylim_h_max": request.form.get("ylim_h_max", "").strip(),
                "ylim_p_min": request.form.get("ylim_p_min", "").strip(),
                "ylim_p_max": request.form.get("ylim_p_max", "").strip(),
                "offline_sec": str(max(0, int(request.form.get("offline_sec", 30) or 0))),
                "refresh_sec": request.form.get("refresh_sec", "5"),
                "retention_days": str(max(0, int(request.form.get("retention_days", 0) or 0))),
                "admin_pass": final_pw
            }
            with get_db() as conn:
                for k, v in updates.items():
                    conn.execute("INSERT OR REPLACE INTO settings (k, v) VALUES (?, ?)", (k, v))
            msg = "Settings saved!"
            cfg = load_settings()

    return render_template_string(HTML_SETTINGS, cfg=cfg, msg=msg, err=err, stats=get_db_stats(), sensors=get_sensors())

@app.route("/settings/sensor", methods=["POST"])
def settings_sensor():
    cfg = load_settings()
    if cfg["admin_pass"] and request.form.get("auth_pass", "") != cfg["admin_pass"]:
        return render_template_string(HTML_SETTINGS, cfg=cfg, msg=None, err="Incorrect password.", stats=get_db_stats(), sensors=get_sensors())
    old_sid = request.form.get("old_sid", "").strip()
    new_sid = request.form.get("new_sid", "").strip()
    act = request.form.get("act", "")
    msg = None
    with get_db() as conn:
        if act == "rename" and old_sid and new_sid and old_sid != new_sid:
            cur = conn.execute("UPDATE readings SET sensor_id = ? WHERE sensor_id = ?", (new_sid, old_sid))
            msg = f"Renamed '{old_sid}' to '{new_sid}' ({cur.rowcount:,} rows)."
        elif act == "delete" and old_sid:
            cur = conn.execute("DELETE FROM readings WHERE sensor_id = ?", (old_sid,))
            conn.execute("VACUUM;")
            msg = f"Deleted '{old_sid}' ({cur.rowcount:,} rows)."
    return render_template_string(HTML_SETTINGS, cfg=cfg, msg=msg, err=None, stats=get_db_stats(), sensors=get_sensors())

@app.route("/settings/prune", methods=["POST"])
def settings_prune():
    cfg = load_settings()
    if cfg["admin_pass"] and request.form.get("auth_pass", "") != cfg["admin_pass"]:
        return render_template_string(HTML_SETTINGS, cfg=cfg, msg=None, err="Incorrect password.", stats=get_db_stats(), sensors=get_sensors())
    days = int(cfg.get("retention_days", "0"))
    deleted = prune_old_data(days)
    with get_db() as conn:
        conn.execute("VACUUM;")
    msg = f"Deleted {deleted:,} old rows." if days > 0 else "Retention is set to 0 (Keep All)."
    return render_template_string(HTML_SETTINGS, cfg=cfg, msg=msg, err=None, stats=get_db_stats(), sensors=get_sensors())

@app.route("/api/history")
def history():
    hours = float(request.args.get("hours", 1))
    sid = request.args.get("sensor_id", "Outdoor")
    with get_db() as conn:
        conn.row_factory = sqlite3.Row
        total = conn.execute("SELECT COUNT(*) FROM readings WHERE sensor_id = ?", (sid,)).fetchone()[0]
        last_row = conn.execute("SELECT ts FROM readings WHERE sensor_id = ? ORDER BY id DESC LIMIT 1", (sid,)).fetchone()
        age_sec = 0
        if last_row:
            last_dt = datetime.strptime(last_row["ts"], "%Y-%m-%d %H:%M:%S")
            age_sec = max(0, int((datetime.now() - last_dt).total_seconds()))

        cutoff_3h = (datetime.now() - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
        p3_row = conn.execute("SELECT pres FROM readings WHERE sensor_id = ? AND ts >= ? ORDER BY id ASC LIMIT 1", (sid, cutoff_3h)).fetchone()
        pres_3h = p3_row["pres"] if p3_row else None

        cutoff_24 = (datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
        mm_row = conn.execute("""
            SELECT MIN(temp) AS min_t, MAX(temp) AS max_t,
                   MIN(hum) AS min_h, MAX(hum) AS max_h,
                   MIN(pres) AS min_p, MAX(pres) AS max_p
            FROM readings WHERE sensor_id = ? AND ts >= ?
        """, (sid, cutoff_24)).fetchone()
        mm = dict(mm_row) if mm_row else {}

        if hours > 0:
            cutoff = (datetime.now() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
            count = conn.execute("SELECT COUNT(*) FROM readings WHERE sensor_id = ? AND ts >= ?", (sid, cutoff)).fetchone()[0]
            step = max(1, count // 1000)
            rows = conn.execute(
                "SELECT ts, temp, hum, dew, pres FROM readings WHERE sensor_id = ? AND ts >= ? AND (id % ?) = 0 ORDER BY ts ASC",
                (sid, cutoff, step)
            ).fetchall()
        else:
            step = max(1, total // 1000)
            rows = conn.execute(
                "SELECT ts, temp, hum, dew, pres FROM readings WHERE sensor_id = ? AND (id % ?) = 0 ORDER BY ts ASC",
                (sid, step)
            ).fetchall()
    return jsonify({"total": total, "age_sec": age_sec, "pres_3h": pres_3h, "mm": mm, "rows": [dict(r) for r in rows]})

@app.route("/export.csv")
def export_csv():
    sid = request.args.get("sensor_id", "Outdoor")
    def generate():
        yield "timestamp,sensor_id,temp_c,humidity_pct,dew_point_c,pressure_hpa\n"
        with get_db() as conn:
            for r in conn.execute("SELECT ts, sensor_id, temp, hum, dew, pres FROM readings WHERE sensor_id = ? ORDER BY ts ASC", (sid,)):
                yield f"{r[0]},{r[1]},{r[2]},{r[3]},{r[4]},{r[5]}\n"
    return Response(generate(), mimetype="text/csv", headers={"Content-Disposition": f"attachment;filename={sid}_weather.csv"})

def run_http():
    app.run(host="0.0.0.0", port=8085, threaded=True)

if __name__ == "__main__":
    init_db()
    threading.Thread(target=run_http, daemon=True).start()
    app.run(host="0.0.0.0", port=8443, ssl_context=("/app/cert.pem", "/app/key.pem"), threaded=True)
