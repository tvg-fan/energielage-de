/* Energielage Deutschland: Dashboard-Karte
 * Eine Karte, sieben Ansichten: start, energiemix, handel, dunkelflaute, statistik, methodik, quellen.
 * Daten: energy-charts.info (Fraunhofer ISE) und SMARD.de (Bundesnetzagentur), CC BY 4.0, über die Integration energielage_de. */
(() => {
  "use strict";
  const D = "energielage_de";
  const TZ = "Europe/Berlin";
  /* Reihenfolge = Stapelreihenfolge; Farben für Hell und Dunkel auf Farbsehschwächen geprüft. */
  const ORDER = ["gas", "hard_coal", "lignite", "hydro", "wind_onshore", "biomass", "wind_offshore", "solar", "nuclear", "storage", "other", "unknown"];
  const GREEN = new Set(["hydro", "wind_onshore", "biomass", "wind_offshore", "solar"]);
  const LEVEL = { 0: ["keine Daten", "–"], 1: ["unauffällig", "✓"], 2: ["angespannt", "!"], 3: ["Dunkelflaute", "✕"] };
  const MONTHS = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];
  const KIND = { day: "Tag", week: "Woche", month: "Monat", year: "Jahr" };

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const nf = (d) => new Intl.NumberFormat("de-DE", { minimumFractionDigits: d, maximumFractionDigits: d });
  const NF = [nf(0), nf(1), nf(2)];
  const num = (v, d = 1) => (v == null || !isFinite(v) ? "–" : NF[d].format(v).replace("-", "−"));
  const gw = (mw) => `${num(mw / 1000)} GW`;
  const energy = (mwh) => {
    if (mwh == null) return "–";
    const a = Math.abs(mwh);
    return a >= 1e7 ? `${num(mwh / 1e6)} TWh` : a >= 1e5 ? `${num(mwh / 1e3, 0)} GWh` : `${num(mwh / 1e3)} GWh`;
  };
  const pct = (v) => num(v, Number.isInteger(v) ? 0 : 1);
  const sum = (o) => Object.values(o || {}).reduce((a, b) => a + b, 0);
  const dt = (ts, o) => new Intl.DateTimeFormat("de-DE", { timeZone: TZ, ...o }).format(new Date(ts * 1000));
  const hm = (ts) => dt(ts, { hour: "2-digit", minute: "2-digit" });
  const dm = (ts) => dt(ts, { day: "numeric", month: "short" });
  const full = (ts) => `${dt(ts, { weekday: "short", day: "numeric", month: "short", year: "numeric" })}, ${hm(ts)}`;
  const isoDate = (d) => `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;
  const parse = (s) => new Date(`${s}T00:00:00Z`);
  const today = () => new Intl.DateTimeFormat("sv-SE", { timeZone: TZ }).format(new Date());
  const dayText = (s, o = { weekday: "short", day: "numeric", month: "long", year: "numeric" }) => new Intl.DateTimeFormat("de-DE", { timeZone: "UTC", ...o }).format(parse(s));
  const shift = (s, kind, n) => {
    const d = parse(s);
    if (kind === "day") d.setUTCDate(d.getUTCDate() + n);
    else if (kind === "week") d.setUTCDate(d.getUTCDate() + 7 * n);
    else if (kind === "month") { d.setUTCDate(1); d.setUTCMonth(d.getUTCMonth() + n); }
    else { d.setUTCMonth(0, 1); d.setUTCFullYear(d.getUTCFullYear() + n); }
    return isoDate(d);
  };
  const periodText = (p) => {
    if (p.kind === "day") return dayText(p.first);
    if (p.kind === "week") return `${dayText(p.first, { day: "numeric", month: "short" })} bis ${dayText(p.last, { day: "numeric", month: "short", year: "numeric" })}`;
    if (p.kind === "month") return dayText(p.first, { month: "long", year: "numeric" });
    return p.first.slice(0, 4);
  };
  /* Ohne einen einzigen Messwert ist eine Summe unbekannt, nicht null. */
  const known = (t) => {
    if (!t) return t;
    if (!t.n_gen) t.gen_total = null;
    if (!t.n_load) { t.load = null; t.residual = null; }
    if (!t.n_flow) { t.import = null; t.export = null; t.net = null; }
    return t;
  };
  const net = (mw) => (mw == null ? "Saldo" : mw >= 0 ? "Netto-Import" : "Netto-Export");

  const CSS = `
:host{display:block;font-family:'Plus Jakarta Sans',system-ui,sans-serif}
*{box-sizing:border-box;min-width:0}
.f{min-height:var(--h,100vh);padding:18px 24px 14px;color:var(--ink);background:var(--sky);display:flex;flex-direction:column;gap:14px;font-size:15px;line-height:1.35}
.f.day{--sky:linear-gradient(155deg,#e3f1ff 0%,#a9d2f5 50%,#6c9fe0 100%);--ink:#0f1d36;--dim:#3b4a66;--tile:#f3f7fc;--soft:#e2ebf6;--line:#c9d6e6;--hot:#0f1d36;--hotink:#fff;
--gas:#f47230;--hard_coal:#d95a97;--lignite:#a8472c;--hydro:#00b894;--wind_onshore:#257de0;--biomass:#008a17;--wind_offshore:#6a4ce2;--solar:#f2a600;--nuclear:#6f7787;--storage:#939bab;--other:#b3bac7;--unknown:#d2d8e2;
--l0:transparent;--l1:#cfe0f3;--l2:#fab219;--l3:#c93434;--l3i:#fff;--imp:#257de0;--exp:#d9622b}
.f.night{--sky:linear-gradient(155deg,#26305a 0%,#232450 50%,#0c1124 100%);--ink:#f3f5ff;--dim:#b9c1dc;--tile:#1b2138;--soft:#272f4c;--line:#3a4364;--hot:#f3f5ff;--hotink:#1b2138;
--gas:#e76624;--hard_coal:#d65f9b;--lignite:#a9502f;--hydro:#00a888;--wind_onshore:#338ced;--biomass:#0aac23;--wind_offshore:#9887ef;--solar:#d28e05;--nuclear:#8d95a8;--storage:#6f778c;--other:#565e75;--unknown:#40475d;
--l0:transparent;--l1:#33405f;--l2:#fab219;--l3:#e05252;--l3i:#fff;--imp:#338ced;--exp:#e76624}
button{font:inherit;color:inherit;background:none;border:0;cursor:pointer;-webkit-tap-highlight-color:transparent}
button:focus-visible,[tabindex]:focus-visible{outline:3px solid var(--wind_onshore);outline-offset:2px}
.top{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.top h1{margin:0;font-size:26px;font-weight:800;letter-spacing:-.02em}
.top .st{font-size:14px;font-weight:600;color:var(--dim)}
.sp{flex:1}
.btn{min-height:44px;padding:0 16px;border-radius:14px;background:var(--tile);font-weight:700;font-size:15px;display:inline-flex;align-items:center;gap:8px}
.btn[disabled]{opacity:.4;cursor:default}
.note{background:var(--tile);border-radius:14px;padding:10px 16px;font-weight:600;font-size:14px;color:var(--dim)}
.t{background:var(--tile);border-radius:22px;padding:16px 18px;display:flex;flex-direction:column;gap:10px;box-shadow:0 18px 34px -24px rgba(10,20,50,.7)}
.t[data-go]{cursor:pointer}
.t h2{margin:0;font-size:17px;font-weight:800;display:flex;align-items:center;gap:10px;min-height:36px}
.t h2 .r{margin-left:auto;display:flex;align-items:center;gap:8px}
.sm b{white-space:nowrap}.scroll .seg button{padding:0 10px}
.go{font-size:14px;font-weight:700;color:var(--dim);white-space:nowrap;min-height:36px;padding:0 2px}
.grid{flex:1;display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:14px;align-content:stretch}
.c4{grid-column:span 4}.c5{grid-column:span 5}.c6{grid-column:span 6}.c7{grid-column:span 7}.c8{grid-column:span 8}.c12{grid-column:span 12}
.start{grid-template-rows:auto auto;align-content:stretch}
.f.home{padding:12px 24px 10px;gap:10px}.home .grid{gap:12px}.home .t{padding:9px 16px 11px;gap:7px}.home .bars{gap:0 12px}.home .kp>div{padding:6px 11px}.home .kp b{font-size:22px}.home .kp span{display:block;line-height:1.2}.home .mx{gap:4px}.home .sb{height:18px}
.home .t[data-go=energiemix] .lg{flex:1;align-content:space-evenly}
.seg{display:inline-flex;background:var(--soft);border-radius:12px;padding:3px}
.seg button{min-height:36px;padding:0 13px;border-radius:10px;font-weight:700;font-size:14px;color:var(--dim)}
.seg button[aria-pressed=true]{background:var(--hot);color:var(--hotink)}
.kp{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.kp.k4{grid-template-columns:repeat(4,minmax(0,1fr))}
.kp>div{background:var(--soft);border-radius:14px;padding:9px 13px}
.kp b{display:block;font-size:24px;font-weight:800;letter-spacing:-.02em;white-space:nowrap}
.kp span{font-size:13px;font-weight:600;color:var(--dim)}
.sb{display:flex;height:22px;gap:2px}
.sb i{display:block;border-radius:3px;background:var(--c);min-width:2px}
.lg{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:3px 14px;font-size:14px}
.lg div{display:flex;align-items:center;gap:6px;white-space:nowrap}
.lg b{margin-left:auto;font-variant-numeric:tabular-nums}
.dot{width:11px;height:11px;border-radius:4px;background:var(--c);flex:none;display:inline-block}
.bars{display:grid;grid-template-columns:auto minmax(40px,1fr) auto auto;gap:3px 12px;align-items:center;font-size:14px;font-variant-numeric:tabular-nums;flex:1;align-content:space-evenly}
.bars .n{display:flex;align-items:center;gap:7px;white-space:nowrap}
.bars .b{height:12px;border-radius:0 4px 4px 0;background:var(--c);min-width:2px}
.bars .v{text-align:right;white-space:nowrap}.bars .v.s{color:var(--dim)}
.mx{display:grid;gap:5px}.mx .h{white-space:nowrap;display:flex;justify-content:space-between;font-weight:700;font-size:14px;gap:10px}
.mx .h span{color:var(--dim);font-weight:600}
.mx .k{display:flex;flex-wrap:wrap;gap:2px 12px;font-size:13px;color:var(--dim);font-weight:600}
.mx .k span{display:inline-flex;align-items:center;gap:5px;white-space:nowrap}
.lv{display:inline-flex;align-items:center;gap:8px;font-weight:800;font-size:19px}
.lv i{width:26px;height:26px;border-radius:9px;display:grid;place-items:center;font-style:normal;font-size:15px;font-weight:800;background:var(--l1);color:var(--ink)}
.lv.l2 i{background:var(--l2);color:#231a00}.lv.l3 i{background:var(--l3);color:var(--l3i)}
.sm{font-size:14px;color:var(--dim);font-weight:600}
.dk{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:16px;flex:1;align-items:center}
.mini{display:grid;grid-template-columns:repeat(7,28px);gap:3px;font-size:12px;font-weight:700;text-align:center}
.mini em{font-style:normal;color:var(--dim);font-size:11px}
.cell{border-radius:6px;background:var(--l1);display:grid;place-items:center;position:relative;color:var(--ink)}
.mini .cell{height:24px}
.cell.l0{background:none;box-shadow:inset 0 0 0 1px var(--line);color:var(--dim)}.cell.l2{background:var(--l2);color:#231a00}.cell.l3{background:var(--l3);color:var(--l3i)}
.cell.short::after{content:"";position:absolute;right:3px;top:3px;width:6px;height:6px;border-radius:50%;background:var(--l3);box-shadow:0 0 0 1.5px var(--tile)}
.cell.sel{outline:3px solid var(--ink);outline-offset:1px}
.yr{display:grid;grid-template-columns:34px repeat(31,minmax(0,1fr));gap:3px;font-size:12px;font-weight:700;align-items:center}
.yr .cell{height:26px;width:100%;padding:0;font-size:11px}.yr span{color:var(--dim)}
.key{display:flex;flex-wrap:wrap;gap:4px 18px;font-size:13px;font-weight:600;color:var(--dim)}
.key div{display:flex;align-items:center;gap:7px}.key .cell{width:20px;height:18px;font-size:11px}
.src{display:grid;gap:7px;font-size:14px}.src div{display:grid;grid-template-columns:96px minmax(0,1fr);gap:10px}.src span{color:var(--dim);font-weight:700}.src a{color:inherit;font-weight:600}.t.hit{outline:3px solid var(--wind_onshore);outline-offset:-3px}
.scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}
table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}
th{font-size:13px;color:var(--dim);font-weight:700;text-align:right;padding:6px 6px;border-bottom:1px solid var(--line);white-space:nowrap}
td{text-align:right;padding:6px 6px;border-bottom:1px solid var(--line);white-space:nowrap}
th:first-child,td:first-child{text-align:left;padding-left:0}th:last-child,td:last-child{padding-right:0}td .dot{margin-right:7px;vertical-align:-1px}
tr[data-ev],tr[data-land]{cursor:pointer}tr.on td{background:var(--soft)}
.ch{position:relative;width:100%}.ch svg{display:block;width:100%;overflow:visible}
.ch text{fill:var(--dim);font-size:12px;font-weight:600;font-family:inherit}
.tip{position:absolute;pointer-events:none;background:var(--hot);color:var(--hotink);border-radius:10px;padding:8px 11px;font-size:13px;font-weight:600;display:none;z-index:3;white-space:nowrap;line-height:1.4}
.tip .dot{width:9px;height:9px;border-radius:3px;margin-right:6px}
.foot{font-size:12px;font-weight:600;color:var(--dim)}.f.day .foot{color:#13233f}
.foot a,.tx a{color:inherit}
.tx{line-height:1.5}.tx p{margin:0 0 8px}.tx ul{margin:0 0 8px;padding-left:20px}
.nav{display:inline-flex;align-items:center;gap:6px}.nav b{min-width:150px;text-align:center;font-size:15px}
.nav .btn{padding:0 14px;font-size:20px}
.f.sub .btn.back{background:var(--hot);color:var(--hotink)}
@media(max-width:860px){
.f{padding:12px 12px 24px;gap:12px}.home .top h1,.home .top .st{width:100%}.f.home{padding:12px 12px 24px}.home .t{padding:12px 14px 14px;gap:10px}.home .bars{gap:7px 8px}.home .kp b{font-size:18px}.home .top .sp{display:none}.home .top .btn{flex:1;justify-content:center}.top h1{font-size:21px}.top{gap:10px}.sub .top .sp{display:none}.grid{gap:12px}.start{grid-template-rows:none}
.grid>*{grid-column:span 12}.t{padding:14px;border-radius:18px}.kp b{font-size:19px}.kp>div{padding:8px 10px}.kp span{font-size:12px}
.kp.k4{grid-template-columns:repeat(2,minmax(0,1fr))}.dk{grid-template-columns:1fr}.mini{grid-template-columns:repeat(7,minmax(0,1fr))}.mini .cell{height:30px}
.yr{min-width:0;grid-template-columns:28px repeat(16,minmax(0,1fr))}.yr .cell{height:24px;font-size:11px}
.t h2{flex-wrap:wrap}.nav{width:100%}.nav b{flex:1;min-width:0}.lg{grid-template-columns:1fr 1fr;font-size:13px}.seg button{padding:0 11px}.bars{gap:7px 8px}
td,th{padding:6px 3px}table{font-size:13px}th{font-size:12px}td .dot{margin-right:5px}}
`;

  /* ---------- Quellen ---------- */
  const SRC = {
    ec: ["Energy-Charts (Fraunhofer ISE)", "https://www.energy-charts.info/sources.html?c=DE&l=de"],
    api: ["Energy-Charts-API", "https://api.energy-charts.info"],
    unb: ["Übertragungsnetzbetreiber 50Hertz, Amprion, TenneT, TransnetBW", "https://www.netztransparenz.de"],
    entsoe: ["ENTSO-E Transparency Platform", "https://transparency.entsoe.eu"],
    eex: ["EEX Transparency", "https://www.eex-transparency.com/power"],
    bnetza: ["Bundesnetzagentur", "https://www.bundesnetzagentur.de"],
    smard: ["SMARD (Bundesnetzagentur)", "https://www.smard.de"],
    mastr: ["Marktstammdatenregister (Bundesnetzagentur)", "https://www.marktstammdatenregister.de"],
    destatis: ["Statistisches Bundesamt", "https://www.destatis.de/DE/Presse/Pressemitteilungen/2026/12/PD26_421_43312.html"],
    agee: ["AGEE-Stat und Bundeswirtschaftsministerium", "https://www.umweltbundesamt.de/themen/klima-energie/erneuerbare-energien/arbeitsgruppe-erneuerbare-energien-statistik"],
    mockert: ["Mockert et al. 2023, DOI 10.1002/met.2141", "https://doi.org/10.1002/met.2141"],
    osm: ["OpenStreetMap", "https://www.openstreetmap.org/copyright"],
    dwd: ["Deutscher Wetterdienst", "https://www.dwd.de"],
    opsd: ["Open Power System Data", "https://data.open-power-system-data.org"],
    epex: ["EPEX SPOT", "https://www.epexspot.com"],
    gie: ["GIE AGSI+", "https://agsi.gie.eu"],
    freq: ["netzfrequenz.info", "https://www.netzfrequenz.info"],
    nord: ["Nord Pool", "https://www.nordpoolgroup.com"],
  };
  const POWER = ["unb", "entsoe", "eex", "bnetza", "destatis", "agee"];
  /* Schlüssel, Kachel, gezeigte Werte, Ursprungsquellen, eigene Berechnung */
  const TILES = [
    ["jetzt", "Jetzt", "Erzeugung je Energieträger, Verbrauch, Netto-Import", POWER, "Anteil der Erneuerbaren an der Last, Umrechnung in GW"],
    ["energiemix", "Energiemix", "Erzeugung je Energieträger und Last, je Viertelstunde", POWER, "Summen in GWh, Anteile, Vergleich mit Vorperiode und Vorjahr"],
    ["handel", "Import und Export", "Physikalische Grenzflüsse je Nachbarland und Erzeugung der Nachbarländer", ["entsoe", "unb"], "Summen für Import und Export, Saldo. Import- und Exportmix sind eine Näherung ohne Transit und keine Messung"],
    ["dunkelflaute", "Dunkelflaute", "Erzeugung aus Wind und Solar, installierte Leistung, Prognose bis morgen", ["unb", "entsoe", "bnetza"], "Auslastung, 48-Stunden-Mittel, Kalender und Ereignisse. Die 6-%-Grenze stammt aus der Studie, die Stufe „angespannt“ ist eine eigene", ["mockert"]],
    ["statistik", "Statistik", "Dieselben Daten wie Energiemix, Import und Export und Dunkelflaute, seit 2024", POWER, "Rekorde, Monats- und Jahresvergleich, Dauerlinie der Residuallast"],
    ["pruefung", "Prüfung (Methodik)", "Stromeinspeisung, Import und Export im 3. Quartal 2026", ["destatis"], "Abweichung der eigenen Summen von der amtlichen Statistik"],
  ];
  /* Seite, Adresse, gezeigte Werte, Quellen, Zusatz */
  const SITES = [
    ["Energy-Charts", "https://www.energy-charts.info", "Erzeugung, Last, Preise, Grenzflüsse", ["unb", "entsoe", "eex", "bnetza", "destatis", "agee", "epex"], "Fraunhofer ISE, Grundlage dieses Dashboards"],
    ["stromnetz-live.de", "https://stromnetz-live.de/info", "Live-Daten zu Netz, Erzeugung, Preisen und Speichern", ["entsoe", "ec", "smard", "mastr", "epex", "gie", "freq", "dwd"], "Dunkelflauten kommen auf der Methodikseite nicht vor"],
    ["Windkraft-Karte (Jan Koch)", "https://windkraft.jankoch.co", "Windräder in Deutschland und ihre Einspeisung", ["mastr", "smard", "dwd", "opsd", "osm"], ""],
    ["Open Infrastructure Map", "https://openinframap.org/about", "Leitungen, Umspannwerke, Kraftwerke, Pipelines", ["osm"], "Gemeinschaftsdaten, keine amtliche Quelle"],
    ["Electricity Maps", "https://app.electricitymaps.com", "CO₂-Intensität, Strommix, Preise", ["entsoe", "nord", "ec"], "Für Deutschland: Last und Erzeugung von ENTSO-E, Preise von Nord Pool, installierte Leistung von Fraunhofer ISE. CO₂ mit Importen ist eine eigene Berechnung"],
  ];
  const ORIGIN = [
    ["unb", "Betreiben das Höchstspannungsnetz, messen und melden Last, Einspeisung und Grenzflüsse"],
    ["entsoe", "Verband der europäischen Netzbetreiber. Veröffentlichung ist nach EU-Verordnung 543/2013 Pflicht"],
    ["smard", "Amtliche Strommarktdaten für Deutschland"],
    ["mastr", "Amtliches Register aller Kraftwerke, Windräder, Solaranlagen und Speicher"],
    ["eex", "Meldungen der Kraftwerksbetreiber zu Erzeugung und Ausfällen"],
    ["destatis", "Amtliche Statistik der Stromeinspeisung, vierteljährlich"],
    ["agee", "Amtliche Zeitreihen zu erneuerbaren Energien"],
  ];
  const link = (k) => `<a href="${SRC[k][1]}" target="_blank" rel="noopener">${esc(SRC[k][0])}</a>`;

  /* ---------- Diagramme ---------- */
  const nice = (max) => {
    if (!(max > 0)) return [0, 1];
    const raw = max / 4, p = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * p).find((s) => s >= raw);
    const out = [];
    for (let v = 0; v < max + step * 0.999; v += step) out.push(v);
    return out;
  };

  class EnergielageCard extends HTMLElement {
    setConfig(config) {
      this._config = { view: "start", base: "/energielage-deutschland", ...config };
      this._s = { kind: "day", date: null, land: null, year: null, sel: null, metric: "re_share" };
    }
    getCardSize() { return 12; }
    getGridOptions() { return { columns: "full" }; }

    set hass(hass) {
      this._hass = hass;
      const sun = hass.states["sun.sun"];
      const night = sun ? sun.state === "below_horizon" : new Date().getHours() < 7 || new Date().getHours() > 18;
      if (this._night !== night) { this._night = night; if (this._f) this._f.className = this._cls(); }
      const st = hass.states["sensor.energielage_deutschland_datenstand"];
      const sig = st ? st.state : "";
      if (!this._root) this._build();
      else if (sig !== this._sig) this._load();
      this._sig = sig;
    }
    connectedCallback() {
      this._ro = new ResizeObserver(() => this._resize());
      this._ro.observe(this);
      this._onWin = () => this._resize();
      window.addEventListener("resize", this._onWin);
      this._timer = setInterval(() => this._load(), 120000);
      if (this._root) this._load();
    }
    disconnectedCallback() {
      this._ro.disconnect();
      window.removeEventListener("resize", this._onWin);
      clearInterval(this._timer);
    }
    _cls() { return `f ${this._night ? "night" : "day"}${this._config.view === "start" ? " home" : " sub"}`; }
    _resize() {
      if (!this._f) return;
      const top = Math.max(0, this.getBoundingClientRect().top + (window.scrollY || 0));
      this._f.style.setProperty("--h", `${Math.max(320, window.innerHeight - top)}px`);
      const w = this.clientWidth;
      if (w && w !== this._w) { this._w = w; if (this._o) this._render(); }
    }
    _build() {
      if (!document.getElementById("zuhause-font")) {
        const l = document.createElement("link");
        l.id = "zuhause-font"; l.rel = "stylesheet";
        l.href = "https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap";
        document.head.appendChild(l);
      }
      this._root = this.attachShadow({ mode: "open" });
      this._root.innerHTML = `<style>${CSS}</style><div class="${this._cls()}"><div class="note">Daten werden geladen …</div></div>`;
      this._f = this._root.querySelector(".f");
      this._f.addEventListener("click", (e) => this._click(e));
      this._f.addEventListener("keydown", (e) => {
        if ((e.key === "Enter" || e.key === " ") && e.target.matches("[data-land],[data-ev]")) { e.preventDefault(); this._click(e); }
      });
      this._resize();
      this._load();
    }
    _ws(type, data = {}) { return this._hass.callWS({ type: `${D}/${type}`, ...data }); }

    async _load() {
      if (!this._hass || !this._root) return;
      const run = (this._run = (this._run || 0) + 1);
      const s = this._s, v = this._config.view;
      const p = { kind: s.kind, date: s.date || today() };
      try {
        const jobs = { o: this._ws("overview") };
        if (v === "start" || v === "energiemix" || v === "handel") jobs.p = this._ws("period", p);
        if (v === "handel" && s.land) jobs.l = this._ws("country", { code: s.land, ...p });
        if (v === "start" || v === "dunkelflaute") jobs.c = this._ws("calendar", { year: s.year || +today().slice(0, 4) });
        if (v === "dunkelflaute") jobs.d = this._ws("day_cf", { date: s.sel || today() });
        if (v === "statistik") jobs.st = this._ws("stats");
        if (v === "methodik") jobs.k = this._ws("check");
        const keys = Object.keys(jobs);
        const res = await Promise.all(Object.values(jobs));
        if (run !== this._run) return;
        this._data = Object.fromEntries(keys.map((k, i) => [k, res[i]]));
        this._o = this._data.o;
        if (this._data.p) known(this._data.p.total);
        if (this._data.st) Object.values(this._data.st.years).forEach((y) => known(y.total));
        this._render();
      } catch (err) {
        if (run !== this._run) return;
        this._f.innerHTML = `<div class="note">Keine Daten: ${esc(err.message || err)}. Ist die Integration „Energielage Deutschland“ geladen?</div>`;
        this._o = null;
      }
    }
    _go(view, hash = "") {
      history.pushState(null, "", `${this._config.base}/${view}${hash ? `#${hash}` : ""}`);
      window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
    }
    _click(e) {
      const path = e.composedPath();
      const hit = (sel) => path.find((n) => n.matches && n.matches(sel));
      const s = this._s;
      let n;
      if (hit("a")) return;
      if ((n = hit("[data-src]"))) { this._go("quellen", n.dataset.src); return; }
      if ((n = hit("[data-kind]"))) { s.kind = n.dataset.kind; if (this._config.view === "start") s.date = null; this._load(); return; }
      if ((n = hit("[data-nav]"))) {
        if (n.dataset.nav === "0") s.date = null;
        else { s.date = shift(s.date || today(), s.kind, +n.dataset.nav); if (s.date >= today()) s.date = null; }
        this._load(); return;
      }
      if ((n = hit("[data-land]"))) { s.land = s.land === n.dataset.land ? null : n.dataset.land; this._load(); return; }
      if ((n = hit("[data-year]"))) { s.year = +n.dataset.year; this._load(); return; }
      if ((n = hit("[data-day]"))) { s.sel = n.dataset.day; this._load(); return; }
      if ((n = hit("[data-ev]"))) { s.sel = n.dataset.ev; this._load(); return; }
      if ((n = hit("[data-metric]"))) { s.metric = n.dataset.metric; this._render(); return; }
      if ((n = hit("[data-go]"))) this._go(n.dataset.go);
    }

    /* ---------- Bausteine ---------- */
    _name(g) { return this._o.groups[g] || g; }
    _seg(kinds) { return `<div class="seg" role="group" aria-label="Zeitraum">${kinds.map((k) => `<button data-kind="${k}" aria-pressed="${this._s.kind === k}">${KIND[k]}</button>`).join("")}</div>`; }
    _groups(o) { return ORDER.filter((g) => (o || {})[g] > 0); }
    _stack(o, label) {
      const t = sum(o);
      if (!t) return `<div class="sm">Noch keine Daten</div>`;
      return `<div class="sb" role="img" aria-label="${esc(label)}">${this._groups(o).map((g) => `<i style="--c:var(--${g});flex:${(o[g] / t).toFixed(5)}" title="${esc(this._name(g))} ${num((100 * o[g]) / t)} %"></i>`).join("")}</div>`;
    }
    _mix(title, right, o, max = 99) {
      const t = sum(o);
      const top = this._groups(o).sort((a, b) => o[b] - o[a]).slice(0, max);
      const rest = t ? 100 - top.reduce((a, g) => a + (100 * o[g]) / t, 0) : 0;
      return `<div class="mx"><div class="h">${esc(title)}<span>${right}</span></div>${this._stack(o, title)}<div class="k">${top.map((g) => `<span><i class="dot" style="--c:var(--${g})"></i>${esc(this._name(g))} ${num((100 * o[g]) / t, 0)} %</span>`).join("")}${rest > 0.5 ? `<span>übrige ${num(rest, 0)} %</span>` : ""}</div></div>`;
    }
    _level(l, text) { return `<span class="lv l${l}"><i>${LEVEL[l][1]}</i>${esc(text || LEVEL[l][0])}</span>`; }
    _fallback() { const p = this._o.progress; return p.offline_since && p.fallback && this._o.smard_days > 0; }
    _missing() {
      const m = this._o.now.flow_missing || [];
      return m.length ? ` <small style="font-weight:600">(teils ohne ${m.map((c) => esc(this._o.countries[c])).join(", ")})</small>` : "";
    }
    _progress() {
      const p = this._o.progress;
      if (this._fallback()) {
        if (p.de_done < p.de_total) return `Historie lädt von der Ersatzquelle SMARD: ${p.de_done} von ${p.de_total} Monatsblöcken.`;
        return "";
      }
      if (p.offline_since) return `energy-charts.info antwortet seit ${full(p.offline_since)} nicht. Neue Daten kommen von selbst, sobald die Quelle wieder erreichbar ist.`;
      const left = p.de_total - p.de_done, nb = p.neighbours_total - p.neighbours_done;
      if (!left && !nb) return "";
      return left
        ? `Historie lädt noch: ${p.de_done} von ${p.de_total} Monatsblöcken für Deutschland. Vergleiche und Kalender füllen sich nach und nach.`
        : `Historie der Nachbarländer lädt noch: ${p.neighbours_done} von ${p.neighbours_total} Monatsblöcken. Bis dahin steht beim Importmix teils „Unbekannt“.`;
    }
    _foot() {
      const s = this._o.smard_days || 0, all = s && s === this._o.days;
      const ec = `<a href="https://www.energy-charts.info" target="_blank" rel="noopener">energy-charts.info</a> (Fraunhofer ISE), CC BY 4.0`;
      const sm = `<a href="https://www.smard.de" target="_blank" rel="noopener">SMARD.de</a> (Bundesnetzagentur), CC BY 4.0`;
      return `<div class="foot">Daten: ${all ? sm : s ? `${ec}, an ${s} von ${this._o.days} Tagen ${sm}` : ec}, eigene Berechnung</div>`;
    }
    _src(key) { return `<button class="go" data-src="${key}" aria-label="Quellen dieser Kachel">Quellen</button>`; }
    _top(title, extra = "", src = null) {
      return `<div class="top"><button class="btn back" data-go="start" aria-label="Zurück zur Übersicht">‹ Übersicht</button><h1>${title}</h1>${src == null ? "" : `<button class="go" data-src="${src}">Quellen</button>`}<div class="sp"></div>${extra}</div>`;
    }
    _periodNav() {
      const p = this._data.p, now = !this._s.date;
      return `<div class="nav"><button class="btn" data-nav="-1" aria-label="Zurück blättern"${p.first <= (this._o.first || "") ? " disabled" : ""}>‹</button><b>${periodText(p)}</b><button class="btn" data-nav="1" aria-label="Vor blättern"${now ? " disabled" : ""}>›</button></div>${now ? "" : `<button class="btn" data-nav="0">Heute</button>`}${this._seg(["day", "week", "month", "year"])}`;
    }

    _render() {
      if (!this._o || !this._data) return;
      this._after = [];
      const v = this._config.view;
      const html = this[`_v_${v}`] ? this[`_v_${v}`]() : `<div class="note">Unbekannte Ansicht ${esc(v)}</div>`;
      this._f.innerHTML = html;
      for (const fn of this._after) fn();
    }

    /* ---------- Startansicht ---------- */
    _v_start() {
      const { o, p, c } = this._data, n = o.now, d = o.dunkel || {};
      const t = p.total, prog = this._progress();
      const gen = n.gen || {}, gt = sum(gen);
      const groups = this._groups(gen);
      const gtot = t.gen_total;
      const rows = this._groups(t.gen).sort((a, b) => t.gen[b] - t.gen[a]);
      const maxv = Math.max(1, ...rows.map((g) => t.gen[g]));
      const when = { day: "heute", week: "diese Woche", month: "diesen Monat" }[p.kind] || "";
      const stale = n.ts && Date.now() / 1000 - n.ts > 3 * 3600;
      return `<div class="top"><h1>Energielage Deutschland</h1><span class="st">${n.ts ? `Stand ${full(n.ts)}${stale ? " (veraltet)" : ""}${this._fallback() ? ", Ersatzquelle SMARD" : ""}${n.estimated ? ", Wind und Solar: Prognose" : ""}` : "Noch keine Daten"}</span><div class="sp"></div><button class="btn" data-go="statistik">Statistik</button><button class="btn" data-go="methodik">Methodik</button><button class="btn" data-src="">Quellen</button></div>
${prog ? `<div class="note">${prog}</div>` : ""}
<div class="grid start">
<section class="t c5" data-go="energiemix"><h2>Jetzt<span class="r">${this._src("jetzt")}<button class="go" data-go="energiemix">Verlauf ›</button></span></h2>
<div class="kp"><div><b>${n.load == null ? "–" : gw(n.load)}</b><span>Verbrauch</span></div><div><b>${num(n.re_share, 0)} %</b><span>Erneuerbare an der Last</span></div><div><b>${n.net == null ? "–" : gw(Math.abs(n.net))}</b><span>${n.net == null ? "Austausch" : net(n.net)}</span></div></div>
${this._stack(gen, "Erzeugung jetzt nach Energieträger")}
<div class="lg">${groups.map((g) => `<div><i class="dot" style="--c:var(--${g})"></i>${esc(this._name(g))}<b>${gw(gen[g])}</b></div>`).join("")}<div><i class="dot" style="--c:transparent"></i>Erzeugung<b>${gt ? gw(gt) : "–"}</b></div></div></section>
<section class="t c7" data-go="energiemix"><h2>Energiemix ${when}<span class="r">${this._seg(["day", "week", "month"])}${this._src("energiemix")}<button class="go" data-go="energiemix">Details ›</button></span></h2>
<div class="bars">${rows.map((g) => `<span class="n"><i class="dot" style="--c:var(--${g})"></i>${esc(this._name(g))}</span><span class="b" style="--c:var(--${g});width:${((100 * t.gen[g]) / maxv).toFixed(2)}%"></span><span class="v">${num(t.gen[g] / 1000, t.gen[g] < 1e5 ? 1 : 0)} GWh</span><span class="v s">${num((100 * t.gen[g]) / gtot)} %</span>`).join("")}</div>
<div class="sm">${gtot == null ? "Noch keine Daten für diesen Zeitraum" : `Erzeugt ${energy(gtot)}, Erneuerbare decken ${num(t.re_share, 0)} % der Last`}</div></section>
<section class="t c7" data-go="handel"><h2>Import und Export ${when}${this._missing()}<span class="r">${this._src("handel")}<button class="go" data-go="handel">Nachbarländer ›</button></span></h2>
<div class="kp"><div><b>${energy(t.import)}</b><span>Import</span></div><div><b>${energy(t.export)}</b><span>Export</span></div><div><b>${energy(t.net == null ? null : Math.abs(t.net))}</b><span>${net(t.net)}</span></div></div>
${this._mix("Importmix", "rechnerische Näherung, ohne Transit", t.imix, 4)}${this._mix("Exportmix", "rechnerische Näherung, ohne Transit", t.xmix, 4)}</section>
<section class="t c5" data-go="dunkelflaute"><h2>Dunkelflaute<span class="r">${this._src("dunkelflaute")}<button class="go" data-go="dunkelflaute">Kalender ›</button></span></h2>
<div class="dk"><div style="display:grid;gap:9px">${this._level(d.level || 0)}<div class="sm">Wind und Solar liefern im 48-Stunden-Mittel <b style="color:var(--ink)">${num(d.mean48)} %</b> ihrer installierten Leistung.</div>${this._outlook(d)}</div>${this._mini(c)}</div></section>
</div>${this._foot()}`;
    }
    _outlook(d) {
      const u = d.outlook;
      if (!u) return `<div class="sm">Ausblick: noch keine Prognose verfügbar</div>`;
      return `<div class="sm">Ausblick bis ${dt(u.until, { weekday: "short", hour: "2-digit", minute: "2-digit" })} (Prognose): <b style="color:var(--ink)">${LEVEL[u.level][0]}</b>, tiefstes Mittel ${num(u.min48)} %</div>`;
    }
    _cell(day, info, label, tag = "span", extra = "") {
      const l = info ? info.level : 0;
      const tx = `${dayText(day)}: ${LEVEL[l][0]}${info && info.short ? ", kurze Flaute" : ""}${info && info.cf != null ? `, Auslastung ${num(info.cf)} %` : ""}`;
      return `<${tag} class="cell l${l}${info && info.short ? " short" : ""}${this._s.sel === day && tag === "button" ? " sel" : ""}" title="${esc(tx)}" aria-label="${esc(tx)}" ${extra}>${label}</${tag}>`;
    }
    _mini(c) {
      const t = today(), first = `${t.slice(0, 7)}-01`;
      const lead = (parse(first).getUTCDay() + 6) % 7;
      const n = new Date(Date.UTC(+t.slice(0, 4), +t.slice(5, 7), 0)).getUTCDate();
      let h = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"].map((x) => `<em>${x}</em>`).join("") + "<span></span>".repeat(lead);
      for (let i = 1; i <= n; i++) { const k = `${t.slice(0, 8)}${String(i).padStart(2, "0")}`; h += this._cell(k, c.days[k], i); }
      return `<div class="mini" aria-label="Kalender ${dayText(first, { month: "long" })}">${h}</div>`;
    }

    /* ---------- Energiemix ---------- */
    _v_energiemix() {
      const { p } = this._data, t = p.total, prev = p.prev.total, ya = p.year_ago.total;
      const rows = this._groups(t.gen);
      const diff = (a, b) => (b ? `${a >= b ? "+" : "−"}${num(Math.abs(100 * (a / b - 1)), 0)} %` : "–");
      const id = this._chart((w) => this._stackChart(w, p.series, "gen"), 330);
      const cmp = p.running ? " bis zur selben Uhrzeit" : "";
      const line = (name, f, dot = "") => `<tr><td>${dot}${name}</td><td>${energy(f(t))}</td><td>${num((100 * f(t)) / t.gen_total)} %</td><td>${prev ? diff(f(t), f(prev)) : "–"}</td><td>${ya ? diff(f(t), f(ya)) : "–"}</td></tr>`;
      return `${this._top("Energiemix", this._periodNav(), "energiemix")}<div class="grid" style="align-content:start">
<section class="t c12"><div class="kp k4"><div><b>${energy(t.gen_total)}</b><span>Erzeugung</span></div><div><b>${energy(t.load)}</b><span>Verbrauch (Last)</span></div><div><b>${num(t.re_share)} %</b><span>Erneuerbare an der Last</span></div><div><b>${energy(t.net == null ? null : Math.abs(t.net))}</b><span>${net(t.net)}</span></div></div></section>
<section class="t c6"><h2>Verlauf in ${p.series.unit}</h2>${id}<div class="key">${rows.map((g) => `<div><i class="dot" style="--c:var(--${g})"></i>${esc(this._name(g))}</div>`).join("")}<div><i style="width:16px;height:0;border-top:2.5px solid var(--ink)"></i>Last</div></div></section>
<section class="t c6"><h2>Vergleich</h2><div class="scroll"><table><thead><tr><th>Energieträger</th><th>Menge</th><th>Anteil</th><th>Vorher</th><th>Vorjahr</th></tr></thead><tbody>${rows.slice().reverse().map((g) => line(esc(this._name(g)), (x) => x.gen[g] || 0, `<i class="dot" style="--c:var(--${g})"></i>`)).join("")}${line("<b>Summe</b>", (x) => x.gen_total)}</tbody></table></div><div class="sm">Vorher ab ${dayText(p.prev.first, { day: "numeric", month: "short", year: "numeric" })}, Vorjahr ab ${dayText(p.year_ago.first, { day: "numeric", month: "short", year: "numeric" })}${cmp}. „–“ heißt: noch keine vollständigen Daten.</div></section>
</div>${this._foot()}`;
    }

    /* ---------- Import und Export ---------- */
    _v_handel() {
      const { o, p, l } = this._data, t = p.total;
      const codes = Object.keys(o.countries).filter((c) => t.imp[c] || t.exp[c]).sort((a, b) => (t.imp[b] || 0) + (t.exp[b] || 0) - (t.imp[a] || 0) - (t.exp[a] || 0));
      const max = Math.max(1, ...codes.map((c) => Math.max(t.imp[c] || 0, t.exp[c] || 0)));
      const bar = (v, c, right) => `<div style="display:flex;justify-content:${right ? "flex-end" : "flex-start"}"><div style="height:12px;min-width:${v ? 2 : 0}px;width:${((100 * (v || 0)) / max).toFixed(2)}%;background:var(--${c});border-radius:${right ? "4px 0 0 4px" : "0 4px 4px 0"}"></div></div>`;
      const id = this._chart((w) => this._tradeChart(w, p.series), 220);
      const tw = max >= 1e6, val = (v) => num((v || 0) / (tw ? 1e6 : 1e3), 1);
      const detail = l
        ? `<h2>${esc(o.countries[l.code])}: Strommix im Zeitraum</h2>${l.days ? this._mix(`Erzeugung ${energy(sum(l.gen))}`, `Import ${energy(l.imp)}, Export ${energy(l.exp)}`, l.gen) : `<div class="sm">Für diesen Zeitraum sind noch keine Daten geladen.</div>`}`
        : "";
      return `${this._top("Import und Export", this._periodNav(), "handel")}<div class="grid" style="align-content:start">
<section class="t c12"><div class="kp"><div><b>${energy(t.import)}</b><span>Import</span></div><div><b>${energy(t.export)}</b><span>Export</span></div><div><b>${energy(t.net == null ? null : Math.abs(t.net))}</b><span>${net(t.net)}</span></div></div></section>
<section class="t c6"><h2>Nachbarländer in ${tw ? "TWh" : "GWh"}</h2><table style="table-layout:fixed"><thead><tr><th style="width:26%">Land</th><th style="width:17%">Import</th><th style="width:20%"></th><th style="width:20%"></th><th style="width:17%;text-align:left">Export</th></tr></thead><tbody>${codes.map((c) => `<tr data-land="${c}" tabindex="0" role="button" class="${this._s.land === c ? "on" : ""}" aria-label="Strommix ${esc(o.countries[c])}"><td style="overflow:hidden;text-overflow:ellipsis">${esc(o.countries[c])}</td><td>${val(t.imp[c])}</td><td style="padding-right:1px">${bar(t.imp[c], "imp", true)}</td><td style="padding-left:1px">${bar(t.exp[c], "exp", false)}</td><td style="text-align:left">${val(t.exp[c])}</td></tr>`).join("")}</tbody></table><div class="sm">Tippe auf ein Land, um seinen Strommix zu sehen.</div>${detail}</section>
<section class="t c6"><h2>Zusammensetzung</h2>${this._mix("Import", energy(t.import), t.imix)}${this._mix("Export", energy(t.export), t.xmix)}<div class="sm">Rechnerische Näherung, ohne Transit: Importmenge je Land mal Strommix des Landes zur selben Viertelstunde. Beim Export gilt der deutsche Mix.${this._fallback() ? " Energy-Charts antwortet gerade nicht. Die Ersatzquelle SMARD kennt den Mix nur für Österreich und Luxemburg, deshalb ist viel „Unbekannt“." : ""}</div>
<h2>Verlauf in ${p.series.unit}</h2>${id}<div class="key"><div><i class="dot" style="--c:var(--imp)"></i>Import</div><div><i class="dot" style="--c:var(--exp)"></i>Export</div></div></section></div>${this._foot()}`;
    }

    /* ---------- Dunkelflaute ---------- */
    _v_dunkelflaute() {
      const { o, c, d } = this._data, k = o.dunkel || {}, y = c.year;
      const narrow = this._w < 860;
      let cal = "";
      for (let m = 0; m < 12; m++) {
        const n = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
        cal += `<span>${MONTHS[m]}</span>`;
        for (let i = 1; i <= 31; i++) {
          if (narrow && i === 17) cal += "<span></span>";
          const key = `${y}-${String(m + 1).padStart(2, "0")}-${String(i).padStart(2, "0")}`;
          cal += i > n ? "<span></span>" : this._cell(key, c.days[key], i, "button", `data-day="${key}"`);
        }
        if (narrow) cal += "<span></span>";
      }
      const id = this._chart((w) => this._cfChart(w, d.rows, o), 230);
      const u = k.outlook;
      const id2 = u ? this._chart((w) => this._cfChart(w, u.cf.map((x) => { const m = u.mean.find((z) => z[0] === x[0]); return [x[0], x[1], m ? m[1] : null]; }), o), 200) : "";
      const ev = c.events.slice().reverse();
      return `${this._top("Dunkelflaute", `<div class="seg" role="group" aria-label="Jahr">${c.years.slice().reverse().map((x) => `<button data-year="${x}" aria-pressed="${x === y}">${x}</button>`).join("")}</div>`, "dunkelflaute")}
<div class="grid" style="align-content:start">
<section class="t c12"><h2>Kalender ${y}</h2><div class="yr">${cal}</div><div class="key"><div><span class="cell l3">✕</span>Dunkelflaute (unter ${pct(o.low)} %)</div><div><span class="cell l2">!</span>angespannt (unter ${pct(o.tense)} %, eigene Vorstufe)</div><div><span class="cell l1"></span>unauffällig</div><div><span class="cell l1 short"></span>kurze Flaute, 48 Stunden nicht erreicht</div><div><span class="cell l0"></span>keine Daten</div></div></section>
<section class="t c7"><h2>Auslastung rund um ${dayText(d.day)}</h2>${id}<div class="key"><div><i style="width:16px;border-top:2.5px solid var(--wind_onshore)"></i>Auslastung</div><div><i style="width:16px;border-top:3px solid var(--ink)"></i>48-Stunden-Mittel</div><div><i style="width:16px;border-top:2px dashed var(--l3)"></i>Schwelle</div></div></section>
<section class="t c5"><h2>Jetzt und Ausblick</h2><div style="display:grid;gap:8px">${this._level(k.level || 0)}<div class="sm">48-Stunden-Mittel ${num(k.mean48)} %, momentan ${num(k.cf)} %</div>${this._outlook(k)}</div>${id2}${u ? `<div class="sm">Prognosewerte, keine Messung</div>` : ""}</section>
<section class="t c12"><h2>Ereignisse ${y}</h2>${ev.length ? `<div class="scroll"><table><thead><tr><th>Beginn</th><th>Ende</th><th>Tage</th><th>Ø 48 h</th><th>Tief</th></tr></thead><tbody>${ev.map((e) => { const day = new Intl.DateTimeFormat("sv-SE", { timeZone: TZ }).format(new Date((e.start + e.end) * 500)); return `<tr data-ev="${day}" tabindex="0" role="button"><td>${dm(e.start)}, ${hm(e.start)}</td><td>${e.open ? "dauert an" : `${dm(e.end)}, ${hm(e.end)}`}</td><td>${num(e.hours / 24)}</td><td>${num(e.min48)} %</td><td>${num(e.min)} %</td></tr>`; }).join("")}</tbody></table></div><div class="sm">Ø 48 h: niedrigstes 48-Stunden-Mittel. Tief: niedrigste Viertelstunde. Tippe auf ein Ereignis, um seinen Verlauf zu sehen.</div>` : `<div class="sm">In den geladenen Daten gibt es für ${y} keine Dunkelflaute nach dieser Definition.</div>`}</section>
</div>${this._foot()}`;
    }

    /* ---------- Statistik ---------- */
    _v_statistik() {
      const { st } = this._data, years = Object.keys(st.years).map(Number), pk = st.peaks;
      const M = { re_share: ["Erneuerbare an der Last", "%", (m) => m.re_share], gen_total: ["Erzeugung", "TWh", (m) => m.gen_total / 1e6], wind: ["Wind", "TWh", (m) => ((m.gen.wind_onshore || 0) + (m.gen.wind_offshore || 0)) / 1e6], solar: ["Solar", "TWh", (m) => (m.gen.solar || 0) / 1e6], import: ["Import", "TWh", (m) => m.import / 1e6], export: ["Export", "TWh", (m) => m.export / 1e6] };
      const [, unit, get] = M[this._s.metric];
      const cols = ["wind_onshore", "gas", "hydro", "solar"];
      const col = (y) => cols[(y - 2024) % cols.length];
      const series = years.map((y) => ({ name: String(y), color: col(y), values: st.years[y].months.map((m) => (m ? get(m) : null)) }));
      const c1 = this._chart((w) => this._monthChart(w, series, unit), 250);
      const c2 = this._chart((w) => this._durChart(w, years.map((y) => ({ name: String(y), color: col(y), values: st.years[y].duration.map((v) => v / 1000) }))), 250);
      const rec = [["share_max", "Höchster Anteil Erneuerbarer", "%", 1], ["share_min", "Niedrigster Anteil Erneuerbarer", "%", 1], ["wind_max", "Meiste Windleistung", "GW", 1000], ["solar_max", "Meiste Solarleistung", "GW", 1000], ["load_max", "Höchste Last", "GW", 1000], ["residual_max", "Höchste Residuallast", "GW", 1000], ["net_max", "Größter Netto-Import", "GW", 1000], ["net_min", "Größter Netto-Export", "GW", 1000]];
      const key = years.map((y) => `<div><i class="dot" style="--c:var(--${col(y)})"></i>${y}</div>`).join("");
      return `${this._top("Statistik", "", "statistik")}${this._progress() ? `<div class="note">${this._progress()}</div>` : ""}<div class="grid" style="align-content:start">
<section class="t c12"><h2>Rekorde${this._o.first ? ` seit ${dayText(this._o.first, { month: "long", year: "numeric" })}` : ""}</h2>${Object.keys(pk).length ? "" : `<div class="sm">Noch keine Daten</div>`}<div class="kp k4">${rec.map(([k, name, un, div]) => (pk[k] ? `<div><b>${num((k === "net_min" ? -pk[k][0] : pk[k][0]) / div)} ${un}</b><span>${name}<br>${full(pk[k][1])}</span></div>` : "")).join("")}</div></section>
<section class="t c6"><h2>Monatsvergleich in ${unit}</h2><div class="scroll"><div class="seg">${Object.entries(M).map(([k, v]) => `<button data-metric="${k}" aria-pressed="${k === this._s.metric}">${v[0].replace("Erneuerbare an der Last", "Erneuerbare")}</button>`).join("")}</div></div>${c1}<div class="key">${key}</div></section>
<section class="t c6"><h2>Dauerlinie der Residuallast in GW</h2>${c2}<div class="key">${key}</div><div class="sm">So viele Prozent der Stunden lag die Last abzüglich Wind und Solar mindestens so hoch. Unter null gab es mehr Wind- und Solarstrom als Verbrauch.</div></section>
<section class="t c12"><h2>Jahre im Vergleich</h2><div class="scroll"><table><thead><tr><th>Jahr</th><th>Erzeugung</th><th>Erneuerbare</th><th>Import</th><th>Export</th><th>Saldo</th><th>Dunkelflauten</th><th>Stunden</th><th>Längste</th><th>Angespannt</th></tr></thead><tbody>${years.slice().reverse().map((y) => { const a = st.years[y], t = a.total; return `<tr><td><b>${y}</b>${t.days < 365 ? ` <span class="sm">(${t.days} Tage)</span>` : ""}</td><td>${energy(t.gen_total)}</td><td>${num(t.re_share)} %</td><td>${energy(t.import)}</td><td>${energy(t.export)}</td><td>${energy(t.net == null ? null : Math.abs(t.net))} ${t.net >= 0 ? "Imp." : "Exp."}</td><td>${a.events}</td><td>${num(a.event_hours, 0)}</td><td>${num(a.longest / 24)} Tage</td><td>${a.tense_days} Tage</td></tr>`; }).join("")}</tbody></table></div></section>
</div>${this._foot()}`;
    }

    /* ---------- Methodik ---------- */
    _v_methodik() {
      const { o, k } = this._data, pr = o.progress;
      const ok = k.complete && k.coverage > 99 && k.coverage_flow > 99;
      const why = { solar: "Destatis zählt nur Netzeinspeisung, ohne Eigenverbrauch der Haushalte.", gas: "Andere Abgrenzung, vor allem bei Kraft-Wärme-Kopplung und Industrie.", hydro: "Andere Abgrenzung kleiner Anlagen und der Pumpspeicher.", import: "Hier wird je Grenze und Viertelstunde saldiert, die Statistik zählt gleichzeitige Flüsse in beide Richtungen.", export: "Wie beim Import.", total: "Summe der Abweichungen darunter, plus sonstige Quellen." };
      return `${this._top("Methodik und Prüfung", "", "pruefung")}<div class="grid" style="align-content:start">
<section class="t c7"><h2>Prüfung: 3. Quartal 2026 gegen Destatis</h2>${ok ? "" : `<div class="note" style="background:var(--soft)">Vorläufig: Die Daten dieses Quartals sind noch nicht vollständig (Erzeugung ${num(k.coverage)} %, Grenzflüsse ${num(k.coverage_flow)} %).</div>`}<div class="scroll"><table><thead><tr><th>Größe</th><th>Destatis</th><th>Eigen</th><th>Differenz</th><th>Ziel</th></tr></thead><tbody>${k.rows.map((r) => `<tr><td>${esc(r.name.replace(" (physikalisch)", "").replace("Einspeisung gesamt", "Gesamt"))}</td><td>${num(r.ref)}</td><td>${r.own ? num(r.own, 2) : "–"}</td><td><b>${r.own ? `${r.diff > 0 ? "+" : ""}${num(r.diff)} %` : "–"}</b></td><td>${r.goal == null ? "–" : !r.own ? `±${num(r.goal, 0)} %` : `${Math.abs(r.diff) <= r.goal ? "✓" : "✕"} ±${num(r.goal, 0)} %`}</td></tr>`).join("")}</tbody></table></div>
<div class="tx sm"><p>Quelle: <a href="${esc(k.url)}" target="_blank" rel="noopener">Destatis, Pressemitteilung 421 vom Dezember 2026</a>, vorläufige Werte. Import und Export physikalisch, Mengen in TWh (1 TWh = 1 Mrd. kWh). „Eigen“ ist die Berechnung dieses Dashboards, „Ziel“ die höchste zulässige Abweichung.</p><p>Mögliche Gründe für Abweichungen:</p><ul>${Object.entries(why).map(([a, b]) => `<li>${esc((k.rows.find((r) => r.key === a) || {}).name)}: ${b}</li>`).join("")}</ul></div></section>
<section class="t c5"><h2>Datenstand</h2><table><tbody><tr><td>Erzeugung und Last</td><td>${o.now.ts ? full(o.now.ts) : "–"}</td></tr><tr><td>Grenzflüsse</td><td>${o.now.flow_ts ? full(o.now.flow_ts) : "–"}</td></tr><tr><td>Historie Deutschland</td><td>${pr.de_done} von ${pr.de_total} Blöcken</td></tr><tr><td>Historie Nachbarländer</td><td>${pr.neighbours_done} von ${pr.neighbours_total} Blöcken</td></tr>${pr.error ? `<tr><td>Letzter Fehler</td><td style="white-space:normal">${esc(pr.error)}</td></tr>` : ""}</tbody></table>
<h2>Quellen</h2><div class="tx sm"><p>Viertelstundenwerte der Energy-Charts-API des Fraunhofer ISE (Erzeugung, Last, physikalische Grenzflüsse, installierte Leistung, Prognose), Lizenz CC BY 4.0.</p><p>Deutschland wird alle 15 Minuten abgerufen, die Nachbarländer stündlich. Die Werte sind vorläufig und werden später teils korrigiert.</p>${this._fallback() ? `<p><b>Ersatzbetrieb:</b> energy-charts.info antwortet seit ${full(o.progress.offline_since)} nicht. Die neuen Werte kommen von ${link("smard")}, CC BY 4.0.</p>` : ""}</div></section>
<section class="t c12"><h2>So wird gerechnet</h2><div class="tx"><ul>
<li><b>Energie:</b> Leistung mal 0,25 Stunden je Viertelstunde, Tage nach deutscher Ortszeit, auch bei Zeitumstellung. Lücken bleiben Lücken und zählen nicht als null.</li>
<li><b>Energiemix:</b> öffentliche Nettostromerzeugung. Pumpspeicherverbrauch, Stromhandel, Last und Residuallast zählen nicht zur Erzeugung. „Speicher“ ist die Abgabe aus Pumpspeichern und Batterien, „Sonstige“ enthält Müll, Öl, Kokereigas und Geothermie.</li>
<li><b>Import und Export:</b> je Viertelstunde getrennt aus allen Grenzflüssen, weil Deutschland oft gleichzeitig importiert und exportiert.</li>
<li><b>Zusammensetzung des Imports:</b> Menge je Land mal Strommix dieses Landes zur selben Zeit. Strom, der nur durch ein Land fließt, wird dabei dem Durchleitungsland zugerechnet. Es ist also eine Näherung.</li>
<li><b>Dunkelflaute:</b> Wind- und Solarleistung geteilt durch die installierte Leistung des Monats, als gleitendes 48-Stunden-Mittel. Unter ${pct(o.low)} % ist es eine Dunkelflaute. Der Standardwert 6 % folgt Mockert et al. 2023 (<a href="https://doi.org/10.1002/met.2141" target="_blank" rel="noopener">DOI 10.1002/met.2141</a>). Alle Stunden eines solchen Fensters zählen zum Ereignis.</li>
<li><b>Angespannt:</b> unter ${pct(o.tense)} %. Das ist eine eigene Vorstufe. Eine amtlich einheitliche Definition der Dunkelflaute gibt es nicht.</li>
<li><b>Kalender:</b> Ein Tag bekommt eine Stufe, wenn mindestens 6 seiner Stunden dazugehören. Der rote Punkt markiert Tage mit einem Tagesmittel unter ${pct(o.low)} %, die keine 48 Stunden erreichen.</li>
<li><b>Schwellen ändern:</b> in Home Assistant über die beiden Zahlen „Schwelle Dunkelflaute“ und „Schwelle angespannt“.</li>
<li><b>Ersatzquelle SMARD:</b> Antwortet Energy-Charts nicht, kommen die Werte von der Bundesnetzagentur. Ein Tag stammt immer ganz aus einer Quelle, und Energy-Charts ersetzt die Werte, sobald es wieder erreichbar ist. SMARD kennt den Strommix der Nachbarn nur für Österreich und Luxemburg, der Rest steht als „Unbekannt“. Die installierte Leistung gibt es dort nur zum 1. Januar. Im laufenden Jahr fehlt deshalb der Zubau, und die Auslastung fällt etwas zu hoch aus.${o.caps_smard ? " <b>Das gilt gerade.</b>" : ""}</li>
<li><b>Lücken bei SMARD:</b> Fehlen dort in den letzten Tagen Messwerte für Wind und Solar, steht vorläufig die Day-Ahead-Prognose der Netzbetreiber. Die Startansicht weist darauf hin, und Messwerte ersetzen sie, sobald sie veröffentlicht sind.</li>
</ul></div></section></div>${this._foot()}`;
    }

    /* ---------- Quellen ---------- */
    _v_quellen() {
      const want = location.hash.slice(1);
      const row = (a, b) => (b ? `<div><span>${a}</span><p style="margin:0">${b}</p></div>` : "");
      const links = (l) => l.map(link).join(", ");
      const tile = ([k, name, what, src, own, method]) => `<section class="t ${want === k ? "c12 hit" : "c6"}"><h2>${want === k ? "Quellen: " : ""}${name}</h2><div class="src">${row("Werte", esc(what))}${row("Abruf über", k === "pruefung" ? "Fester Vergleichswert aus der Pressemitteilung" : `${link("ec")}, CC BY 4.0. Ersatz bei Ausfall: ${link("smard")}, CC BY 4.0`)}${row("Ursprung", links(src))}${row("Methode", method && links(method))}${row("Eigene Rechnung", esc(own))}</div></section>`;
      return `${this._top("Quellen")}<div class="grid" style="align-content:start">${TILES.filter((t) => t[0] === want).map(tile).join("")}
<section class="t c12"><h2>So kommen die Zahlen hierher</h2><div class="tx">Netzbetreiber und Behörden messen und veröffentlichen die Daten. ${link("ec")} sammelt und bereinigt sie. Dieses Dashboard ruft sie dort ab und rechnet daraus Summen, Anteile und Dunkelflauten.<br>Energy-Charts nennt seine Quellen je Themenbereich, aber nicht für jede einzelne Zahl. Unter „Ursprung“ stehen deshalb die Quellen, die für den Bereich in Frage kommen.</div></section>
${TILES.filter((t) => t[0] !== want).map(tile).join("")}
<section class="t c12"><h2>Woher andere Energieseiten ihre Werte haben</h2><div class="grid">${SITES.map(([name, url, what, src, note]) => `<div class="c6 src" style="align-content:start;border-top:1px solid var(--line);padding-top:10px"><b><a href="${url}" target="_blank" rel="noopener">${esc(name)}</a></b>${row("Werte", esc(what))}${row("Quellen", links(src))}${row("Hinweis", esc(note))}</div>`).join("")}</div><div class="sm">Laut den Angaben der Seiten selbst, bei Electricity Maps laut dem offenen Programmcode. Stand Dezember 2026. Keine der Seiten misst selbst.</div></section>
<section class="t c12"><h2>Die Ursprungsquellen</h2><div class="src">${ORIGIN.map(([k, t]) => `<div style="grid-template-columns:minmax(0,1fr) minmax(0,1.4fr)"><p style="margin:0">${link(k)}</p><span style="font-weight:600">${esc(t)}</span></div>`).join("")}</div></section>
</div>${this._foot()}`;
    }

    /* ---------- SVG ---------- */
    _chart(draw, h) {
      const id = `c${this._after.length}`;
      this._after.push(() => {
        const el = this._root.getElementById(id);
        const w = Math.max(240, el.clientWidth);
        const c = draw(w);
        el.innerHTML = `<svg viewBox="0 0 ${w} ${h}" height="${h}" role="img" aria-label="${esc(c.label)}">${c.svg(h)}<line class="cur" y1="8" y2="${h - 24}" stroke="var(--ink)" stroke-width="1" visibility="hidden"/></svg><div class="tip"></div>`;
        const tip = el.querySelector(".tip"), cur = el.querySelector(".cur");
        const move = (e) => {
          const r = el.getBoundingClientRect();
          const i = c.index(((e.clientX - r.left) * w) / r.width);
          const html = i == null ? null : c.tip(i);
          if (!html) return hide();
          const x = (c.x(i) * r.width) / w;
          cur.setAttribute("x1", c.x(i)); cur.setAttribute("x2", c.x(i)); cur.setAttribute("visibility", "visible");
          tip.innerHTML = html; tip.style.display = "block";
          const tw = tip.offsetWidth;
          tip.style.left = `${Math.max(0, x + 12 + tw > r.width ? x - tw - 12 : x + 12)}px`; tip.style.top = "8px";
        };
        const hide = () => { tip.style.display = "none"; cur.setAttribute("visibility", "hidden"); };
        el.addEventListener("pointermove", move); el.addEventListener("pointerdown", move); el.addEventListener("pointerleave", hide);
      });
      return `<div class="ch" id="${id}" style="min-height:${h}px"></div>`;
    }
    _axis(ticks, y, w, L, fmt) {
      return ticks.map((v) => `<line x1="${L}" x2="${w}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)" stroke-width="1"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${fmt(v)}</text>`).join("");
    }
    _tick(s, t) {
      if (s.step === "month") return MONTHS[+dt(t, { month: "numeric" }) - 1];
      if (s.step === "day") return dt(t, { day: "numeric" });
      return s.rows.length <= 30 ? dt(t, { hour: "2-digit" }).replace(" Uhr", "") : dt(t, { weekday: "short", day: "numeric" });
    }
    _xlabels(s, x, h, w) {
      const n = s.rows.length;
      const every = s.step === "hour" ? (n <= 30 ? 4 : 24) : s.step === "day" ? (w < 420 ? 5 : 3) : w < 420 ? 2 : 1;
      return s.rows.map((r, i) => (i % every ? "" : `<text x="${x(i)}" y="${h - 6}" text-anchor="${every === 24 ? "start" : "middle"}">${this._tick(s, r.t)}</text>`)).join("");
    }
    _when(s, t) { return s.step === "month" ? dt(t, { month: "long", year: "numeric" }) : s.step === "day" ? dt(t, { weekday: "short", day: "numeric", month: "long" }) : `${dm(t)}, ${hm(t)}`; }
    _stackChart(w, s) {
      const L = 38, n = s.rows.length, bw = (w - L) / n;
      const x = (i) => L + (i + 0.5) * bw;
      const max = Math.max(...s.rows.map((r) => Math.max(r.gen ? sum(r.gen) : 0, r.load || 0)));
      const ticks = nice(max), top = ticks[ticks.length - 1];
      const gap = bw > 6 ? 2 : 0;
      return {
        label: "Erzeugung nach Energieträger und Last im Zeitverlauf", x,
        index: (px) => { const i = Math.floor((px - L) / bw); return i >= 0 && i < n ? i : null; },
        tip: (i) => {
          const r = s.rows[i];
          if (!r.gen) return null;
          return `<b>${this._when(s, r.t)}</b>${this._groups(r.gen).reverse().map((g) => `<br><i class="dot" style="--c:var(--${g})"></i>${esc(this._name(g))} ${num(r.gen[g])}`).join("")}<br>Last ${num(r.load)} ${s.unit}`;
        },
        svg: (h) => {
          const y = (v) => h - 24 - ((h - 34) * v) / top;
          let out = this._axis(ticks, y, w, L, (v) => num(v, top < 5 ? 1 : 0));
          s.rows.forEach((r, i) => {
            if (!r.gen) return;
            let acc = 0;
            for (const g of this._groups(r.gen)) {
              const a = y(acc), b = y((acc += r.gen[g]));
              const hh = a - b - (gap && a - b > 4 ? 1.5 : 0);
              if (hh > 0) out += `<rect x="${(L + i * bw + gap / 2).toFixed(2)}" y="${b.toFixed(2)}" width="${(bw - gap + (gap ? 0 : 0.4)).toFixed(2)}" height="${hh.toFixed(2)}" fill="var(--${g})"/>`;
            }
          });
          out += this._line(s.rows.map((r, i) => (r.load == null ? null : [x(i), y(r.load)])), "var(--ink)", 2.5);
          return out + this._xlabels(s, (i) => (n > 30 && s.step === "hour" ? L + i * bw : x(i)), h, w);
        },
      };
    }
    _line(pts, color, width = 2, dash = "") {
      let d = "", pen = false;
      for (const p of pts) { if (!p) { pen = false; continue; } d += `${pen ? "L" : "M"}${p[0].toFixed(1)} ${p[1].toFixed(1)}`; pen = true; }
      return `<path d="${d}" fill="none" stroke="${color}" stroke-width="${width}" stroke-linejoin="round" stroke-linecap="round"${dash ? ` stroke-dasharray="${dash}"` : ""}/>`;
    }
    _tradeChart(w, s) {
      const L = 38, n = s.rows.length, bw = (w - L) / n, x = (i) => L + (i + 0.5) * bw;
      const ticks = nice(Math.max(...s.rows.map((r) => Math.max(r.imp || 0, r.exp || 0)))), top = ticks[ticks.length - 1];
      const gap = bw > 6 ? 2 : 0;
      return {
        label: "Import nach oben, Export nach unten", x,
        index: (px) => { const i = Math.floor((px - L) / bw); return i >= 0 && i < n ? i : null; },
        tip: (i) => { const r = s.rows[i]; return r.imp == null ? null : `<b>${this._when(s, r.t)}</b><br><i class="dot" style="--c:var(--imp)"></i>Import ${num(r.imp)} ${s.unit}<br><i class="dot" style="--c:var(--exp)"></i>Export ${num(r.exp)} ${s.unit}`; },
        svg: (h) => {
          const mid = (h - 16) / 2, y = (v) => mid - ((mid - 8) * v) / top;
          const t2 = [-top, -top / 2, 0, top / 2, top];
          let out = this._axis(t2, y, w, L, (v) => num(Math.abs(v), top < 5 ? 1 : 0));
          s.rows.forEach((r, i) => {
            if (r.imp == null) return;
            const X = (L + i * bw + gap / 2).toFixed(2), W = (bw - gap + (gap ? 0 : 0.4)).toFixed(2);
            out += `<rect x="${X}" y="${y(r.imp).toFixed(2)}" width="${W}" height="${(y(0) - y(r.imp)).toFixed(2)}" fill="var(--imp)"/><rect x="${X}" y="${(y(0) + 1).toFixed(2)}" width="${W}" height="${Math.max(0, y(-r.exp) - y(0) - 1).toFixed(2)}" fill="var(--exp)"/>`;
          });
          return out + this._xlabels(s, (i) => (n > 30 && s.step === "hour" ? L + i * bw : x(i)), h, w);
        },
      };
    }
    _cfChart(w, rows, o) {
      const L = 38, n = rows.length, x = (i) => L + ((w - L) * i) / Math.max(1, n - 1);
      const ticks = nice(Math.max(o.tense * 1.3, ...rows.map((r) => Math.max(r[1] || 0, r[2] || 0)))), top = ticks[ticks.length - 1];
      return {
        label: "Auslastung von Wind und Solar in Prozent der installierten Leistung", x,
        index: (px) => { const i = Math.round(((px - L) / (w - L)) * (n - 1)); return i >= 0 && i < n ? i : null; },
        tip: (i) => `<b>${dm(rows[i][0])}, ${hm(rows[i][0])}</b><br>Auslastung ${num(rows[i][1])} %<br>48-Stunden-Mittel ${num(rows[i][2])} %`,
        svg: (h) => {
          const y = (v) => h - 24 - ((h - 34) * v) / top;
          let out = this._axis(ticks, y, w, L, (v) => `${num(v, 0)} %`);
          out += `<line x1="${L}" x2="${w}" y1="${y(o.low)}" y2="${y(o.low)}" stroke="var(--l3)" stroke-width="2" stroke-dasharray="6 5"/>`;
          out += this._line(rows.map((r, i) => (r[1] == null ? null : [x(i), y(r[1])])), "var(--wind_onshore)", 2);
          out += this._line(rows.map((r, i) => (r[2] == null ? null : [x(i), y(r[2])])), "var(--ink)", 3);
          const marks = [];
          rows.forEach((r, i) => { const d = dt(r[0], { weekday: "short", day: "numeric", month: "short" }); if (!marks.length || marks[marks.length - 1][1] !== d) marks.push([x(i), d]); });
          if (marks.length > 1 && marks[1][0] - marks[0][0] < 90) marks.shift();
          for (const [X, d] of marks) if (X < w - 60) out += `<text x="${X}" y="${h - 6}">${d}</text>`;
          return out;
        },
      };
    }
    _monthChart(w, series, unit) {
      const L = 38, gw_ = (w - L) / 12, k = series.length, bw = Math.min(16, (gw_ - 6) / k);
      const ticks = nice(Math.max(0, ...series.flatMap((s) => s.values.filter((v) => v != null)))), top = ticks[ticks.length - 1];
      const x = (i) => L + (i + 0.5) * gw_;
      return {
        label: "Monatswerte je Jahr", x,
        index: (px) => { const i = Math.floor((px - L) / gw_); return i >= 0 && i < 12 ? i : null; },
        tip: (i) => `<b>${MONTHS[i]}</b>${series.map((s) => (s.values[i] == null ? "" : `<br><i class="dot" style="--c:var(--${s.color})"></i>${s.name}: ${num(s.values[i])} ${unit}`)).join("")}`,
        svg: (h) => {
          const y = (v) => h - 24 - ((h - 34) * v) / top;
          let out = this._axis(ticks, y, w, L, (v) => num(v, top < 5 ? 1 : 0));
          series.forEach((s, j) => s.values.forEach((v, i) => {
            if (v == null) return;
            const X = x(i) - (k * bw) / 2 + j * bw + 1, hh = y(0) - y(v), r = Math.min(3, hh);
            out += `<path d="M${X} ${y(0)}V${y(v) + r}q0 -${r} ${r} -${r}h${Math.max(0, bw - 2 - 2 * r)}q${r} 0 ${r} ${r}V${y(0)}z" fill="var(--${s.color})"/>`;
          }));
          return out + MONTHS.map((m, i) => (w < 420 && i % 2 ? "" : `<text x="${x(i)}" y="${h - 6}" text-anchor="middle">${m}</text>`)).join("");
        },
      };
    }
    _durChart(w, series) {
      const L = 38, x = (i) => L + ((w - L - 8) * i) / 100;
      const all = series.flatMap((s) => s.values);
      const hi = nice(Math.max(1, ...all)), step = hi[1] - hi[0], lo = Math.min(0, ...all);
      const ticks = [...Array(Math.ceil(-lo / step)).keys()].map((i) => -(i + 1) * step).reverse().concat(hi);
      const a = ticks[0], b = ticks[ticks.length - 1];
      return {
        label: "Dauerlinie der Residuallast je Jahr", x,
        index: (px) => { const i = Math.round(((px - L) / (w - L - 8)) * 100); return i >= 0 && i <= 100 ? i : null; },
        tip: (i) => `<b>${i} % der Stunden</b>${series.map((s) => (s.values.length ? `<br><i class="dot" style="--c:var(--${s.color})"></i>${s.name}: ab ${num(s.values[i])} GW` : "")).join("")}`,
        svg: (h) => {
          const y = (v) => h - 24 - ((h - 34) * (v - a)) / (b - a);
          let out = this._axis(ticks, y, w, L, (v) => num(v, step < 1 ? 2 : 0));
          out += `<line x1="${L}" x2="${w}" y1="${y(0)}" y2="${y(0)}" stroke="var(--dim)" stroke-width="1.5"/>`;
          for (const s of series) out += this._line(s.values.map((v, i) => [x(i), y(v)]), `var(--${s.color})`, 2);
          return out + [0, 25, 50, 75, 100].map((p) => `<text x="${x(p)}" y="${h - 6}" text-anchor="${p === 100 ? "end" : p ? "middle" : "start"}">${p} %</text>`).join("");
        },
      };
    }
  }
  if (!customElements.get("energielage-card")) customElements.define("energielage-card", EnergielageCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: "energielage-card", name: "Energielage Deutschland", description: "Strommix, Import/Export und Dunkelflauten" });
})();
