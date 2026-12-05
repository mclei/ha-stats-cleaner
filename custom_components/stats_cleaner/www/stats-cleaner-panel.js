// Stats Cleaner – sidebar panel for Home Assistant.
// Plain web component, no build step and no external libraries.
// Chart data come from the core websocket commands
// recorder/statistics_during_period and history/history_during_period;
// counting and deleting use stats_cleaner/run, the backup list and restore use
// stats_cleaner/backups, stats_cleaner/backup_data and stats_cleaner/restore.

const CHART_H = 380;
const HOUR = 3600e3;
const DAY = 24 * HOUR;
const SHORT_TERM_DAYS = 9; // recorder keeps 5-minute statistics ~10 days
const HISTORY_MAX_SPAN = 31 * DAY;
const PERIOD_MS = { "5minute": 5 * 60e3, hour: HOUR, day: DAY };
const STORAGE_KEY = "stats-cleaner-entity";

const TEXTS = {
  cs: {
    intro:
      "Stats Cleaner maže vadná data senzoru za vybraný úsek: historii stavů i krátkodobé a dlouhodobé statistiky. " +
      "Hodí se, když čidlo nějakou dobu měřilo nesmysly, které kazí grafy a min/max. Vyber senzor, v grafu myší označ úsek, " +
      "případně zadej meze, aby se smazaly jen hodnoty mimo platný rozsah, a podívej se na náhled. " +
      "Smazané řádky se nejdřív uloží do zálohy, ze které je jde ještě {days} dní vrátit.",
    sensor: "Senzor",
    sensorPh: "Začni psát název nebo entity_id…",
    view: "Zobrazit",
    h24: "24 h",
    d7: "7 dní",
    d30: "30 dní",
    y1: "1 rok",
    viewFrom: "Od",
    viewTo: "Do",
    load: "Načíst",
    hint: "Táhni myší v grafu a vyber úsek ke smazání. Dvojklik výběr zruší.",
    zoomSel: "Přiblížit na výběr",
    zoomOut: "Oddálit",
    noData: "Pro tento senzor a období nejsou žádná data.",
    pickSensor: "Nahoře vyber senzor.",
    loading: "Načítám…",
    delTitle: "Smazání",
    delFrom: "Smazat od",
    delTo: "Smazat do",
    above: "Smazat hodnoty nad",
    below: "Smazat hodnoty pod",
    optional: "nepovinné",
    incStats: "Statistiky",
    incStates: "Historie stavů",
    preview: "Náhled",
    delete: "Smazat…",
    confirmQ: "Opravdu smazat? Smazané řádky se uloží do zálohy.",
    yes: "Ano, smazat",
    no: "Zrušit",
    needSel: "Nejdřív vyber úsek v grafu nebo vyplň „Smazat od/do“.",
    thrInverted: "„Smazat hodnoty pod“ musí být menší než „Smazat hodnoty nad“, jinak by se smazalo všechno v úseku.",
    toDelete: "Ke smazání",
    deleted: "Smazáno",
    lts: "dlouhodobé statistiky",
    sts: "krátkodobé statistiky",
    hist: "historie stavů",
    rangeVals: "Hodnoty v úseku: min {min} · max {max}",
    nothing: "S tímto nastavením v úseku není co smazat.",
    sumWarn:
      "Tento senzor má součtové statistiky (energie, měřák). Ty se tady mazat nedají. Použij Nástroje pro vývojáře → Statistiky → upravit.",
    legMean: "průměr",
    legBand: "min–max",
    legStates: "historie stavů",
    legDel: "smaže se",
    legSel: "vybraný úsek",
    res: { "5minute": "rozlišení 5 min", hour: "rozlišení 1 h", day: "rozlišení 1 den" },
    mean: "Ø",
    backupSaved: "Smazané řádky jsou uložené v záloze {name}.",
    bTitle: "Zálohy smazaných dat",
    bHint: "Před každým smazáním se smazané řádky uloží do zálohy. Zálohy se automaticky mažou po {days} dnech.",
    bNone: "Zatím žádné zálohy.",
    bCreated: "Smazáno",
    bSensors: "Senzory",
    bPeriod: "Úsek",
    bRows: "Řádků",
    bPreview: "Náhled obnovy",
    bRestore: "Obnovit…",
    bRestoreQ: "Obnovit tuto zálohu?",
    bYes: "Ano, obnovit",
    bToRestore: "Obnoví se",
    bRestored: "Obnoveno",
    bConflicts: "přeskočeno (čas už je obsazený)",
    bChartNote: "V grafu nahoře jsou zeleně hodnoty, které obnova vrátí.",
    legRestore: "obnoví se",
  },
  en: {
    intro:
      "Stats Cleaner deletes bad sensor data in a selected range: state history as well as short- and long-term statistics. " +
      "Use it when a sensor reported nonsense for a while that spoils your graphs and min/max. Pick a sensor, drag across " +
      "the chart to select the range, optionally set thresholds to delete only values outside the valid range, and check the preview. " +
      "The deleted rows are saved to a backup first, which you can restore for {days} days.",
    sensor: "Sensor",
    sensorPh: "Start typing a name or entity_id…",
    view: "Show",
    h24: "24 h",
    d7: "7 days",
    d30: "30 days",
    y1: "1 year",
    viewFrom: "From",
    viewTo: "To",
    load: "Load",
    hint: "Drag in the chart to select the range to delete. Double-click clears the selection.",
    zoomSel: "Zoom to selection",
    zoomOut: "Zoom out",
    noData: "No data for this sensor and period.",
    pickSensor: "Choose a sensor above.",
    loading: "Loading…",
    delTitle: "Delete",
    delFrom: "Delete from",
    delTo: "Delete to",
    above: "Delete values above",
    below: "Delete values below",
    optional: "optional",
    incStats: "Statistics",
    incStates: "State history",
    preview: "Preview",
    delete: "Delete…",
    confirmQ: "Really delete? The deleted rows are saved to a backup.",
    yes: "Yes, delete",
    no: "Cancel",
    needSel: "First select a range in the chart or fill in “Delete from/to”.",
    thrInverted: "“Delete values below” must be lower than “Delete values above”, otherwise everything in the range would be deleted.",
    toDelete: "To delete",
    deleted: "Deleted",
    lts: "long-term statistics",
    sts: "short-term statistics",
    hist: "state history",
    rangeVals: "Values in range: min {min} · max {max}",
    nothing: "Nothing to delete in this range with these settings.",
    sumWarn:
      "This sensor has sum statistics (energy, meter). They cannot be deleted here. Use Developer tools → Statistics → adjust.",
    legMean: "mean",
    legBand: "min–max",
    legStates: "state history",
    legDel: "will be deleted",
    legSel: "selected range",
    res: { "5minute": "5-min resolution", hour: "hourly resolution", day: "daily resolution" },
    mean: "Ø",
    backupSaved: "The deleted rows are saved in backup {name}.",
    bTitle: "Backups of deleted data",
    bHint: "Before every deletion the deleted rows are saved to a backup. Backups are removed automatically after {days} days.",
    bNone: "No backups yet.",
    bCreated: "Deleted",
    bSensors: "Sensors",
    bPeriod: "Range",
    bRows: "Rows",
    bPreview: "Preview restore",
    bRestore: "Restore…",
    bRestoreQ: "Restore this backup?",
    bYes: "Yes, restore",
    bToRestore: "Will be restored",
    bRestored: "Restored",
    bConflicts: "skipped (time slot already taken)",
    bChartNote: "The chart above shows the values the restore would bring back in green.",
    legRestore: "will be restored",
  },
};

const pad2 = (n) => String(n).padStart(2, "0");
const toLocalInput = (ms) => {
  const d = new Date(ms);
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
};
const fromLocalInput = (s) => {
  if (!s) return null;
  const t = new Date(s).getTime();
  return Number.isFinite(t) ? t : null;
};
const toMs = (v) => (typeof v === "number" ? (v < 1e11 ? v * 1000 : v) : new Date(v).getTime());
const num = (v) => {
  if (v === null || v === undefined || v === "") return null;
  const n = typeof v === "number" ? v : parseFloat(v);
  return Number.isFinite(n) ? n : null;
};

function niceStep(raw) {
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  const f = raw / p;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p;
}

class StatsCleanerPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._s = {
      entityId: "",
      view: null, // {start, end} in ms
      stats: [],
      states: [],
      period: "hour",
      sel: null, // {start, end} in ms
      above: null,
      below: null,
      incStats: true,
      incStates: true,
      loading: false,
      confirm: false,
      busy: false,
      backups: [],
      retention: 30,
      bConfirm: null, // backup name waiting for confirmation
      restorePreview: null, // {id, lts, sts, states, start, end} drawn in green
      bBusy: false,
    };
    this._drag = null;
    this._hover = null;
    this._loadSeq = 0;
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._build();
    if (this._menu) this._menu.hass = hass;
  }
  get hass() {
    return this._hass;
  }
  set narrow(v) {
    this._narrow = v;
    if (this._menu) this._menu.narrow = v;
  }
  set panel(v) {
    this._panel = v;
  }
  set route(v) {}

  disconnectedCallback() {
    if (this._ro) this._ro.disconnect();
  }
  connectedCallback() {
    if (this._ro && this.$) this._ro.observe(this.$.chartBox);
  }

  _t(key, vars) {
    const lang = (this._hass?.locale?.language || this._hass?.language || "en").startsWith("cs") ? "cs" : "en";
    let s = key.split(".").reduce((o, k) => (o ? o[k] : undefined), TEXTS[lang]) ?? key;
    if (vars) for (const [k, v] of Object.entries(vars)) s = s.replace(`{${k}}`, v);
    return s;
  }

  _fmt(v, digits = 2) {
    if (v === null || v === undefined) return "–";
    const lang = this._hass?.locale?.language || this._hass?.language;
    return new Intl.NumberFormat(lang, { maximumFractionDigits: digits }).format(v);
  }

  _fmtTime(ms, opts) {
    const lang = this._hass?.locale?.language || this._hass?.language;
    return new Intl.DateTimeFormat(lang, opts).format(new Date(ms));
  }

  // ---------------------------------------------------------------- layout

  _build() {
    const t = (k) => this._t(k);
    this.shadowRoot.innerHTML = `
      <style>
        :host { display:block; min-height:100vh; background:var(--primary-background-color);
          color:var(--primary-text-color); font-family:var(--ha-font-family-body, Roboto, Noto, sans-serif); }
        .toolbar { height:var(--header-height, 56px); display:flex; align-items:center; gap:8px; padding:0 12px;
          background:var(--app-header-background-color, var(--primary-color)); color:var(--app-header-text-color, #fff);
          border-bottom:var(--app-header-border-bottom, none); box-sizing:border-box; }
        .toolbar .title { font-size:20px; margin-left:8px; }
        .content { max-width:1240px; margin:0 auto; padding:16px; display:grid; gap:16px; }
        .card { background:var(--card-background-color, #fff); border-radius:var(--ha-card-border-radius, 12px);
          border:1px solid var(--divider-color, #e0e0e0); box-shadow:var(--ha-card-box-shadow, none); padding:16px; }
        .card h2 { margin:0 0 12px; font-size:18px; font-weight:500; }
        .row { display:flex; flex-wrap:wrap; gap:12px; align-items:flex-end; }
        label.f { display:flex; flex-direction:column; gap:4px; font-size:12px; color:var(--secondary-text-color); }
        label.f.grow { flex:1 1 320px; }
        input[type=text], input[type=number], input[type=datetime-local] {
          font:inherit; font-size:14px; padding:8px 10px; border-radius:6px; min-height:38px; box-sizing:border-box;
          border:1px solid var(--divider-color, #ccc); background:var(--input-fill-color, var(--secondary-background-color, #fafafa));
          color:var(--primary-text-color); }
        input[type=number] { width:150px; }
        input:focus { outline:2px solid var(--primary-color); outline-offset:-1px; }
        button { font:inherit; font-size:14px; padding:8px 14px; border-radius:18px; min-height:36px; cursor:pointer;
          border:1px solid var(--divider-color, #ccc); background:transparent; color:var(--primary-color); }
        button:hover:not(:disabled) { background:rgba(127,127,127,.12); }
        button:disabled { opacity:.45; cursor:default; }
        button.primary { background:var(--primary-color); color:var(--text-primary-color, #fff); border-color:var(--primary-color); }
        button.danger { background:var(--error-color, #db4437); color:#fff; border-color:var(--error-color, #db4437); }
        button.active { background:rgba(127,127,127,.16); }
        .seg { display:flex; gap:6px; flex-wrap:wrap; }
        .chartbox { position:relative; margin-top:12px; height:${CHART_H}px; user-select:none; touch-action:none; }
        canvas { display:block; cursor:crosshair; }
        .overlay { position:absolute; inset:0; display:flex; align-items:center; justify-content:center;
          color:var(--secondary-text-color); pointer-events:none; font-size:15px; }
        .below { display:flex; flex-wrap:wrap; justify-content:space-between; gap:8px 16px; margin-top:8px;
          font-size:13px; color:var(--secondary-text-color); align-items:center; }
        .legend { display:flex; flex-wrap:wrap; gap:6px 14px; }
        .legend span { display:inline-flex; align-items:center; gap:6px; }
        .sw { width:14px; height:10px; border-radius:2px; display:inline-block; }
        .checks { display:flex; gap:16px; align-items:center; min-height:38px; }
        .checks label { display:flex; gap:6px; align-items:center; font-size:14px; cursor:pointer; }
        .actions { display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-top:16px; }
        .msg { margin-top:14px; padding:10px 12px; border-radius:8px; font-size:14px; line-height:1.5; display:none; }
        .msg.show { display:block; }
        .msg.info { background:rgba(3,169,244,.1); }
        .msg.ok { background:rgba(67,160,71,.14); }
        .msg.warn { background:rgba(255,152,0,.16); }
        .msg.error { background:rgba(219,68,55,.14); }
        .msg table { border-collapse:collapse; margin-top:6px; }
        .msg td { padding:2px 14px 2px 0; }
        .msg td.n { text-align:right; font-variant-numeric:tabular-nums; font-weight:500; }
        .confirmq { font-weight:500; color:var(--error-color, #db4437); }
        .hint { font-size:13px; color:var(--secondary-text-color); }
        .intro { margin:0; font-size:14px; line-height:1.55; color:var(--secondary-text-color); }
        .blist { overflow-x:auto; margin-top:8px; }
        .blist table { border-collapse:collapse; width:100%; font-size:14px; }
        .blist th { text-align:left; font-weight:500; color:var(--secondary-text-color); font-size:12px; padding:6px 10px 6px 0;
          border-bottom:1px solid var(--divider-color, #e0e0e0); }
        .blist td { padding:6px 10px 6px 0; border-bottom:1px solid var(--divider-color, #e0e0e0); vertical-align:middle; }
        .blist td.n { text-align:right; font-variant-numeric:tabular-nums; }
        .blist td.act { white-space:nowrap; text-align:right; }
        .blist td.act button { margin-left:6px; }
      </style>
      <div class="toolbar"><ha-menu-button id="menu"></ha-menu-button><div class="title">Stats Cleaner</div></div>
      <div class="content">
        <p class="intro" id="intro"></p>
        <div class="card">
          <div class="row">
            <label class="f grow">${t("sensor")}
              <input id="entity" type="text" list="entities" placeholder="${t("sensorPh")}" autocomplete="off">
              <datalist id="entities"></datalist>
            </label>
            <div class="seg" id="quick">
              <button data-span="${DAY}">${t("h24")}</button>
              <button data-span="${7 * DAY}">${t("d7")}</button>
              <button data-span="${30 * DAY}">${t("d30")}</button>
              <button data-span="${365 * DAY}">${t("y1")}</button>
            </div>
          </div>
          <div class="row" style="margin-top:12px">
            <label class="f">${t("viewFrom")}<input id="vfrom" type="datetime-local"></label>
            <label class="f">${t("viewTo")}<input id="vto" type="datetime-local"></label>
            <button id="load">${t("load")}</button>
            <button id="zoomsel" disabled>${t("zoomSel")}</button>
            <button id="zoomout">${t("zoomOut")}</button>
          </div>
          <div class="chartbox" id="chartBox">
            <canvas id="canvas"></canvas>
            <div class="overlay" id="overlay"></div>
          </div>
          <div class="below">
            <div class="legend" id="legend"></div>
            <div id="resinfo"></div>
          </div>
          <div class="hint" style="margin-top:6px">${t("hint")}</div>
        </div>

        <div class="card">
          <h2>${t("delTitle")}</h2>
          <div class="row">
            <label class="f">${t("delFrom")}<input id="sfrom" type="datetime-local"></label>
            <label class="f">${t("delTo")}<input id="sto" type="datetime-local"></label>
            <label class="f">${t("below")}<input id="below" type="number" step="any" placeholder="${t("optional")}"></label>
            <label class="f">${t("above")}<input id="above" type="number" step="any" placeholder="${t("optional")}"></label>
            <div class="checks">
              <label><input id="incStats" type="checkbox" checked>${t("incStats")}</label>
              <label><input id="incStates" type="checkbox" checked>${t("incStates")}</label>
            </div>
          </div>
          <div class="actions" id="actions"></div>
          <div class="msg" id="msg"></div>
        </div>

        <div class="card">
          <h2>${t("bTitle")}</h2>
          <div class="hint" id="bhint"></div>
          <div class="blist" id="blist"></div>
          <div class="msg" id="bmsg"></div>
        </div>
      </div>`;

    const $ = (id) => this.shadowRoot.getElementById(id);
    this.$ = {};
    for (const id of ["menu", "entity", "entities", "quick", "vfrom", "vto", "load", "zoomsel", "zoomout",
      "chartBox", "canvas", "overlay", "legend", "resinfo", "sfrom", "sto", "below", "above",
      "incStats", "incStates", "actions", "msg", "bhint", "blist", "bmsg", "intro"]) this.$[id] = $(id);
    this._menu = this.$.menu;
    this._menu.hass = this._hass;
    this._menu.narrow = this._narrow;

    this._fillEntities();
    this.$.entity.addEventListener("focus", () => this._fillEntities());
    this.$.entity.addEventListener("change", () => this._pickEntity(this.$.entity.value.trim()));
    this.$.entity.addEventListener("keydown", (e) => {
      if (e.key === "Enter") this._pickEntity(this.$.entity.value.trim());
    });

    this.$.quick.addEventListener("click", (e) => {
      const span = Number(e.target?.dataset?.span);
      if (!span) return;
      const end = Math.ceil(Date.now() / HOUR) * HOUR;
      this._setView(end - span, end);
    });
    this.$.load.addEventListener("click", () => {
      const a = fromLocalInput(this.$.vfrom.value);
      const b = fromLocalInput(this.$.vto.value);
      if (a !== null && b !== null && b > a) this._setView(a, b);
    });
    this.$.zoomsel.addEventListener("click", () => {
      const sel = this._s.sel;
      if (!sel) return;
      const pad = Math.max((sel.end - sel.start) * 0.15, HOUR);
      this._setView(sel.start - pad, sel.end + pad);
    });
    this.$.zoomout.addEventListener("click", () => {
      const v = this._s.view;
      if (!v) return;
      const span = v.end - v.start;
      const end = Math.min(v.end + span, Math.ceil(Date.now() / HOUR) * HOUR);
      this._setView(end - span * 3, end);
    });

    const selInput = () => {
      const a = fromLocalInput(this.$.sfrom.value);
      const b = fromLocalInput(this.$.sto.value);
      this._s.sel = a !== null && b !== null && b > a ? { start: a, end: b } : null;
      this._afterSelChange(false);
    };
    this.$.sfrom.addEventListener("change", selInput);
    this.$.sto.addEventListener("change", selInput);
    const thr = () => {
      this._s.above = num(this.$.above.value);
      this._s.below = num(this.$.below.value);
      this._resetConfirm();
      this._draw();
    };
    this.$.above.addEventListener("input", thr);
    this.$.below.addEventListener("input", thr);
    this.$.incStats.addEventListener("change", () => {
      this._s.incStats = this.$.incStats.checked;
      this._resetConfirm();
    });
    this.$.incStates.addEventListener("change", () => {
      this._s.incStates = this.$.incStates.checked;
      this._resetConfirm();
    });

    this._bindChart();
    this._ro = new ResizeObserver(() => this._draw());
    this._ro.observe(this.$.chartBox);
    this._renderLegend();
    this._renderActions();
    this._renderBackups(); // fills the intro and the backup card before the list arrives
    this._loadBackups();

    let saved = "";
    try {
      saved = window.localStorage.getItem(STORAGE_KEY) || "";
    } catch (e) {
      /* storage unavailable */
    }
    const end = Math.ceil(Date.now() / HOUR) * HOUR;
    this._s.view = { start: end - 7 * DAY, end };
    this._syncViewInputs();
    if (saved && this._hass.states[saved]) {
      this.$.entity.value = saved;
      this._pickEntity(saved);
    } else {
      this._draw();
    }
  }

  _fillEntities() {
    const list = Object.values(this._hass.states)
      .filter((s) => s.attributes.state_class || (s.attributes.unit_of_measurement && !isNaN(parseFloat(s.state))))
      .sort((a, b) => (a.attributes.friendly_name || a.entity_id).localeCompare(b.attributes.friendly_name || b.entity_id));
    const frag = document.createDocumentFragment();
    for (const s of list) {
      const o = document.createElement("option");
      o.value = s.entity_id;
      o.label = s.attributes.friendly_name || s.entity_id;
      o.textContent = s.attributes.friendly_name || s.entity_id;
      frag.appendChild(o);
    }
    this.$.entities.replaceChildren(frag);
  }

  _pickEntity(id) {
    if (!id || id === this._s.entityId) return;
    if (!this._hass.states[id] && !id.includes(":")) return;
    this._s.entityId = id;
    this._clearRestorePreview();
    try {
      window.localStorage.setItem(STORAGE_KEY, id);
    } catch (e) {
      /* storage unavailable */
    }
    this._s.sel = null;
    this._syncSelInputs();
    this._resetConfirm();
    this._setMsg("");
    const sc = this._hass.states[id]?.attributes?.state_class;
    if (sc === "total" || sc === "total_increasing") this._setMsg(this._t("sumWarn"), "warn");
    this._load();
  }

  _setView(start, end) {
    this._s.view = { start, end };
    this._syncViewInputs();
    this._load();
  }

  _syncViewInputs() {
    const v = this._s.view;
    this.$.vfrom.value = v ? toLocalInput(v.start) : "";
    this.$.vto.value = v ? toLocalInput(v.end) : "";
  }

  _syncSelInputs() {
    const s = this._s.sel;
    this.$.sfrom.value = s ? toLocalInput(s.start) : "";
    this.$.sto.value = s ? toLocalInput(s.end) : "";
  }

  _afterSelChange(syncInputs = true) {
    if (syncInputs) this._syncSelInputs();
    this.$.zoomsel.disabled = !this._s.sel;
    this._resetConfirm();
    this._draw();
  }

  _unit() {
    return this._hass.states[this._s.entityId]?.attributes?.unit_of_measurement || "";
  }

  // ---------------------------------------------------------------- data

  async _load() {
    const s = this._s;
    if (!s.entityId || !s.view) {
      this._draw();
      return;
    }
    const seq = ++this._loadSeq;
    s.loading = true;
    this._draw();
    const { start, end } = s.view;
    const span = end - start;
    let period = span <= 3 * DAY && start > Date.now() - SHORT_TERM_DAYS * DAY ? "5minute" : span <= 400 * DAY ? "hour" : "day";
    try {
      const fetchStats = (p) =>
        this._hass.callWS({
          type: "recorder/statistics_during_period",
          start_time: new Date(start).toISOString(),
          end_time: new Date(end).toISOString(),
          statistic_ids: [s.entityId],
          period: p,
          types: ["mean", "min", "max"],
        });
      const histP =
        span <= HISTORY_MAX_SPAN && !s.entityId.includes(":")
          ? this._hass
              .callWS({
                type: "history/history_during_period",
                start_time: new Date(start).toISOString(),
                end_time: new Date(end).toISOString(),
                entity_ids: [s.entityId],
                minimal_response: true,
                no_attributes: true,
                significant_changes_only: false,
              })
              .catch(() => ({}))
          : Promise.resolve({});
      let res = await fetchStats(period);
      let rows = res?.[s.entityId] || [];
      if (!rows.length && period === "5minute") {
        period = "hour";
        res = await fetchStats(period);
        rows = res?.[s.entityId] || [];
      }
      const hist = await histP;
      if (seq !== this._loadSeq) return;
      const pm = PERIOD_MS[period];
      s.stats = rows
        .map((r) => {
          const t = toMs(r.start);
          return { t, t2: r.end !== undefined ? toMs(r.end) : t + pm, mean: num(r.mean), min: num(r.min), max: num(r.max) };
        })
        .filter((r) => r.mean !== null || r.min !== null || r.max !== null)
        .sort((a, b) => a.t - b.t);
      s.states = (hist?.[s.entityId] || [])
        .map((p) => ({ t: toMs(p.lu ?? p.last_updated ?? p.lc ?? p.last_changed), v: num(p.s ?? p.state) }))
        .filter((p) => p.v !== null && p.t >= start && p.t <= end);
      s.period = period;
    } catch (e) {
      if (seq !== this._loadSeq) return;
      s.stats = [];
      s.states = [];
      this._setMsg(e?.message || String(e), "error");
    } finally {
      if (seq === this._loadSeq) {
        s.loading = false;
        this.$.resinfo.textContent = s.stats.length ? this._t(`res.${s.period}`) : "";
        this._draw();
      }
    }
  }

  // ---------------------------------------------------------------- chart

  _colors() {
    const cs = getComputedStyle(this);
    const v = (name, fb) => cs.getPropertyValue(name).trim() || fb;
    return {
      primary: v("--primary-color", "#03a9f4"),
      states: v("--accent-color", "#ff9800"),
      error: v("--error-color", "#db4437"),
      text: v("--secondary-text-color", "#727272"),
      grid: v("--divider-color", "rgba(0,0,0,.12)"),
      card: v("--card-background-color", "#fff"),
      primaryText: v("--primary-text-color", "#212121"),
      restore: v("--success-color", "#43a047"),
    };
  }

  _renderLegend() {
    const c = this._colors();
    const item = (style, label) => `<span><i class="sw" style="${style}"></i>${label}</span>`;
    this.$.legend.innerHTML =
      item(`background:${c.primary}`, this._t("legMean")) +
      item(`background:${c.primary};opacity:.25`, this._t("legBand")) +
      item(`background:${c.states}`, this._t("legStates")) +
      item(`background:${c.error};opacity:.22`, this._t("legSel")) +
      item(`background:${c.error};border-radius:50%;width:10px`, this._t("legDel")) +
      (this._s.restorePreview ? item(`background:${c.restore}`, this._t("legRestore")) : "");
  }

  _isOutlier(lo, hi) {
    const { above, below } = this._s;
    return (above !== null && hi !== null && hi > above) || (below !== null && lo !== null && lo < below);
  }

  _draw() {
    if (!this.$) return;
    const s = this._s;
    const box = this.$.chartBox;
    const c = this.$.canvas;
    const w = Math.max(box.clientWidth, 200);
    const h = CHART_H;
    const dpr = window.devicePixelRatio || 1;
    if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
      c.width = Math.round(w * dpr);
      c.height = Math.round(h * dpr);
      c.style.width = `${w}px`;
      c.style.height = `${h}px`;
    }
    const g = c.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    const col = this._colors();
    const ov = this.$.overlay;

    if (!s.entityId) {
      ov.textContent = this._t("pickSensor");
      this._scale = null;
      return;
    }
    if (s.loading) {
      ov.textContent = this._t("loading");
      return;
    }

    let lo = Infinity;
    let hi = -Infinity;
    const take = (v) => {
      if (v !== null && Number.isFinite(v)) {
        if (v < lo) lo = v;
        if (v > hi) hi = v;
      }
    };
    for (const r of s.stats) {
      take(r.min);
      take(r.max);
      take(r.mean);
    }
    for (const p of s.states) take(p.v);
    const rp = this._previewRows();
    for (const r of rp.rows) {
      take(r.min);
      take(r.max);
      take(r.mean);
    }
    for (const p of rp.states) take(p.v);
    if (!Number.isFinite(lo)) {
      ov.textContent = this._t("noData");
      this._scale = null;
      return;
    }
    ov.textContent = "";
    take(s.above);
    take(s.below);
    if (hi === lo) {
      hi += 1;
      lo -= 1;
    }
    const step = niceStep((hi - lo) / 5);
    lo = Math.floor(lo / step) * step;
    hi = Math.ceil(hi / step) * step;

    g.font = "12px Roboto, Noto, sans-serif";
    let labelW = 0;
    for (let v = lo; v <= hi + step / 2; v += step) labelW = Math.max(labelW, g.measureText(this._fmt(v)).width);
    const x0 = Math.ceil(labelW) + 14;
    const x1 = w - 10;
    const y0 = 10;
    const y1 = h - 26;
    const { start: t0, end: t1 } = s.view;
    const X = (t) => x0 + ((t - t0) / (t1 - t0)) * (x1 - x0);
    const Y = (v) => y1 - ((v - lo) / (hi - lo)) * (y1 - y0);
    this._scale = { x0, x1, y0, y1, t0, t1, X, Y, invX: (x) => t0 + ((x - x0) / (x1 - x0)) * (t1 - t0) };

    // grid and y labels
    g.lineWidth = 1;
    g.textBaseline = "middle";
    g.textAlign = "right";
    for (let v = lo; v <= hi + step / 2; v += step) {
      const y = Math.round(Y(v)) + 0.5;
      g.strokeStyle = col.grid;
      g.beginPath();
      g.moveTo(x0, y);
      g.lineTo(x1, y);
      g.stroke();
      g.fillStyle = col.text;
      g.fillText(this._fmt(v), x0 - 6, y);
    }
    this._drawXAxis(g, col, X, x0, x1, y1, t0, t1);

    g.save();
    g.beginPath();
    g.rect(x0, y0 - 2, x1 - x0, y1 - y0 + 4);
    g.clip();

    // thresholds: shaded zones and dashed lines
    for (const [th, zoneTo] of [
      [s.above, y0],
      [s.below, y1],
    ]) {
      if (th === null) continue;
      const y = Y(th);
      g.globalAlpha = 0.06;
      g.fillStyle = col.error;
      g.fillRect(x0, Math.min(y, zoneTo), x1 - x0, Math.abs(zoneTo - y));
      g.globalAlpha = 0.9;
      g.strokeStyle = col.error;
      g.setLineDash([6, 4]);
      g.beginPath();
      g.moveTo(x0, y);
      g.lineTo(x1, y);
      g.stroke();
      g.setLineDash([]);
      g.globalAlpha = 1;
    }

    // selection
    if (s.sel) {
      const a = Math.max(X(s.sel.start), x0);
      const b = Math.min(X(s.sel.end), x1);
      if (b > a) {
        g.globalAlpha = 0.14;
        g.fillStyle = col.error;
        g.fillRect(a, y0, b - a, y1 - y0);
        g.globalAlpha = 0.8;
        g.strokeStyle = col.error;
        g.beginPath();
        g.moveTo(a, y0);
        g.lineTo(a, y1);
        g.moveTo(b, y0);
        g.lineTo(b, y1);
        g.stroke();
        g.globalAlpha = 1;
      }
    }

    // statistics: min–max band + mean line, broken at gaps
    const pm = PERIOD_MS[s.period];
    const segments = [];
    let cur = [];
    for (const r of s.stats) {
      if (cur.length && r.t - cur[cur.length - 1].t2 > pm * 0.5) {
        segments.push(cur);
        cur = [];
      }
      cur.push(r);
    }
    if (cur.length) segments.push(cur);
    const mid = (r) => (r.t + r.t2) / 2;

    g.fillStyle = col.primary;
    g.globalAlpha = 0.22;
    for (const seg of segments) {
      const pts = seg.filter((r) => r.min !== null && r.max !== null);
      if (!pts.length) continue;
      g.beginPath();
      if (pts.length === 1) {
        const r = pts[0];
        g.rect(X(r.t), Y(r.max), Math.max(X(r.t2) - X(r.t), 2), Math.max(Y(r.min) - Y(r.max), 1));
      } else {
        pts.forEach((r, i) => (i ? g.lineTo(X(mid(r)), Y(r.max)) : g.moveTo(X(mid(r)), Y(r.max))));
        for (let i = pts.length - 1; i >= 0; i--) g.lineTo(X(mid(pts[i])), Y(pts[i].min));
        g.closePath();
      }
      g.fill();
    }
    g.globalAlpha = 1;

    g.strokeStyle = col.primary;
    g.lineWidth = 1.6;
    g.lineJoin = "round";
    for (const seg of segments) {
      const pts = seg.filter((r) => r.mean !== null);
      if (!pts.length) continue;
      g.beginPath();
      pts.forEach((r, i) => (i ? g.lineTo(X(mid(r)), Y(r.mean)) : g.moveTo(X(mid(r)), Y(r.mean))));
      if (pts.length === 1) g.lineTo(X(mid(pts[0])) + 1, Y(pts[0].mean));
      g.stroke();
    }

    // raw state history (step line)
    if (s.states.length) {
      g.strokeStyle = col.states;
      g.lineWidth = 1.1;
      g.globalAlpha = 0.9;
      g.beginPath();
      s.states.forEach((p, i) => {
        const x = X(p.t);
        const y = Y(p.v);
        if (i) g.lineTo(x, Y(s.states[i - 1].v));
        i ? g.lineTo(x, y) : g.moveTo(x, y);
      });
      g.stroke();
      g.globalAlpha = 1;
    }

    // values that would be deleted by the thresholds
    if (s.above !== null || s.below !== null) {
      const inSel = (a, b) => !s.sel || (b > s.sel.start && a < s.sel.end);
      const dot = (x, y, strong) => {
        g.globalAlpha = strong ? 1 : 0.3;
        g.beginPath();
        g.arc(x, y, strong ? 3.5 : 2.5, 0, Math.PI * 2);
        g.fill();
      };
      g.fillStyle = col.error;
      for (const r of s.stats) {
        const rhi = r.max ?? r.mean;
        const rlo = r.min ?? r.mean;
        if (!this._isOutlier(rlo, rhi)) continue;
        const strong = inSel(r.t, r.t2);
        if (s.above !== null && rhi !== null && rhi > s.above) dot(X(mid(r)), Y(rhi), strong);
        if (s.below !== null && rlo !== null && rlo < s.below) dot(X(mid(r)), Y(rlo), strong);
      }
      for (const p of s.states) if (this._isOutlier(p.v, p.v)) dot(X(p.t), Y(p.v), inSel(p.t, p.t + 1));
      g.globalAlpha = 1;
    }

    // restore preview: values stored in the backup, in green
    if (s.restorePreview) {
      const rpv = s.restorePreview;
      g.globalAlpha = 0.07;
      g.fillStyle = col.restore;
      g.fillRect(X(rpv.start), y0, X(rpv.end) - X(rpv.start), y1 - y0);
      const segs = [];
      let part = [];
      for (const r of rp.rows) {
        if (part.length && r.t > part[part.length - 1].t2 + 1) {
          segs.push(part);
          part = [];
        }
        part.push(r);
      }
      if (part.length) segs.push(part);
      g.globalAlpha = 0.3;
      for (const seg of segs) {
        const pts = seg.filter((r) => r.min !== null && r.max !== null);
        if (!pts.length) continue;
        g.beginPath();
        pts.forEach((r, i) => (i ? g.lineTo(X(mid(r)), Y(r.max)) : g.moveTo(X(mid(r)), Y(r.max))));
        for (let i = pts.length - 1; i >= 0; i--) g.lineTo(X(mid(pts[i])), Y(pts[i].min));
        g.closePath();
        g.fill();
      }
      g.globalAlpha = 1;
      g.strokeStyle = col.restore;
      g.lineWidth = 2;
      for (const seg of segs) {
        const pts = seg.filter((r) => r.mean !== null);
        if (!pts.length) continue;
        g.beginPath();
        pts.forEach((r, i) => (i ? g.lineTo(X(mid(r)), Y(r.mean)) : g.moveTo(X(mid(r)), Y(r.mean))));
        if (pts.length === 1) g.lineTo(X(mid(pts[0])) + 2, Y(pts[0].mean));
        g.stroke();
      }
      for (const p of rp.states) {
        g.beginPath();
        g.arc(X(p.t), Y(p.v), 2.5, 0, Math.PI * 2);
        g.fill();
      }
    }
    g.restore();

    this._drawHover(g, col);
  }

  _drawXAxis(g, col, X, x0, x1, y1, t0, t1) {
    const span = t1 - t0;
    const maxTicks = Math.max(2, Math.floor((x1 - x0) / 90));
    const steps = [5 * 60e3, 15 * 60e3, 30 * 60e3, HOUR, 2 * HOUR, 3 * HOUR, 6 * HOUR, 12 * HOUR,
      DAY, 2 * DAY, 3 * DAY, 4 * DAY, 7 * DAY, 14 * DAY, 30 * DAY, 91 * DAY, 182 * DAY, 365 * DAY];
    const step = steps.find((st) => span / st <= maxTicks) || 365 * DAY;
    const ticks = [];
    if (step < DAY) {
      const d = new Date(t0);
      d.setHours(0, 0, 0, 0);
      for (let t = d.getTime(); t <= t1; t += step) if (t >= t0) ticks.push(t);
    } else if (step < 30 * DAY) {
      const n = Math.round(step / DAY);
      const d = new Date(t0);
      d.setHours(0, 0, 0, 0);
      while (d.getTime() < t0) d.setDate(d.getDate() + 1);
      for (; d.getTime() <= t1; d.setDate(d.getDate() + n)) ticks.push(d.getTime());
    } else {
      const n = Math.round(step / (30 * DAY));
      const d = new Date(t0);
      d.setHours(0, 0, 0, 0);
      d.setDate(1);
      while (d.getTime() < t0) d.setMonth(d.getMonth() + 1);
      for (; d.getTime() <= t1; d.setMonth(d.getMonth() + n)) ticks.push(d.getTime());
    }
    g.textAlign = "center";
    g.textBaseline = "top";
    g.fillStyle = col.text;
    g.strokeStyle = col.grid;
    for (const t of ticks) {
      const x = Math.round(X(t)) + 0.5;
      const d = new Date(t);
      const midnight = d.getHours() === 0 && d.getMinutes() === 0;
      let label;
      if (step < DAY && !midnight) label = this._fmtTime(t, { hour: "2-digit", minute: "2-digit" });
      else if (step >= 30 * DAY) label = this._fmtTime(t, { month: "short", year: "numeric" });
      else label = this._fmtTime(t, { day: "numeric", month: "numeric" });
      g.globalAlpha = midnight && step < DAY ? 0.9 : 0.45;
      g.beginPath();
      g.moveTo(x, 10);
      g.lineTo(x, y1);
      g.stroke();
      g.globalAlpha = 1;
      const half = g.measureText(label).width / 2;
      g.fillText(label, Math.min(Math.max(x, half + 2), x1 + 8 - half), y1 + 6);
    }
  }

  _drawHover(g, col) {
    const sc = this._scale;
    const hv = this._hover;
    const s = this._s;
    if (!sc || !hv || this._drag || !s.stats.length) return;
    // nearest statistics row
    let best = null;
    let bestD = Infinity;
    for (const r of s.stats) {
      const d = Math.abs((r.t + r.t2) / 2 - hv.t);
      if (d < bestD) {
        bestD = d;
        best = r;
      }
    }
    if (!best) return;
    const x = sc.X((best.t + best.t2) / 2);
    if (x < sc.x0 || x > sc.x1) return;
    g.strokeStyle = col.text;
    g.globalAlpha = 0.6;
    g.beginPath();
    g.moveTo(Math.round(x) + 0.5, sc.y0);
    g.lineTo(Math.round(x) + 0.5, sc.y1);
    g.stroke();
    g.globalAlpha = 1;

    const unit = this._unit();
    const u = unit ? ` ${unit}` : "";
    const timeOpts = s.period === "day"
      ? { day: "numeric", month: "numeric", year: "numeric" }
      : { day: "numeric", month: "numeric", hour: "2-digit", minute: "2-digit" };
    const lines = [
      this._fmtTime(best.t, timeOpts),
      `${this._t("mean")} ${this._fmt(best.mean)}${u}`,
      `min ${this._fmt(best.min)}${u} · max ${this._fmt(best.max)}${u}`,
    ];
    g.font = "12px Roboto, Noto, sans-serif";
    const tw = Math.max(...lines.map((l) => g.measureText(l).width)) + 16;
    const th = lines.length * 17 + 10;
    let bx = x + 12;
    if (bx + tw > sc.x1) bx = x - 12 - tw;
    const by = sc.y0 + 6;
    g.fillStyle = col.card;
    g.strokeStyle = col.grid;
    g.globalAlpha = 0.96;
    g.beginPath();
    if (g.roundRect) g.roundRect(bx, by, tw, th, 6);
    else g.rect(bx, by, tw, th);
    g.fill();
    g.stroke();
    g.globalAlpha = 1;
    g.fillStyle = col.primaryText;
    g.textAlign = "left";
    g.textBaseline = "top";
    lines.forEach((l, i) => g.fillText(l, bx + 8, by + 6 + i * 17));
  }

  _bindChart() {
    const c = this.$.canvas;
    const pos = (e) => {
      const r = c.getBoundingClientRect();
      return e.clientX - r.left;
    };
    const clampT = (x) => {
      const sc = this._scale;
      return sc.invX(Math.min(Math.max(x, sc.x0), sc.x1));
    };
    c.addEventListener("pointerdown", (e) => {
      if (!this._scale || e.button !== 0) return;
      const x = pos(e);
      if (x < this._scale.x0 - 4) return;
      c.setPointerCapture(e.pointerId);
      this._drag = { x, t: clampT(x) };
    });
    c.addEventListener("pointermove", (e) => {
      if (!this._scale) return;
      const x = pos(e);
      if (this._drag) {
        if (Math.abs(x - this._drag.x) < 4) return;
        const t = clampT(x);
        const a = Math.min(t, this._drag.t);
        const b = Math.max(t, this._drag.t);
        // round to whole minutes, like the datetime inputs
        this._s.sel = { start: Math.floor(a / 60e3) * 60e3, end: Math.ceil(b / 60e3) * 60e3 };
        this._afterSelChange(true);
      } else {
        this._hover = { t: clampT(x) };
        this._draw();
      }
    });
    const end = () => {
      if (this._drag) {
        this._drag = null;
        this._draw();
      }
    };
    c.addEventListener("pointerup", end);
    c.addEventListener("pointercancel", end);
    c.addEventListener("pointerleave", () => {
      if (!this._drag) {
        this._hover = null;
        this._draw();
      }
    });
    c.addEventListener("dblclick", () => {
      this._s.sel = null;
      this._afterSelChange(true);
    });
  }

  // ---------------------------------------------------------------- actions

  _resetConfirm() {
    if (this._s.confirm) {
      this._s.confirm = false;
      this._renderActions();
    }
  }

  // Rows of the restore preview matching the chart resolution (5-minute rows when the
  // chart shows 5-minute statistics, otherwise hourly ones).
  _previewRows() {
    const rpv = this._s.restorePreview;
    if (!rpv || rpv.id !== this._s.entityId) return { rows: [], states: [] };
    const rows = this._s.period === "5minute" && rpv.sts.length ? rpv.sts : rpv.lts.length ? rpv.lts : rpv.sts;
    return { rows, states: rpv.states };
  }

  _showRestorePreview(chart) {
    const s = this._s;
    const ids = chart?.ids || [];
    const id = ids.includes(s.entityId) ? s.entityId : ids[0];
    const d = chart?.data?.[id];
    if (!id || !d) return false;
    const rows = (list, sec) =>
      list.map((r) => {
        const t = toMs(r.start);
        const mean = r.mean ?? r.state ?? null;
        return { t, t2: t + sec * 1000, mean, min: r.min ?? null, max: r.max ?? null };
      });
    const start = Date.parse(chart.start_time);
    const end = Date.parse(chart.end_time);
    const pad = Math.max((end - start) * 0.5, 6 * HOUR);
    // a red deletion range over the green values would only confuse
    s.sel = null;
    this._syncSelInputs();
    this._resetConfirm();
    s.view = { start: start - pad, end: Math.min(end + pad, Math.ceil(Date.now() / HOUR) * HOUR) };
    this._syncViewInputs();
    if (id !== s.entityId) {
      this.$.entity.value = id;
      this._pickEntity(id); // loads the chart for the new view
      if (s.entityId !== id) return false; // entity no longer exists
    } else {
      this._load();
    }
    s.restorePreview = {
      id,
      start,
      end,
      lts: rows(d.statistics || [], 3600),
      sts: rows(d.statistics_short_term || [], 300),
      states: (d.states || []).map((p) => ({ t: toMs(p.t), v: p.v })),
    };
    this._renderLegend();
    this._draw();
    this.$.chartBox.scrollIntoView({ behavior: "smooth", block: "center" });
    return true;
  }

  _clearRestorePreview() {
    if (!this._s.restorePreview) return;
    this._s.restorePreview = null;
    this._renderLegend();
    this._draw();
  }

  _renderActions() {
    const s = this._s;
    const a = this.$.actions;
    a.replaceChildren();
    const btn = (label, cls, fn, disabled = false) => {
      const b = document.createElement("button");
      b.textContent = label;
      if (cls) b.className = cls;
      b.disabled = disabled || s.busy;
      b.addEventListener("click", fn);
      a.appendChild(b);
      return b;
    };
    if (s.confirm) {
      const q = document.createElement("span");
      q.className = "confirmq";
      q.textContent = this._t("confirmQ");
      a.appendChild(q);
      btn(this._t("yes"), "danger", () => this._run(false));
      btn(this._t("no"), "", () => {
        s.confirm = false;
        this._renderActions();
      });
    } else {
      btn(this._t("preview"), "", () => this._run(true));
      btn(this._t("delete"), "danger", () => {
        if (!this._checkReady()) return;
        s.confirm = true;
        this._renderActions();
      });
    }
  }

  _checkReady() {
    const s = this._s;
    if (!s.entityId) {
      this._setMsg(this._t("pickSensor"), "warn");
      return false;
    }
    if (!s.sel) {
      this._setMsg(this._t("needSel"), "warn");
      return false;
    }
    if (s.above !== null && s.below !== null && s.below >= s.above) {
      this._setMsg(this._t("thrInverted"), "warn");
      return false;
    }
    return true;
  }

  async _run(dryRun) {
    const s = this._s;
    if (!this._checkReady()) return;
    const msg = {
      type: "stats_cleaner/run",
      statistic_id: s.entityId,
      start_time: new Date(s.sel.start).toISOString(),
      end_time: new Date(s.sel.end).toISOString(),
      include_statistics: s.incStats,
      include_states: s.incStates,
      dry_run: dryRun,
    };
    if (s.above !== null) msg.delete_above = s.above;
    if (s.below !== null) msg.delete_below = s.below;
    this._clearRestorePreview();
    s.busy = true;
    s.confirm = false;
    this._renderActions();
    try {
      const res = await this._hass.callWS(msg);
      const r = res?.[s.entityId] || {};
      this._showResult(r, dryRun);
      if (!dryRun) {
        this._loadBackups();
        await this._load();
      }
    } catch (e) {
      this._setMsg(e?.code === "sum_statistic" ? this._t("sumWarn") : e?.message || String(e), "error");
    } finally {
      s.busy = false;
      this._renderActions();
    }
  }

  _showResult(r, dryRun) {
    const n = (v) => (typeof v === "number" ? this._fmt(v, 0) : "–");
    const total = ["statistics", "statistics_short_term", "states"]
      .map((k) => (typeof r[k] === "number" ? r[k] : 0))
      .reduce((a, b) => a + b, 0);
    const unit = this._unit();
    const u = unit ? ` ${unit}` : "";
    const el = document.createElement("div");
    const head = document.createElement("div");
    head.style.fontWeight = "500";
    head.textContent = dryRun && total === 0 ? this._t("nothing") : dryRun ? this._t("toDelete") : this._t("deleted");
    el.appendChild(head);
    const table = document.createElement("table");
    for (const [k, label] of [
      ["statistics", this._t("lts")],
      ["statistics_short_term", this._t("sts")],
      ["states", this._t("hist")],
    ]) {
      const tr = document.createElement("tr");
      const a = document.createElement("td");
      a.textContent = label;
      const b = document.createElement("td");
      b.className = "n";
      b.textContent = n(r[k]);
      tr.append(a, b);
      table.appendChild(tr);
    }
    el.appendChild(table);
    if (dryRun && (r.range_min != null || r.range_max != null)) {
      const p = document.createElement("div");
      p.style.marginTop = "6px";
      p.textContent = this._t("rangeVals", { min: this._fmt(r.range_min) + u, max: this._fmt(r.range_max) + u });
      el.appendChild(p);
    }
    if (!dryRun && r.backup) {
      const p = document.createElement("div");
      p.style.marginTop = "6px";
      p.textContent = this._t("backupSaved", { name: r.backup });
      el.appendChild(p);
    }
    this._setMsg(el, dryRun ? (total ? "info" : "warn") : "ok");
  }

  // ---------------------------------------------------------------- backups

  async _loadBackups() {
    try {
      const r = await this._hass.callWS({ type: "stats_cleaner/backups" });
      this._s.backups = r?.backups || [];
      if (r?.retention_days) this._s.retention = r.retention_days;
    } catch (e) {
      this._s.backups = [];
      this._setMsg(e?.message || String(e), "error", this.$.bmsg);
    }
    this._renderBackups();
  }

  _renderBackups() {
    const s = this._s;
    this.$.bhint.textContent = this._t("bHint", { days: s.retention });
    this.$.intro.textContent = this._t("intro", { days: s.retention });
    const box = this.$.blist;
    box.replaceChildren();
    if (!s.backups.length) {
      const p = document.createElement("p");
      p.className = "hint";
      p.textContent = this._t("bNone");
      box.appendChild(p);
      return;
    }
    const dt = { dateStyle: "short", timeStyle: "short" };
    const table = document.createElement("table");
    const head = document.createElement("tr");
    for (const k of ["bCreated", "bSensors", "bPeriod", "bRows", ""]) {
      const th = document.createElement("th");
      th.textContent = k ? this._t(k) : "";
      if (k === "bRows") th.style.textAlign = "right";
      head.appendChild(th);
    }
    table.appendChild(head);
    for (const b of s.backups) {
      const tr = document.createElement("tr");
      tr.dataset.name = b.name;
      const cell = (text, cls) => {
        const td = document.createElement("td");
        if (cls) td.className = cls;
        td.textContent = text;
        td.title = b.name;
        tr.appendChild(td);
        return td;
      };
      const rows = Object.values(b.counts || {})
        .flatMap((c) => ["statistics", "statistics_short_term", "states"].map((k) => c[k] || 0))
        .reduce((x, y) => x + y, 0);
      cell(b.created ? this._fmtTime(Date.parse(b.created), dt) : "–");
      cell((b.ids || []).map((id) => this._hass.states[id]?.attributes?.friendly_name || id).join(", "));
      cell(
        b.start_time && b.end_time
          ? `${this._fmtTime(Date.parse(b.start_time), dt)} – ${this._fmtTime(Date.parse(b.end_time), dt)}`
          : "–",
      );
      cell(this._fmt(rows, 0), "n");
      const act = cell("", "act");
      const btn = (label, cls, fn) => {
        const x = document.createElement("button");
        x.textContent = label;
        if (cls) x.className = cls;
        x.disabled = s.bBusy;
        x.addEventListener("click", fn);
        act.appendChild(x);
      };
      if (s.bConfirm === b.name) {
        const q = document.createElement("span");
        q.className = "confirmq";
        q.textContent = this._t("bRestoreQ");
        act.appendChild(q);
        btn(this._t("bYes"), "primary", () => this._restore(b, false));
        btn(this._t("no"), "", () => {
          s.bConfirm = null;
          this._renderBackups();
        });
      } else {
        btn(this._t("bPreview"), "", () => this._restore(b, true));
        btn(this._t("bRestore"), "primary", () => {
          s.bConfirm = b.name;
          this._renderBackups();
        });
      }
      table.appendChild(tr);
    }
    box.appendChild(table);
  }

  async _restore(b, dryRun) {
    const s = this._s;
    s.bBusy = true;
    s.bConfirm = null;
    this._renderBackups();
    try {
      const [res, chart] = await Promise.all([
        this._hass.callWS({ type: "stats_cleaner/restore", backup: b.name, dry_run: dryRun }),
        dryRun
          ? this._hass.callWS({ type: "stats_cleaner/backup_data", backup: b.name }).catch(() => null)
          : Promise.resolve(null),
      ]);
      const el = document.createElement("div");
      const head = document.createElement("div");
      head.style.fontWeight = "500";
      head.textContent = `${dryRun ? this._t("bToRestore") : this._t("bRestored")} – ${b.name}`;
      el.appendChild(head);
      const table = document.createElement("table");
      const v = (x) => (typeof x === "number" ? this._fmt(x, 0) : x ?? "–");
      for (const [id, r] of Object.entries(res || {})) {
        const name = this._hass.states[id]?.attributes?.friendly_name || id;
        for (const [k, label] of [
          ["statistics", this._t("lts")],
          ["statistics_short_term", this._t("sts")],
          ["states", this._t("hist")],
          ["conflicts", this._t("bConflicts")],
        ]) {
          if (r[k] === undefined || (k === "conflicts" && !r[k])) continue;
          const tr = document.createElement("tr");
          const a = document.createElement("td");
          a.textContent = `${name}: ${label}`;
          const c = document.createElement("td");
          c.className = "n";
          c.textContent = v(r[k]);
          tr.append(a, c);
          table.appendChild(tr);
        }
      }
      el.appendChild(table);
      if (dryRun && this._showRestorePreview(chart)) {
        const p = document.createElement("div");
        p.style.marginTop = "6px";
        p.textContent = this._t("bChartNote");
        el.appendChild(p);
      }
      this._setMsg(el, dryRun ? "info" : "ok", this.$.bmsg);
      if (!dryRun) {
        this._clearRestorePreview();
        this._setMsg(""); // the "Deleted" message above is no longer true
        if ((b.ids || []).includes(s.entityId)) await this._load();
      }
    } catch (e) {
      this._setMsg(e?.message || String(e), "error", this.$.bmsg);
    } finally {
      s.bBusy = false;
      this._renderBackups();
    }
  }

  _setMsg(content, kind = "info", target = null) {
    const m = target || this.$.msg;
    if (!content) {
      m.className = "msg";
      m.replaceChildren();
      return;
    }
    m.className = `msg show ${kind}`;
    if (typeof content === "string") m.textContent = content;
    else m.replaceChildren(content);
  }
}

if (!customElements.get("stats-cleaner-panel")) {
  customElements.define("stats-cleaner-panel", StatsCleanerPanel);
}
