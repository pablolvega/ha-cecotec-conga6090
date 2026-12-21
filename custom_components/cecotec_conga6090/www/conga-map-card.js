/*
 * Tarjeta del mapa para la integración cecotec_conga6090 (no oficial).
 *
 * Diseño propio: mapa interactivo con estancias de colores, selección de estancias, zonas,
 * dividir, unir y renombrar, potencia y agua, programaciones e historial.
 *
 *   type: custom:conga-map-card
 *   entity: vacuum.mi_robot
 *
 * Los datos llegan de /api/cecotec_conga6090/map/<entity_id>; las órdenes son servicios de HA.
 */
const DOMAIN = "cecotec_conga6090";
const VERSION = "0.2.0";

const ROOM_COLORS = [
  [126, 178, 221], [244, 162, 97], [131, 197, 145], [229, 133, 155], [181, 156, 214],
  [236, 201, 104], [102, 194, 190], [214, 150, 120], [150, 170, 110], [170, 140, 190],
];
const FLOOR = [214, 218, 224];
const WALL = [72, 80, 94];
const MAX_ZONES = 5;
const DAY_KEYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];

const I18N = {
  es: {
    map: "Mapa", plans: "Programaciones", history: "Historial",
    states: { docked: "En la base", idle: "Parado", cleaning: "Limpiando", paused: "En pausa",
              returning: "Volviendo a la base", unknown: "Desconocido" },
    modes: { rooms: "Estancias", zone: "Zona", split: "Dividir", merge: "Unir", rename: "Nombre" },
    hint: {
      rooms: "Toca las estancias que quieras limpiar (en ese orden).",
      zone: "Arrastra sobre el mapa para marcar hasta 5 zonas.",
      split: "Toca una estancia y arrastra una línea por donde dividirla.",
      merge: "Toca dos o más estancias vecinas para unirlas.",
      rename: "Toca una estancia para cambiarle el nombre.",
    },
    cleanAll: "Limpiar todo", cleanRooms: (n) => `Limpiar ${n} ${n === 1 ? "estancia" : "estancias"}`,
    cleanZones: (n) => `Limpiar ${n} ${n === 1 ? "zona" : "zonas"}`, clearZones: "Borrar zonas",
    doSplit: "Dividir", doMerge: "Unir", save: "Guardar", cancel: "Cancelar", clear: "Quitar selección",
    start: "Empezar", pause: "Pausa", resume: "Seguir", dock: "A la base", refresh: "Actualizar mapa",
    power: "Potencia", water: "Agua", twice: "Doble pasada",
    modeOpt: ["Auto", "Bordes"], mode: "Modo", carpet: "Turbo en alfombras", carpetShort: "Alfombra",
    fan: { off: "Apagada", eco: "Eco", normal: "Normal", turbo: "Turbo", auto: "Auto" },
    waterOpt: { off: "Sin agua", low: "Baja", medium: "Media", high: "Alta" },
    battery: "Batería", area: "Superficie", time: "Tiempo", room: "Estancia",
    cloudOther: (s) => `Otra sesión con la misma cuenta (¿la app del móvil?) está conectada. Home Assistant volverá a intentarlo en ${s} s; tus órdenes reconectan al momento.`,
    cloudOff: "Sin conexión con la nube.", cached: "Estado guardado en la nube (el robot no responde).",
    noMap: "Todavía no hay mapa.", loading: "Cargando…",
    noMapHint: "Pulsa Empezar: el robot crea el mapa en su primera limpieza y aquí se va dibujando mientras limpia.",
    stop: "Detener", nextPlan: "Próxima", noNextPlan: "No hay ninguna limpieza programada activa.",
    newPlan: "Nueva programación", edit: "Editar", del: "Borrar", name: "Nombre", hour: "Hora",
    days: "Días", rooms: "Estancias", repeat: "Repetir cada semana", enabled: "Activa",
    delConfirm: (n) => `¿Borrar la programación «${n}»?`,
    mapEditConfirm: "Cambiar las estancias del mapa puede borrar las programaciones del robot. ¿Seguir?",
    allRooms: "Todas", roomOrder: "Orden y ajustes de cada estancia", up: "Subir", down: "Bajar", noPlans: "No hay programaciones.",
    dayShort: ["L", "M", "X", "J", "V", "S", "D"],
    dayLong: ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"],
    histEmpty: "Sin limpiezas en estos días.", histTotal: (n, a, t) => `${n} ${n === 1 ? "limpieza" : "limpiezas"} · ${a} m² · ${t}`,
    days30: "Últimos 30 días", histStart: "Inicio", histEnd: "Fin", histDuration: "Duración",
    histStatus: "Resultado", histDone: "Completada", histStopped: "Interrumpida", histMap: "Mapa",
    histNoImage: "Sin imagen de esta limpieza.", histImgError: "No se pudo cargar la imagen.",
    newName: "Nombre nuevo", splitRoom: (r) => `Dividir «${r}»`,
    allRooms: "Todas", min: "min", fault: "Aviso del robot", orderHint: "orden",
    done: "Hecho",
  },
  en: {
    map: "Map", plans: "Schedules", history: "History",
    states: { docked: "Docked", idle: "Idle", cleaning: "Cleaning", paused: "Paused",
              returning: "Returning", unknown: "Unknown" },
    modes: { rooms: "Rooms", zone: "Zone", split: "Split", merge: "Merge", rename: "Rename" },
    hint: {
      rooms: "Tap the rooms to clean (in that order).",
      zone: "Drag on the map to mark up to 5 zones.",
      split: "Tap a room and drag a line where to split it.",
      merge: "Tap two or more neighbouring rooms to merge them.",
      rename: "Tap a room to rename it.",
    },
    cleanAll: "Clean everything", cleanRooms: (n) => `Clean ${n} room${n === 1 ? "" : "s"}`,
    cleanZones: (n) => `Clean ${n} zone${n === 1 ? "" : "s"}`, clearZones: "Clear zones",
    doSplit: "Split", doMerge: "Merge", save: "Save", cancel: "Cancel", clear: "Clear selection",
    start: "Start", pause: "Pause", resume: "Resume", dock: "Dock", refresh: "Refresh map",
    power: "Suction", water: "Water", twice: "Two passes",
    modeOpt: ["Auto", "Edges"], mode: "Mode", carpet: "Carpet boost", carpetShort: "Carpet",
    fan: { off: "Off", eco: "Eco", normal: "Normal", turbo: "Turbo", auto: "Auto" },
    waterOpt: { off: "No water", low: "Low", medium: "Medium", high: "High" },
    battery: "Battery", area: "Area", time: "Time", room: "Room",
    cloudOther: (s) => `Another session with the same account (the phone app?) is connected. Home Assistant will retry in ${s} s; your commands reconnect right away.`,
    cloudOff: "No connection to the cloud.", cached: "Status cached in the cloud (robot not answering).",
    noMap: "No map yet.", loading: "Loading…",
    noMapHint: "Press Start: the robot creates the map on its first cleaning, drawn here as it cleans.",
    stop: "Stop", nextPlan: "Next", noNextPlan: "No active scheduled cleaning.",
    newPlan: "New schedule", edit: "Edit", del: "Delete", name: "Name", hour: "Time",
    days: "Days", rooms: "Rooms", repeat: "Repeat weekly", enabled: "Enabled",
    delConfirm: (n) => `Delete schedule "${n}"?`,
    mapEditConfirm: "Changing the map rooms may delete the robot's schedules. Continue?",
    allRooms: "All", roomOrder: "Order and settings of each room", up: "Move up", down: "Move down", noPlans: "No schedules.",
    dayShort: ["M", "T", "W", "T", "F", "S", "S"],
    dayLong: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    histEmpty: "No cleanings in these days.", histTotal: (n, a, t) => `${n} ${n === 1 ? "cleaning" : "cleanings"} · ${a} m² · ${t}`,
    days30: "Last 30 days", histStart: "Start", histEnd: "End", histDuration: "Duration",
    histStatus: "Result", histDone: "Completed", histStopped: "Interrupted", histMap: "Map",
    histNoImage: "No image for this cleaning.", histImgError: "Couldn't load the image.",
    newName: "New name", splitRoom: (r) => `Split "${r}"`,
    allRooms: "All", min: "min", fault: "Robot warning", orderHint: "order",
    done: "Done",
  },
};

function roomOf(v) {
  if (v >= 10 && v <= 49) return v;
  if (v >= 60 && v <= 99) return v - 50;
  return null;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function inflate(b64) {
  const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const stream = new Blob([bin]).stream().pipeThrough(new DecompressionStream("deflate"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

function fmtMinutes(min) {
  const h = Math.floor(min / 60), m = min % 60;
  return h ? `${h} h ${m} min` : `${m} min`;
}

class CongaMapCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = "map";
    this._mode = "rooms";
    this._selected = [];
    this._zones = [];
    this._split = null; // {room, a:[x,y], b:[x,y]} en celdas del svg
    this._renameRoom = null;
    this._view = null; // viewBox {x,y,w,h}
    this._pointers = new Map();
    this._busy = false;
    this._twice = false;
    this._history = null;
    this._histOpen = null;   // índice de la limpieza abierta en el historial
    this._histImgs = {};     // image → {url} | {error} | {loading}
    this._planEdit = null;
    this._sig = "";
    this._data = null;
    this._grid = null;
  }

  static getStubConfig(hass) {
    const ent = Object.values(hass.entities || {}).find((e) => e.platform === DOMAIN && e.entity_id.startsWith("vacuum."));
    return { entity: ent ? ent.entity_id : "vacuum.robot" };
  }

  setConfig(config) {
    if (!config || !config.entity || !config.entity.startsWith("vacuum.")) {
      throw new Error("Indica entity: vacuum.<robot>");
    }
    this._config = config;
    this._sig = "";
    if (this._hass) this._scheduleFetch(0);
  }

  getCardSize() { return 10; }
  getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

  get _t() {
    const lang = (this._hass?.locale?.language || this._hass?.language || "en").slice(0, 2);
    return I18N[lang] || I18N.en;
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._config) return;
    if (!this.shadowRoot.firstChild) this._renderShell();
    // Se vuelve a pedir el mapa cuando cambia cualquier entidad del robot.
    const dev = hass.entities?.[this._config.entity]?.device_id;
    const ids = dev ? Object.values(hass.entities).filter((e) => e.device_id === dev).map((e) => e.entity_id)
                    : [this._config.entity];
    const sig = ids.map((id) => `${id}=${hass.states[id]?.last_updated}`).join("|");
    if (sig !== this._sig) {
      this._sig = sig;
      this._scheduleFetch(this._data ? 600 : 0);
    }
  }

  _scheduleFetch(delay) {
    clearTimeout(this._fetchTimer);
    this._fetchTimer = setTimeout(() => this._fetch(), delay);
  }

  async _fetch() {
    try {
      const data = await this._hass.callApi("GET", `${DOMAIN}/map/${this._config.entity}`);
      const map = data.map;
      if (map && (!this._data?.map || this._data.map.grid !== map.grid)) {
        this._grid = await inflate(map.grid);
        this._image = null;
        if (!this._view || this._data?.map?.width !== map.width || this._data?.map?.height !== map.height) {
          this._view = { x: 0, y: 0, w: map.width, h: map.height };
        }
      }
      this._data = data;
      this._error = null;
    } catch (err) {
      this._error = err?.body?.message || err?.message || String(err);
    }
    this._render();
  }

  // ------------------------------------------------------------------ geometría

  _toSvg(x, y) { // metros → svg
    const m = this._data.map;
    return [(x - m.min_x) / m.resolution - m.x0, m.height - ((y - m.min_y) / m.resolution - m.y0)];
  }

  _toWorld(sx, sy) { // svg → metros
    const m = this._data.map;
    return [m.min_x + (sx + m.x0) * m.resolution, m.min_y + (m.height - sy + m.y0) * m.resolution];
  }

  _roomAtSvg(sx, sy) {
    const m = this._data.map;
    const i = Math.floor(sx), j = Math.floor(m.height - sy);
    if (i < 0 || j < 0 || i >= m.width || j >= m.height) return null;
    return roomOf(this._grid[j * m.width + i]);
  }

  _eventSvg(ev) {
    const svg = this.shadowRoot.querySelector("svg.map");
    const pt = svg.createSVGPoint();
    pt.x = ev.clientX; pt.y = ev.clientY;
    const p = pt.matrixTransform(svg.getScreenCTM().inverse());
    return [p.x, p.y];
  }

  _roomColor(id) {
    const rooms = this._data.map.rooms.map((r) => r.id).sort((a, b) => a - b);
    const idx = Math.max(0, rooms.indexOf(id));
    return ROOM_COLORS[idx % ROOM_COLORS.length];
  }

  _mapImage() {
    const m = this._data.map;
    const key = `${this._mode}|${this._selected.join(",")}|${this._split?.room ?? ""}|${this._renameRoom ?? ""}`;
    if (this._image && this._imageKey === key) return this._image;
    const canvas = document.createElement("canvas");
    canvas.width = m.width; canvas.height = m.height;
    const ctx = canvas.getContext("2d");
    const img = ctx.createImageData(m.width, m.height);
    const focus = new Set(this._mode === "split" ? (this._split ? [this._split.room] : [])
      : this._mode === "rename" ? (this._renameRoom != null ? [this._renameRoom] : []) : this._selected);
    const dim = focus.size > 0 && this._mode !== "zone";
    const colors = {};
    for (const r of m.rooms) colors[r.id] = this._roomColor(r.id);
    for (let j = 0; j < m.height; j++) {
      const row = m.height - 1 - j;
      for (let i = 0; i < m.width; i++) {
        const v = this._grid[j * m.width + i];
        const o = (row * m.width + i) * 4;
        let c = null, a = 255;
        const room = roomOf(v);
        if (room != null) {
          c = colors[room] || ROOM_COLORS[room % ROOM_COLORS.length];
          if (v >= 60) c = c.map((x) => Math.min(255, x + 25));
          if (dim && !focus.has(room)) { c = c.map((x) => Math.round(x * 0.35 + 200 * 0.65)); }
        } else if (v === 255) c = WALL;
        else if (v !== 0) c = FLOOR;
        if (!c) { a = 0; c = [0, 0, 0]; }
        img.data[o] = c[0]; img.data[o + 1] = c[1]; img.data[o + 2] = c[2]; img.data[o + 3] = a;
      }
    }
    ctx.putImageData(img, 0, 0);
    this._image = canvas.toDataURL();
    this._imageKey = key;
    return this._image;
  }

  // ------------------------------------------------------------------ servicios

  async _call(domain, service, data = {}, target = true) {
    if (this._busy) return;
    this._busy = true;
    this._render();
    try {
      const payload = target ? { entity_id: this._config.entity, ...data } : data;
      await this._hass.callService(domain, service, payload);
      return true;
    } catch (err) {
      this._toast(err?.message || String(err));
      return false;
    } finally {
      this._busy = false;
      this._render();
    }
  }

  _toast(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", { detail: { message }, bubbles: true, composed: true }));
  }


  // ------------------------------------------------------------------ render

  _renderShell() {
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card><div class="root"></div></ha-card>`;
    const root = this.shadowRoot.querySelector(".root");
    root.addEventListener("click", (ev) => this._onClick(ev));
    root.addEventListener("change", (ev) => this._onChange(ev));
    root.addEventListener("keydown", (ev) => {  // Enter en el campo de nombre = Guardar
      if (ev.key === "Enter" && ev.target.dataset?.keep === "rename") this.shadowRoot.querySelector('button[data-act="rename"]')?.click();
    });
    root.addEventListener("pointerdown", (ev) => this._onPointerDown(ev));
    root.addEventListener("pointermove", (ev) => this._onPointerMove(ev));
    root.addEventListener("pointerup", (ev) => this._onPointerUp(ev));
    root.addEventListener("pointercancel", (ev) => this._onPointerUp(ev));
    root.addEventListener("wheel", (ev) => this._onWheel(ev), { passive: false });
  }

  _render() {
    if (!this.shadowRoot.firstChild) this._renderShell();
    const root = this.shadowRoot.querySelector(".root");
    const t = this._t;
    const d = this._data;
    if (!d) {
      root.innerHTML = `<div class="msg">${esc(this._error || t.loading)}</div>`;
      return;
    }
    const focused = this.shadowRoot.activeElement;
    const keep = focused && focused.dataset?.keep ? { key: focused.dataset.keep, value: focused.value, pos: focused.selectionStart } : null;
    root.innerHTML = `
      ${this._headerHtml()}
      ${this._bannerHtml()}
      <div class="tabs">
        ${["map", "plans", "history"].map((k) => `<button class="tab ${this._tab === k ? "on" : ""}" data-tab="${k}">${t[k]}</button>`).join("")}
      </div>
      ${this._tab === "map" ? this._mapTabHtml() : this._tab === "plans" ? this._plansHtml() : this._historyHtml()}
    `;
    root.querySelectorAll("[data-indeterminate]").forEach((el) => { el.indeterminate = true; });
    if (keep) {
      const el = root.querySelector(`[data-keep="${keep.key}"]`);
      if (el) { el.value = keep.value; el.focus(); try { el.setSelectionRange(keep.pos, keep.pos); } catch (_) { /* */ } }
    }
  }

  // Texto del error en el idioma de HA, del sensor «Error» del mismo dispositivo; si no, el código.
  _faultText(s) {
    const dev = this._hass.entities?.[this._config.entity]?.device_id;
    const ent = dev && Object.values(this._hass.entities).find(
      (e) => e.device_id === dev && e.platform === DOMAIN && e.translation_key === "error");
    const st = ent && this._hass.states[ent.entity_id];
    if (st && st.state !== "none" && this._hass.formatEntityState) return this._hass.formatEntityState(st);
    return String(s.fault_code);
  }

  _headerHtml() {
    const t = this._t, s = this._data.status;
    const name = this._hass.states[this._config.entity]?.attributes?.friendly_name || this._config.entity;
    if (!s) return `<div class="head"><div class="name">${esc(this._config.title || name)}</div></div>`;
    const icon = s.charging ? "mdi:battery-charging" : s.battery > 80 ? "mdi:battery" : s.battery > 40 ? "mdi:battery-50" : "mdi:battery-20";
    const roomName = s.cleaning_room_id ? (this._data.rooms.find((r) => r.id === s.cleaning_room_id)?.name || "") : "";
    const active = s.state === "cleaning";
    const paused = s.state === "paused";
    return `
      <div class="head">
        <div class="name">${esc(this._config.title || name)}</div>
        <div class="state ${esc(s.state)}">${esc(t.states[s.state] || s.state)}${roomName ? ` · ${esc(roomName)}` : ""}</div>
        <div class="stats">
          <span title="${t.battery}"><ha-icon icon="${icon}"></ha-icon>${s.battery}%</span>
          <span title="${t.area}"><ha-icon icon="mdi:texture-box"></ha-icon>${s.clean_area_m2} m²</span>
          <span title="${t.time}"><ha-icon icon="mdi:timer-outline"></ha-icon>${s.clean_time_min} ${t.min}</span>
          ${s.problem ? `<span class="warn" title="${t.fault} (${s.fault_code})"><ha-icon icon="mdi:alert"></ha-icon>${esc(this._faultText(s))}</span>` : ""}
        </div>
        <div class="controls">
          ${active ? `<button class="ctl" data-act="pause" ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:pause"></ha-icon>${t.pause}</button>`
                   : `<button class="ctl" data-act="start" ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:play"></ha-icon>${paused ? t.resume : t.start}</button>`}
          ${active || paused || s.state === "returning" ? `<button class="ctl" data-act="stop" ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:stop"></ha-icon>${t.stop}</button>` : ""}
          <button class="ctl" data-act="dock" ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:home-import-outline"></ha-icon>${t.dock}</button>
        </div>
      </div>`;
  }

  _bannerHtml() {
    const t = this._t, c = this._data.cloud;
    let html = "";
    if (c.other_session) html += `<div class="banner"><ha-icon icon="mdi:cellphone-link"></ha-icon><span>${esc(t.cloudOther(c.retry_in))}</span></div>`;
    else if (!c.connected) html += `<div class="banner"><ha-icon icon="mdi:cloud-off-outline"></ha-icon><span>${esc(t.cloudOff)}</span></div>`;
    if (this._data.status?.from_cloud_cache) html += `<div class="banner soft"><span>${esc(t.cached)}</span></div>`;
    if (this._error) html += `<div class="banner"><span>${esc(this._error)}</span></div>`;
    return html;
  }

  _mapTabHtml() {
    const t = this._t, d = this._data;
    if (!d.map) return `<div class="msg">${t.noMap}<div class="hint">${t.noMapHint}</div></div>`;
    const modes = ["rooms", "zone", "split", "merge", "rename"];
    return `
      <div class="modes">
        ${modes.map((m) => `<button class="mode ${this._mode === m ? "on" : ""}" data-mode="${m}">${t.modes[m]}</button>`).join("")}
      </div>
      <div class="hint">${esc(t.hint[this._mode])}</div>
      <div class="mapbox">
        ${this._svgHtml()}
        <div class="zoom">
          <button data-zoom="in" title="+"><ha-icon icon="mdi:plus"></ha-icon></button>
          <button data-zoom="out" title="−"><ha-icon icon="mdi:minus"></ha-icon></button>
          <button data-zoom="reset" title="1:1"><ha-icon icon="mdi:fit-to-screen-outline"></ha-icon></button>
          <button data-act="refresh" title="${t.refresh}" ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:refresh"></ha-icon></button>
        </div>
      </div>
      ${this._actionsHtml()}
      ${this._prefsHtml()}`;
  }

  _svgHtml() {
    const d = this._data, m = d.map, v = this._view;
    const px = Math.max(v.w, v.h) / 300; // unidad de dibujo ≈ 1 px de pantalla a 300 px
    const image = `<image href="${this._mapImage()}" x="0" y="0" width="${m.width}" height="${m.height}" style="image-rendering:pixelated"/>`;
    return `<svg class="map" viewBox="${v.x} ${v.y} ${v.w} ${v.h}" preserveAspectRatio="xMidYMid meet">${image}<g class="ov">${this._overlayHtml()}</g></svg>`;
  }

  _overlayHtml() {
    const m = this._data.map, v = this._view;
    const px = Math.max(v.w, v.h) / 300;
    const parts = [];
    if (m.path.length > 1) {
      const pts = m.path.map(([x, y]) => this._toSvg(x, y).map((n) => n.toFixed(2)).join(",")).join(" ");
      parts.push(`<polyline class="path" points="${pts}" stroke-width="${(px * 1.2).toFixed(3)}"/>`);
    }
    for (const a of [...m.virtual_walls, ...m.areas]) {
      const pts = a.points.map(([x, y]) => this._toSvg(x, y).join(",")).join(" ");
      parts.push(`<polygon class="area" points="${pts}" stroke-width="${px}"/>`);
    }
    // Zonas
    this._zones.forEach((z, idx) => {
      const x = Math.min(z[0], z[2]), y = Math.min(z[1], z[3]);
      const w = Math.abs(z[2] - z[0]), h = Math.abs(z[3] - z[1]);
      parts.push(`<rect class="zone" x="${x}" y="${y}" width="${w}" height="${h}" stroke-width="${px * 1.5}"/>`);
      if (this._mode === "zone") {
        parts.push(`<g class="zdel" data-zone="${idx}"><circle cx="${x + w}" cy="${y}" r="${px * 9}"/><text x="${x + w}" y="${y}" font-size="${px * 13}">×</text></g>`);
      }
    });
    if (this._drawing) {
      const z = this._drawing;
      parts.push(`<rect class="zone drawing" x="${Math.min(z[0], z[2])}" y="${Math.min(z[1], z[3])}" width="${Math.abs(z[2] - z[0])}" height="${Math.abs(z[3] - z[1])}" stroke-width="${px * 1.5}"/>`);
    }
    if (this._split?.a && this._split?.b) {
      const [a, b] = [this._split.a, this._split.b];
      parts.push(`<line class="split" x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}" stroke-width="${px * 2.5}"/>`);
      parts.push(`<circle class="handle" data-handle="a" cx="${a[0]}" cy="${a[1]}" r="${px * 7}"/>`);
      parts.push(`<circle class="handle" data-handle="b" cx="${b[0]}" cy="${b[1]}" r="${px * 7}"/>`);
    }
    // Base y robot
    if (m.charger) {
      const [cx, cy] = this._toSvg(m.charger.x, m.charger.y);
      parts.push(`<g class="dock"><rect x="${cx - px * 6}" y="${cy - px * 6}" width="${px * 12}" height="${px * 12}" rx="${px * 3}"/>
        <path d="M${cx - px * 3},${cy + px * 2} L${cx},${cy - px * 2.5} L${cx + px * 3},${cy + px * 2}" stroke-width="${px * 1.6}"/></g>`);
    }
    if (m.robot && (m.robot.x || m.robot.y)) {
      const [rx, ry] = this._toSvg(m.robot.x, m.robot.y);
      const phi = m.robot.phi || 0;
      const hx = rx + Math.cos(phi) * px * 7, hy = ry - Math.sin(phi) * px * 7;
      parts.push(`<g class="robot"><circle cx="${rx}" cy="${ry}" r="${px * 7}" stroke-width="${px * 1.5}"/>
        <line x1="${rx}" y1="${ry}" x2="${hx}" y2="${hy}" stroke-width="${px * 2}"/></g>`);
    }
    // Nombres de las estancias
    const order = this._mode === "rooms" ? this._selected : [];
    for (const r of m.rooms) {
      if (r.x == null || r.y == null || !r.on_map) continue;
      const [lx, ly] = this._toSvg(r.x, r.y);
      const n = order.indexOf(r.id);
      const badge = n >= 0 ? `<circle class="badge" cx="${lx}" cy="${ly - px * 15}" r="${px * 8}"/><text class="badgetxt" x="${lx}" y="${ly - px * 15}" font-size="${px * 10}">${n + 1}</text>` : "";
      parts.push(`${badge}<text class="label" x="${lx}" y="${ly}" font-size="${px * 11}" stroke-width="${px * 3}">${esc(r.name)}</text>`);
    }
    return parts.join("");
  }

  _renderOverlay() {
    const g = this.shadowRoot.querySelector("svg.map g.ov");
    if (g) g.innerHTML = this._overlayHtml(); else this._render();
  }

  _actionsHtml() {
    const t = this._t, busy = this._busy ? "disabled" : "";
    const rooms = this._data.map.rooms;
    const nameOf = (id) => rooms.find((r) => r.id === id)?.name ?? id;
    switch (this._mode) {
      case "rooms":
        return `<div class="actions">
          ${this._selected.length ? `<div class="chips">${this._selected.map((id, i) => `<span class="chip">${i + 1}. ${esc(nameOf(id))}</span>`).join("")}</div>` : ""}
          <div class="row">
            ${this._selected.length ? `<button class="btn flat" data-act="clear">${t.clear}</button>` : ""}
            <button class="btn" data-act="clean" ${busy}><ha-icon icon="mdi:broom"></ha-icon>${this._selected.length ? t.cleanRooms(this._selected.length) : t.cleanAll}</button>
          </div></div>`;
      case "zone":
        return `<div class="actions"><div class="row">
          ${this._zones.length ? `<button class="btn flat" data-act="clearzones">${t.clearZones}</button>` : ""}
          <button class="btn" data-act="cleanzones" ${this._zones.length ? busy : "disabled"}><ha-icon icon="mdi:selection-drag"></ha-icon>${t.cleanZones(this._zones.length)}</button>
        </div></div>`;
      case "split":
        return `<div class="actions"><div class="row">
          ${this._split ? `<span class="what">${esc(t.splitRoom(nameOf(this._split.room)))}</span><button class="btn flat" data-act="clear">${t.cancel}</button>` : ""}
          <button class="btn" data-act="split" ${this._split?.b ? busy : "disabled"}><ha-icon icon="mdi:vector-line"></ha-icon>${t.doSplit}</button>
        </div></div>`;
      case "merge":
        return `<div class="actions">
          ${this._selected.length ? `<div class="chips">${this._selected.map((id) => `<span class="chip">${esc(nameOf(id))}</span>`).join("")}</div>` : ""}
          <div class="row">
          ${this._selected.length ? `<button class="btn flat" data-act="clear">${t.clear}</button>` : ""}
          <button class="btn" data-act="merge" ${this._selected.length >= 2 ? busy : "disabled"}><ha-icon icon="mdi:vector-union"></ha-icon>${t.doMerge}</button>
        </div></div>`;
      case "rename":
        if (this._renameRoom == null) return `<div class="actions"></div>`;
        return `<div class="actions"><div class="row">
          <input class="text" data-keep="rename" maxlength="30" placeholder="${t.newName}" value="${esc(nameOf(this._renameRoom))}">
          <button class="btn flat" data-act="clear">${t.cancel}</button>
          <button class="btn" data-act="rename" ${busy}><ha-icon icon="mdi:check"></ha-icon>${t.save}</button>
        </div></div>`;
      default:
        return "";
    }
  }

  _prefsHtml() {
    const t = this._t, s = this._data.status;
    if (!s || !(this._mode === "rooms" || this._mode === "zone")) return "";
    const water = Object.entries(this._data.water_options);
    // Potencia y agua viajan con la orden de limpieza (por estancia), así que solo valen para estancias.
    const roomsMode = this._mode === "rooms";
    const power = this._power ?? s.wind_power ?? 2;
    const wl = this._water ?? s.water_level ?? 10;
    return `<div class="prefs">
      ${roomsMode ? `<div class="pref"><span class="plabel">${t.power}</span><div class="seg">
        ${this._data.fan_speeds.slice(0, 4).map((f, i) => `<button class="${power === i ? "on" : ""}" data-fan="${i}">${t.fan[f] || f}</button>`).join("")}
      </div></div>
      <div class="pref"><span class="plabel">${t.water}</span><div class="seg">
        ${water.map(([k, v]) => `<button class="${wl === v ? "on" : ""}" data-water="${v}">${t.waterOpt[k] || k}</button>`).join("")}
      </div></div>` : ""}
      <label class="pref check"><input type="checkbox" data-twice ${this._twice ? "checked" : ""}> ${t.twice}</label>
    </div>`;
  }

  // ------------------------------------------------------------------ programaciones

  _plansHtml() {
    const t = this._t, plans = this._data.plans;
    if (this._planEdit) return this._planEditorHtml();
    if (plans == null) return `<div class="msg">${t.loading}</div>`;
    const list = plans.length ? plans.map((p) => `
      <div class="plan ${p.enabled ? "" : "off"}">
        <div class="ptime">${esc(p.time)}</div>
        <div class="pbody">
          <div class="pname">${esc(p.name)}</div>
          <div class="pdays">${t.dayShort.map((d, i) => `<span class="${p.weekdays.includes(i) ? "on" : ""}">${d}</span>`).join("")}</div>
          <div class="prooms">${esc(p.rooms.map((r) => r.name).join(" · "))}</div>
        </div>
        <div class="pact">
          ${p.switch ? `<label class="switch"><input type="checkbox" data-plan-toggle="${esc(p.switch)}" ${p.enabled ? "checked" : ""}><span></span></label>` : ""}
          <button class="icon" data-plan-edit="${p.id}" title="${t.edit}"><ha-icon icon="mdi:pencil"></ha-icon></button>
          <button class="icon" data-plan-del="${p.id}" title="${t.del}"><ha-icon icon="mdi:delete-outline"></ha-icon></button>
        </div>
      </div>`).join("") : `<div class="msg">${t.noPlans}</div>`;
    const np = this._data.next_plan;
    const lang = this._hass.locale?.language || "es";
    // En la zona horaria de Home Assistant, que es la del robot (no la del navegador).
    const when = np && new Intl.DateTimeFormat(lang, { weekday: "long", day: "numeric", month: "long", hour: "2-digit",
      minute: "2-digit", timeZone: this._hass.config?.time_zone || undefined }).format(new Date(np.at));
    const next = `<div class="pnext"><ha-icon icon="mdi:calendar-clock"></ha-icon>${np
      ? `<span>${t.nextPlan}: <b>${esc(when)}</b> · ${esc(np.name)}</span>` : `<span>${t.noNextPlan}</span>`}</div>`;
    return `<div class="plans">${plans.length ? next : ""}${list}<div class="row"><button class="btn" data-act="newplan"><ha-icon icon="mdi:plus"></ha-icon>${t.newPlan}</button></div></div>`;
  }

  _planEditorHtml() {
    const t = this._t, e = this._planEdit;
    const rooms = this._data.rooms;
    const nameOf = (id) => rooms.find((r) => r.id === id)?.name ?? `#${id}`;
    const fans = this._data.fan_speeds.slice(0, 4);
    const waters = Object.entries(this._data.water_options);
    const same = (k) => e.rooms.length && e.rooms.every((r) => r[k] === e.rooms[0][k]) ? e.rooms[0][k] : null;
    const fanSel = (val, attr) => `<select class="sel" ${attr} title="${t.power}">
        ${val == null ? `<option value="" selected>—</option>` : ""}
        ${fans.map((f, i) => `<option value="${i}" ${val === i ? "selected" : ""}>${t.fan[f]}</option>`).join("")}</select>`;
    const waterSel = (val, attr) => `<select class="sel" ${attr} title="${t.water}">
        ${val == null ? `<option value="" selected>—</option>` : ""}
        ${waters.map(([k, v]) => `<option value="${v}" ${val === v ? "selected" : ""}>${t.waterOpt[k]}</option>`).join("")}</select>`;
    const box = (val, attr, label, title) => `<label class="x2" title="${title}"><input type="checkbox" ${attr} ${val ? "checked" : ""}
        ${val == null ? 'data-indeterminate="1"' : ""}>${label}</label>`;
    const twiceBox = (val, attr) => box(val, attr, "×2", t.twice);
    const carpetBox = (val, attr) => box(val, attr, t.carpetShort, t.carpet);
    const modeSel = (val, attr) => `<select class="sel" ${attr} title="${t.mode}">
        ${val == null ? `<option value="" selected>—</option>` : ""}
        ${t.modeOpt.map((m, i) => `<option value="${i}" ${val === i ? "selected" : ""}>${m}</option>`).join("")}</select>`;
    const controls = (r, i) => `<div class="pctl">
        ${modeSel(r.clean_mode, `data-prf="clean_mode" data-pri="${i}"`)}
        ${fanSel(r.wind_power, `data-prf="wind_power" data-pri="${i}"`)}
        ${waterSel(r.water_level, `data-prf="water_level" data-pri="${i}"`)}
        ${twiceBox(r.twice, `data-prf="twice" data-pri="${i}"`)}
        ${carpetBox(r.carpet, `data-prf="carpet" data-pri="${i}"`)}</div>`;
    const n = e.rooms.length;
    const rows = e.rooms.map((r, i) => `
      <div class="proomrow">
        <span class="pnum">${i + 1}</span><span class="pname2">${esc(nameOf(r.id))}</span>
        <button class="icon sm" data-pmove="${i}:-1" title="${t.up}" ${i === 0 ? "disabled" : ""}><ha-icon icon="mdi:chevron-up"></ha-icon></button>
        <button class="icon sm" data-pmove="${i}:1" title="${t.down}" ${i === n - 1 ? "disabled" : ""}><ha-icon icon="mdi:chevron-down"></ha-icon></button>
        ${controls(r, i)}
      </div>`).join("");
    const all = n > 1 ? `
      <div class="proomrow all">
        <span class="pnum"></span><span class="pname2">${t.allRooms}</span>
        <span class="icon sm"></span><span class="icon sm"></span>
        ${controls({ clean_mode: same("clean_mode"), wind_power: same("wind_power"), water_level: same("water_level"),
                     twice: same("twice"), carpet: same("carpet") }, "all")}
      </div>` : "";
    return `<div class="editor">
      <label>${t.name}<input class="text" data-keep="pname" data-pf="name" maxlength="30" value="${esc(e.name)}"></label>
      <label>${t.hour}<input class="text" type="time" data-pf="time" value="${esc(e.time)}"></label>
      <div class="flabel">${t.days}</div>
      <div class="daypick">${t.dayShort.map((d, i) => `<button class="${e.days.includes(i) ? "on" : ""}" data-pday="${i}" title="${t.dayLong[i]}">${d}</button>`).join("")}</div>
      <div class="flabel">${t.rooms}</div>
      <div class="chips pick">${rooms.map((r) => `<button class="chip ${e.rooms.some((x) => x.id === r.id) ? "on" : ""}" data-proom="${r.id}">${esc(r.name)}</button>`).join("")}</div>
      ${n ? `<div class="flabel">${t.roomOrder}</div><div class="proomlist">${rows}${all}</div>` : ""}
      <label class="check"><input type="checkbox" data-pf="repeat" ${e.repeat ? "checked" : ""}> ${t.repeat}</label>
      <label class="check"><input type="checkbox" data-pf="enabled" ${e.enabled ? "checked" : ""}> ${t.enabled}</label>
      <div class="row">
        <button class="btn flat" data-act="plancancel">${t.cancel}</button>
        <button class="btn" data-act="plansave" ${this._busy || !e.days.length || !n || !e.name.trim() ? "disabled" : ""}><ha-icon icon="mdi:check"></ha-icon>${t.save}</button>
      </div>
    </div>`;
  }

  _openPlanEditor(plan) {
    const known = this._data.rooms.map((r) => r.id);
    const room = (r) => ({ id: r.id, wind_power: r.wind_power ?? 2, water_level: r.water_level ?? 10, twice: !!r.twice_clean,
                           clean_mode: r.clean_mode ?? 0, carpet: !!r.carpet_boost });
    if (plan) {
      this._planEdit = {
        id: plan.id, name: plan.name, time: plan.time, days: [...plan.weekdays],
        rooms: plan.rooms.filter((r) => known.includes(r.id)).map(room),
        repeat: plan.repeat, enabled: plan.enabled,
      };
    } else {
      this._planEdit = { id: null, name: "", time: "09:00", days: [], rooms: known.map((id) => room({ id })),
                         repeat: true, enabled: true };
    }
  }

  _togglePlanRoom(id) {
    const e = this._planEdit;
    const i = e.rooms.findIndex((r) => r.id === id);
    if (i >= 0) { e.rooms.splice(i, 1); return; }
    const last = e.rooms[e.rooms.length - 1];  // la nueva copia los ajustes de la última
    e.rooms.push({ id, wind_power: last?.wind_power ?? 2, water_level: last?.water_level ?? 10, twice: last?.twice ?? false,
                   clean_mode: last?.clean_mode ?? 0, carpet: last?.carpet ?? false });
  }

  _setPlanRoom(index, field, value) {
    const targets = index === "all" ? this._planEdit.rooms : [this._planEdit.rooms[Number(index)]];
    for (const r of targets) if (r) r[field] = value;
  }

  async _savePlan() {
    const e = this._planEdit;
    const data = {
      name: e.name.trim(), time: `${e.time}:00`, days: [...e.days].sort().map((i) => DAY_KEYS[i]),
      rooms: e.rooms.map((r) => r.id), enabled: e.enabled, repeat: e.repeat,
      room_settings: e.rooms.map((r) => ({ room: r.id, wind_power: r.wind_power, water_level: r.water_level, twice_clean: r.twice,
                                           clean_mode: r.clean_mode, carpet_boost: r.carpet })),
    };
    if (e.id != null) data.plan = e.id;
    if (await this._call(DOMAIN, "save_plan", data)) { this._planEdit = null; this._render(); }
  }

  // ------------------------------------------------------------------ historial

  _historyHtml() {
    const t = this._t, h = this._history;
    if (!h) { this._loadHistory(); return `<div class="msg">${t.loading}</div>`; }
    if (h.error) return `<div class="msg">${esc(h.error)}</div>`;
    if (!h.records.length) return `<div class="msg">${t.histEmpty}</div>`;
    const area = h.records.reduce((a, r) => a + r.area_m2, 0);
    const time = h.records.reduce((a, r) => a + r.duration_min, 0);
    const lang = this._hass.locale?.language || "es";
    const fmt = new Intl.DateTimeFormat(lang, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    return `<div class="hist">
      <div class="hsum">${t.days30}: ${esc(t.histTotal(h.records.length, Math.round(area), fmtMinutes(time)))}</div>
      ${h.records.map((r, i) => {
        const open = this._histOpen === i, done = r.status !== 2;
        return `<button class="hrow ${open ? "open" : ""}" data-hist="${i}" aria-expanded="${open}">
          <ha-icon class="${done ? "" : "warn"}" icon="${done ? "mdi:check-circle-outline" : "mdi:alert-circle-outline"}"></ha-icon>
          <span class="hdate">${esc(fmt.format(new Date(r.begin)))}</span>
          <span>${r.area_m2} m²</span><span>${fmtMinutes(r.duration_min)}</span>
          <ha-icon class="chev" icon="${open ? "mdi:chevron-up" : "mdi:chevron-down"}"></ha-icon></button>
          ${open ? this._historyDetailHtml(r, lang) : ""}`;
      }).join("")}
    </div>`;
  }

  _historyDetailHtml(r, lang) {
    const t = this._t;
    const hm = new Intl.DateTimeFormat(lang, { hour: "2-digit", minute: "2-digit" });
    const day = new Intl.DateTimeFormat(lang, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
    const rows = [
      [t.histStart, `${day.format(new Date(r.begin))}, ${hm.format(new Date(r.begin))}`],
      [t.histEnd, hm.format(new Date(r.end))],
      [t.histDuration, fmtMinutes(r.duration_min)],
      [t.area, `${r.area_m2} m²`],
      [t.histStatus, r.status === 2 ? t.histStopped : r.status === 1 ? t.histDone : String(r.status)],
    ];
    if (r.fan_speed) rows.push([t.power, t.fan[r.fan_speed] || r.fan_speed]);
    if (r.water) rows.push([t.water, t.waterOpt[r.water] || r.water]);
    if (r.room_name) rows.push([t.rooms, r.room_name]);
    if (r.map_name) rows.push([t.histMap, r.map_name]);
    let img;
    if (!r.image) img = `<div class="msg">${t.histNoImage}</div>`;
    else {
      const st = this._histImgs[r.image];
      if (!st) this._loadHistoryImage(r.image);
      img = st?.url ? `<img src="${st.url}" alt="${esc(t.histMap)}">`
        : st?.error ? `<div class="msg">${t.histImgError}<div class="herr">${esc(st.error)}</div></div>` : `<div class="msg">${t.loading}</div>`;
    }
    return `<div class="hdetail">
      <div class="himg">${img}</div>
      <dl>${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
    </div>`;
  }

  async _loadHistoryImage(name) {
    if (this._histImgs[name]) return;
    this._histImgs[name] = { loading: true };
    try {
      const res = await this._hass.fetchWithAuth(
        `/api/${DOMAIN}/history_image/${this._config.entity}?name=${encodeURIComponent(name)}`);
      if (!res.ok) {
        let msg = `HTTP ${res.status}`;
        try { msg = (await res.json()).message || msg; } catch (e) { /* sin cuerpo JSON */ }
        throw new Error(msg);
      }
      this._histImgs[name] = { url: URL.createObjectURL(await res.blob()) };
    } catch (err) {
      this._histImgs[name] = { error: err?.message || String(err) };
    }
    if (this._tab === "history") this._render();
  }

  async _loadHistory() {
    if (this._historyLoading) return;
    this._historyLoading = true;
    try {
      const res = await this._hass.callWS({
        type: "call_service", domain: DOMAIN, service: "get_history", service_data: { days: 30 },
        target: { entity_id: this._config.entity }, return_response: true,
      });
      const r = res?.response || {};
      this._history = { records: (r[this._config.entity] || r).records || [] };  // respuesta agrupada por entidad
    } catch (err) {
      this._history = { error: err?.message || String(err), records: [] };
    } finally {
      this._historyLoading = false;
      this._render();
    }
  }

  // ------------------------------------------------------------------ eventos

  async _onClick(ev) {
    const el = ev.target.closest("button");
    if (!el) return;
    const ds = el.dataset;
    const t = this._t;
    if (ds.tab) { this._tab = ds.tab; if (ds.tab === "history") { this._history = null; this._histOpen = null; } this._planEdit = null; this._render(); return; }
    if (ds.hist !== undefined) { const i = Number(ds.hist); this._histOpen = this._histOpen === i ? null : i; this._render(); return; }
    if (ds.mode) { this._setMode(ds.mode); return; }
    if (ds.zoom) { this._zoomButton(ds.zoom); return; }
    if (ds.fan !== undefined) { this._power = Number(ds.fan); this._render(); return; }
    if (ds.water !== undefined) { this._water = Number(ds.water); this._render(); return; }
    if (ds.planEdit) { this._openPlanEditor(this._data.plans.find((p) => String(p.id) === ds.planEdit)); this._render(); return; }
    if (ds.planDel) {
      const p = this._data.plans.find((x) => String(x.id) === ds.planDel);
      if (p && confirm(t.delConfirm(p.name))) await this._call(DOMAIN, "delete_plan", { plan: p.id });
      return;
    }
    if (ds.pday !== undefined) { this._toggleIn(this._planEdit.days, Number(ds.pday)); this._render(); return; }
    if (ds.proom !== undefined) { this._togglePlanRoom(Number(ds.proom)); this._render(); return; }
    if (ds.pmove !== undefined) {
      const [i, d] = ds.pmove.split(":").map(Number), list = this._planEdit.rooms;
      if (list[i + d]) [list[i], list[i + d]] = [list[i + d], list[i]];
      this._render(); return;
    }
    const act = ds.act;
    if (!act) return;
    const status = this._data.status;
    switch (act) {
      case "start":
        await this._call("vacuum", "start"); break;
      case "pause":
        await this._call("vacuum", "pause"); break;
      case "stop":
        await this._call("vacuum", "stop"); break;
      case "dock":
        await this._call("vacuum", "return_to_base"); break;
      case "refresh":
        await this._call("vacuum", "send_command", { command: "refresh_map" }); this._scheduleFetch(500); break;
      case "clear":
        this._selected = []; this._split = null; this._renameRoom = null; this._render(); break;
      case "clean": {
        const rooms = this._selected.length ? [...this._selected] : this._data.map.rooms.filter((r) => r.on_map).map((r) => r.id);
        const data = { rooms, twice_clean: this._twice,
                       wind_power: this._power ?? status?.wind_power ?? 2, water_level: this._water ?? status?.water_level ?? 10 };
        if (await this._call(DOMAIN, "clean_rooms", data)) { this._selected = []; this._render(); }
        break;
      }
      case "clearzones":
        this._zones = []; this._render(); break;
      case "cleanzones": {
        const zones = this._zones.map((z) => {
          const a = this._toWorld(z[0], z[1]), b = this._toWorld(z[2], z[3]);
          return [a[0], a[1], b[0], b[1]].map((v) => Math.round(v * 1000));
        });
        if (await this._call(DOMAIN, "clean_zone", { zones, repeats: this._twice ? 2 : 1 })) { this._zones = []; this._render(); }
        break;
      }
      case "split": {
        if (this._data.plans?.length && !confirm(t.mapEditConfirm)) break;
        const s = this._split;
        const a = this._toWorld(...s.a), b = this._toWorld(...s.b);
        const line = [a, b].map((p) => p.map((v) => Math.round(v * 1000)));
        if (await this._call(DOMAIN, "split_room", { line, room: s.room })) { this._split = null; this._scheduleFetch(0); }
        break;
      }
      case "merge":
        if (this._data.plans?.length && !confirm(t.mapEditConfirm)) break;
        if (await this._call(DOMAIN, "merge_rooms", { rooms: [...this._selected] })) { this._selected = []; this._scheduleFetch(0); }
        break;
      case "rename": {
        const name = this.shadowRoot.querySelector('[data-keep="rename"]')?.value?.trim();
        if (name && await this._call(DOMAIN, "rename_room", { room: this._renameRoom, name })) { this._renameRoom = null; this._scheduleFetch(0); }
        break;
      }
      case "newplan":
        this._openPlanEditor(null); this._render(); break;
      case "plancancel":
        this._planEdit = null; this._render(); break;
      case "plansave":
        await this._savePlan(); break;
      default:
        break;
    }
  }

  _onChange(ev) {
    const el = ev.target;
    if (el.dataset.twice !== undefined) { this._twice = el.checked; return; }
    if (el.dataset.planToggle) {
      this._call("switch", el.checked ? "turn_on" : "turn_off", { entity_id: el.dataset.planToggle }, false);
      return;
    }
    if (el.dataset.prf && this._planEdit) {
      const f = el.dataset.prf;
      if (el.type !== "checkbox" && el.value === "") return;
      this._setPlanRoom(el.dataset.pri, f, el.type === "checkbox" ? el.checked : Number(el.value));
      this._render();
      return;
    }
    const f = el.dataset.pf;
    if (f && this._planEdit) {
      this._planEdit[f] = el.type === "checkbox" ? el.checked : el.value;
      if (f === "name") return; // sin repintar mientras se escribe
      this._render();
    }
  }

  _toggleIn(list, v) {
    const i = list.indexOf(v);
    if (i >= 0) list.splice(i, 1); else list.push(v);
  }

  _setMode(mode) {
    this._mode = mode;
    this._selected = [];
    this._split = null;
    this._renameRoom = null;
    this._drawing = null;
    this._render();
  }

  // Mapa: tocar, arrastrar, pellizcar y rueda
  _onPointerDown(ev) {
    const svg = ev.target.closest("svg.map");
    if (!svg) return;
    ev.preventDefault();
    svg.setPointerCapture?.(ev.pointerId);
    const p = this._eventSvg(ev);
    this._pointers.set(ev.pointerId, { start: p, last: [ev.clientX, ev.clientY], moved: false, startClient: [ev.clientX, ev.clientY] });
    if (this._pointers.size === 2) { this._pinch = this._pinchState(); this._drawing = null; this._dragHandle = null; return; }
    const del = ev.target.closest(".zdel");
    if (del) { this._pointers.delete(ev.pointerId); this._zones.splice(Number(del.dataset.zone), 1); this._render(); return; }
    const handle = ev.target.dataset?.handle;
    if (this._mode === "split" && handle && this._split) { this._dragHandle = handle; return; }
    if (this._mode === "zone" && !ev.target.closest(".zdel") && this._zones.length < MAX_ZONES) {
      this._drawing = [p[0], p[1], p[0], p[1]];
    }
    if (this._mode === "split" && this._split && !handle) {
      const room = this._roomAtSvg(...p);
      if (room === this._split.room) { this._split.a = p; this._split.b = null; this._splitDrawing = true; }
    }
  }

  _onPointerMove(ev) {
    const st = this._pointers.get(ev.pointerId);
    if (!st) return;
    const dx = ev.clientX - st.startClient[0], dy = ev.clientY - st.startClient[1];
    if (Math.hypot(dx, dy) > 6) st.moved = true;
    if (this._pointers.size === 2 && this._pinch) {
      st.last = [ev.clientX, ev.clientY];
      this._applyPinch();
      return;
    }
    const p = this._eventSvg(ev);
    if (this._dragHandle) { this._split[this._dragHandle] = p; this._renderOverlay(); return; }
    if (this._drawing) { this._drawing[2] = p[0]; this._drawing[3] = p[1]; this._renderOverlay(); return; }
    if (this._splitDrawing) { this._split.b = p; this._renderOverlay(); return; }
    if (st.moved) { // desplazar el mapa
      const svg = this.shadowRoot.querySelector("svg.map");
      const scale = this._view.w / svg.getBoundingClientRect().width;
      const ex = ev.clientX - st.last[0], ey = ev.clientY - st.last[1];
      this._view.x -= ex * scale; this._view.y -= ey * scale;
      st.last = [ev.clientX, ev.clientY];
      svg.setAttribute("viewBox", `${this._view.x} ${this._view.y} ${this._view.w} ${this._view.h}`);
      return;
    }
    st.last = [ev.clientX, ev.clientY];
  }

  _onPointerUp(ev) {
    const st = this._pointers.get(ev.pointerId);
    if (!st) return;
    this._pointers.delete(ev.pointerId);
    if (this._pinch) { if (this._pointers.size < 2) this._pinch = null; return; }
    if (this._dragHandle) { this._dragHandle = null; return; }
    if (this._drawing) {
      const z = this._drawing;
      this._drawing = null;
      const minSide = 0.3 / this._data.map.resolution;
      if (Math.abs(z[2] - z[0]) >= minSide && Math.abs(z[3] - z[1]) >= minSide) this._zones.push(z);
      this._render();
      return;
    }
    if (this._splitDrawing) {
      this._splitDrawing = false;
      if (this._split?.b && Math.hypot(this._split.b[0] - this._split.a[0], this._split.b[1] - this._split.a[1]) < 3) this._split.b = null;
      this._render();
      return;
    }
    if (st.moved || ev.type === "pointercancel") return;
    this._tap(st.start);
  }

  _tap(p) {
    const room = this._roomAtSvg(...p);
    if (room == null) return;
    if (this._mode === "rooms" || this._mode === "merge") {
      this._toggleIn(this._selected, room);
      if (this._mode === "merge" && this._selected.length > 1) {
        // Solo vecinas: si la nueva no toca a ninguna de las otras, empieza una selección nueva.
        const nb = this._data.map.neighbours || {};
        const others = this._selected.filter((r) => r !== room);
        if (this._selected.includes(room) && !others.some((o) => (nb[String(o)] || []).includes(room))) this._selected = [room];
      }
    } else if (this._mode === "split") {
      this._split = { room, a: null, b: null };
    } else if (this._mode === "rename") {
      this._renameRoom = room;
    }
    this._render();
    if (this._mode === "rename") this.shadowRoot.querySelector('[data-keep="rename"]')?.select();
  }

  _pinchState() {
    const pts = [...this._pointers.values()].map((s) => s.last);
    return { dist: Math.hypot(pts[0][0] - pts[1][0], pts[0][1] - pts[1][1]), view: { ...this._view } };
  }

  _applyPinch() {
    const pts = [...this._pointers.values()].map((s) => s.last);
    const dist = Math.hypot(pts[0][0] - pts[1][0], pts[0][1] - pts[1][1]);
    if (!this._pinch.dist) return;
    const f = this._pinch.dist / dist;
    const v0 = this._pinch.view;
    this._zoomTo(v0, f, v0.x + v0.w / 2, v0.y + v0.h / 2);
  }

  _onWheel(ev) {
    if (!ev.target.closest("svg.map") || !(ev.ctrlKey || ev.metaKey)) return;  // sin Ctrl, la rueda desplaza la página
    ev.preventDefault();
    const [cx, cy] = this._eventSvg(ev);
    this._zoomTo(this._view, ev.deltaY > 0 ? 1.15 : 1 / 1.15, cx, cy);
  }

  _zoomButton(kind) {
    const m = this._data.map;
    if (kind === "reset") { this._view = { x: 0, y: 0, w: m.width, h: m.height }; this._render(); return; }
    const v = this._view;
    this._zoomTo(v, kind === "in" ? 1 / 1.4 : 1.4, v.x + v.w / 2, v.y + v.h / 2);
  }

  _zoomTo(v, f, cx, cy) {
    const m = this._data.map;
    const maxW = m.width * 1.5, minW = 20;
    const w = Math.min(maxW, Math.max(minW, v.w * f));
    const k = w / v.w;
    this._view = { x: cx - (cx - v.x) * k, y: cy - (cy - v.y) * k, w, h: v.h * k };
    const svg = this.shadowRoot.querySelector("svg.map");
    if (!svg) { this._render(); return; }
    svg.setAttribute("viewBox", `${this._view.x} ${this._view.y} ${this._view.w} ${this._view.h}`);
    this._renderOverlay();
  }
}

const STYLE = `
  :host { display: block; }
  ha-card { overflow: hidden; }
  .root { padding: 12px 14px 14px; display: flex; flex-direction: column; gap: 10px;
          --c-accent: var(--primary-color); --c-soft: var(--secondary-background-color, #f2f3f5);
          --c-line: var(--divider-color, rgba(0,0,0,.12)); color: var(--primary-text-color); }
  .msg { padding: 18px; text-align: center; color: var(--secondary-text-color); }
  .msg .hint { margin-top: 8px; font-size: .9em; }
  .head { display: grid; grid-template-columns: 1fr auto; gap: 4px 12px; align-items: center; }
  .name { font-size: 1.25em; font-weight: 600; }
  .state { justify-self: end; font-size: .9em; padding: 3px 10px; border-radius: 999px; background: var(--c-soft); }
  .state.cleaning { background: color-mix(in srgb, var(--c-accent) 18%, transparent); color: var(--c-accent); }
  .state.returning { background: color-mix(in srgb, #e9a23b 22%, transparent); }
  .stats { display: flex; gap: 14px; flex-wrap: wrap; color: var(--secondary-text-color); font-size: .92em; }
  .stats span { display: inline-flex; align-items: center; gap: 4px; }
  .stats ha-icon { --mdc-icon-size: 18px; }
  .stats .warn { color: var(--error-color, #d33); }
  .controls { justify-self: end; display: flex; gap: 6px; }
  button { font: inherit; color: inherit; cursor: pointer; }
  button:disabled { opacity: .45; cursor: default; }
  .ctl, .btn { display: inline-flex; align-items: center; gap: 6px; border: none; border-radius: 10px;
               padding: 7px 12px; background: var(--c-accent); color: var(--text-primary-color, #fff); font-weight: 500; }
  .ctl { background: var(--c-soft); color: var(--primary-text-color); }
  .ctl ha-icon, .btn ha-icon { --mdc-icon-size: 18px; }
  .btn.flat { background: transparent; color: var(--c-accent); }
  .banner { display: flex; gap: 8px; align-items: flex-start; padding: 8px 10px; border-radius: 10px; font-size: .9em;
            background: color-mix(in srgb, var(--warning-color, #e9a23b) 18%, transparent); }
  .banner.soft { background: var(--c-soft); }
  .banner ha-icon { --mdc-icon-size: 20px; flex: none; }
  .tabs, .modes { display: flex; gap: 4px; background: var(--c-soft); border-radius: 12px; padding: 3px; }
  .tab, .mode { flex: 1; border: none; background: transparent; padding: 7px 4px; border-radius: 9px; font-size: .92em; }
  .tab.on, .mode.on { background: var(--card-background-color, #fff); box-shadow: 0 1px 3px rgba(0,0,0,.15); font-weight: 600; }
  .modes { background: transparent; padding: 0; gap: 6px; flex-wrap: wrap; }
  .mode { border: 1px solid var(--c-line); flex: 1 1 auto; }
  .mode.on { border-color: var(--c-accent); color: var(--c-accent); box-shadow: none; }
  .hint { font-size: .85em; color: var(--secondary-text-color); }
  .proomlist { display: flex; flex-direction: column; gap: 6px; }
  .proomrow { display: grid; grid-template-columns: 22px minmax(60px, 1fr) 30px 30px; gap: 4px 6px; align-items: center;
    padding: 6px 8px; border-radius: 10px; background: var(--c-soft); }
  .proomrow.all { background: transparent; border: 1px dashed var(--c-line); }
  .pnum { width: 22px; height: 22px; border-radius: 50%; display: grid; place-items: center; font-size: .75em;
    background: var(--c-accent); color: var(--text-primary-color, #fff); }
  .proomrow.all .pnum { background: transparent; }
  .pname2 { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .sel { font: inherit; font-size: .85em; padding: 4px 6px; border-radius: 8px; border: 1px solid var(--c-line);
    background: var(--card-background-color); color: var(--primary-text-color); max-width: 120px; }
  .pctl { grid-column: 2 / -1; display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .x2 { display: flex; align-items: center; gap: 3px; font-size: .85em; white-space: nowrap; }
  .icon.sm { width: 30px; height: 30px; }
  .icon.sm[disabled] { opacity: .3; }
  .mapbox { position: relative; border-radius: 14px; background: var(--c-soft); overflow: hidden; touch-action: none; }
  svg.map { width: 100%; height: ${"min(62vh, 520px)"}; display: block; user-select: none; -webkit-user-select: none; }
  .zoom { position: absolute; right: 8px; top: 8px; display: flex; flex-direction: column; gap: 6px; }
  .zoom button { width: 34px; height: 34px; border-radius: 10px; border: none; display: grid; place-items: center;
                 background: var(--card-background-color, #fff); box-shadow: 0 1px 3px rgba(0,0,0,.2); }
  .zoom ha-icon { --mdc-icon-size: 18px; }
  .path { fill: none; stroke: rgba(255,255,255,.85); stroke-linejoin: round; stroke-linecap: round; }
  .area { fill: rgba(220, 60, 60, .15); stroke: rgba(200, 40, 40, .8); }
  .zone { fill: color-mix(in srgb, var(--c-accent) 18%, transparent); stroke: var(--c-accent); }
  .zone.drawing { stroke-dasharray: 2 1; }
  .zdel circle { fill: var(--c-accent); cursor: pointer; }
  .zdel text { fill: #fff; text-anchor: middle; dominant-baseline: central; pointer-events: none; font-weight: 700; }
  .split { stroke: #e0425a; stroke-linecap: round; }
  .handle { fill: #fff; stroke: #e0425a; stroke-width: .6; cursor: grab; }
  .dock rect { fill: #2e9d62; stroke: #fff; stroke-width: .5; }
  .dock path { fill: none; stroke: #fff; stroke-linecap: round; stroke-linejoin: round; }
  .robot circle { fill: #2b6fd6; stroke: #fff; }
  .robot line { stroke: #fff; stroke-linecap: round; }
  .label { fill: #1d232c; stroke: rgba(255,255,255,.9); paint-order: stroke; text-anchor: middle; dominant-baseline: central;
           font-weight: 600; pointer-events: none; }
  .badge { fill: var(--c-accent); stroke: #fff; stroke-width: .5; }
  .badgetxt { fill: #fff; text-anchor: middle; dominant-baseline: central; font-weight: 700; pointer-events: none; }
  .actions { display: flex; flex-direction: column; gap: 8px; }
  .row { display: flex; gap: 8px; justify-content: flex-end; align-items: center; flex-wrap: wrap; }
  .what { margin-right: auto; font-size: .92em; }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .chip { padding: 4px 10px; border-radius: 999px; background: var(--c-soft); font-size: .88em; border: 1px solid transparent; }
  .chips.pick .chip.on { border-color: var(--c-accent); color: var(--c-accent); background: color-mix(in srgb, var(--c-accent) 10%, transparent); }
  .text { flex: 1; min-width: 140px; font: inherit; padding: 8px 10px; border-radius: 10px; border: 1px solid var(--c-line);
          background: var(--card-background-color, #fff); color: inherit; }
  .prefs { display: flex; flex-direction: column; gap: 8px; padding-top: 4px; border-top: 1px solid var(--c-line); }
  .pref { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .plabel { width: 72px; font-size: .9em; color: var(--secondary-text-color); }
  .seg { display: flex; flex: 1; background: var(--c-soft); border-radius: 10px; padding: 2px; gap: 2px; }
  .seg button { flex: 1; border: none; background: transparent; border-radius: 8px; padding: 6px 2px; font-size: .86em; }
  .seg button.on { background: var(--c-accent); color: var(--text-primary-color, #fff); }
  .check { display: flex; gap: 8px; align-items: center; font-size: .92em; }
  .plans { display: flex; flex-direction: column; gap: 8px; }
  .pnext { display: flex; align-items: center; gap: 8px; font-size: .92em; padding: 2px 2px 6px; }
  .pnext ha-icon { --mdc-icon-size: 18px; color: var(--primary-color); }
  .pnext b { font-weight: 600; }
  .plan { display: grid; grid-template-columns: auto 1fr auto; gap: 12px; align-items: center; padding: 10px 12px;
          border-radius: 12px; background: var(--c-soft); }
  .plan.off { opacity: .6; }
  .ptime { font-size: 1.5em; font-weight: 600; font-variant-numeric: tabular-nums; }
  .pname { font-weight: 600; }
  .pdays { display: flex; gap: 3px; margin: 3px 0; }
  .pdays span { width: 20px; height: 20px; border-radius: 50%; display: grid; place-items: center; font-size: .72em;
                color: var(--secondary-text-color); }
  .pdays span.on { background: var(--c-accent); color: var(--text-primary-color, #fff); }
  .prooms { font-size: .82em; color: var(--secondary-text-color); }
  .pact { display: flex; align-items: center; gap: 2px; }
  .icon { border: none; background: transparent; width: 34px; height: 34px; border-radius: 50%; display: grid; place-items: center; }
  .icon ha-icon { --mdc-icon-size: 20px; }
  .switch { position: relative; width: 38px; height: 22px; margin-right: 4px; }
  .switch input { opacity: 0; width: 0; height: 0; }
  .switch span { position: absolute; inset: 0; border-radius: 999px; background: var(--c-line); transition: .2s; }
  .switch span::after { content: ""; position: absolute; width: 16px; height: 16px; left: 3px; top: 3px; border-radius: 50%; background: #fff; transition: .2s; }
  .switch input:checked + span { background: var(--c-accent); }
  .switch input:checked + span::after { transform: translateX(16px); }
  .editor { display: flex; flex-direction: column; gap: 10px; }
  .editor > label:not(.check) { display: flex; flex-direction: column; gap: 4px; font-size: .9em; color: var(--secondary-text-color); }
  .editor > label .text { color: var(--primary-text-color); }
  .flabel { font-size: .9em; color: var(--secondary-text-color); }
  .daypick { display: flex; gap: 6px; }
  .daypick button { width: 36px; height: 36px; border-radius: 50%; border: 1px solid var(--c-line); background: transparent; }
  .daypick button.on { background: var(--c-accent); border-color: var(--c-accent); color: var(--text-primary-color, #fff); }
  .hist { display: flex; flex-direction: column; gap: 4px; }
  .hsum { font-size: .9em; color: var(--secondary-text-color); padding-bottom: 6px; }
  .hrow { display: grid; grid-template-columns: auto 1fr auto auto auto; gap: 12px; align-items: center; padding: 8px 4px;
          border: none; border-bottom: 1px solid var(--c-line); background: transparent; text-align: left; width: 100%;
          font-size: .92em; }
  .hrow:hover, .hrow.open { background: var(--secondary-background-color, rgba(0,0,0,.04)); }
  .hrow ha-icon { --mdc-icon-size: 18px; color: var(--success-color, #2e9d62); }
  .hrow ha-icon.warn { color: var(--warning-color, #e0a030); }
  .hrow ha-icon.chev { color: var(--secondary-text-color); }
  .hdetail { display: flex; flex-wrap: wrap; gap: 12px 16px; padding: 10px 4px 14px; border-bottom: 1px solid var(--c-line); }
  .himg { flex: 1 1 220px; min-height: 120px; display: flex; align-items: center; justify-content: center;
          background: var(--secondary-background-color, #f2f3f5); border-radius: 10px; overflow: hidden; }
  .himg .herr { margin-top: 6px; font-size: .8em; color: var(--secondary-text-color); word-break: break-word; }
  .himg img { display: block; max-width: 100%; max-height: 360px; object-fit: contain; }
  .hdetail dl { flex: 1 1 180px; margin: 0; display: grid; grid-template-columns: auto 1fr; gap: 6px 12px;
                align-content: start; font-size: .9em; }
  .hdetail dt { color: var(--secondary-text-color); }
  .hdetail dd { margin: 0; }
  .hdetail dd:first-of-type::first-letter { text-transform: uppercase; }
  .hdate { text-transform: capitalize; }
`;

if (!customElements.get("conga-map-card")) {
  customElements.define("conga-map-card", CongaMapCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "conga-map-card",
    name: "Mapa del robot (cecotec_conga6090)",
    description: "Mapa interactivo: estancias, zonas, dividir y unir, programaciones e historial.",
    preview: false,
  });
  console.info(`%c conga-map-card %c ${VERSION} `, "background:#2b6fd6;color:#fff", "");
}
