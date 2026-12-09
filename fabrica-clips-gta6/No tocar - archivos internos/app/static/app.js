// Fábrica de Clips GTA 6 — interfaz
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const SIN_CONEXION = "Se ha perdido la conexión con la fábrica. Comprueba que la ventana de inicio sigue abierta (si la cerraste, vuelve a abrir la app con doble clic) y recarga la página.";
const api = async (ruta, opts = {}) => {
  let r;
  try {
    r = await fetch(ruta, { headers: { "Content-Type": "application/json" }, ...opts,
      body: opts.body ? JSON.stringify(opts.body) : undefined });
  } catch (e) { throw new Error(SIN_CONEXION); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    const err = new Error(d.error || (r.status === 404 ? "No encuentro eso. Puede que se haya borrado: vuelve al inicio y ábrelo otra vez." : "Algo ha fallado. Inténtalo de nuevo en un momento."));
    err.datos = d;
    throw err;
  }
  return d;
};
const plural = (n, uno, varios) => `${n} ${Number(n) === 1 ? uno : varios}`;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtDur = (s) => { s = Math.round(s || 0); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}` : `${m}:${String(x).padStart(2, "0")}`; };
const fmtNum = (n) => { n = Math.round(Number(n) || 0); return n >= 1e6 ? (n / 1e6).toFixed(1).replace(".0", "").replace(".", ",") + " M" : n >= 1e3 ? (n / 1e3).toFixed(n >= 1e4 ? 0 : 1).replace(".0", "").replace(".", ",") + " mil" : String(n); };
const fmtFecha = (t) => { if (!t) return "—"; const d = new Date(t * 1000); return d.toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }); };
const sym = () => (AJ?.ingresos_moneda === "EUR" ? "€" : "$");
const conMoneda = (txt) => (sym() === "€" ? `${txt} €` : `$${txt}`);   // en España: 7,80 € / $7,80
const fmtMoney = (n) => conMoneda(Number(n || 0).toLocaleString("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const zona = () => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || "Europe/Andorra"; } catch { return "Europe/Andorra"; } };
function toast(msg, error = false, ms = 0) {
  const t = $("#toast"); t.textContent = msg; t.className = "toast on" + (error ? " error" : "");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.className = "toast", ms || (error ? 6000 : 3500));
}

let AJ = null, ESTADO = {}, TRABAJO = null, poll = null, filtro = "todos";
let APP = "fabrica", ING = { items: [], resumen: {} };
const FASES = [
  ["⬇️", "Descargando audio y transcripción", "Solo el audio: rápido"],
  ["📈", "Detectando gritos y picos", "Audio + reacciones"],
  ["🧠", "IA eligiendo mejores momentos", "Que se entiendan sin contexto"],
  ["🎞️", "Montando clips verticales", "9:16 + gancho + subtítulos"],
];
function fasesPantalla() {
  const prov = (TRABAJO && TRABAJO.opciones && TRABAJO.opciones.proveedor) || (AJ && AJ.proveedor) || "local";
  const gratis = !prov || prov === "local";
  // RC6: Kick no da el audio suelto: se baja el stream entero y tarda más
  const kick = /kick\.com/i.test((TRABAJO && TRABAJO.url) || "");
  return FASES.map((f, i) => i === 0 && kick ? [f[0], "Descargando el stream y la transcripción", "En Kick tarda más: unos minutos"]
    : i !== 2 ? f : [f[0], gratis ? "Eligiendo los mejores momentos" : f[1], f[2]]);
}
const AYUDA_DEP = {
  ffmpeg: "Falta la herramienta que monta los vídeos. Cierra la fábrica (también su ventana de inicio) y vuelve a abrirla con internet: se descarga sola.",
  "yt-dlp": "Falta la herramienta que descarga los streams. Cierra la fábrica (también su ventana de inicio) y vuelve a abrirla con internet: se prepara sola.",
  numpy: "Falta una pieza de la fábrica. Cierra la fábrica (también su ventana de inicio) y vuelve a abrirla con internet: se prepara sola.",
  js_runtime: "Falta una pieza para descargar bien de YouTube. Cierra la fábrica (también su ventana de inicio) y vuelve a abrirla con internet: se prepara sola.",
};

// ---------------- pestañas de la app ----------------
function irApp(nombre) {
  if (nombre === "publicar") nombre = "fabrica";
  APP = nombre;
  document.body.classList.toggle("modo-alt", nombre !== "fabrica");
  $("#app-fabrica").classList.toggle("oculto", nombre !== "fabrica");
  $("#app-ingresos").classList.toggle("oculto", nombre !== "ingresos");
  $$("#nav-app [data-app]").forEach((b) => b.classList.toggle("activo", b.dataset.app === nombre));
  if (nombre === "ingresos") cargarIngresos();
  window.scrollTo({ top: 0, behavior: "smooth" });
}
$$("#nav-app [data-app]").forEach((b) => b.onclick = () => irApp(b.dataset.app));

// ---------------- navegación de la fábrica ----------------
function ir(n) {
  document.body.classList.remove("abriendo");
  if (n === 1) urlTrabajo(null);
  $$(".vista").forEach((v) => v.classList.toggle("activa", v.id === "vista-" + n));
  $$(".paso").forEach((p) => {
    const k = +p.dataset.ir; p.classList.toggle("activo", k === n); p.classList.toggle("hecho", k < n);
  });
  window.scrollTo({ top: 0, behavior: "smooth" });
}
$$(".paso").forEach((p) => p.onclick = () => { const n = +p.dataset.ir; if (n === 1 || TRABAJO) ir(n); });

// ---------------- opciones rápidas ----------------
function marcar(grupo, valor) { $$(`#${grupo} [data-v]`).forEach((b) => b.classList.toggle("activo", b.dataset.v == valor)); }
function grupo(id, clave, cb) {
  $$(`#${id} [data-v]`).forEach((b) => b.onclick = () => { marcar(id, b.dataset.v); AJ[clave] = isNaN(+b.dataset.v) ? b.dataset.v : +b.dataset.v;
    guardarRapido({ [clave]: AJ[clave] }); cb && cb(); });
}
const guardarRapido = (d) => api("/api/ajustes", { method: "POST", body: d }).catch(() => {});
const DURS = [20, 30, 45, 60];
function duracionChip(v) {
  v = Number(v) || 30;
  return DURS.reduce((best, x) => Math.abs(x - v) < Math.abs(best - v) ? x : best, 30);
}
const UI_IA = ["local", "claude_cli", "codex_cli", "gemini_cli"];
const NOMBRE_IA = { local: "Gratis", claude_cli: "Claude", codex_cli: "ChatGPT", gemini_cli: "Gemini" };
function normalizarProveedor(k) {
  if (UI_IA.includes(k)) return k;
  if (k === "anthropic") return "claude_cli";
  if (k === "openai") return "codex_cli";
  if (k === "gemini") return "gemini_cli";
  return "local";
}
function iaInstalada(k) { return k === "local" || !!ESTADO.sesiones?.[k]?.instalado; }
function nombreIA(k) { return NOMBRE_IA[normalizarProveedor(k)] || "Gratis"; }
function iaConectada(k) {
  if (k === "local") return true;
  const s = ESTADO.sesiones?.[k];
  return !!(s && s.conectada);
}
function iasVisibles() { return UI_IA.filter((k) => k === "local" || iaConectada(k)); }
function pintarOpciones() {
  if (!AJ) return;
  const dur = duracionChip(AJ.duracion_clip);
  if (dur !== Number(AJ.duracion_clip)) { AJ.duracion_clip = dur; guardarRapido({ duracion_clip: dur }); }
  marcar("op-dur", AJ.duracion_clip);
  pintarTramo(); marcar("aj-idioma", AJ.idioma_textos);
  AJ.num_clips = Math.max(1, Math.min(25, Number(AJ.num_clips) || 4));
  $("#op-num").value = AJ.num_clips; $("#txt-num").textContent = AJ.num_clips;
  $("#aj-subs").checked = AJ.subtitulos !== false;
  let elegido = normalizarProveedor(AJ.proveedor);
  const visibles = iasVisibles();
  if (!visibles.includes(elegido)) { elegido = "local"; if (AJ.proveedor !== "local") { AJ.proveedor = "local"; guardarRapido({ proveedor: "local" }); } }
  else AJ.proveedor = elegido;
  const caja = $("#op-ia");
  const bloqueIa = $("#op-ia-bloque");
  if (bloqueIa) bloqueIa.classList.toggle("oculto", visibles.length <= 1);
  if (visibles.length <= 1) {
    caja.innerHTML = `<button type="button" class="activo" data-v="local">Gratis</button>`;
  } else {
    caja.innerHTML = visibles.map((k) =>
      `<button type="button" data-v="${k}" class="${k === elegido ? "activo" : ""}">${nombreIA(k)}</button>`
    ).join("");
    $$("#op-ia [data-v]").forEach((b) => b.onclick = () => {
      AJ.proveedor = b.dataset.v; guardarRapido({ proveedor: AJ.proveedor }); pintarOpciones();
    });
  }
  $("#pill-ia").textContent = "IA: " + nombreIA(AJ.proveedor);
}
grupo("op-dur", "duracion_clip");
// «¿Qué parte analizar?»: Todo / 30 min / 1 h / 2 h / Elegir tramo
function pintarTramo() {
  const tramo = Number(AJ?.tramo_fin) > 0;
  marcar("op-min", tramo ? "tramo" : AJ.minutos_max);
  $("#tramo").classList.toggle("oculto", !tramo);
  if (tramo) { $("#tramo-desde").value = AJ.tramo_inicio || 0; $("#tramo-hasta").value = AJ.tramo_fin; }
}
$$("#op-min [data-v]").forEach((b) => b.onclick = () => {
  if (b.dataset.v === "tramo") {
    const desde = Math.max(0, Number(AJ.tramo_inicio) || 0);
    AJ.tramo_inicio = desde; AJ.tramo_fin = Number(AJ.tramo_fin) > desde ? AJ.tramo_fin : desde + 30;
    pintarTramo(); guardarRapido({ tramo_inicio: AJ.tramo_inicio, tramo_fin: AJ.tramo_fin });
    setTimeout(() => $("#tramo-desde").focus(), 0);
    return;
  }
  AJ.minutos_max = +b.dataset.v; AJ.tramo_inicio = 0; AJ.tramo_fin = 0;
  pintarTramo(); guardarRapido({ minutos_max: AJ.minutos_max, tramo_inicio: 0, tramo_fin: 0 });
});
function leerTramo() {
  const desde = Math.max(0, Math.floor(Number(String($("#tramo-desde").value).replace(",", ".")) || 0));
  const hasta = Math.max(0, Math.floor(Number(String($("#tramo-hasta").value).replace(",", ".")) || 0));
  return { desde, hasta };
}
["#tramo-desde", "#tramo-hasta"].forEach((id) => $(id).addEventListener("change", () => {
  const { desde, hasta } = leerTramo();
  if (hasta <= desde) { $("#tramo-aviso").textContent = "El minuto final tiene que ser mayor que el inicial."; return; }
  $("#tramo-aviso").textContent = "";
  AJ.tramo_inicio = desde; AJ.tramo_fin = hasta; guardarRapido({ tramo_inicio: desde, tramo_fin: hasta });
}));
grupo("aj-idioma", "idioma_textos");
$("#op-num").oninput = (e) => { AJ.num_clips = Math.max(1, Math.min(25, +e.target.value || 4)); $("#txt-num").textContent = AJ.num_clips; };
$("#op-num").onchange = () => guardarRapido({ num_clips: AJ.num_clips });

// ---------------- dependencias ----------------
async function cargarEstado() {
  ESTADO = await api("/api/estado");
  const d = ESTADO.dependencias || {};
  const malas = Object.entries(d).filter(([k, v]) => !v.ok && k !== "whisper_local");
  if (!malas.length) {
    $("#deps").innerHTML = "";
    return;
  }
  $("#deps").innerHTML = malas.map(([k]) => `<div class="aviso error">⚠️ ${esc(AYUDA_DEP[k] || "Falta una pieza de la fábrica. Ciérrala y vuelve a abrirla con internet: se prepara sola.")}</div>`).join("");
}

// ---------------- buscar streams ----------------
function tituloResultados() {
  const t = $("#res-titulo");
  if (t) t.textContent = $("#periodo").value === "semana" ? "Streams de GTA 6 de esta semana" : "Streams de GTA 6 de hoy";
}
async function buscar() {
  tituloResultados();
  $("#resultados-wrap").classList.remove("oculto");
  $("#resultados").innerHTML = Array(8).fill('<div class="esqueleto"></div>').join("");
  $("#resultados-wrap").scrollIntoView({ behavior: "smooth" });
  try {
    const d = await api(`/api/buscar?q=${encodeURIComponent($("#q").value)}&periodo=${$("#periodo").value}`);
    $("#resultados").innerHTML = d.resultados.length ? d.resultados.map((r) => `
      <div class="stream${r.recomendado || r.ideal ? " ideal" : ""}">
        <div class="img"><img src="${esc(r.miniatura)}" loading="lazy" alt="">
          ${r.en_vivo_ahora ? '<span class="badge vivo">🔴 En directo</span>' : (r.recomendado || r.ideal) ? '<span class="badge ideal">⭐ Ideal para clipear</span>' : r.directo ? '<span class="badge vod">Directo grabado</span>' : ""}
          <span class="badge dur">${fmtDur(r.duracion)}</span></div>
        <div class="info"><b>${esc(r.titulo)}</b><small>${[r.canal ? esc(r.canal) : "", r.vistas ? fmtNum(r.vistas) + " visitas" : ""].filter(Boolean).join(" · ") || "YouTube"}</small>
          ${r.en_vivo_ahora ? '<button class="btn" disabled title="Cuando termine el directo podrás usar la grabación">Aún en directo · vuelve luego</button>' : `<button class="btn primario" data-url="${esc(r.url)}">${(r.recomendado || r.ideal) ? "Clipear este ⭐" : "Elegir este stream"}</button>`}</div>
      </div>`).join("") : '<div class="vacio">No he encontrado streams con esa búsqueda. Prueba «Esta semana», cambia las palabras o pega el enlace del stream arriba.</div>';
    $$("#resultados [data-url]").forEach((b) => b.onclick = () => { if (GENERANDO) return; $("#url").value = b.dataset.url; actualizarAbrirStream(); generar(); });
  } catch (e) { $("#resultados").innerHTML = `<div class="vacio">${esc(e.message)}</div>`; }
}
$("#btn-buscar").onclick = buscar; $("#btn-rebuscar").onclick = buscar;
$("#periodo").addEventListener("change", tituloResultados);
$("#q").addEventListener("keydown", (e) => { if (e.key === "Enter") buscar(); });

// ---------------- historial ----------------
const HIST_ACTIVOS = 10;
const ES_PERSONAL = new URLSearchParams(location.search).get("personal") === "1";
async function historial() {
  try {
    const d = await api("/api/trabajos");
    const trabajos = d.trabajos || [];
    $("#historial-wrap").classList.toggle("oculto", !trabajos.length);
    $("#historial").innerHTML = trabajos.map((t, i) => {
      const activo = !ES_PERSONAL || i < HIST_ACTIVOS;
      const estado = t.estado === "listo" ? "✅" : t.estado === "error" ? "⚠️" : t.estado === "cancelado" ? "✋" : "⏳";
      // RC6: sin miniatura (tanda cancelada o fallida) o si la imagen ya no carga (Kick la caduca): recuadro con el estado
      const vacia = `<div class="hist-mini-vacia" aria-hidden="true">${activo ? estado : ""}</div>`;
      const img = activo && t.miniatura
        ? `<img src="${esc(t.miniatura)}" alt="" loading="lazy" data-estado="${esc(estado)}">`
        : vacia;
      const del = activo
        ? `<button type="button" class="del" data-del="${t.id}" title="Eliminar esta tanda de clips" aria-label="Eliminar">✕</button>`
        : "";
      return `<div class="hist ${activo ? "hist-activo" : "hist-archivo"}" data-id="${t.id}">${img}
        <div><b>${esc(t.titulo || t.url)}</b><small>${t.canal ? esc(t.canal) + " · " : ""}${plural(t.num_clips || 0, "clip", "clips")} · ${estado}</small></div>
        ${del}</div>`;
    }).join("");
    $$("#historial img[data-estado]").forEach((im) => {
      const cambiar = () => { const d = document.createElement("div"); d.className = "hist-mini-vacia"; d.setAttribute("aria-hidden", "true"); d.textContent = im.dataset.estado; im.replaceWith(d); };
      if (im.complete && !im.naturalWidth) cambiar(); else im.addEventListener("error", cambiar, { once: true });
    });
    $$("#historial .hist-activo").forEach((h) => h.onclick = () => { if (!GENERANDO) abrirTrabajo(h.dataset.id); });
    $$("#historial [data-del]").forEach((b) => b.onclick = (e) => { e.stopPropagation(); eliminarTrabajo(b.dataset.del); });
  } catch (e) { $("#historial-wrap").classList.add("oculto"); }
}

// ---------------- generar ----------------
const KICK_TOKEN = /^(?:https?:\/\/)?(?:www\.|m\.)?kick\.com(?=[/?#]|$)/i;
const KICK_UUID = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const KICK_RESERVADOS = ["video", "videos", "categories", "category", "search", "auth", "browse", "following", "clips", "dashboard", "settings", "terms-of-service", "privacy-policy", "community-guidelines"];
const MSG_KICK_CANAL = "Ese enlace de Kick es el de un canal (o de un directo que está emitiendo ahora), no el de un vídeo. Pega el enlace de una grabación (kick.com/canal/videos/…) o de un clip. Si el streamer está en directo ahora mismo, espera a que acabe y copia el enlace de la grabación.";
const MSG_KICK_LISTA = "Ese enlace de Kick es la lista de vídeos o de clips de un canal. Abre una grabación o un clip concreto y copia su enlace.";
const MSG_KICK_INCOMPLETO = "Ese enlace de Kick está incompleto o cortado. Ábrelo en el navegador, comprueba que se ve el vídeo y copia el enlace otra vez (en la app de Kick: Compartir → Copiar enlace).";
function kickLimpiarToken(t) { return t.trim().replace(/^[<>()\[\]"'“”‘’,;]+|[<>()\[\]"'“”‘’,;]+$/g, "").replace(/[.!?…]+$/, ""); }
// Analiza un enlace de Kick (con espacios, sin https, de la app del móvil o con basura al final). null si no es de Kick.
function kickAnalizar(texto) {
  texto = (texto || "").trim();
  if (!texto || !/kick\.com/i.test(texto)) return null;
  const cands = texto.split(/\s+/).map(kickLimpiarToken).filter((t) => KICK_TOKEN.test(t));
  const pegado = kickLimpiarToken(texto.replace(/\s+/g, ""));
  if (KICK_TOKEN.test(pegado) && !cands.includes(pegado)) cands.push(pegado);
  if (!cands.length) return null;
  let mejor = null;
  for (const t of cands) { const r = kickAnalizarToken(t); if (r.url) return { ...r, token: t }; mejor = mejor || { ...r, token: t }; }
  return mejor;
}
function kickAnalizarToken(t) {
  let u;
  try { u = new URL(/^https?:\/\//i.test(t) ? t : "https://" + t.replace(/^\/+/, "")); } catch (e) { return { tipo: "incompleto", url: "" }; }
  const segs = u.pathname.split("/").filter(Boolean);
  const clip = u.searchParams.get("clip") || "";
  if (clip) {
    const canal = segs.length && !KICK_RESERVADOS.includes(segs[0].toLowerCase()) ? segs[0] : "";
    if (/^clip_[\w-]{8,}$/.test(clip) && canal) return { tipo: "clip", url: `https://kick.com/${canal}/clips/${clip}` };
    return { tipo: "incompleto", url: "" };
  }
  if (segs.length >= 2 && segs[0].toLowerCase() === "video")
    return KICK_UUID.test(segs[1]) ? { tipo: "vod", url: `https://kick.com/video/${segs[1].toLowerCase()}` } : { tipo: "incompleto", url: "" };
  if (segs.length >= 3 && segs[1].toLowerCase() === "videos")
    return KICK_UUID.test(segs[2]) ? { tipo: "vod", url: `https://kick.com/${segs[0]}/videos/${segs[2].toLowerCase()}` } : { tipo: "incompleto", url: "" };
  if (segs.length >= 3 && segs[1].toLowerCase() === "clips")
    return /^clip_[\w-]{8,}$/.test(segs[2]) ? { tipo: "clip", url: `https://kick.com/${segs[0]}/clips/${segs[2]}` } : { tipo: "incompleto", url: "" };
  if (segs.length === 2 && ["videos", "clips"].includes(segs[1].toLowerCase())) return { tipo: "lista", url: "" };
  return { tipo: "canal", url: "" };
}
// RC6: si pegan «mira esto https://youtube.com/watch?v=… gracias», se queda con el primer enlace de YouTube, Twitch o Kick
const DOMINIOS_STREAM = /^(?:https?:\/\/)?(?:www\.)?(?:m\.|music\.)?(?:youtube\.com|youtu\.be|twitch\.tv)\//i;
function extraerEnlaceStream(texto) {
  texto = (texto || "").trim();
  if (!/\s/.test(texto)) return texto;
  for (const bruto of texto.split(/\s+/)) {
    const t = kickLimpiarToken(bruto);
    if (DOMINIOS_STREAM.test(t)) return t;
    if (KICK_TOKEN.test(t) && kickAnalizarToken(t).url) return t;
  }
  return texto;
}
function normalizarEnlace(url) {
  url = extraerEnlaceStream(url);
  if (!url) return url;
  const k = kickAnalizar(url);
  if (k) return k.url || (/^https?:\/\//i.test(k.token) ? k.token : "https://" + k.token.replace(/^\/+/, ""));
  const baja = url.toLowerCase();
  if (!(baja.startsWith("http://") || baja.startsWith("https://"))) {
    if (!/^(www\.)?(m\.|music\.)?(youtube\.com|youtu\.be|twitch\.tv)\b/i.test(url)) return url;
    url = "https://" + url.replace(/^\/+/, "");
  }
  // quita la lista de reproducción de un enlace de vídeo (watch?v=…&list=…)
  try {
    const u = new URL(url);
    if (/youtube\.com|youtu\.be/i.test(u.hostname) && (u.searchParams.has("v") || /youtu\.be/i.test(u.hostname) || /^\/(live|shorts)\//.test(u.pathname))) {
      ["list", "index", "start_radio", "pp", "si", "feature", "ab_channel"].forEach((k) => u.searchParams.delete(k));
      url = u.toString();
    }
  } catch (e) {}
  return url;
}
function enlacePareceValido(url) {
  const n = normalizarEnlace(url);
  const u = n.toLowerCase();
  if (!u) return "Pega un enlace de YouTube, Twitch o Kick, o pulsa «Buscar streams de GTA 6 de hoy».";
  if (!(u.startsWith("http://") || u.startsWith("https://"))) return "Eso no parece un enlace. Debe ser de YouTube, de Twitch o de Kick.";
  const k = kickAnalizar(n);
  if (k) return k.url ? "" : ({ canal: MSG_KICK_CANAL, lista: MSG_KICK_LISTA }[k.tipo] || MSG_KICK_INCOMPLETO);
  if (!["youtube.com", "youtu.be", "twitch.tv"].some((d) => u.includes(d))) return "Por ahora solo acepto enlaces de YouTube, Twitch o Kick. Pega el enlace de un directo grabado o pulsa «Buscar streams de GTA 6 de hoy».";
  if (/youtube\.com\/(playlist|@|channel\/|c\/|user\/)/.test(u) || /youtube\.com\/?($|\?)/.test(u))
    return "Ese enlace es de un canal o de una lista, no de un vídeo. Abre el directo grabado y copia su enlace (o pulsa «Buscar streams de GTA 6 de hoy»).";
  return "";
}
async function eliminarTrabajo(id) {
  if (!id) return;
  if (!confirm("¿Eliminar esta tanda de clips de tu ordenador? Esta acción no se puede deshacer.")) return;
  try {
    await api(`/api/trabajos/${id}/eliminar`, { method: "POST", body: {} });
    if (TRABAJO && TRABAJO.id === id) { TRABAJO = null; clearInterval(poll); ir(1); }
    await historial();
    toast("Tanda eliminada");
  } catch (e) { toast(e.message, true); }
}

let GENERANDO = false;
async function generar() {
  if (GENERANDO) return;            // doble clic, Intro repetido o tarjeta pulsada dos veces
  const url = normalizarEnlace($("#url").value);
  $("#url").value = url;
  const err = enlacePareceValido(url);
  if (err) { toast(err, true); $("#url").focus(); return; }
  let tramo = { tramo_inicio: 0, tramo_fin: 0 };
  if (Number(AJ.tramo_fin) > 0) {
    const { desde, hasta } = leerTramo();
    if (hasta <= desde) { toast("En «Elegir tramo», el minuto final tiene que ser mayor que el inicial.", true); $("#tramo-hasta").focus(); return; }
    tramo = { tramo_inicio: desde, tramo_fin: hasta };
  }
  GENERANDO = true;
  const b = $("#btn-generar"); b.disabled = true; b.textContent = "Generando…";
  $$("#resultados [data-url]").forEach((x) => x.disabled = true);
  try {
    const t = await api("/api/trabajos", { method: "POST", body: { url, opciones: {
      num_clips: AJ.num_clips, duracion_clip: AJ.duracion_clip, ...tramo,
      minutos_max: tramo.tramo_fin ? 0 : AJ.minutos_max, subtitulos: AJ.subtitulos, idioma_textos: AJ.idioma_textos, proveedor: AJ.proveedor } } });
    if (t.repetido) toast("Ese stream ya se está generando. Te llevo a esa tanda.");
    await abrirTrabajo(t.id);
  } catch (e) { toast(e.message, true); } finally {
    GENERANDO = false; b.disabled = false; b.textContent = "⚡ Generar clips";
    $$("#resultados [data-url]").forEach((x) => x.disabled = false);
  }
}
$("#btn-generar").onclick = generar;
$("#url").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.repeat) generar(); });
const aplicarEnlace = () => { const n = normalizarEnlace($("#url").value); if (n && n !== $("#url").value) $("#url").value = n; actualizarAbrirStream(); };
$("#url").addEventListener("paste", () => setTimeout(aplicarEnlace, 0));
$("#url").addEventListener("blur", aplicarEnlace);
$("#url").addEventListener("input", actualizarAbrirStream);

function actualizarAbrirStream() {
  const a = $("#btn-abrir-stream");
  if (!a) return;
  const url = normalizarEnlace($("#url").value);
  if (enlacePareceValido(url)) { a.classList.add("oculto"); a.removeAttribute("href"); return; }
  a.href = url;
  a.classList.remove("oculto");
}

function urlTrabajo(id) {
  const q = new URLSearchParams(location.search);
  if (id) q.set("trabajo", id); else q.delete("trabajo");
  q.delete("buscar");
  const s = q.toString();
  history.replaceState(null, "", location.pathname + (s ? "?" + s : ""));
}
async function abrirTrabajo(id) {
  TRABAJO = { id }; clearInterval(poll);
  $("#previa").innerHTML = ""; $("#btn-ver-clips").classList.add("oculto");
  irApp("fabrica");
  try {
    const t = await api(`/api/trabajos/${id}`);
    TRABAJO = t;
    urlTrabajo(t.id);   // al recargar la página (F5) vuelves a esta misma tanda
    filtro = "todos"; $$("#filtros button").forEach((x) => x.classList.toggle("activo", x.dataset.f === "todos"));
    if (t.estado === "listo" && (t.clips || []).length) {
      pintarFeed();
      ir(3);
      return;
    }
    await refrescar({ saltarAutomatico: false });
    ir(2);
    if (t.estado === "trabajando") poll = setInterval(() => refrescar({ saltarAutomatico: true }), 1500);
  } catch (e) {
    TRABAJO = null; urlTrabajo(null); ir(1);
    toast(e.message, true);
  }
}

async function refrescar(opts = {}) {
  if (!TRABAJO) return;
  const saltar = opts.saltarAutomatico !== false;
  let t; try { t = await api(`/api/trabajos/${TRABAJO.id}`); } catch { return; }
  TRABAJO = t;
  $("#t-titulo").textContent = t.titulo || "Leyendo el stream…";
  $("#t-mini").classList.toggle("oculto", !t.miniatura);
  $("#t-canal").textContent = t.canal || "";
  $("#t-msg").textContent = t.mensaje || "";
  if (t.miniatura && $("#t-mini").getAttribute("src") !== t.miniatura) {
    $("#t-mini").onerror = () => $("#t-mini").classList.add("oculto");   // RC6: nunca una imagen rota
    $("#t-mini").src = t.miniatura;
  }
  $("#fases").innerHTML = fasesPantalla().map(([ico, tit, sub], i) => {
    const n = i + 1, cls = t.estado === "listo" || n < t.fase ? "hecha" : n === t.fase && t.estado === "trabajando" ? "activa" : "";
    return `<div class="fase ${cls}"><div class="ico">${cls === "hecha" ? "✓" : ico}</div><div><small>Fase ${n}</small><b>${tit}</b><small>${sub}</small></div></div>`;
  }).join("");
  // RC6: si la tanda acaba sin clips o se cancela, la barra no se queda a medias (p. ej. en el 64 %)
  const parada = t.estado === "error" || t.estado === "cancelado";
  $("#barra").style.width = (parada ? 100 : (t.progreso || 0)) + "%";
  $("#barra").classList.toggle("parada", parada);
  $("#pct").textContent = t.estado === "error" ? "Terminado sin clips" : t.estado === "cancelado" ? "Cancelada" : Math.round(t.progreso || 0) + " %";
  const seg = t.segundos ?? Math.max(0, Math.round(Date.now() / 1000 - t.creado));
  $("#crono").textContent = "⏱ " + fmtDur(seg);
  $("#avisos").innerHTML = (t.avisos || []).map((a) => `<div class="aviso">ℹ️ ${esc(a)}</div>`).join("") +
    (t.estado === "error" ? `<div class="aviso error">⚠️ ${esc(t.mensaje)}</div>` : "");
  if (t.clips.length) $("#previa").innerHTML = t.clips.map((c) => tarjeta(c, true)).join("");
  $("#btn-cancelar").classList.toggle("oculto", t.estado !== "trabajando");
  if (t.estado === "cancelado") $("#avisos").innerHTML += `<div class="aviso">✋ ${esc(t.mensaje)}</div>`;
  if (t.estado !== "trabajando") {
    clearInterval(poll);
    if (t.estado === "listo") {
      $("#btn-ver-clips").classList.remove("oculto");
      if (saltar && $("#vista-2").classList.contains("activa")) setTimeout(() => verClips(), 900);
    }
    historial();
  }
}
$("#btn-ver-clips").onclick = () => verClips();
// Cancelar la tanda en marcha sin cerrar la fábrica (los clips que ya estaban listos se guardan)
$("#btn-cancelar").onclick = async () => {
  if (!TRABAJO || !confirm("¿Parar esta tanda? Los clips que ya estén listos se guardan; el resto no se hace.")) return;
  const b = $("#btn-cancelar"); b.disabled = true;
  try {
    await api(`/api/trabajos/${TRABAJO.id}/cancelar`, { method: "POST", body: {} });
    toast("Cancelando…");
    await refrescar({ saltarAutomatico: false });
  } catch (e) { toast(e.message, true); }
  finally { b.disabled = false; }
};
$("#btn-volver-1").onclick = () => ir(1);

// ---------------- feed ----------------
function verClips() { ir(3); pintarFeed(); }
function tarjeta(c, mini = false) {
  const v = `/media/${TRABAJO.id}/${c.archivo}?v=${c.version}`;
  const sc = c.puntuacion >= 80 ? "alta" : "media";
  const etiqueta = { aprobado: "✓ Aprobado", publicado: "🚀 Publicado", programado: "📅 Programado", descartado: "Descartado" }[c.estado] || "";
  return `<div class="clip ${c.estado}" data-id="${c.id}">
    <div class="video"><video src="${v}" poster="/media/${TRABAJO.id}/${c.poster}?v=${c.version}" controls playsinline preload="none"></video>
      <span class="score ${sc}">🔥 ${c.puntuacion}</span>${etiqueta ? `<span class="estado-b ${c.estado}">${etiqueta}</span>` : ""}</div>
    ${mini ? "" : `<div class="cuerpo">
      <div class="meta"><span>⏱ ${fmtDur(c.inicio)} – ${fmtDur(c.fin)} del stream</span><span>${c.mp4 ? `${c.mp4.ancho}×${c.mp4.alto} · ${Math.round(c.mp4.duracion)} s` : ""}</span></div>
      <div class="motivo">${c.sin_contexto ? "✅ Se entiende sin contexto · " : ""}${esc(c.motivo)}</div>
      <div class="campo"><label>Gancho (texto grande del vídeo)</label>
        <div class="hook-fila"><input class="hook" value="${esc(c.hook)}" maxlength="80"><button class="btn" data-acc="rehacer">↻ Aplicar</button></div>
        <small class="muted">Hasta 3 líneas. Acentos, ñ, ¿? y ¡! salen bien; los emojis no salen en el vídeo (ponlos en el texto de la publicación).</small></div>
      <div class="campo"><label>Texto de la publicación</label><textarea class="caption">${esc(c.caption)}</textarea></div>
      <div class="acciones">
        <button class="btn verde" data-acc="aprobar">✓ Aprobar</button>
        <button class="btn rojo" data-acc="descartar">✕ Descartar</button>
        <button class="btn ancho" data-acc="descargar">⬇️ Descargar MP4 + copiar texto</button>
      </div></div>`}
  </div>`;
}
function pintarFeed() {
  const t = TRABAJO; if (!t) return;
  $("#f-titulo").textContent = `${plural(t.clips.length, "clip", "clips")} de ${t.canal || "tu vídeo"}`;
  $("#f-sub").textContent = t.titulo || "";
  const lista = t.clips.filter((c) => filtro === "todos" || c.estado === filtro);
  $("#feed").innerHTML = lista.length ? lista.map((c) => tarjeta(c)).join("") : '<div class="vacio">Nada por aquí todavía. Genera clips de un stream o cambia el filtro.</div>';
  $$("#feed .clip").forEach((el) => {
    $$("[data-acc]", el).forEach((b) => b.onclick = () => accion(el.dataset.id, b.dataset.acc, el, b));
    $(".caption", el).onchange = (e) => guardarClip(el.dataset.id, { caption: e.target.value }, false);
  });
  // Mismo criterio que el .zip del servidor: clips aprobados con su vídeo. Solo se ofrece en «Todos» y «Aprobados»
  // (en «Por revisar» o «Descartados» decía «3 aprobados» sin que se vieran).
  const nAprob = (t.clips || []).filter((c) => c.estado === "aprobado" && c.archivo).length;
  const zip = $("#btn-zip-aprobados");
  if (zip) {
    zip.classList.toggle("oculto", nAprob < 1 || !(filtro === "todos" || filtro === "aprobado"));
    zip.textContent = nAprob <= 1 ? "⬇️ Descargar aprobados (.zip)" : `⬇️ Descargar ${nAprob} aprobados (.zip)`;
  }
}
$$("#filtros button").forEach((b) => b.onclick = () => { filtro = b.dataset.f; $$("#filtros button").forEach((x) => x.classList.toggle("activo", x === b)); pintarFeed(); });
$("#btn-zip-aprobados") && ($("#btn-zip-aprobados").onclick = () => {
  if (!TRABAJO) return;
  const a = document.createElement("a");
  a.href = `/api/trabajos/${TRABAJO.id}/aprobados.zip`;
  a.click();
  toast("Descargando los clips aprobados en un zip ✓");
});

async function guardarClip(cid, datos, repintar = true) {
  const d = await api(`/api/trabajos/${TRABAJO.id}/clips/${cid}`, { method: "POST", body: datos });
  const i = TRABAJO.clips.findIndex((c) => c.id === cid); TRABAJO.clips[i] = d.clip;
  if (repintar) pintarFeed();
  return d.clip;
}

async function accion(cid, acc, el, btn) {
  const clip = TRABAJO.clips.find((c) => c.id === cid);
  const caption = $(".caption", el)?.value;
  try {
    if (acc === "aprobar") { await guardarClip(cid, { estado: "aprobado", caption }); toast("Clip aprobado ✓"); }
    if (acc === "descartar") { await guardarClip(cid, { estado: "descartado" }); toast("Clip descartado"); }
    if (acc === "rehacer") {
      btn.disabled = true; btn.textContent = "Montando…";
      const d = await api(`/api/trabajos/${TRABAJO.id}/clips/${cid}/rehacer`, { method: "POST", body: { hook: $(".hook", el).value } });
      const i = TRABAJO.clips.findIndex((c) => c.id === cid); TRABAJO.clips[i] = d.clip; pintarFeed();
      toast(d.clip.hook ? "Gancho aplicado al vídeo ✓" : "Vídeo montado sin gancho ✓");
    }
    if (acc === "descargar") {
      const claveDesc = `descargado:${TRABAJO.id}:${cid}`;
      let yaBajado = false;
      try { yaBajado = !!localStorage.getItem(claveDesc); } catch {}
      if (yaBajado && !confirm("Ya descargaste este clip antes.\n\nSúbelo a UNA sola cuenta: si subes el mismo vídeo en varias, Instagram y TikTok lo detectan como repetido y la segunda subida casi no tiene visitas.\n\n¿Quieres descargarlo otra vez?")) return;
      try { localStorage.setItem(claveDesc, String(Date.now())); } catch {}
      let copiado = true;
      try { await navigator.clipboard.writeText(caption || ""); } catch { copiado = false; }
      const nombre = nombreArchivoClip(clip, cid);
      const a = document.createElement("a"); a.href = `/media/${TRABAJO.id}/${clip.archivo}?descargar=${encodeURIComponent(nombre)}`; a.click();
      toast(copiado ? "Vídeo descargándose y texto copiado ✓" : "Vídeo descargándose. Copia el texto a mano si no está en el portapapeles.");
      abrirModalCampana();
    }
  } catch (e) { toast(e.message, true); if (btn) btn.disabled = false; pintarFeed(); }
}

// Mismo nombre que dentro del .zip de aprobados: 01_ESTO_SOLO_PASA_EN_GTA_6.mp4
function nombreSeguro(txt, defecto = "clip") {
  const s = String(txt || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").replace(/[^A-Za-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  return s.slice(0, 40) || defecto;
}
function nombreArchivoClip(clip, cid) {
  const num = String(cid || "").match(/\d+/);
  return `${num ? num[0].padStart(2, "0").slice(-2) : "01"}_${nombreSeguro(clip.hook || cid)}.mp4`;
}

// ---------------- ajustes (solo IA por suscripción) ----------------
async function refrescarSesiones() {
  try { const d = await api("/api/estado?forzar=1"); Object.assign(ESTADO, d); } catch (e) {}
}
async function abrirAjustes(opts = {}) {
  provSel = null; provAviso = "";
  await refrescarSesiones();
  pintarAjustes();
  try { ING = await api("/api/ingresos"); } catch (e) {}
  pintarAjustesIngresos();
  $("#ajustes").classList.add("abierto"); $("#velo").classList.add("on");
  if (opts.seccion === "ingresos") {
    setTimeout(() => $("#aj-ingresos")?.scrollIntoView({ behavior: "smooth", block: "start" }), 80);
  }
}
function cerrarAjustes() {
  $("#ajustes").classList.remove("abierto"); $("#velo").classList.remove("on");
  if (APP === "ingresos") cargarIngresos();
}
$("#btn-ajustes").onclick = abrirAjustes; $("[data-cerrar]").onclick = cerrarAjustes; $("#velo").onclick = cerrarAjustes;
let provSel = null, provAviso = "";
const CONEXION = {};
function pintarAjustes() {
  provSel = normalizarProveedor(provSel || AJ.proveedor);
  $("#prov").innerHTML = `<div class="prov">${UI_IA.map((k) => {
    let sub = "Lista";
    if (k !== "local") sub = iaConectada(k) ? "Conectada ✓" : "Sin conectar";
    const usada = normalizarProveedor(AJ.proveedor) === k ? " en-uso" : "";
    return `<button type="button" data-p="${k}" class="${k === provSel ? "activo" : ""}${usada}">${nombreIA(k)}<small>${sub}</small></button>`;
  }).join("")}</div>`;
  $$("#prov button").forEach((b) => b.onclick = () => {
    provSel = b.dataset.p; provAviso = "";
    // Gratis o una IA ya conectada: se usa al momento, sin más pasos
    if (provSel === "local" || iaConectada(provSel)) usarIA(provSel);
    pintarAjustes();
  });
  const nom = nombreIA(provSel);
  const aviso = provAviso ? `<div class="aviso">${esc(provAviso)}</div>` : "";
  if (provSel === "local") {
    $("#prov-detalle").innerHTML = `<p class="muted">El modo Gratis funciona desde el primer momento, sin cuentas. Para ganchos y elección de momentos más listos, conecta Claude, ChatGPT o Gemini con tu propia cuenta.</p>`;
  } else if (iaConectada(provSel)) {
    $("#prov-detalle").innerHTML = `<p class="muted">✅ ${nom} está conectada con tu cuenta y es la IA que se usará al generar clips.</p>${aviso}
       <button type="button" id="btn-probar" class="btn ghost">Comprobar conexión</button>`;
  } else {
    const c = CONEXION[provSel];
    const enCurso = c && ["empezando", "instalando", "login", "probando"].includes(c.fase);
    const texto = enCurso ? `<div class="aviso">⏳ ${esc(c.mensaje)}</div>`
      : (aviso || `<p class="muted">Pulsa el botón y entra con tu cuenta de ${nom} en la ventana que se abre en tu navegador. ${iaInstalada(provSel) ? "" : "La primera vez se prepara sola y puede tardar unos minutos. "}No hace falta nada más. Mientras tanto, el modo Gratis funciona igual.</p>`);
    $("#prov-detalle").innerHTML = `${texto}
       <button type="button" id="btn-conectar" class="btn primario" ${enCurso ? "disabled" : ""}>${enCurso ? "Conectando…" : "Conectar " + nom}</button>`;
  }
  const p = $("#btn-probar");
  if (p) p.onclick = async () => {
    const prov = provSel;
    p.disabled = true; p.textContent = "Comprobando…";
    try {
      const d = await api("/api/ia/probar", { method: "POST", body: { proveedor: prov } });
      if (d.sesiones) ESTADO.sesiones = d.sesiones; else await refrescarSesiones();
      provAviso = "";
      await usarIA(prov);
      pintarAjustes();
      toast(nombreIA(prov) + " conectada ✓ Se usará al generar clips.");
    } catch (e) {
      if (e.datos?.sesiones) ESTADO.sesiones = e.datos.sesiones; else await refrescarSesiones();
      provAviso = e.message;
      pintarAjustes();
      pintarOpciones();
    }
  };
  const bc = $("#btn-conectar");
  if (bc) bc.onclick = () => conectarIA(provSel);
}
// Conectar: la fábrica prepara la IA sola y abre su inicio de sesión; aquí solo seguimos el progreso.
async function conectarIA(prov) {
  provAviso = "";
  try {
    CONEXION[prov] = await api("/api/ia/conectar", { method: "POST", body: { proveedor: prov } });
  } catch (e) { CONEXION[prov] = null; provAviso = e.message; if (provSel === prov) pintarAjustes(); return; }
  if (provSel === prov) pintarAjustes();
  seguirConexion(prov);
}
async function seguirConexion(prov) {
  for (;;) {
    await new Promise((r) => setTimeout(r, 2000));
    let d;
    try { d = await api("/api/ia/conectar?proveedor=" + encodeURIComponent(prov)); } catch (e) { continue; }
    CONEXION[prov] = d;
    if (d.sesiones) ESTADO.sesiones = d.sesiones;
    if (d.fase === "lista") {
      CONEXION[prov] = null;
      await refrescarSesiones();
      await usarIA(prov);
      if (provSel === prov) pintarAjustes();
      pintarOpciones();
      toast(nombreIA(prov) + " conectada ✓ Se usará al generar clips.");
      return;
    }
    if (d.fase === "error" || d.fase === "nada") {
      CONEXION[prov] = null;
      provAviso = d.mensaje || "No se ha podido conectar. Vuelve a pulsar el botón.";
      if (provSel === prov) pintarAjustes();
      pintarOpciones();
      return;
    }
    if (provSel === prov && $("#ajustes").classList.contains("abierto")) pintarAjustes();
  }
}
async function usarIA(k) {
  k = normalizarProveedor(k);
  if (k !== "local" && !iaConectada(k)) return;
  AJ.proveedor = k;
  try { AJ = await api("/api/ajustes", { method: "POST", body: { proveedor: k } }); } catch (e) { toast(e.message, true); }
  pintarOpciones();
  if (provSel) pintarAjustes();
}
async function guardar(cerrar = true) {
  const datos = {
    idioma_textos: AJ.idioma_textos,
    subtitulos: $("#aj-subs").checked,
    ingresos_cpm: leerCpm() ?? AJ.ingresos_cpm,
    ingresos_moneda: AJ.ingresos_moneda || "USD",
  };
  // Solo se guarda una IA que esté conectada de verdad (si no, seguirías en Gratis sin saberlo)
  const elegida = normalizarProveedor(provSel || AJ.proveedor);
  if (elegida === "local" || iaConectada(elegida)) datos.proveedor = elegida;
  try {
    AJ = await api("/api/ajustes", { method: "POST", body: datos });
  } catch (e) { toast(e.message, true); return; }
  pintarOpciones();
  if (cerrar) {
    cerrarAjustes();
    if (elegida !== "local" && !iaConectada(elegida)) toast(`Ajustes guardados. ${nombreIA(elegida)} aún no está conectada, así que se sigue usando ${nombreIA(AJ.proveedor)}.`, true);
    else toast("Ajustes guardados ✓");
  }
}
$("#btn-guardar").onclick = () => guardar(true);
$("#aj-subs").onchange = (e) => { AJ.subtitulos = e.target.checked; guardarRapido({ subtitulos: AJ.subtitulos }); };

// ---------------- plataformas (ingresos) ----------------
const ICO = { tiktok: "🎵", youtube: "▶️", instagram: "📸", facebook: "📘", twitter: "𝕏", threads: "🧵" };
const NOM_PLAT = { tiktok: "TikTok", youtube: "YouTube", instagram: "Instagram", facebook: "Facebook", twitter: "X", threads: "Threads" };
const nomPlat = (p) => NOM_PLAT[p] || (p || "");
// ---------------- Ingresos ----------------
let grafMetrica = "ingresos";

function puntosEvolucion(metrica) {
  const items = ING.items || [];
  const cpm = Number(AJ.ingresos_cpm || 0);
  let times = [...new Set(items.flatMap((i) => (i.historial || []).map((h) => h.t)))].sort((a, b) => a - b);
  // RC6g: los ingresos cuentan desde el punto de partida de cada cuenta (su primera lectura), así que la línea
  // de ingresos empieza en 0 ahí y no pega un salto con las visitas que la cuenta ya tenía.
  const conBase = (i) => i.base_t != null && i.vistas_base != null;
  if (metrica === "ingresos") {
    const t0 = Math.min(...items.filter(conBase).map((i) => Number(i.base_t)));
    times = times.filter((t) => t >= t0 - 1);
  }
  return times.map((t) => {
    let vistas = 0, nuevas = 0;
    items.forEach((i) => {
      const h = (i.historial || []).filter((x) => x.t <= t).pop();
      if (!h) return;
      vistas += Number(h.vistas) || 0;
      if (conBase(i) && t >= Number(i.base_t) - 1) nuevas += Math.max(0, (Number(h.vistas) || 0) - Number(i.vistas_base));
    });
    return { t, vistas, ingresos: nuevas / 1000 * cpm };
  });
}
function fmtAxisMoney(n) {
  if (n >= 1e6) return conMoneda((n / 1e6).toFixed(1).replace(".0", "").replace(".", ",") + " M");
  if (n >= 1e3) return conMoneda((n / 1e3).toFixed(n >= 1e4 ? 0 : 1).replace(".0", "").replace(".", ",") + " mil");
  return fmtMoney(n);
}
function mismoDia(pts) {
  const dias = new Set(pts.map((p) => {
    const d = new Date(p.t * 1000);
    return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
  }));
  return dias.size <= 1;
}
function fmtEjeX(t, soloHora) {
  const d = new Date(t * 1000);
  return soloHora
    ? d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString("es-ES", { day: "numeric", month: "short" });
}
function fmtTipFecha(t, soloHora) {
  const d = new Date(t * 1000);
  return soloHora
    ? d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
function unoPorDia(pts) {
  // v1.6 (RC2): con varias recargas el mismo día, un solo punto por día (el último valor de ese día)
  const porDia = new Map();
  pts.forEach((p) => {
    const d = new Date(p.t * 1000);
    porDia.set(`${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`, p);
  });
  return [...porDia.values()];
}
function pintarGrafica() {
  let pts = puntosEvolucion(grafMetrica);
  if (!mismoDia(pts)) {
    const primero = pts[0];
    pts = unoPorDia(pts);
    if (grafMetrica === "ingresos") pts[0] = primero;   // la línea de ingresos sale siempre del punto de partida (0)
  }
  const caja = $("#ing-graf");
  if (pts.length < 2) {
    caja.innerHTML = '<div class="graf-vacio">La evolución aparecerá aquí con cada recarga. Hacen falta al menos dos recargas para ver la tendencia.</div>';
    return;
  }
  const w = 800, h = 230, l = 62, r = 16, top = 18, b = 36;
  const iw = w - l - r, ih = h - top - b;
  const key = grafMetrica === "ingresos" ? "ingresos" : "vistas";
  const soloHora = mismoDia(pts);
  const ys = pts.map((p) => p[key]);
  let minY = Math.min(...ys), maxY = Math.max(...ys);
  const pad = maxY === minY ? (maxY || 1) * 0.08 : (maxY - minY) * 0.18;
  minY = Math.max(0, minY - pad); maxY = maxY + pad;
  const x = (i) => l + (pts.length === 1 ? iw / 2 : i * iw / (pts.length - 1));
  const y = (v) => top + ih - ((v - minY) / (maxY - minY || 1)) * ih;
  const line = pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p[key]).toFixed(1)}`).join(" ");
  const area = `${line} L${x(pts.length - 1).toFixed(1)},${(top + ih).toFixed(1)} L${x(0).toFixed(1)},${(top + ih).toFixed(1)} Z`;
  const yTicks = 4;
  let grid = "";
  for (let i = 0; i <= yTicks; i++) {
    const v = minY + (maxY - minY) * i / yTicks;
    const yy = y(v).toFixed(1);
    grid += `<line x1="${l}" y1="${yy}" x2="${w - r}" y2="${yy}" stroke="#2a2a3a" stroke-width="1"/>`;
    grid += `<text x="${l - 8}" y="${(+yy + 4).toFixed(1)}" fill="#9a9ab0" font-size="10" text-anchor="end">${esc(key === "vistas" ? fmtNum(v) : fmtAxisMoney(v))}</text>`;
  }
  const step = pts.length > 6 ? Math.ceil((pts.length - 1) / 5) : 1;
  let ejeX = "";
  pts.forEach((p, i) => {
    if (i % step !== 0 && i !== pts.length - 1) return;
    ejeX += `<text x="${x(i).toFixed(1)}" y="${h - 10}" fill="#9a9ab0" font-size="10" text-anchor="middle">${esc(fmtEjeX(p.t, soloHora))}</text>`;
  });
  const dots = pts.map((p, i) => `<circle cx="${x(i).toFixed(1)}" cy="${y(p[key]).toFixed(1)}" r="${i === pts.length - 1 ? 4.5 : 3}" fill="${i === pts.length - 1 ? "#ff2d87" : "#ff8a00"}"/>`).join("");
  caja.innerHTML = `<div class="graf-wrap">
    <svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Evolución de ${key === "vistas" ? "visitas" : "ingresos"}">
      <defs><linearGradient id="gIng" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#ff2d87" stop-opacity="0.35"/><stop offset="100%" stop-color="#ff2d87" stop-opacity="0"/>
      </linearGradient>
      <linearGradient id="gradLine" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="#ff2d87"/><stop offset="100%" stop-color="#ff8a00"/></linearGradient></defs>
      ${grid}${ejeX}
      <path d="${area}" fill="url(#gIng)"/>
      <path d="${line}" fill="none" stroke="url(#gradLine)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
      ${dots}
      <line class="graf-guia" x1="0" x2="0" y1="${top}" y2="${top + ih}" stroke="#ff2d87" stroke-opacity="0.55" stroke-dasharray="3 3" visibility="hidden"/>
      <circle class="graf-punto-guia" r="6" fill="#ff2d87" visibility="hidden"/>
      <rect class="graf-hit" x="${l}" y="${top}" width="${iw}" height="${ih}" fill="transparent"/>
    </svg>
    <div class="graf-tooltip" hidden></div>
  </div>`;
  const svg = caja.querySelector("svg");
  const tip = caja.querySelector(".graf-tooltip");
  const guia = caja.querySelector(".graf-guia");
  const punto = caja.querySelector(".graf-punto-guia");
  const wrap = caja.querySelector(".graf-wrap");
  const xyDeEvento = (ev) => {
    const pt = svg.createSVGPoint();
    pt.x = ev.clientX; pt.y = ev.clientY;
    const ctm = svg.getScreenCTM();
    if (!ctm) return { x: 0, y: 0 };
    return pt.matrixTransform(ctm.inverse());
  };
  const ocultar = () => {
    if (guia) guia.setAttribute("visibility", "hidden");
    if (punto) punto.setAttribute("visibility", "hidden");
    if (tip) tip.hidden = true;
  };
  svg.addEventListener("mousemove", (ev) => {
    const loc = xyDeEvento(ev);
    let best = 0, bestD = Infinity;
    pts.forEach((_, i) => { const d = Math.abs(x(i) - loc.x); if (d < bestD) { bestD = d; best = i; } });
    const px = x(best), py = y(pts[best][key]), pto = pts[best];
    guia.setAttribute("x1", px); guia.setAttribute("x2", px); guia.setAttribute("visibility", "visible");
    punto.setAttribute("cx", px); punto.setAttribute("cy", py); punto.setAttribute("visibility", "visible");
    tip.hidden = false;
    tip.innerHTML = `<b>${esc(fmtTipFecha(pto.t, soloHora))}</b><div>${esc(fmtNum(pto.vistas))} visitas</div><div>${esc(fmtMoney(pto.ingresos))} estimados</div>`;
    const rect = wrap.getBoundingClientRect();
    const svgRect = svg.getBoundingClientRect();
    const sx = svgRect.width / w, sy = svgRect.height / h;
    let left = (svgRect.left - rect.left) + px * sx;
    let topY = (svgRect.top - rect.top) + py * sy;
    const tipW = tip.offsetWidth || 140, tipH = tip.offsetHeight || 60;
    if (left < tipW / 2 + 8) left = tipW / 2 + 8;
    if (left > rect.width - tipW / 2 - 8) left = rect.width - tipW / 2 - 8;
    tip.style.left = left + "px";
    tip.style.top = Math.max(tipH + 8, topY) + "px";
  });
  svg.addEventListener("mouseleave", ocultar);
}

function pintarDash() {
  const r = ING.resumen || {};
  const cpmTxt = `${fmtMoney(r.cpm)} / 1.000 visitas`;
  $("#ing-badge").textContent = "Tarifa " + cpmTxt;
  $("#ing-sub").textContent = "Estimación con las visitas nuevas de tus cuentas desde que las añadiste y tu tarifa.";
  const sub30 = r.proyeccion_30d_ingresos == null
    ? `<em>Aparece cuando haya datos de al menos 12 horas.</em>`
    : `<em>Si sigue el ritmo del último día</em>`;
  $("#ing-dash").innerHTML = `
    <div class="card oro"><small>Ingresos</small><b>${fmtMoney(r.ingresos_estimados)}</b></div>
    <div class="card"><small>Visitas totales</small><b>${fmtNum(r.vistas_totales)}</b><em>${plural(r.items || 0, "cuenta", "cuentas")} en seguimiento</em></div>
    <div class="card"><small>Próximos 30 días</small><b>${r.proyeccion_30d_ingresos == null ? "—" : fmtMoney(r.proyeccion_30d_ingresos)}</b>${sub30}</div>`;
}
function pintarIngresos() {
  const items = ING.items || [];
  const vacio = !items.length;
  $("#ing-vacio").classList.toggle("oculto", !vacio);
  $("#ing-cuerpo").classList.toggle("oculto", vacio);
  $("#ing-badge").classList.toggle("oculto", vacio);
  $("#btn-ing-recargar").classList.toggle("oculto", vacio);
  if (vacio) return;
  pintarDash();
  pintarGrafica();
  $("#ing-lista").innerHTML = `<table><thead><tr>
      <th>Cuenta</th><th>Red</th>
      <th class="der">Visitas</th><th class="der">Ingresos</th><th class="der">Última recarga</th>
    </tr></thead><tbody>${items.map((i) => {
      const dinero = Number(i.ingresos || 0);   // solo lo ganado desde que se añadió la cuenta (lo calcula la fábrica)
      return `<tr data-id="${esc(i.id)}">
        <td><div class="nombre">${esc(i.nombre || i.url)}<a href="${esc(i.url)}" target="_blank" rel="noopener">${esc(i.url)}</a></div>
          ${i.conectar_instagram ? htmlConectarIG() : ""}</td>
        <td><span class="plat">${ICO[i.plataforma] || "•"} ${esc(nomPlat(i.plataforma))}${i.tipo === "clip" ? " · Clip" : ""}</span></td>
        <td class="der cifra">${fmtNum(i.vistas)}</td>
        <td class="der cifra">${fmtMoney(dinero)}</td>
        <td class="der cifra"><small>${fmtFecha(i.ultima_recarga)}</small></td>
      </tr>`;
    }).join("")}</tbody></table>`;
}

// ---------------- Conectar Instagram ----------------
// La fábrica abre una ventana para entrar en Instagram una sola vez; aquí solo se sigue cómo va.
// Sin cajas de aviso: mientras se entra, el propio botón dice que está esperando.
const igEstado = () => ING.instagram || {};
function htmlConectarIG() {
  const enCurso = !!igEstado().en_curso;
  return `<button type="button" class="btn primario" data-ig-conectar style="margin-top:8px" ${enCurso ? "disabled" : ""}>${enCurso ? "Esperando a que entres…" : "Conectar Instagram"}</button>`;
}
// Fallos de lectura: se dicen una vez, en un aviso emergente, al añadir o al recargar. No se deja nada fijo bajo las filas.
const MS_FALLO = 9000;
function esAvisoConectar(i) {
  // «Pulsa Conectar Instagram» no es un fallo: ya está el botón. No se enseña en la caja rosa de abajo.
  return !!(i && i.conectar_instagram && /Conectar Instagram/.test(String(i.aviso || "")));
}
function avisarRecarga(items, textoBien) {
  const fallos = (items || []).filter((i) => String(i.aviso || "").trim() && !esAvisoConectar(i));
  if (!fallos.length) {
    if ((items || []).some(esAvisoConectar)) return;   // falta conectar: ya está el botón, no se dice que se ha actualizado
    toast(textoBien); return;
  }
  if (fallos.length === 1) {
    const f = fallos[0], solo = (ING.items || []).length === 1;
    toast(solo ? f.aviso : `${f.nombre || nomPlat(f.plataforma)}: ${f.aviso}`, true, MS_FALLO);
    return;
  }
  const nombres = fallos.map((i) => i.nombre || nomPlat(i.plataforma));
  const lista = nombres.slice(0, -1).join(", ") + " y " + nombres[nombres.length - 1];
  const faltaIG = fallos.some((i) => i.conectar_instagram);
  const consejo = faltaIG ? " Para Instagram, pulsa «Conectar Instagram»." : " Vuelve a pulsar «Recargar visitas» dentro de un rato.";
  toast((lista.length <= 70 ? `No pude actualizar algunas cuentas: ${lista}.` : `No pude actualizar ${fallos.length} cuentas.`) + consejo, true, MS_FALLO);
}
function igHaceFalta() {
  // Solo si Instagram no está conectado. Si ya hay sesión, no se enseña ni el texto ni el botón,
  // aunque la cuenta se añadiera antes de conectar y aún no se haya terminado de leer.
  const ig = (ING.items || []).filter((i) => i.plataforma === "instagram");
  return ig.length > 0 && !igEstado().conectado;
}
function pintarConectarIG() {
  const caja = $("#aj-ig-conectar");
  if (!caja) return;
  if (igEstado().en_curso || igHaceFalta()) {
    caja.innerHTML = `<small class="muted">Instagram: para leer sus visitas, pulsa «Conectar Instagram» y entra con tu cuenta en la ventana que se abre. Solo hace falta una vez.</small>` + htmlConectarIG();
  } else {
    caja.innerHTML = "";
  }
}
function yaConectadoIG() {
  if (!igEstado().conectado) return;
  (ING.items || []).forEach((i) => {
    if (i.plataforma === "instagram") i.conectar_instagram = false;
  });
}
function repintarIG() {
  yaConectadoIG();
  pintarConectarIG();
  if (APP === "ingresos") pintarIngresos();
}
async function conectarInstagram() {
  try { ING.instagram = await api("/api/ingresos/instagram/conectar", { method: "POST", body: {} }); }
  catch (e) { toast(e.message, true); return; }
  repintarIG();
  seguirInstagram();
}
let igSiguiendo = false;
async function seguirInstagram() {
  if (igSiguiendo) return;
  igSiguiendo = true;
  try {
    for (;;) {
      await new Promise((r) => setTimeout(r, 2000));
      let d;
      try { d = await api("/api/ingresos/instagram/estado"); } catch (e) { continue; }
      ING.instagram = d;
      if (d.en_curso) continue;
      yaConectadoIG();
      repintarIG();
      if (d.ultimo_ok) {
        toast("Instagram conectado ✓ Leyendo tus visitas…");
        try {
          ING = await api("/api/ingresos/recargar", { method: "POST", body: { plataforma: "instagram" } });
          avisarRecarga((ING.items || []).filter((i) => i.plataforma === "instagram"), "Visitas de Instagram actualizadas ✓");
        } catch (e) { toast(e.message, true); }
        repintarIG();
        pintarAjustesIngresos();
      } else if (d.error) toast(d.error, true);
      return;
    }
  } finally { igSiguiendo = false; }
}
document.addEventListener("click", (e) => { if (e.target.closest && e.target.closest("[data-ig-conectar]")) conectarInstagram(); });

async function cargarIngresos() {
  try { ING = await api("/api/ingresos"); pintarIngresos(); if (igEstado().en_curso) seguirInstagram(); }
  catch (e) { $("#ing-cuerpo").classList.add("oculto"); $("#ing-vacio").classList.remove("oculto"); toast("No pude cargar ingresos: " + e.message, true); }
}

function pintarAjustesIngresos() {
  if (!$("#aj-cpm")) return;
  $("#aj-cpm").value = Number(AJ.ingresos_cpm ?? 1.5).toFixed(2).replace(".", ",");
  marcar("aj-moneda", AJ.ingresos_moneda || "USD");
  const items = ING.items || [];
  $("#aj-ing-lista").innerHTML = items.length ? items.map((i) => `
    <div class="aj-ing-fila" data-id="${esc(i.id)}">
      <b>${esc(i.nombre || i.url)}</b>
      <div class="sub">${ICO[i.plataforma] || "•"} ${esc(nomPlat(i.plataforma))} · ${fmtNum(i.vistas)} visitas · ${esc(i.url)}</div>
      <div class="fila-acc">
        <button type="button" class="btn rojo" data-acc="del">Quitar</button>
      </div>
    </div>`).join("") : '<p class="muted">Todavía no hay cuentas. Pega el enlace de tu cuenta de YouTube, TikTok o Instagram y pulsa Añadir.</p>';
  pintarConectarIG();
  $$("#aj-ing-lista .aj-ing-fila").forEach((el) => {
    $("[data-acc=del]", el).onclick = async () => {
      try { ING = await api("/api/ingresos/eliminar", { method: "POST", body: { id: el.dataset.id } }); pintarAjustesIngresos(); toast("Quitado de la lista"); }
      catch (e) { toast(e.message, true); }
    };
  });
}

function leerCpm() {
  const txt = String($("#aj-cpm")?.value || "").replace(/[^\d,.]/g, "").replace(",", ".");
  const n = parseFloat(txt);
  return Number.isFinite(n) && n >= 0 && n <= 1000 ? n : null;
}
async function guardarIngresosCfg() {
  const cpm = leerCpm();
  if (cpm == null) {
    toast("Escribe la tarifa con números, por ejemplo 1,50", true);
    $("#aj-cpm").value = Number(AJ.ingresos_cpm ?? 1.5).toFixed(2).replace(".", ",");
    return;
  }
  AJ = await api("/api/ajustes", { method: "POST", body: { ingresos_cpm: cpm, ingresos_moneda: AJ.ingresos_moneda || "USD" } });
  $("#aj-cpm").value = Number(AJ.ingresos_cpm).toFixed(2).replace(".", ",");
}

$("#aj-cpm") && ($("#aj-cpm").onchange = () => guardarIngresosCfg().catch((e) => toast(e.message, true)));
$$("#aj-moneda [data-v]").forEach((b) => b.onclick = async () => {
  AJ.ingresos_moneda = b.dataset.v; marcar("aj-moneda", AJ.ingresos_moneda);
  try { await guardarIngresosCfg(); } catch (e) { toast(e.message, true); }
});
// RC6: de un texto pegado («mira mi cuenta https://… gracias») se queda con el primer enlace de YouTube, TikTok o Instagram
function extraerEnlaceRed(texto) {
  texto = (texto || "").trim();
  const m = texto.match(/(?:https?:\/\/)?(?:www\.|m\.|vm\.)?(?:youtube\.com|youtu\.be|tiktok\.com|instagram\.com|instagr\.am)\S*/i);
  return m ? m[0].replace(/^[<>()\[\]"'“”‘’,;]+|[<>()\[\]"'“”‘’,;]+$/g, "").replace(/[.!?…]+$/, "") : texto;
}
$("#btn-aj-ing-add").onclick = async () => {
  let url = extraerEnlaceRed($("#aj-ing-url").value);
  $("#aj-ing-url").value = url;
  if (url && !/^https?:\/\//i.test(url) && /^(www\.)?(m\.|vm\.)?(youtube\.com|youtu\.be|tiktok\.com|instagram\.com)\b/i.test(url)) {
    url = "https://" + url.replace(/^\/+/, "");
    $("#aj-ing-url").value = url;
  }
  if (!url) { toast("Pega el enlace de una cuenta de YouTube, TikTok o Instagram", true); return; }
  const b = $("#btn-aj-ing-add"); b.disabled = true;
  b.textContent = /instagram\.com|instagr\.am/i.test(url) ? "Leyendo visitas de Instagram…" : "Añadiendo…";
  try {
    ING = await api("/api/ingresos/items", { method: "POST", body: { url } });
    $("#aj-ing-url").value = "";
    pintarAjustesIngresos();
    if (ING.item?.aviso && !esAvisoConectar(ING.item)) toast(ING.item.aviso, true, MS_FALLO); else toast("Añadido ✓");
  } catch (e) { toast(e.message, true); }
  finally { b.disabled = false; b.textContent = "＋ Añadir"; }
};
$("#aj-ing-url").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#btn-aj-ing-add").click(); });
$("#btn-ing-vacio").onclick = () => abrirAjustes({ seccion: "ingresos" });
$$("#ing-graf-metrica [data-v]").forEach((b) => b.onclick = () => {
  grafMetrica = b.dataset.v; marcar("ing-graf-metrica", grafMetrica); pintarGrafica();
});
$("#btn-ing-recargar").onclick = async () => {
  if (!(ING.items || []).length) { abrirAjustes({ seccion: "ingresos" }); toast("Añade primero una cuenta o un clip en Ajustes"); return; }
  const b = $("#btn-ing-recargar"); b.disabled = true; b.textContent = "Recargando…";
  try { ING = await api("/api/ingresos/recargar", { method: "POST", body: {} }); pintarIngresos(); avisarRecarga(ING.items, "Visitas actualizadas ✓"); }
  catch (e) { toast(e.message, true); }
  finally { b.disabled = false; b.textContent = "↻ Recargar visitas"; }
};

// ---------------- modal campaña (tras descargar) ----------------
let cuentaTimer = null, cuentaFin = 0;
function abrirModalCampana() {
  const m = $("#modal-campana");
  if (!m) return;
  m.classList.remove("oculto");
  cuentaFin = Date.now() + 30 * 60 * 1000;
  const caja = m.querySelector(".cuenta-atras");
  const tick = () => {
    const s = Math.max(0, Math.round((cuentaFin - Date.now()) / 1000));
    const el = $("#cuenta");
    if (el) el.textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
    if (caja) caja.classList.toggle("urgente", s > 0 && s <= 5 * 60);
    if (s <= 0) clearInterval(cuentaTimer);
  };
  clearInterval(cuentaTimer);
  tick();
  cuentaTimer = setInterval(tick, 1000);
}
function cerrarModalCampana() {
  const m = $("#modal-campana");
  if (m) m.classList.add("oculto");
  clearInterval(cuentaTimer);
}
$("#btn-cerrar-campana") && ($("#btn-cerrar-campana").onclick = cerrarModalCampana);
$("#modal-campana") && ($("#modal-campana").onclick = (e) => { if (e.target === $("#modal-campana")) cerrarModalCampana(); });
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if ($("#modal-campana") && !$("#modal-campana").classList.contains("oculto")) { cerrarModalCampana(); return; }
  if ($("#ajustes").classList.contains("abierto")) cerrarAjustes();
});

// ---------------- RC6: ¿sigue abierta la fábrica? ----------------
// Cerrar la ventana de inicio apaga la fábrica (a propósito). En vez de dejar la página congelada, lo decimos claro.
let fallosPing = 0, fabricaCerrada = false;
async function comprobarFabrica() {
  try {
    const r = await fetch("/api/ping", { cache: "no-store" });
    if (!r.ok) throw new Error();
    fallosPing = 0;
    if (fabricaCerrada) location.reload();   // la han vuelto a abrir: se recarga sola
  } catch (e) {
    fallosPing += 1;
    if (fallosPing >= 2 && !fabricaCerrada) {
      fabricaCerrada = true;
      clearInterval(poll);
      $("#fabrica-cerrada").classList.remove("oculto");
    }
  }
}
setInterval(comprobarFabrica, 3000);

// ---------------- arranque ----------------
(async () => {
  try {
    await cargarEstado();
    AJ = await api("/api/ajustes");
    pintarOpciones();
    await historial();
    const q = new URLSearchParams(location.search);
    if (q.get("trabajo")) await abrirTrabajo(q.get("trabajo"));
    else if (q.get("buscar")) buscar();
    else if (q.get("tab") === "ingresos") irApp("ingresos");
    if (q.get("ajustes") === "ingresos") await abrirAjustes({ seccion: "ingresos" });
  } catch (e) { document.body.classList.remove("abriendo"); toast(SIN_CONEXION, true); }
})();
