"""Pipeline real: descarga -> transcripción -> picos -> elección -> render vertical 9:16."""
import glob
import html
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
import urllib.parse
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import ia
import textos
from config import (CANCELADOS, FUENTES, TRABAJOS, cargar_ajustes, contexto, ffmpeg_bin, ffprobe_bin,
                    hay_whisper_local, matar_procesos, run, ytdlp_cmd)

FASE_ELEGIR_IA = "IA eligiendo mejores momentos"
FASE_ELEGIR_GRATIS = "Eligiendo los mejores momentos"
FASES = [
    "Descargando audio y transcripción",
    "Detectando gritos y picos",
    FASE_ELEGIR_IA,
    "Montando clips verticales",
]


def fases_para(proveedor="local"):
    """Títulos de las 4 fases según el modo activo (Gratis o IA)."""
    fases = list(FASES)
    if (proveedor or "local") == "local":
        fases[2] = FASE_ELEGIR_GRATIS
    return fases

_locks = {}


# ======================= estado del trabajo =======================

def ruta(tid, *p):
    return os.path.join(TRABAJOS, tid, *p)


def _leer_json_reintentando(p):
    """Windows (y a veces el antivirus) bloquea un instante el archivo mientras se reemplaza: reintenta en silencio."""
    for i in range(40):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except (PermissionError, json.JSONDecodeError):
            if i == 39:
                raise
            time.sleep(0.05 + 0.01 * i)


def _reemplazar_reintentando(tmp, destino):
    for i in range(60):
        try:
            os.replace(tmp, destino)
            return
        except PermissionError:
            if i == 59:
                raise
            time.sleep(0.05 + 0.01 * i)


def _escribir_estado(tid, est):
    tmp = ruta(tid, "estado.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(est, f, ensure_ascii=False, indent=2)
    _reemplazar_reintentando(tmp, ruta(tid, "estado.json"))


def leer_estado(tid):
    return _leer_json_reintentando(ruta(tid, "estado.json"))


def guardar_estado(tid, est):
    lock = _locks.setdefault(tid, threading.Lock())
    with lock:
        _escribir_estado(tid, est)


def actualizar(tid, **cambios):
    lock = _locks.setdefault(tid, threading.Lock())
    with lock:
        est = leer_estado_sin_lock(tid)
        est.update(cambios)
        _escribir_estado(tid, est)
        return est


def leer_estado_sin_lock(tid):
    return _leer_json_reintentando(ruta(tid, "estado.json"))


def modificar_clip(tid, cid, fn):
    lock = _locks.setdefault(tid, threading.Lock())
    with lock:
        est = leer_estado_sin_lock(tid)
        for c in est.get("clips", []):
            if c["id"] == cid:
                fn(c)
        _escribir_estado(tid, est)
        return est


class Cancelado(Exception):
    """El usuario ha pulsado «Cancelar» en esta tanda."""


_CANCELADOS = CANCELADOS


def comprobar_cancelado(tid=None):
    if tid is None:
        tid = getattr(contexto, "tid", None)
    if tid is not None and tid in _CANCELADOS:
        raise Cancelado()


def progreso(tid, fase, pct, mensaje):
    comprobar_cancelado(tid)
    actualizar(tid, fase=fase, progreso=round(pct, 1), mensaje=mensaje)


def listar_trabajos():
    res = []
    for d in glob.glob(os.path.join(TRABAJOS, "*", "estado.json")):
        try:
            e = reparar_huerfano(_leer_json_reintentando(d))
            res.append({k: e.get(k) for k in ("id", "titulo", "canal", "creado", "estado", "miniatura", "url")}
                       | {"num_clips": len(e.get("clips", []))})
        except Exception:
            pass
    return sorted(res, key=lambda x: x.get("creado") or 0, reverse=True)


_DOMINIOS = re.compile(
    r"(?i)^(www\.)?(m\.|music\.)?(youtube\.com|youtu\.be|twitch\.tv)\b"
)
_YT_ID = re.compile(
    r"(?:youtube\.com/(?:watch\?(?:[^#]*&)?v=|embed/|live/|shorts/|v/)|youtu\.be/)([\w-]{11})"
)
_TW_ID = re.compile(r"twitch\.tv/videos/(\d+)")

# ---------- Kick ----------
_KICK_TOKEN = re.compile(r"(?i)^(?:https?://)?(?:www\.|m\.)?kick\.com(?=[/?#]|$)")
_KICK_UUID = re.compile(r"(?i)^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$")
_KICK_RESERVADOS = {"video", "videos", "categories", "category", "search", "auth", "browse", "following",
                    "clips", "dashboard", "settings", "terms-of-service", "privacy-policy", "community-guidelines"}

MSG_PLATAFORMAS = ("Por ahora solo acepto enlaces de YouTube, Twitch o Kick. Pega el enlace de un directo grabado "
                   "o pulsa «Buscar streams de GTA 6 de hoy».")
MSG_KICK_CANAL = ("Ese enlace de Kick es el de un canal (o de un directo que está emitiendo ahora), no el de un vídeo. "
                  "Pega el enlace de una grabación (kick.com/canal/videos/…) o de un clip. "
                  "Si el streamer está en directo ahora mismo, espera a que acabe y copia el enlace de la grabación.")
MSG_KICK_LISTA = ("Ese enlace de Kick es la lista de vídeos o de clips de un canal. Abre una grabación o un clip "
                  "concreto y copia su enlace.")
MSG_KICK_INCOMPLETO = ("Ese enlace de Kick está incompleto o cortado. Ábrelo en el navegador, comprueba que se ve el "
                       "vídeo y copia el enlace otra vez (en la app de Kick: Compartir → Copiar enlace).")


def _kick_limpiar_token(t):
    return t.strip().strip("<>()[]\"'“”‘’,;").rstrip(".!?…")


def _kick_analizar(texto):
    """Analiza un enlace de Kick (incluso pegado con espacios, sin https, de la app del móvil o con basura
    al final). None si no es de Kick. Si lo es: dict(tipo=vod|clip|canal|lista|incompleto, url=canónica|None)."""
    texto = (texto or "").strip()
    if not texto or "kick.com" not in texto.lower():
        return None
    candidatos = [_kick_limpiar_token(t) for t in texto.split()]
    candidatos = [t for t in candidatos if _KICK_TOKEN.match(t)]
    pegado = _kick_limpiar_token("".join(texto.split()))  # «kick.com/ canal /videos/ …» con espacios por medio
    if _KICK_TOKEN.match(pegado) and pegado not in candidatos:
        candidatos.append(pegado)
    if not candidatos:
        return None
    mejor = None
    for t in candidatos:
        r = _kick_analizar_token(t)
        if r["url"]:
            return r
        mejor = mejor or r
    return mejor


def _kick_analizar_token(t):
    try:
        p = urllib.parse.urlsplit(t if re.match(r"(?i)^https?://", t) else "https://" + t.lstrip("/"))
    except ValueError:
        return {"tipo": "incompleto", "url": None}
    segs = [x for x in p.path.split("/") if x]
    q = urllib.parse.parse_qs(p.query)
    clip = next((v for v in q.get("clip", []) if v), "")
    if clip:
        canal = segs[0] if segs and segs[0].lower() not in _KICK_RESERVADOS else ""
        if re.fullmatch(r"clip_[\w-]{8,}", clip) and canal:
            return {"tipo": "clip", "url": f"https://kick.com/{canal}/clips/{clip}"}
        return {"tipo": "incompleto", "url": None}
    if len(segs) >= 2 and segs[0].lower() == "video":
        if _KICK_UUID.match(segs[1]):
            return {"tipo": "vod", "url": f"https://kick.com/video/{segs[1].lower()}"}
        return {"tipo": "incompleto", "url": None}
    if len(segs) >= 3 and segs[1].lower() == "videos":
        if _KICK_UUID.match(segs[2]):
            return {"tipo": "vod", "url": f"https://kick.com/{segs[0]}/videos/{segs[2].lower()}"}
        return {"tipo": "incompleto", "url": None}
    if len(segs) >= 3 and segs[1].lower() == "clips":
        if re.fullmatch(r"clip_[\w-]{8,}", segs[2]):
            return {"tipo": "clip", "url": f"https://kick.com/{segs[0]}/clips/{segs[2]}"}
        return {"tipo": "incompleto", "url": None}
    if len(segs) == 2 and segs[1].lower() in ("videos", "clips"):
        return {"tipo": "lista", "url": None}
    return {"tipo": "canal", "url": None}


_KICK_CAB = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/130.0 Safari/537.36", "Accept": "application/json"}
_KICK_V7 = re.compile(r"(?i)^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[0-9a-f]{4}-[0-9a-f]{12}$")
_kick_cache = {}


def _kick_json(url):
    import urllib.request
    with urllib.request.urlopen(urllib.request.Request(url, headers=_KICK_CAB), timeout=20) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _kick_epoch(t):
    """'2026-12-04 06:37:26' o '2026-12-04T06:37:26Z' (UTC) -> segundos, o None."""
    import calendar
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})", str(t or ""))
    return calendar.timegm(tuple(int(x) for x in m.groups()) + (0, 0, 0)) if m else None


def kick_vod_id_nuevo(canal, uuid):
    """v1.6.2: desde otoño de 2026 Kick solo abre las grabaciones con el identificador NUEVO (01a2…-7…, el que sale en la
    barra del navegador). Los enlaces con el identificador antiguo (xxxxxxxx-xxxx-4xxx-…: los de apps y webs de terceros,
    o de la API antigua) devuelven NOT_FOUND aunque la grabación exista. Se busca la misma grabación (misma hora de
    inicio) en la lista de vídeos del canal y se devuelve su identificador nuevo. None si no se encuentra."""
    uuid = (uuid or "").lower()
    if _KICK_V7.match(uuid):
        return uuid
    clave = (str(canal).lower(), uuid)
    if clave in _kick_cache:
        return _kick_cache[clave]
    nuevo = None
    try:
        antiguos = _kick_json(f"https://kick.com/api/v2/channels/{urllib.parse.quote(str(canal))}/videos")
        v = next((x for x in antiguos if isinstance(x, dict)
                  and str((x.get("video") or {}).get("uuid") or "").lower() == uuid), None)
        if v:
            ini, dur = _kick_epoch(v.get("start_time") or v.get("created_at")), float(v.get("duration") or 0) / 1000.0
            nuevos = _kick_json(f"https://web.kick.com/api/v1/channels/{v['channel_id']}/videos").get("data") or []
            mejor = None
            for x in nuevos:
                t = _kick_epoch(x.get("start_time"))
                if ini is None or t is None or not _KICK_V7.match(str(x.get("id") or "")):
                    continue
                d = abs(t - ini) + (abs(float(x.get("duration") or 0) - dur) / 100.0 if dur else 0)
                if abs(t - ini) <= 5 and (mejor is None or d < mejor[0]):
                    mejor = (d, str(x["id"]).lower())
            nuevo = mejor[1] if mejor else None
    except Exception:
        nuevo = None
    if nuevo:
        _kick_cache[clave] = nuevo
    return nuevo


def _kick_para_descargar(url):
    """yt-dlp solo reconoce kick.com/canal/videos/<id>: kick.com/video/<id> se reescribe (el canal no hace falta).
    v1.6.2: si el enlace lleva el identificador antiguo de Kick, se cambia por el nuevo (ver kick_vod_id_nuevo)."""
    m = re.match(r"(?i)^https://kick\.com/video/([0-9a-f-]{36})$", url or "")
    if m:
        return f"https://kick.com/kick/videos/{m.group(1)}"
    m = re.match(r"(?i)^https://kick\.com/([\w-]+)/videos/([0-9a-f-]{36})(?=[/?#]|$)", url or "")
    if m and not _KICK_V7.match(m.group(2)) and m.group(1).lower() != "kick":
        nuevo = kick_vod_id_nuevo(m.group(1), m.group(2))
        if nuevo:
            return f"https://kick.com/{m.group(1)}/videos/{nuevo}"
    return url


def _es_kick(url):
    return bool(re.match(r"(?i)^https?://(?:www\.|m\.)?kick\.com(?=[/?#]|$)", (url or "").strip()))


_DOMINIOS_STREAM = re.compile(r"(?i)^(?:https?://)?(?:www\.)?(?:m\.|music\.)?(?:youtube\.com|youtu\.be|twitch\.tv)/")


def _extraer_enlace(texto):
    """RC6: de «mira esto https://youtube.com/watch?v=… gracias» se queda con el primer enlace de YouTube, Twitch o Kick."""
    if not re.search(r"\s", texto):
        return texto
    for bruto in texto.split():
        t = _kick_limpiar_token(bruto)
        if _DOMINIOS_STREAM.match(t):
            return t
        if _KICK_TOKEN.match(t) and _kick_analizar_token(t)["url"]:
            return t
    return texto


def normalizar_enlace(url):
    """Antepone https:// si pegan youtube.com/…, youtu.be/…, twitch.tv/… o kick.com/… sin esquema; limpia los de Kick."""
    url = (url or "").strip()
    if not url:
        return url
    if os.path.exists(url):
        return url
    url = _extraer_enlace(url)
    k = _kick_analizar(url)
    if k:
        if k["url"]:
            return k["url"]
        # Enlace de Kick que no es un vídeo: se deja con https:// para que validar_url explique por qué
        tok = next((_kick_limpiar_token(t) for t in url.split() if _KICK_TOKEN.match(_kick_limpiar_token(t))),
                   _kick_limpiar_token("".join(url.split())))
        return tok if re.match(r"(?i)^https?://", tok) else "https://" + tok.lstrip("/")
    baja = url.lower()
    if not baja.startswith(("http://", "https://")):
        if not _DOMINIOS.match(url):
            return url
        url = "https://" + url.lstrip("/")
    return _quitar_lista(url)


def _quitar_lista(url):
    """watch?v=X&list=…&index=… -> watch?v=X (si no, yt-dlp lee la lista entera y tarda muchísimo)."""
    try:
        p = urllib.parse.urlsplit(url)
        if "youtube.com" in p.netloc.lower() or "youtu.be" in p.netloc.lower():
            q = urllib.parse.parse_qsl(p.query, keep_blank_values=True)
            if any(k == "v" for k, _ in q) or "youtu.be" in p.netloc.lower() or p.path.startswith(("/live/", "/shorts/")):
                q = [(k, v) for k, v in q if k not in ("list", "index", "start_radio", "pp", "si", "feature", "ab_channel")]
                return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, urllib.parse.urlencode(q), ""))
    except ValueError:
        pass
    return url


def validar_url(url):
    """Mensaje de error en español, o None si el enlace (o un vídeo local) vale."""
    url = normalizar_enlace(url)
    if not url:
        return "Pega un enlace de YouTube, Twitch o Kick, o pulsa «Buscar streams de GTA 6 de hoy»."
    if os.path.exists(url) and url.lower().endswith((".mp4", ".mkv", ".webm", ".mov", ".m4v")):
        return None
    baja = url.lower()
    if not (baja.startswith("http://") or baja.startswith("https://")):
        host_candidato = (url.split("/")[0].split("?")[0].split(":")[0]).lower()
        if "." in host_candidato:
            return MSG_PLATAFORMAS
        return "Eso no parece un enlace. Debe ser de YouTube, de Twitch o de Kick."
    k = _kick_analizar(url)
    if k:
        if k["url"]:
            return None
        return {"canal": MSG_KICK_CANAL, "lista": MSG_KICK_LISTA}.get(k["tipo"], MSG_KICK_INCOMPLETO)
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host not in ("youtube.com", "m.youtube.com", "youtu.be", "twitch.tv") and not host.endswith(".twitch.tv"):
        return MSG_PLATAFORMAS
    if re.search(r"youtube\.com/(playlist|@|channel/|c/|user/)", baja) or re.search(r"youtube\.com/?($|\?)", baja):
        return ("Ese enlace es de un canal o de una lista, no de un vídeo. Abre el directo grabado y copia su enlace "
                "(o pulsa «Buscar streams de GTA 6 de hoy»).")
    return None


def id_de_stream(url, info=None):
    """Identificador estable de un vídeo (para no repetir clips en la siguiente tirada)."""
    if info and info.get("id"):
        ext = (info.get("extractor_key") or info.get("extractor") or "video").lower()
        return f"{ext}:{info['id']}".lower()
    url = normalizar_enlace(url or "")
    if url and os.path.exists(url):
        try:
            return "file:" + os.path.realpath(url)
        except Exception:
            return "file:" + url
    m = _YT_ID.search(url)
    if m:
        return "youtube:" + m.group(1)
    m = _TW_ID.search(url)
    if m:
        return "twitch:" + m.group(1)
    m = re.search(r"(?i)kick\.com/(?:video/|[\w-]+/videos/)([0-9a-f-]{36})", url)
    if m:
        return "kickvod:" + m.group(1).lower()
    m = re.search(r"(?i)kick\.com/[\w-]+/clips/(clip_[\w-]+)", url)
    if m:
        return "kickclip:" + m.group(1).lower()
    return (url or "").split("?")[0].rstrip("/").lower()


def _solapa(ini, fin, usados, margen=5.0):
    for a, b in usados:
        if (ini - margen) < b and (fin + margen) > a:
            return True
    return False


def intervalos_previos(url, info=None, excluir_tid=None):
    """Tramos [inicio, fin] ya recortados de este mismo vídeo en otras fábricas."""
    clave = id_de_stream(url, info)
    usados = []
    for t in listar_trabajos():
        if t.get("id") == excluir_tid:
            continue
        try:
            est = leer_estado(t["id"])
        except Exception:
            continue
        otra = est.get("video_id") or id_de_stream(est.get("url") or t.get("url") or "")
        if otra != clave:
            continue
        for c in est.get("clips") or []:
            try:
                ini, fin = float(c["inicio"]), float(c["fin"])
            except (KeyError, TypeError, ValueError):
                continue
            if fin > ini:
                usados.append((ini, fin))
    return usados


def listar_clips_aprobados():
    """Clips aprobados, publicados o programados de todos los trabajos."""
    res = []
    for t in listar_trabajos():
        try:
            est = leer_estado(t["id"])
        except Exception:
            continue
        for c in est.get("clips") or []:
            if c.get("estado") not in ("aprobado", "publicado", "programado"):
                continue
            item = {k: c.get(k) for k in (
                "hook", "titulo", "caption", "archivo", "poster", "puntuacion",
                "mp4", "version", "estado")}
            item.update({
                "trabajo_id": t["id"],
                "clip_id": c.get("id"),
                "canal": est.get("canal") or "",
                "trabajo_titulo": est.get("titulo") or "",
                "publicaciones": c.get("publicaciones") or [],
                "programaciones": c.get("programaciones") or [],
            })
            res.append(item)
    return res


# ======================= búsqueda de streams =======================

def _ytdlp_busqueda_cmd():
    """Comando ligero de yt-dlp para búsquedas (sin remote-components ni JS runtime)."""
    import sys
    try:
        import yt_dlp  # noqa: F401
        return [sys.executable, "-m", "yt_dlp", "--no-warnings", "--encoding", "utf-8"]
    except Exception:
        return [ytdlp_cmd()[0], "--no-warnings", "--encoding", "utf-8"]


def buscar_streams(consulta="GTA 6 stream", periodo="hoy"):
    # sp: filtros de YouTube -> hoy+larga (>20 min) / semana+larga
    sp = {"hoy": "EgQIAhgC", "semana": "EgQIAxgC"}.get(periodo, "EgQIAhgC")
    q = urllib_quote(consulta)
    base = _ytdlp_busqueda_cmd()
    datos = None
    ultimo_err = ""
    # 1) Búsqueda por API interna de YouTube (ytsearch) o resultados con filtro de fecha.
    # En Europa/Andorra la URL HTML de results puede devolver aviso de cookies o vacío,
    # por eso probamos primero la búsqueda filtrada y si falla o viene vacía caemos a ytsearch24.
    intentos = [
        f"https://www.youtube.com/results?search_query={q}&sp={sp}",
        f"ytsearch24:{consulta}",
    ]
    for objetivo in intentos:
        try:
            out = run(base + ["-J", "--flat-playlist", "--playlist-end", "24", objetivo], timeout=45)
            d = json.loads(out)
            if d.get("entries"):
                datos = d
                break
        except Exception as e:
            ultimo_err = str(e)[:200]
    if not datos:
        raise RuntimeError(
            "No pude buscar streams ahora mismo. Comprueba tu conexión a internet e inténtalo de nuevo."
        )
    res = []
    for e in datos.get("entries") or []:
        if not e or not e.get("id"):
            continue
        thumbs = e.get("thumbnails") or []
        mini = thumbs[-1]["url"] if thumbs else f"https://i.ytimg.com/vi/{e['id']}/hqdefault.jpg"
        dur = e.get("duration") or 0
        vivo = e.get("live_status") == "is_live"
        fue_directo = e.get("live_status") in ("was_live", "is_live") or bool(e.get("was_live"))
        # Ideal: directo ya terminado y lo bastante largo como para sacar varios clips.
        ideal = (not vivo) and fue_directo and dur >= 20 * 60
        res.append({
            "id": e["id"],
            "url": e.get("url") or f"https://www.youtube.com/watch?v={e['id']}",
            "titulo": e.get("title") or "",
            "canal": e.get("channel") or e.get("uploader") or "",
            "duracion": dur,
            "vistas": e.get("view_count") or 0,
            "directo": fue_directo,
            "en_vivo_ahora": vivo,
            "ideal": ideal,
            "miniatura": mini,
        })
    def _clave(r):
        dur = r["duracion"] or 0
        # 20 min – 8 h es el punto dulce para clipear; fuera de ahí, menos prioridad.
        if 20 * 60 <= dur <= 8 * 3600:
            dulce = 0
        elif dur >= 8 * 3600:
            dulce = 1
        else:
            dulce = 2
        return (r["en_vivo_ahora"], not r["ideal"], _otro_idioma(r["titulo"]), not r["directo"], dulce, -r["vistas"])
    res.sort(key=_clave)
    return res


_OTRO_IDIOMA = re.compile(
    r"[\u0370-\u03ff\u0400-\u04ff\u0590-\u06ff\u0900-\u0dff\u0e00-\u0eff\u1100-\u11ff"
    r"\u3040-\u30ff\u3400-\u9fff\uac00-\ud7afğışİŞĞ]"
    r"|(?i:\b(?:t[üu]rk[çc]e|hindi|tamil|telugu|bangla|urdu|arabic|русский|portugu[eê]s|deutsch|fran[çc]ais|"
    r"italiano|polski|indonesia|tagalog|ao vivo|canl[ıi]|yay[ıi]n)\b)")


def _otro_idioma(titulo):
    """True si el título apunta a un stream que no es en inglés ni en español (salen peor los subtítulos
    y los ganchos): los mandamos al final de la lista, pero siguen ahí por si alguien los quiere."""
    return bool(_OTRO_IDIOMA.search(titulo or ""))


def urllib_quote(s):
    from urllib.parse import quote_plus
    return quote_plus(s)


# ======================= transcripción =======================

_TS = re.compile(r"(\d+):(\d{2}):(\d{2})[.,](\d{3})")


def _seg(ts):
    m = _TS.search(ts)
    if not m:
        h, rest = 0, ts
        mm, ss = rest.split(":")
        s, ms = ss.replace(",", ".").split(".")
        return int(mm) * 60 + int(s) + int(ms) / 1000
    h, mi, s, ms = map(int, m.groups())
    return h * 3600 + mi * 60 + s + ms / 1000


def parsear_vtt(texto):
    """Devuelve lista de palabras [(t, palabra)] con tiempos por palabra si existen."""
    bloques = re.split(r"\n\s*\n", texto.replace("\r", ""))
    cues = []
    for b in bloques:
        lineas = b.strip().split("\n")
        idx = next((i for i, l in enumerate(lineas) if "-->" in l), None)
        if idx is None:
            continue
        ini, fin = lineas[idx].split("-->")[:2]
        try:
            t0, t1 = _seg(ini.strip()), _seg(fin.strip().split(" ")[0])
        except Exception:
            continue
        cues.append((t0, t1, lineas[idx + 1:]))
    con_tags = any("<c>" in "".join(c[2]) or re.search(r"<\d+:\d{2}:\d{2}", "".join(c[2])) for c in cues)
    palabras = []
    if con_tags:
        for t0, t1, lineas in cues:
            for l in lineas:
                if "<" not in l:
                    continue
                partes = re.split(r"(<\d+:\d{2}:\d{2}\.\d{3}>)", l)
                t = t0
                for p in partes:
                    if re.fullmatch(r"<\d+:\d{2}:\d{2}\.\d{3}>", p or ""):
                        t = _seg(p)
                        continue
                    limpio = html.unescape(re.sub(r"<[^>]+>", "", p)).strip()
                    for i, w in enumerate(limpio.split()):
                        palabras.append((t + i * 0.15, w))
    else:
        ultimo = None
        for t0, t1, lineas in cues:
            txt = html.unescape(re.sub(r"<[^>]+>", "", " ".join(lineas))).strip()
            if not txt or txt == ultimo or t1 - t0 < 0.05:
                continue
            ultimo = txt
            ws = txt.split()
            paso = max(0.12, (t1 - t0) / max(1, len(ws)))
            for i, w in enumerate(ws):
                palabras.append((t0 + i * paso, w))
    palabras.sort(key=lambda x: x[0])
    # quitar duplicados exactos
    vistos, res = set(), []
    for t, w in palabras:
        k = (round(t, 2), w)
        if k not in vistos:
            vistos.add(k)
            res.append((round(t, 3), w))
    return res


def _fraccion_legible(palabras):
    """Parte (0-1) de las primeras palabras que se pueden dibujar en pantalla (letras de la tipografía de los clips)."""
    muestra = palabras[:400]
    if not muestra:
        return 0.0
    ok = sum(1 for _, w in muestra if textos._palabra_sub(w) and not textos._es_censura(textos._palabra_sub(w)))
    return ok / len(muestra)


def _bajar_pista(tid, url, pista, es_auto):
    for viejo in glob.glob(ruta(tid, "subs*.vtt")):
        try:
            os.remove(viejo)
        except OSError:
            pass
    flag = "--write-auto-subs" if es_auto else "--write-subs"
    try:
        run_yt(["--skip-download", flag, "--sub-langs", pista, "--sub-format", "vtt",
                "-o", ruta(tid, "subs.%(ext)s"), url], timeout=180)
    except Exception:
        return []
    archivos = glob.glob(ruta(tid, "subs*.vtt"))
    if not archivos:
        return []
    with open(archivos[0], "r", encoding="utf-8", errors="replace") as f:
        return parsear_vtt(f.read())


def descargar_subtitulos(tid, url, info):
    """Intenta subtítulos (manuales o automáticos) solo en el idioma original para evitar 429.
    Si esa pista no se puede dibujar en pantalla (p. ej. hindi de un canal indio que habla inglés),
    se prueba con las de inglés y español antes de rendirse."""
    lang = (info.get("language") or "").split("-")[0] or None
    subs = info.get("subtitles") or {}
    auto = info.get("automatic_captions") or {}
    candidatos = []
    if lang:
        candidatos += [lang, f"{lang}-orig"]
    candidatos += ["en", "es", "en-orig", "es-orig"]
    elegido, es_auto = None, False
    for c in candidatos:
        if c in subs and c != "live_chat":
            elegido = c
            break
    if not elegido:
        for c in ([f"{lang}-orig"] if lang else []) + candidatos:
            if c in auto:
                elegido, es_auto = c, True
                break
    if not elegido:
        return []
    palabras = _bajar_pista(tid, url, elegido, es_auto)
    if palabras and _fraccion_legible(palabras) >= 0.3:
        return palabras
    # Pista vacía o ilegible (otro alfabeto): probamos inglés y español, manuales primero y luego automáticas
    mejor, mejor_f = palabras, _fraccion_legible(palabras)
    for pista, auto_ in [(c, False) for c in ("en", "es", "en-orig", "es-orig") if c in subs and not (c == elegido and not es_auto)] + \
                        [(c, True) for c in ("en", "es", "en-orig", "es-orig") if c in auto and not (c == elegido and es_auto)]:
        alt = _bajar_pista(tid, url, pista, auto_)
        f = _fraccion_legible(alt)
        if alt and f > mejor_f:
            mejor, mejor_f = alt, f
        if f >= 0.3:
            break
    return mejor


def transcribir_whisper_local(audio, inicio, fin):
    from faster_whisper import WhisperModel
    global _WHISPER
    try:
        _WHISPER
    except NameError:
        _WHISPER = WhisperModel("base", device="cpu", compute_type="int8")
    # decodificamos nosotros con FFmpeg (evita depender de PyAV)
    crudo = subprocess.run([ffmpeg_bin(), "-v", "error", "-ss", str(inicio), "-t", str(fin - inicio), "-i", audio,
                            "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True, timeout=120,
                           stdin=subprocess.DEVNULL).stdout
    muestras = np.frombuffer(crudo, dtype=np.int16).astype(np.float32) / 32768.0
    segs, _ = _WHISPER.transcribe(muestras, word_timestamps=True, vad_filter=True)
    palabras = []
    for s in segs:
        for w in (s.words or []):
            palabras.append((round(float(inicio) + float(w.start), 3), w.word.strip()))
    return palabras


def transcribir_whisper_openai(audio, inicio, fin, clave):
    import urllib.request
    tmp = audio + f".{int(inicio)}.mp3"
    run([ffmpeg_bin(), "-y", "-v", "error", "-ss", str(inicio), "-t", str(fin - inicio), "-i", audio,
         "-ac", "1", "-ar", "16000", "-b:a", "48k", tmp], timeout=120)
    limite = uuid.uuid4().hex
    with open(tmp, "rb") as f:
        audio_bytes = f.read()
    partes = []
    for k, v in (("model", "whisper-1"), ("response_format", "verbose_json"), ("timestamp_granularities[]", "word")):
        partes.append(f"--{limite}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    partes.append(f"--{limite}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.mp3\"\r\nContent-Type: audio/mpeg\r\n\r\n".encode()
                  + audio_bytes + b"\r\n")
    partes.append(f"--{limite}--\r\n".encode())
    req = urllib.request.Request("https://api.openai.com/v1/audio/transcriptions", data=b"".join(partes),
                                 headers={"Authorization": f"Bearer {clave}",
                                          "Content-Type": f"multipart/form-data; boundary={limite}"})
    with urllib.request.urlopen(req, timeout=180) as r:
        d = json.loads(r.read().decode())
    try:
        os.remove(tmp)
    except OSError:
        pass
    return [(round(inicio + w["start"], 3), w["word"].strip()) for w in d.get("words", [])]


# ======================= análisis de audio =======================

def energia_audio(audio, limite_seg=None, sr=8000, bloque=0.5, inicio=0.0):
    """Lee el audio con FFmpeg por trozos y devuelve el nivel (dB) cada 0.5 s (desde `inicio`)."""
    cmd = [ffmpeg_bin(), "-v", "error"]
    if inicio:
        cmd += ["-ss", f"{float(inicio):.2f}"]
    cmd += ["-i", audio, "-vn"]
    if limite_seg:
        cmd += ["-t", str(limite_seg)]
    cmd += ["-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    n = int(sr * bloque)
    niveles = []
    resto = b""
    while True:
        chunk = p.stdout.read(n * 2 * 240)  # ~2 min por lectura
        if not chunk:
            break
        chunk = resto + chunk
        usable = len(chunk) // (n * 2) * (n * 2)
        resto = chunk[usable:]
        if usable:
            x = np.frombuffer(chunk[:usable], dtype=np.int16).astype(np.float32).reshape(-1, n) / 32768.0
            rms = np.sqrt(np.mean(x * x, axis=1) + 1e-10)
            niveles.extend((20 * np.log10(rms)).tolist())
    p.wait()
    return np.array(niveles, dtype=np.float32), bloque


def _media_movil(x, w):
    if len(x) == 0:
        return x
    w = max(1, int(w))
    k = np.ones(w) / w
    return np.convolve(x, k, mode="same")


def _mediana_movil(x, w):
    # mediana robusta por bloques (rápida para streams de 10 h)
    if len(x) < 4:
        return np.full_like(x, np.median(x) if len(x) else 0)
    paso = 10
    sub = x[::paso]
    half = max(1, int(w / paso / 2))
    meds = np.array([np.median(sub[max(0, i - half):i + half + 1]) for i in range(len(sub))])
    return np.interp(np.arange(len(x)), np.arange(len(sub)) * paso, meds)


EXCITACION = re.compile(
    r"\b(no way|oh my god|omg|wtf|what the|holy|bro+|dude|let'?s go+|lets go+|yo+|nah+|no no|"
    r"jaja+|haha+|lol|lmao|joder|hostia|madre m[ií]a|vamos+|dios|t[ií]o|no puede ser|"
    r"run|help|ayuda|corre|wait|espera|insane|crazy|locura|what|qu[eé]|oh no|ah+|[a-z]*\!)\b",
    re.I)


def señales_texto(palabras, n_seg):
    """Por segundo: densidad de palabras y palabras de excitación."""
    dens = np.zeros(n_seg, dtype=np.float32)
    exc = np.zeros(n_seg, dtype=np.float32)
    risa = np.zeros(n_seg, dtype=np.float32)
    for t, w in palabras:
        i = int(t)
        if 0 <= i < n_seg:
            dens[i] += 1
            wl = w.lower()
            if EXCITACION.search(wl) or w.isupper() and len(w) > 2:
                exc[i] += 1
            if "[laugh" in wl or "[risa" in wl or re.match(r"(ja){2,}|(ha){2,}", wl):
                risa[i] += 1
    return dens, exc, risa


def _z(x):
    if len(x) == 0:
        return x
    med = np.median(x)
    mad = np.median(np.abs(x - med)) * 1.4826 + 1e-6
    return (x - med) / mad


def detectar_candidatos(niveles, bloque, palabras, dur_clip, max_cand, offset=0.0, excluir=None):
    """Combina picos de audio (gritos) + señales de transcripción -> ventanas candidatas.
    `excluir` son intervalos [inicio, fin] en segundos del vídeo original que no hay que repetir."""
    n_seg = int(len(niveles) * bloque) + 1
    # nivel de audio por segundo (máximo del segundo)
    por_seg = np.full(n_seg, -90.0, dtype=np.float32)
    pasos = int(1 / bloque)
    for i in range(n_seg):
        trozo = niveles[i * pasos:(i + 1) * pasos]
        if len(trozo):
            por_seg[i] = trozo.max()
    base = _mediana_movil(por_seg, 180)
    rel = por_seg - base                                    # dB por encima de lo normal en esa zona
    grito = np.clip(_z(rel), 0, 8)
    dens, exc, risa = señales_texto([(t - offset, w) for t, w in palabras], n_seg)
    dens_z = np.clip(_z(_media_movil(dens, 6)), 0, 6) if palabras else np.zeros(n_seg)
    exc_s = _media_movil(exc, 6) * 6
    risa_s = _media_movil(risa, 6) * 6
    señal = 1.0 * _media_movil(grito, 3) + 0.5 * dens_z + 0.8 * exc_s + 1.0 * risa_s
    señal[:5] = 0  # evitar el arranque del stream
    orden = np.argsort(-señal)
    elegidos = []
    sep = dur_clip * 1.1
    umbral = 0.3 if float(señal.max() if len(señal) else 0) > 0.3 else -1e9  # vídeo plano: sin umbral
    for i in orden:
        if señal[i] <= umbral:
            break
        if i < 5 and umbral > 0:
            continue
        if all(abs(i - j) >= sep for j in elegidos):
            ini_abs = max(0.0, i - 0.62 * dur_clip) + offset
            if excluir and _solapa(ini_abs, ini_abs + dur_clip, excluir, 5):
                continue
            elegidos.append(int(i))
        if len(elegidos) >= max_cand:
            break
    candidatos = []
    for k, pico in enumerate(elegidos):
        inicio = max(0.0, pico - 0.62 * dur_clip)
        fin = min(n_seg - 1.0, inicio + dur_clip)
        inicio = max(0.0, fin - dur_clip)
        # ajustar inicio a una pausa entre palabras si la hay (±3 s)
        cerca = [t - offset for t, _ in palabras if inicio - 3 <= t - offset <= inicio + 3]
        if len(cerca) > 2:
            gaps = [(cerca[j + 1] - cerca[j], cerca[j + 1]) for j in range(len(cerca) - 1)]
            g, t = max(gaps)
            if g > 0.5:
                inicio, fin = t - 0.15, t - 0.15 + dur_clip
        motivos = []
        ventana = slice(int(inicio), int(fin) + 1)
        if grito[ventana].max() > 2.5:
            motivos.append("grito")
        if risa_s[ventana].max() > 0.5:
            motivos.append("risa")
        if exc_s[ventana].max() > 1:
            motivos.append("exclamaciones")
        if dens_z[ventana].max() > 1.5:
            motivos.append("habla rápida")
        if not motivos:
            motivos.append("pico de energía")
        if excluir and _solapa(inicio + offset, fin + offset, excluir, 5):
            continue
        candidatos.append({
            "idx": k + 1,
            "inicio": round(inicio + offset, 2),
            "fin": round(fin + offset, 2),
            "pico": round(pico + offset, 2),
            "score": float(señal[pico]),
            "audio": float(rel[pico]),
            "motivos": motivos,
        })
    return candidatos


def texto_ventana(palabras, ini, fin):
    return " ".join(w for t, w in palabras if ini <= t <= fin)


# ======================= render 9:16 =======================
# Gancho y subtítulos se pintan con Pillow (textos.py) y se superponen con el
# filtro «overlay». Nunca drawtext ni libass: el FFmpeg de Homebrew no los trae.

def _fuente_anton():
    try:
        for n in sorted(os.listdir(FUENTES)):
            if n.lower().endswith((".ttf", ".otf")):
                return os.path.join(FUENTES, n)
    except Exception:
        pass
    return None


# ======================= detección automática de facecam =======================
# Analiza fotogramas REALES del vídeo (nunca la miniatura) y NUNCA se fía de
# caras: en GTA 6 hay caras realistas dentro del juego. Solo hay split si
# aparece un RECUADRO RECTANGULAR FIJO en el mismo sitio en casi todos los
# fotogramas, con aristas que terminan en el propio recuadro y un interior
# estable (la habitación del streamer) frente a un juego que cambia. Si no,
# vertical centrado limpio a pantalla completa.

FACECAM_ZONAS = ("sup-izq", "sup-der", "inf-izq", "inf-der")
_ANCHO_FOCTO = 640
_ALTO_FOCTO = 360
_UMBRAL_ARISTA = 8.0


def _fuente_video(fuente):
    if isinstance(fuente, str) and fuente:
        return fuente
    if isinstance(fuente, (list, tuple)) and fuente:
        return fuente[0]
    return None


def _tiempos_muestra(duracion, extras=None, n=4, desde=0.0):
    """Instantes para sacar fotogramas: los de los clips elegidos + repartidos por el vídeo
    (o solo por el tramo analizado, desde `desde` hasta `duracion`: en un stream de horas
    la escena y la cámara pueden cambiar fuera del trozo elegido)."""
    tiempos = []
    for t in extras or []:
        try:
            t = float(t)
        except (TypeError, ValueError):
            continue
        if t >= 0:
            tiempos.append(t)
    total = float(duracion or 0)
    desde = max(0.0, min(float(desde or 0), max(0.0, total - 3)))
    dur = total - desde
    if dur > 2:
        ini = min(max(0.4, dur * 0.08), max(0.2, dur * 0.2))
        fin = max(ini + 0.4, dur * 0.9)
        if fin >= dur:
            fin = max(0.2, dur - 0.2)
        for i in range(n):
            tiempos.append(desde + ini + (fin - ini) * i / max(1, n - 1))
        tiempos = [t for t in tiempos if 0 <= t <= max(0.1, total - 0.15)]
    elif not dur:
        tiempos.extend([8.0, 20.0, 45.0, 90.0])
    out = []
    for t in sorted({round(float(t), 2) for t in tiempos}):
        if not out or t - out[-1] >= 0.7:
            out.append(t)
    return out[:10] or [0.4]


def _extraer_fotograma(fuente, t, w=_ANCHO_FOCTO, h=_ALTO_FOCTO, timeout=60):
    """Fotograma real del vídeo en RGB (estirado a 640x360 sin recortar). No usa miniaturas."""
    video = _fuente_video(fuente)
    if not video:
        return None
    fd, path = tempfile.mkstemp(suffix=".rgb")
    os.close(fd)
    try:
        run([
            ffmpeg_bin(), "-y", "-v", "error",
            "-ss", f"{float(t):.2f}",
            *(["-seg_max_retry", "5"] if ".m3u8" in str(video).lower() else []),
            "-i", video,
            "-frames:v", "1", "-vf", f"scale={w}:{h}",
            "-f", "rawvideo", "-pix_fmt", "rgb24", path,
        ], timeout=timeout)
        with open(path, "rb") as fh:
            data = fh.read()
        esperado = w * h * 3
        if len(data) < esperado:
            return None
        return np.frombuffer(data[:esperado], dtype=np.uint8).reshape(h, w, 3).copy()
    except Exception:
        return None
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _mapas_persistentes(frames, umbral=_UMBRAL_ARISTA):
    """Aristas verticales y horizontales presentes en ~75 % de los fotogramas."""
    gs = np.stack([(0.299 * f[:, :, 0] + 0.587 * f[:, :, 1] + 0.114 * f[:, :, 2]).astype(np.float32)
                   for f in frames])
    gx = np.zeros_like(gs)
    gy = np.zeros_like(gs)
    gx[:, :, 1:-1] = np.abs(gs[:, :, 2:] - gs[:, :, :-2])
    gy[:, 1:-1, :] = np.abs(gs[:, 2:, :] - gs[:, :-2, :])
    # tolera 1 px de baile por la compresión
    gx = np.maximum(gx, np.maximum(np.roll(gx, 1, 2), np.roll(gx, -1, 2)))
    gy = np.maximum(gy, np.maximum(np.roll(gy, 1, 1), np.roll(gy, -1, 1)))
    k = int(len(frames) * 0.25)
    vp = np.sort(gx, axis=0)[k]
    hp = np.sort(gy, axis=0)[k]
    return (vp > umbral).astype(np.float32), (hp > umbral).astype(np.float32)


def _tramos_largos(b, hueco=0):
    """Para cada columna de b, longitud del tramo continuo más largo de 1s.
    Se perdonan cortes de hasta 2*hueco px (un logo o un emoji encima del borde de la cámara)."""
    if hueco and b.shape[0] > 2 * hueco:
        n = b.shape[0]
        pad = np.pad(b, ((hueco, hueco), (0, 0)))
        dil = np.max([pad[i:i + n] for i in range(2 * hueco + 1)], axis=0)
        pad = np.pad(dil, ((hueco, hueco), (0, 0)), constant_values=1)
        b = np.min([pad[i:i + n] for i in range(2 * hueco + 1)], axis=0)
    best = np.zeros(b.shape[1])
    cur = np.zeros(b.shape[1])
    for fila in b:
        cur = (cur + 1) * fila
        best = np.maximum(best, cur)
    return best


def _picos(r, minimo, n=50):
    idx = [i for i in range(3, len(r) - 3) if r[i] >= minimo and r[i] == r[max(0, i - 2):i + 3].max()]
    idx = sorted(idx, key=lambda i: -r[i])[:n]
    out = []
    for i in sorted(idx):
        if not out or i - out[-1] > 2:
            out.append(i)
    return out


_CAM_ASP_MIN = 1.0   # v1.6.1: proporción mínima (ancho/alto) de un recuadro de cámara (antes 1,2)


def buscar_recuadro_camara(fotogramas):
    """Busca el recuadro fijo de la cámara. Devuelve (x, y, ancho, alto) en fracciones o None."""
    frames = [np.asarray(f) for f in (fotogramas or [])
              if f is not None and getattr(f, "ndim", 0) == 3 and f.size]
    if len(frames) < 3:
        return None
    h, w = frames[0].shape[:2]
    frames = [f for f in frames if f.shape[0] == h and f.shape[1] == w]
    if len(frames) < 3:
        return None
    vb, hb = _mapas_persistentes(frames)
    vc = np.vstack([np.zeros((1, w)), np.cumsum(vb, axis=0)])
    hc = np.hstack([np.zeros((h, 1)), np.cumsum(hb, axis=1)])
    dens = np.maximum(vb, hb)
    di = np.pad(np.cumsum(np.cumsum(dens, 0), 1), ((1, 0), (1, 0)))

    def dsum(x0, y0, x1, y1):
        return di[y1, x1] - di[y0, x1] - di[y1, x0] + di[y0, x0]

    def hcov(y, a, b):
        return (hc[y, b] - hc[y, a]) / max(1, b - a)

    xs = sorted(set(_picos(_tramos_largos(vb), 0.10 * h) + [0, w - 1]))
    ys = sorted(set(_picos(_tramos_largos(hb.T), 0.10 * w) + [0, h - 1]))
    # bordes cortados por un logo o un emoji: también valen si el corte es pequeño
    for y in _picos(_tramos_largos(hb.T, hueco=4), 0.10 * w):
        if all(abs(y - v) > 2 for v in ys):
            ys.append(y)
    ys = np.array(sorted(ys))
    Y0, Y1 = np.meshgrid(ys, ys, indexing="ij")
    BH = Y1 - Y0
    mejor = None
    todos = []
    flojos = []
    for i, x0 in enumerate(xs):
        for x1 in xs[i + 1:]:
            bw = x1 - x0
            if bw < 0.11 * w or bw > 0.5 * w:
                continue
            ok = (BH >= 0.13 * h) & (BH <= 0.62 * h)
            asp = bw / np.maximum(BH, 1)
            # v1.6.1: antes solo valían recuadros de 1,2:1 a 2:1 y muchas cámaras de streamers de GTA (p. ej.
            # dasgasd3m en Kick, ~1,15:1) son casi cuadradas: no se encontraba el recuadro, se elegía un trozo de
            # dentro de la habitación y todos los clips salían solo con el juego. Ahora vale desde 1:1 (cuadrada).
            ok &= (asp >= _CAM_ASP_MIN) & (asp <= 2.0)
            if not ok.any():
                continue
            a = np.clip(Y0 + 2, 0, h)
            b = np.clip(Y1 - 1, 0, h)
            izq = np.ones_like(BH, dtype=np.float32) if x0 == 0 else (vc[b, x0] - vc[a, x0]) / np.maximum(b - a, 1)
            der = np.ones_like(BH, dtype=np.float32) if x1 == w - 1 else (vc[b, x1] - vc[a, x1]) / np.maximum(b - a, 1)
            ch = (hc[ys, x1 - 1] - hc[ys, x0 + 2]) / max(1, x1 - 3 - x0)
            ch = np.where((ys == 0) | (ys == h - 1), 1.0, ch)
            arr = ch[:, None] * np.ones_like(BH)
            aba = ch[None, :] * np.ones_like(BH)
            reales_v = int(x0 != 0) + int(x1 != w - 1)
            reales_h = (Y0 != 0).astype(int) + (Y1 != h - 1).astype(int)
            minimo = np.minimum(np.minimum(izq, der), np.minimum(arr, aba))
            # v1.6 (D-10): recuadro con UN lado flojo (el juego de detrás es del mismo color que la pared de la
            # cámara en la mayoría de fotogramas) y los otros tres perfectos: se guarda aparte, abajo se explica.
            orden = np.sort(np.stack([izq, der, arr, aba]), axis=0)
            debil = (minimo < 0.6) & (orden[0] >= 0.45) & (orden[1] >= 0.75) & (reales_h >= 1) & (reales_v >= 1)
            debil &= (BH >= 0.13 * h) & (BH <= 0.62 * h) & (asp >= _CAM_ASP_MIN) & (asp <= 2.0)
            for jj, kk in zip(*np.nonzero(debil)):
                y0, y1 = int(ys[jj]), int(ys[kk])
                din = dsum(x0 + 3, y0 + 3, x1 - 2, y1 - 2) / max(1, (x1 - x0 - 5) * (y1 - y0 - 5))
                m = int(0.35 * max(bw, y1 - y0))
                X0, X1, YY0, YY1 = max(0, x0 - m), min(w, x1 + m), max(0, y0 - m), min(h, y1 + m)
                fuera = (dsum(X0, YY0, X1, YY1) - dsum(x0, y0, x1, y1)) / max(
                    1, (YY1 - YY0) * (X1 - X0) - (y1 - y0) * (x1 - x0))
                if din >= 0.40 and din - fuera >= 0.22:
                    flojos.append((x0, y0, x1, y1, float(orden[1][jj, kk]), float(din - fuera)))
            ok &= (minimo >= 0.6) & (reales_h >= 1) & (reales_v >= 1)
            for jj, kk in zip(*np.nonzero(ok)):
                y0, y1 = int(ys[jj]), int(ys[kk])
                # 1) las líneas horizontales deben acabar en el recuadro (no barras de cine ni de menús)
                largo = max(6, int(0.25 * bw))
                ext = []
                for y in (y0, y1):
                    if y in (0, h - 1):
                        continue
                    if x0 > 6:
                        ext.append(hcov(y, max(0, x0 - largo), x0 - 3))
                    if x1 < w - 7:
                        ext.append(hcov(y, x1 + 3, min(w, x1 + largo)))
                ext = max(ext) if ext else 0.0
                if ext > 0.6:
                    continue
                # 2) dentro, imagen estable (la habitación); alrededor, el juego que cambia
                din = dsum(x0 + 3, y0 + 3, x1 - 2, y1 - 2) / max(1, (x1 - x0 - 5) * (y1 - y0 - 5))
                m = int(0.35 * max(bw, y1 - y0))
                X0, X1, YY0, YY1 = max(0, x0 - m), min(w, x1 + m), max(0, y0 - m), min(h, y1 + m)
                fuera = (dsum(X0, YY0, X1, YY1) - dsum(x0, y0, x1, y1)) / max(
                    1, (YY1 - YY0) * (X1 - X0) - (y1 - y0) * (x1 - x0))
                # bordes casi perfectos en los 4 lados: basta un contraste menor (juego con barras negras alrededor)
                perfecto = minimo[jj, kk] >= 0.95 and ext <= 0.35
                # v1.6 (RC2): cámara pegada a una esquina con sus dos bordes reales perfectos pero una habitación
                # oscura y lisa (pocas aristas dentro, p. ej. Kick): basta menos detalle dentro si el contraste
                # con el juego de alrededor es claro. Si en ese recuadro no hay cara, la revisión de cada clip
                # lo monta a pantalla completa igualmente.
                din_min = 0.25 if (perfecto and din - fuera >= 0.2) else 0.40
                if din < din_min or din - fuera < (0.12 if perfecto else 0.22):
                    continue
                score = float(minimo[jj, kk]) + 1.5 * (din - fuera) - 0.5 * ext
                todos.append((score, x0, y0, x1, y1, float(minimo[jj, kk])))
                if mejor is None or score > mejor[0]:
                    mejor = (score, x0, y0, x1, y1)
    if not mejor:
        return None
    # Una línea DENTRO de la cámara (la mesa, los cascos) no es el borde: si hay un recuadro
    # que contiene al elegido, con bordes casi perfectos y puntuación parecida, ese es el marco.
    s0, ax0, ay0, ax1, ay1 = mejor
    for sc, bx0, by0, bx1, by1, mn in sorted(todos, key=lambda c: -(c[3] - c[1]) * (c[4] - c[2])):
        if (mn >= 0.85 and sc >= s0 - 0.2 and bx0 <= ax0 + 4 and bx1 >= ax1 - 4 and by0 <= ay0 + 4
                and by1 >= ay1 - 4 and (bx1 - bx0) * (by1 - by0) >= 1.25 * (ax1 - ax0) * (ay1 - ay0)):
            mejor = (sc, bx0, by0, bx1, by1)
            break
    # v1.6 (D-10): el recuadro elegido puede ser solo un trozo de la cámara (el panel del chat que hay justo debajo,
    # una línea de la pared…) si el borde de arriba de la cámara se ve flojo. Si hay un recuadro con tres lados
    # perfectos que lo contiene casi entero y es claramente más grande, ese es el marco real de la cámara.
    _, ax0, ay0, ax1, ay1 = mejor
    area_a = max(1, (ax1 - ax0) * (ay1 - ay0))
    grande = None
    for fx0, fy0, fx1, fy1, f3, contraste in flojos:
        dentro = max(0, min(ax1, fx1) - max(ax0, fx0)) * max(0, min(ay1, fy1) - max(ay0, fy0))
        if dentro >= 0.8 * area_a and (fx1 - fx0) * (fy1 - fy0) >= 1.25 * area_a:
            if grande is None or f3 + contraste > grande[0]:
                grande = (f3 + contraste, fx0, fy0, fx1, fy1)
    if grande:
        mejor = (0.0,) + tuple(grande[1:])
    _, x0, y0, x1, y1 = mejor
    return (round(x0 / w, 4), round(y0 / h, 4), round((x1 - x0) / w, 4), round((y1 - y0) / h, 4))


# ---------- v1.6 (G2): cámaras con fondo verde SIN recuadro ----------
# Muchos streamers recortan su silueta con croma y la ponen encima del juego, sin marco.
# No hay bordes que buscar: lo que delata a la persona es que esa zona (pelo, cascos, sudadera)
# se queda casi igual en todos los fotogramas mientras el juego de alrededor cambia,
# está pegada abajo en una esquina y tiene piel (la cara). Solo se usa si NO hay recuadro,
# así que los streams con marco (Flight, Kai…) salen exactamente igual que en la v1.5.
_CROMA_CELDA = 8
_CROMA = dict(dentro=0.5, contraste=0.2, nucleo=0.25, q_nucleo=0.75, piel_cara=0.04)


def _mascara_piel(rgb):
    r, g, b = [rgb[..., i].astype(np.float32) for i in range(3)]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    cr = (r - y) * 0.713 + 128
    cb = (b - y) * 0.564 + 128
    return (cr >= 135) & (cr <= 180) & (cb >= 77) & (cb <= 130) & (y >= 35)


def _mapas_croma(frames):
    """Celdas de 8x8 px: (quietud 0-1, piel 0-1, alto, ancho). Quietud = mayor fracción de fotogramas
    que se parecen a uno de ellos (aguanta que en parte del vídeo cambie la escena)."""
    c = _CROMA_CELDA
    h, w = frames[0].shape[:2]
    H, W = h // c, w // c
    fs = np.stack([f[:H * c, :W * c] for f in frames]).astype(np.float32)
    st = fs.reshape(len(fs), H, c, W, c, 3).mean(axis=(2, 4))
    q = np.zeros((H, W), np.float32)
    for i in range(len(st)):
        q = np.maximum(q, (np.abs(st - st[i][None]).sum(axis=3) < 36).mean(axis=0))
    luz = np.median(st, axis=0) @ np.array([0.299, 0.587, 0.114], np.float32)
    q[luz < 6] = 0.0                      # barras negras: no dicen nada
    piel = np.median(np.stack([_mascara_piel(f).reshape(H, c, W, c).mean(axis=(1, 3)) for f in fs]), axis=0)
    return q, piel, H, W


def _suma_integral(m):
    return np.pad(np.cumsum(np.cumsum(m, 0), 1), ((1, 0), (1, 0)))


def buscar_camara_sin_marco(fotogramas):
    """Silueta del streamer con fondo verde (sin recuadro) pegada abajo en una esquina.
    Devuelve (x, y, ancho, alto) en fracciones, ya en 16:9 y centrada en la cabeza, o None."""
    frames = [np.asarray(f) for f in (fotogramas or [])
              if f is not None and getattr(f, "ndim", 0) == 3 and f.size]
    if len(frames) < 6:
        return None
    h, w = frames[0].shape[:2]
    frames = [f for f in frames if f.shape[:2] == (h, w)]
    if len(frames) < 6 or w / float(h) < 1.3:
        return None
    q, piel, H, W = _mapas_croma(frames)
    U = _CROMA
    qi, fi = _suma_integral(q), _suma_integral((q >= U["q_nucleo"]).astype(np.float32))

    def suma(I, x0, y0, x1, y1):
        return I[y1, x1] - I[y0, x1] - I[y1, x0] + I[y0, x0]

    total = suma(qi, 0, 0, W, H)
    mejor = None
    for bw in range(int(0.10 * W), int(0.40 * W) + 1):
        for bh in range(int(0.25 * H), int(0.75 * H) + 1):
            y0, y1 = H - bh, H
            for x0 in range(0, W - bw + 1):
                x1 = x0 + bw
                if not (x0 <= 0.08 * W or x1 >= 0.92 * W):      # en una esquina de abajo
                    continue
                a = bw * bh
                dentro = suma(qi, x0, y0, x1, y1) / a
                if dentro < U["dentro"]:
                    continue
                m = max(2, bw // 2)
                X0, X1, Y0 = max(0, x0 - m), min(W, x1 + m), max(0, y0 - m)
                ar = (X1 - X0) * (H - Y0) - a
                if ar <= 0:
                    continue
                anillo = (suma(qi, X0, Y0, X1, H) - suma(qi, x0, y0, x1, y1)) / ar
                resto = (total - suma(qi, x0, y0, x1, y1)) / (W * H - a)
                nucleo = suma(fi, x0, y0, x1, y1) / a
                contraste = dentro - max(anillo, resto)
                if contraste < U["contraste"] or nucleo < U["nucleo"]:
                    continue
                score = contraste + 0.3 * nucleo
                if mejor is None or score > mejor[0]:
                    mejor = (score, x0, y0, x1, y1)
    if not mejor:
        return None
    _, x0, y0, x1, y1 = mejor
    # La cara se mueve y casi nunca sale «quieta»: el cuerpo (pelo, cascos, sudadera) sí.
    # Ancho = el de la silueta; la caja se centra en la piel (la cara) que hay encima o dentro del cuerpo.
    bh = y1 - y0
    m = max(2, (x1 - x0) // 2)
    cx0, cx1 = max(0, x0 - m), min(W, x1 + m)
    ry0 = max(0, int(y0 - 1.5 * bh))
    cols = np.nonzero((q[ry0:H, cx0:cx1] >= 0.6).sum(axis=0) >= 3)[0]
    px0, px1 = (cx0 + cols.min(), cx0 + cols.max() + 1) if len(cols) else (x0, x1)
    # Caja holgada (cabeza + hombros + pecho): la cara queda en la mitad de arriba de la cámara y
    # el gancho, que va en la costura (abajo del todo de la cámara), solo tapa pecho/micro, nunca la cara.
    ancho = min(max((px1 - px0) * 4.0, 0.35 * W), 0.45 * W)
    alto = ancho * 9 / 16            # en celdas cuadradas, 16:9 en píxeles
    zona = piel[ry0:H, px0:px1]
    # ¿La piel destaca aquí o el juego entero es color piel (arena, hierba seca…)?
    piel_destaca = zona.size and zona.mean() >= 1.5 * (float(piel.mean()) + 0.01)
    if zona.sum() > 0 and piel_destaca:
        # la frente = donde empieza la piel (el 10 % más alto); el centro = la media de la piel
        filas = zona.sum(axis=1)
        acum = np.cumsum(filas) / filas.sum()
        frente = ry0 + int(np.searchsorted(acum, 0.10))
        fx = float((np.arange(px0, px1) * zona.sum(axis=0)).sum() / zona.sum()) + 0.5
    else:
        # sin piel fiable: subimos desde el cuerpo mientras haya pelo/cascos quietos (como mucho otro cuerpo)
        frente, fallos, y = y0, 0, y0 - 1
        while y >= max(0, y0 - bh) and fallos <= 2:
            if (q[y, px0:px1] >= 0.5).sum() >= 2:
                frente, fallos = y, 0
            else:
                fallos += 1
            y -= 1
        frente += 0.22 * alto * 0.5
        fx = (px0 + px1) / 2.0
    bx0 = min(max(0.0, fx - ancho / 2), W - ancho)
    by0 = min(max(0.0, frente - 0.22 * alto), H - alto)   # aire para el pelo / los cascos
    yy0, yy1 = int(by0), min(H, int(np.ceil(by0 + alto)))
    xx0, xx1 = int(bx0), min(W, int(np.ceil(bx0 + ancho)))
    cara = float(piel[yy0:yy1, xx0:xx1].mean()) if yy1 > yy0 and xx1 > xx0 else 0.0
    if cara < U["piel_cara"]:
        return None                  # quieto pero sin cara: un logo o el HUD, no el streamer
    return (round(bx0 / W, 4), round(by0 / H, 4), round(ancho / W, 4), round(alto / H, 4))


def cara_sigue_en_caja(seg, desfase, dur, caja, n=12):
    """Comprobación por clip de la cámara sin marco: True solo si en TODO este trozo la persona
    sigue en su sitio. Si se va, cambia el diseño del directo o sale una escena a pantalla
    completa aunque sea un momento, el clip se hace centrado (como en la v1.5)."""
    ts = [float(desfase) + float(dur) * (i + 0.5) / n for i in range(n)]
    fr = [f for f in (_extraer_fotograma(seg, t) for t in ts) if f is not None]
    if len(fr) < n - 2:
        return None
    h, w = fr[0].shape[:2]
    fr = [f for f in fr if f.shape[:2] == (h, w)]
    q, piel, H, W = _mapas_croma(fr)
    x, y, bw, bh = caja
    x0, x1 = int(x * W), max(int(x * W) + 1, int(round((x + bw) * W)))
    y0, y1 = int(y * H), max(int(y * H) + 1, int(round((y + bh) * H)))
    nucleo = q[y0:y1, x0:x1] >= 0.6          # la silueta: lo que no se mueve dentro de la caja
    if nucleo.mean() < 0.2 or piel[y0:y1, x0:x1].mean() < _CROMA["piel_cara"]:
        return False
    c = _CROMA_CELDA
    st = np.stack([f[:H * c, :W * c].astype(np.float32).reshape(H, c, W, c, 3).mean(axis=(1, 3)) for f in fr])
    igual = (np.abs(st - np.median(st, axis=0)[None]).sum(axis=3) < 36)[:, y0:y1, x0:x1]
    # en CADA fotograma, al menos la mitad de la silueta tiene que estar donde siempre
    return bool(min(float(m[nucleo].mean()) for m in igual) >= 0.5)


def caja_a_texto(caja, prefijo="c:"):
    return prefijo + ",".join(f"{v:.4f}" for v in caja)


def es_camara_sin_marco(facecam):
    return str(facecam or "").startswith("k:")


def texto_a_caja(facecam):
    """'c:x,y,w,h' -> tupla. Acepta también las esquinas antiguas (compatibilidad con tandas viejas)."""
    s = str(facecam or "")
    if s.startswith("c:") or s.startswith("k:"):
        try:
            x, y, w, h = [float(v) for v in s[2:].split(",")]
            if w > 0.02 and h > 0.02:
                return (max(0.0, x), max(0.0, y), min(w, 1 - max(0.0, x)), min(h, 1 - max(0.0, y)))
        except ValueError:
            return None
        return None
    antiguas = {"sup-izq": (0, 0), "sup-der": (0.72, 0), "inf-izq": (0, 0.70), "inf-der": (0.72, 0.70),
                "med-izq": (0, 0.35), "med-der": (0.72, 0.35)}
    if s in antiguas:
        x, y = antiguas[s]
        return (x, y, 0.28, 0.30)
    return None



def normalizar_caja_camara(caja, ancho=1920, alto=1080):
    """Fuerza el recuadro a 16:9. Si es más alto (p. ej. 4:3), recorta centrado un poco hacia arriba para no cortar la frente. Si es más bajo, amplía hacia abajo. Si la proporción es absurda, None (sin cámara)."""
    if not caja:
        return None
    x, y, w, h = [float(v) for v in caja]
    if w <= 0.02 or h <= 0.02 or ancho <= 0 or alto <= 0:
        return None
    asp = (w * ancho) / max(1.0, h * alto)
    cerca = min(abs(asp - 16 / 9) / (16 / 9), abs(asp - 4 / 3) / (4 / 3))
    if cerca > 0.45:
        return None
    # alto en fracción del fotograma para que el recuadro mida, en píxeles, ancho × 9/16
    h_obj = w * (ancho / float(alto)) * (9 / 16)
    if h > h_obj + 1e-4:
        # más alto que 16:9 (p. ej. 4:3): recorte centrado, un poco hacia arriba, para no cortar la frente
        y_obj = y + (h - h_obj) * 0.35
        if y_obj < 0 or y_obj + h_obj > 1:
            return None
    else:
        # demasiado plano o ya 16:9: ampliar hacia abajo; si no cabe, pantalla completa
        if y + h_obj > 1 + 1e-6:
            return None
        y_obj = y
    return (round(x, 4), round(y_obj, 4), round(w, 4), round(h_obj, 4))


def _caja_sin_un_fotograma(fotogramas):
    """v1.6 (D-10): si con todos los fotogramas no sale cámara, puede ser porque UNO o dos son una escena a pantalla
    completa o con el juego del mismo color que la pared de la cámara. Se vuelve a buscar quitando cada fotograma
    por turnos; solo vale si, al menos, DOS de esas búsquedas dan el mismo recuadro."""
    fr = [f for f in (fotogramas or []) if f is not None]
    if len(fr) < 6:
        return None
    cajas = []
    for i in range(len(fr)):
        try:
            c = normalizar_caja_camara(buscar_recuadro_camara(fr[:i] + fr[i + 1:]))
        except Exception:
            c = None
        if c:
            cajas.append(c)
    mejor = []
    for c in cajas:
        grupo = [d for d in cajas if all(abs(a - b) <= 0.03 for a, b in zip(c, d))]
        if len(grupo) > len(mejor):
            mejor = grupo
    if len(mejor) < 2:
        return None
    return tuple(round(float(np.median([c[k] for c in mejor])), 4) for k in range(4))


def decidir_formato_facecam(fotogramas, completo=False):
    """('split', 'c:x,y,w,h') si hay recuadro fijo de cámara; ('centrado', '') si no.
    completo=True añade un tercer valor: el recuadro SIN recortar a 16:9 cuando es más alto (o None); sirve para
    reencuadrar la tira en vertical dentro del recuadro (v1.6, D-11)."""
    bruta = buscar_recuadro_camara(fotogramas)
    caja = normalizar_caja_camara(bruta)
    amplia = None
    if caja and bruta and float(bruta[3]) > caja[3] * 1.04 and float(bruta[1]) + float(bruta[3]) <= 1.0001:
        amplia = tuple(round(float(v), 4) for v in bruta)
    if not caja:
        caja = _caja_sin_un_fotograma(fotogramas)
    res = ("split", caja_a_texto(caja)) if caja else ("centrado", "")
    return (res + (amplia,)) if completo else res


def detectar_formato_y_facecam(fuente, duracion=None, tiempos=None, ancho=None, alto=None, desde=0.0, completo=False):
    """Saca hasta 10 fotogramas REALES (en paralelo) y decide split+recuadro o centrado."""
    if ancho and alto and float(ancho) / float(alto) < 1.3:
        return ("centrado", "", None) if completo else ("centrado", "")   # vídeo vertical o cuadrado (Shorts): nunca split
    marcas = _tiempos_muestra(duracion, extras=tiempos, n=4, desde=desde)
    with _pool(4) as ex:
        sacados = list(zip(marcas, ex.map(lambda t: _extraer_fotograma(fuente, t), marcas)))
        # v1.6 (RC2): si Twitch/Kick va lento y algún fotograma no llegó, se pide otra vez (con más margen):
        # con menos fotogramas la cámara se detectaba unas veces sí y otras no con el mismo vídeo.
        fallan = [i for i, (_, f) in enumerate(sacados) if f is None]
        if fallan:
            otra = list(ex.map(lambda i: _extraer_fotograma(fuente, sacados[i][0], timeout=120), fallan))
            for i, f in zip(fallan, otra):
                sacados[i] = (sacados[i][0], f)
    frames = [f for _, f in sacados if f is not None]
    if len(frames) < 3:
        return ("centrado", "", None) if completo else ("centrado", "")
    formato, facecam, amplia = decidir_formato_facecam(frames, completo=True)
    if formato == "centrado":
        # El streamer pudo cambiar de escena en otra parte del vídeo: lo que importa es
        # cómo se ven los clips elegidos. Solo si hay fotogramas de al menos 4 instantes de clips.
        propios = {round(float(t), 2) for t in (tiempos or []) if isinstance(t, (int, float))}
        de_clips = [f for t, f in sacados if f is not None and t in propios]
        if len(de_clips) >= 4:
            formato, facecam, amplia = decidir_formato_facecam(de_clips, completo=True)
    if formato == "centrado":
        # v1.6 (G2): sin recuadro, ¿hay un streamer con fondo verde pegado abajo en una esquina?
        try:
            caja = normalizar_caja_camara(buscar_camara_sin_marco(frames))
        except Exception:
            caja = None
        if caja:
            formato, facecam, amplia = "split", caja_a_texto(caja, "k:"), None
    return (formato, facecam, amplia) if completo else (formato, facecam)


def medidas_split(caja, ancho=1920, alto=1080):
    """Alto del panel de cámara (arriba) para no deformar ni cortar la cabeza."""
    x, y, w, h = caja
    asp = (w * ancho) / max(1.0, h * alto)
    cam_h = int(round(1080 / max(asp, 0.1) / 2) * 2)
    # Si el recuadro es corto (16:9 o más ancho), no forzar 680 px: si no, el escalado
    # recorta los lados y se come el encuadre. Solo se aplica el mínimo a recuadros más altos.
    if asp < 16 / 9 - 0.05:
        cam_h = max(680, cam_h)
    return max(2, min(900, cam_h))


def detectar_barras(seg, desfase, dur, ancho, alto, zona=None):
    """Barras negras de cine (arriba/abajo o a los lados) que hay que quitar. Devuelve (x, y, w, h) o None."""
    try:
        out = subprocess.run(
            [ffmpeg_bin(), "-hide_banner", "-ss", f"{max(0.0, desfase):.2f}", "-t",
             f"{max(1.0, dur):.2f}", "-i", seg, "-an", "-vf", (f"crop={zona[1] - zona[0]}:{int(alto)}:{zona[0]}:0," if zona else "")
             + "fps=2,cropdetect=limit=24:round=2:reset=0:skip=0",
             "-f", "null", "-"], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL).stderr
    except (OSError, subprocess.SubprocessError):
        return None
    hallados = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", out or "")
    if not hallados:
        return None
    cw, ch, cx, cy = [int(v) for v in hallados[-1]]
    ancho, alto = int(ancho), int(alto)
    if zona:
        ancho = zona[1] - zona[0]
    if cw <= 0 or ch <= 0:
        return None
    quitar_v = ch <= 0.94 * alto and abs(cy - (alto - cy - ch)) <= 0.03 * alto and ch >= 0.5 * alto
    quitar_h = cw <= 0.94 * ancho and abs(cx - (ancho - cx - cw)) <= 0.03 * ancho and cw >= 0.4 * ancho
    if not quitar_v:
        ch, cy = alto, 0
    if not quitar_h:
        cw, cx = ancho, 0
    if (cw, ch) == (ancho, alto):
        return None
    return (cx, cy, cw // 2 * 2, ch // 2 * 2)


def filtro_video(formato, facecam, ancho, alto, recorte=None, barras_juego=None):
    ancho, alto = int(ancho or 1920), int(alto or 1080)
    caja = texto_a_caja(facecam) if formato == "split" else None
    if caja:
        caja = normalizar_caja_camara(caja, ancho, alto)
    previo = ""
    if recorte:
        rx, ry, rw, rh = recorte
        previo = f"crop={rw}:{rh}:{rx}:{ry},"
        if caja:
            x, y, w, h = caja
            x0, y0 = max(x * ancho, rx), max(y * alto, ry)
            x1, y1 = min((x + w) * ancho, rx + rw), min((y + h) * alto, ry + rh)
            caja = ((x0 - rx) / rw, (y0 - ry) / rh, (x1 - x0) / rw, (y1 - y0) / rh) if x1 > x0 and y1 > y0 else None
            if caja and (caja[2] < 0.05 or caja[3] < 0.05):
                caja = None
        ancho, alto = rw, rh
    if caja and ancho / max(1, alto) >= 1.3:
        x, y, w, h = caja
        # borde real del recuadro (con su marco) para que el juego no lo arrastre
        borde_x0 = max(0, int(ancho * x) - 4)
        borde_x1 = min(ancho, int(ancho * (x + w)) + 4)
        # metemos el recorte un 2 % hacia dentro para no arrastrar el marco del recuadro
        mx, my = w * 0.02, h * 0.02
        x, y, w, h = x + mx, y + my, w - 2 * mx, h - 2 * my
        cw, chh = max(16, int(ancho * w) // 2 * 2), max(16, int(alto * h) // 2 * 2)
        cx, cy = int(ancho * x), int(alto * y)
        cx, cy = min(cx, ancho - cw), min(cy, alto - chh)
        cam_h = medidas_split((x, y, w, h), ancho, alto)
        juego_h = 1920 - cam_h
        jy, jalto = (int(barras_juego[0]), int(barras_juego[1])) if barras_juego else (0, alto)
        jw = min(ancho, int(jalto * 1080 / juego_h) // 2 * 2)
        jx = (ancho - jw) // 2
        # si el recorte del juego pisa la cámara, lo apartamos hacia el otro lado
        cam_x0, cam_x1 = borde_x0, borde_x1
        cw_total = cam_x1 - cam_x0
        if cam_x1 > jx and cam_x0 < jx + jw:
            if cam_x0 + cw_total / 2 < ancho / 2:
                jx = min(ancho - jw, max(jx, cam_x1))
            else:
                jx = max(0, min(jx, cam_x0 - jw))
        return (f"[0:v]{previo}split=2[a][b];"
                f"[a]crop={cw}:{chh}:{cx}:{cy},scale=1080:{cam_h}:force_original_aspect_ratio=increase,"
                f"crop=1080:{cam_h},setsar=1[cam];"
                f"[b]crop={jw}:{jalto}:{jx}:{jy},scale=1080:{juego_h}:force_original_aspect_ratio=increase,crop=1080:{juego_h},setsar=1[juego];"
                f"[cam][juego]vstack=inputs=2,fps=30,format=yuv420p"), cam_h
    return (f"[0:v]{previo}scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p",
            0)


# YouTube corta a veces la descarga (HTTP 403, «not a bot», formato no disponible) según el
# «cliente» que imita yt-dlp. Antes de rendirnos probamos otros clientes, sin que el usuario haga nada.
_CLIENTES_YT = [None, "youtube:player_client=tv_embedded", "youtube:player_client=mweb",
                "youtube:player_client=web_embedded", "youtube:player_client=ios"]
_NO_REINTENTAR = ("confirm your age", "age-restricted", "inappropriate for some users", "private video",
                  "members-only", "join this channel", "has been removed", "does not exist", "unsupported url",
                  "is not a valid url", "premieres in", "will begin in", "not currently live", "no space left",
                  "not_found", "requested resource not found", "channel subscription")


def _pool(n):
    """ThreadPoolExecutor cuyos hilos saben a qué tanda pertenecen (para poder pararlos con «Cancelar»)."""
    tid = getattr(contexto, "tid", None)
    return ThreadPoolExecutor(max_workers=n, initializer=lambda: setattr(contexto, "tid", tid))


def run_yt(args, timeout=180, pausa=8, linea=None):
    """Lanza yt-dlp con `args` y, si YouTube lo corta, reintenta con otros clientes (2 vueltas)."""
    ultimo = None
    args = [_kick_para_descargar(a) if isinstance(a, str) and _es_kick(a) else a for a in args]
    clientes = [None] if any(isinstance(a, str) and _es_kick(a) for a in args) else _CLIENTES_YT  # Kick no usa los de YouTube
    for vuelta in range(2):
        for cliente in clientes:
            comprobar_cancelado()
            extra = ["--extractor-args", cliente] if cliente else []
            try:
                return run(ytdlp_cmd() + extra + list(args), timeout=timeout, linea=linea)
            except subprocess.TimeoutExpired:
                raise
            except Exception as e:
                comprobar_cancelado()
                ultimo = e
                if any(x in str(e).lower() for x in _NO_REINTENTAR):
                    raise
        comprobar_cancelado()
        time.sleep(pausa)
    raise ultimo


def obtener_urls_media(url):
    out = run_yt(["-g", "-f", "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
                  "--no-playlist", url], timeout=180)
    urls = [l.strip() for l in out.splitlines() if l.strip().startswith("http")]
    if not urls:
        raise RuntimeError("No pude abrir el vídeo de ese stream. Prueba otra vez en un rato o con otro directo.")
    return urls


def huecos_segmento(path):
    """v1.6 (RC2): (primer instante, último instante, hueco más largo) de los fotogramas de vídeo del segmento, en s.
    Un directo de Twitch o Kick a veces llega con trozos que faltan (la conexión se salta unos segundos):
    el clip saldría más corto y con un salto. None si no se pudo mirar."""
    try:
        out = run([ffprobe_bin(), "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
                   "-of", "csv=p=0", path], timeout=120)
    except Exception:
        return None
    ts = []
    for linea in out.splitlines():
        try:
            ts.append(float(linea.strip().split(",")[0]))
        except (ValueError, IndexError):
            pass
    if len(ts) < 2:
        return None
    ts.sort()
    hueco = max(b - a for a, b in zip(ts, ts[1:]))
    return ts[0], ts[-1], hueco


SEGMENTO_HUECO_MAX = 1.0   # s: un salto mayor dentro del segmento es un trozo que falta


def segmento_completo(path, desfase, dur, fin_video=None, inicio=None):
    """True si el segmento cubre el clip entero sin trozos perdidos (o si el vídeo se acaba antes)."""
    h = huecos_segmento(path)
    if h is None:
        return True          # no se pudo comprobar: como antes
    t0, t1, hueco = h
    if hueco > SEGMENTO_HUECO_MAX:
        return False
    if t1 - t0 >= float(desfase) + float(dur) - 1.0:
        return True
    # más corto de lo pedido: solo vale si es porque el vídeo se acaba ahí
    return bool(fin_video and inicio is not None and float(inicio) + float(dur) >= float(fin_video) - 2.0)


def descargar_segmento(fuente, inicio, dur, destino, fin_video=None):
    """fuente: lista de URLs (vídeo[, audio]) o ruta local."""
    pre = 3.0
    ss = max(0.0, inicio - pre)
    if isinstance(fuente, str):
        entradas = ["-ss", f"{ss:.2f}", "-i", fuente]
        mapas = ["-map", "0:v:0", "-map", "0:a:0?"]
    elif len(fuente) >= 2:
        entradas = ["-ss", f"{ss:.2f}", "-i", fuente[0], "-ss", f"{ss:.2f}", "-i", fuente[1]]
        mapas = ["-map", "0:v:0", "-map", "1:a:0"]
    else:
        entradas = ["-ss", f"{ss:.2f}", "-i", fuente[0]]
        mapas = ["-map", "0:v:0", "-map", "0:a:0?"]
    if isinstance(fuente, str):
        run([ffmpeg_bin(), "-y", "-v", "error", *entradas, "-t", f"{dur + pre + 1:.2f}", *mapas, "-c", "copy",
             destino], timeout=600)
        return inicio - ss  # desfase dentro del segmento
    # Leyendo de YouTube: si la conexión se queda colgada, cortamos a los 45 s y reintentamos.
    # v1.6 (RC2): si el trozo llega con cortes (Twitch/Kick a veces se saltan unos segundos), se vuelve a bajar;
    # si sigue llegando cortado, ese momento no se usa (se coge otro) en vez de dar un clip más corto.
    con_espera = []
    for i, x in enumerate(entradas):
        if x == "-i":
            con_espera += ["-rw_timeout", "45000000"]
            if ".m3u8" in str(entradas[i + 1]).lower():
                # Twitch/Kick (HLS): si un trozo de 2-10 s falla al bajar, se reintenta en vez de saltárselo
                con_espera += ["-seg_max_retry", "5"]
        con_espera.append(x)
    error = None
    for intento in range(3):
        try:
            run([ffmpeg_bin(), "-y", "-v", "error", *con_espera, "-t", f"{dur + pre + 1:.2f}", *mapas, "-c", "copy",
                 destino], timeout=300)
            if segmento_completo(destino, inicio - ss, dur, fin_video, inicio):
                return inicio - ss  # desfase dentro del segmento
            error = RuntimeError("El vídeo del stream llegó con cortes en ese momento.")
        except Exception as e:  # noqa: BLE001
            comprobar_cancelado()
            error = e
        comprobar_cancelado()
        time.sleep(3)
    raise error


def medidas_video(path):
    try:
        out = run([ffprobe_bin(), "-v", "error", "-select_streams", "v:0", "-show_entries",
                   "stream=width,height:stream_side_data=rotation", "-of", "json", path], timeout=60)
        s = (json.loads(out).get("streams") or [{}])[0]
        w, h = int(s.get("width") or 0), int(s.get("height") or 0)
        rot = 0
        for sd in s.get("side_data_list") or []:
            rot = abs(int(sd.get("rotation") or 0))
        if rot in (90, 270):
            w, h = h, w
        return w or 1920, h or 1080
    except Exception:
        return 1920, 1080


def cobertura_caja(seg, desfase, dur, caja, n=8):
    """0-1: cuánto se mantiene el borde del recuadro de la cámara DENTRO de este clip.
    Si el streamer cambia de escena (cámara a pantalla completa, pantalla de pausa…), el borde
    desaparece y el «arriba» del vertical sería un trozo de juego: mejor pantalla completa."""
    ts = [float(desfase) + float(dur) * (i + 0.5) / n for i in range(n)]
    fr = [f for f in (_extraer_fotograma(seg, t) for t in ts) if f is not None]
    if len(fr) < 4:
        return None
    vb, hb = _mapas_persistentes(fr)
    h, w = vb.shape
    x, y, bw, bh = caja
    x0, x1 = int(x * w), min(w - 1, int((x + bw) * w))
    y0, y1 = int(y * h), min(h - 1, int((y + bh) * h))
    vals = []

    def col(xc):
        return max((vb[y0:y1, min(w - 1, max(0, xc + d))].mean() if y1 > y0 else 0.0) for d in (-2, -1, 0, 1, 2))

    def fila(yc):
        return max((hb[min(h - 1, max(0, yc + d)), x0:x1].mean() if x1 > x0 else 0.0) for d in (-2, -1, 0, 1, 2))

    if x0 > 3:
        vals.append(col(x0))
    if x1 < w - 4:
        vals.append(col(x1))
    if y0 > 3:
        vals.append(fila(y0))
    if y1 < h - 4:
        vals.append(fila(y1))
    return float(np.mean(vals)) if vals else None


COBERTURA_MINIMA = 0.2



# ======================= v1.6 (D-11): revisión de cada clip ANTES de montarlo =======================
# 1) Calidad de imagen: se descartan los momentos con imagen muy borrosa (menú de pausa desenfocado),
#    muy oscura, quemada o a contraluz durante gran parte del clip.
# 2) Cámara (solo si el clip lleva la tira de cámara arriba): en cada fotograma se busca la cara dentro de la tira.
#    Si el recuadro de la cámara es más alto que la tira (16:9), se elige la altura de la tira que mejor encuadra
#    la cara SIN salir del recuadro. Si aun así en una parte importante del clip no se ve la cara entera
#    (o el gancho la tapa), el momento se descarta y se usa el siguiente candidato.
# Todo es opcional: si falta OpenCV o el modelo de caras, no se comprueban las caras y se monta como antes.

_MODELO_CARAS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modelos", "face_detection_yunet_2023mar.onnx")
CALIDAD_MAX_MALOS = 0.5      # fracción de fotogramas malos a partir de la cual se descarta el momento
CARA_MAX_MALOS = 0.1         # fracción de fotogramas sin cara entera a partir de la cual se descarta
_CARA_ARRIBA = 0.2           # aire mínimo sobre la cara (en alturas de cara) para no cortar la frente/el pelo
_CARA_MIN_ANCHO = 0.06       # una cara más pequeña (fracción del ancho de la cámara) no cuenta
_CARA_MARGEN_GANCHO = 4      # px entre la barbilla y el gancho
_CARA_TAPADA_MAX_ABAJO = 0.78  # el gancho puede tapar como mucho el 22 % inferior del recuadro de la cara (barbilla/cuello)


def _cv2():
    try:
        import cv2
        return cv2
    except Exception:
        return None


def hay_detector_caras():
    return _cv2() is not None and hasattr(_cv2(), "FaceDetectorYN") and os.path.exists(_MODELO_CARAS)


def _fotogramas_crudos(seg, desfase, dur, vf, w, h, formato_pix="gray", fps=1.5):
    """Saca fotogramas de un trozo del segmento (un solo ffmpeg) como array (n, h, w[, 3])."""
    canales = 1 if formato_pix == "gray" else 3
    cmd = [ffmpeg_bin(), "-v", "error", "-ss", f"{max(0.0, desfase):.2f}", "-t", f"{max(1.0, dur):.2f}", "-i", seg,
           "-an", "-vf", f"{vf},fps={fps}", "-f", "rawvideo", "-pix_fmt", formato_pix, "-"]
    try:
        raw = subprocess.run(cmd, capture_output=True, timeout=180, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    n = len(raw) // (w * h * canales)
    if n < 1:
        return None
    a = np.frombuffer(raw[:n * w * h * canales], np.uint8)
    return a.reshape((n, h, w) if canales == 1 else (n, h, w, 3))


def _laplaciano(f):
    f = f.astype(np.float32)
    return 4 * f[1:-1, 1:-1] - f[:-2, 1:-1] - f[2:, 1:-1] - f[1:-1, :-2] - f[1:-1, 2:]


def fotograma_malo(f):
    """f: gris 180x320. (borroso, oscuro, quemado, contraluz) -> cada uno True/False."""
    lap = _laplaciano(f)                                     # 178x318
    t = lap[:174, :312].reshape(6, 29, 8, 39).transpose(0, 2, 1, 3).reshape(48, -1)
    borroso = float((t.var(axis=1) < 8).mean()) >= 0.35      # media imagen sin detalle: desenfocada o plana
    oscuro = float(f.mean()) < 40
    quemado = float((f > 235).mean()) > 0.25
    contraluz = bool(f.std() > 55 and (f < 25).mean() >= 0.15 and (f > 200).mean() >= 0.04)
    return bool(borroso), bool(oscuro), bool(quemado), contraluz


def calidad_clip(seg, desfase, dur):
    """{'malos': fracción de fotogramas malos, 'motivos': {...}} o None si no se pudo mirar."""
    g = _fotogramas_crudos(seg, desfase, dur, "scale=320:180", 320, 180, "gray")
    if g is None or len(g) < 4:
        return None
    r = np.array([fotograma_malo(f) for f in g])
    nombres = ("borrosa", "oscura", "quemada", "a contraluz")
    medias = r.mean(axis=0)
    return {"malos": float(r.any(axis=1).mean()),
            "motivos": {n: round(float(m), 2) for n, m in zip(nombres, medias) if m >= 0.2}}


# v1.6 (RC2): menús, ajustes, textos legales, mapas a pantalla completa… no son un clip publicable.
# Lo que los delata: la imagen del juego se queda QUIETA (casi igual que 0,7 s antes) y es NÍTIDA, con muchos
# bordes muy marcados (letras y botones dibujados). Una escena de noche quieta también está quieta, pero no tiene
# esos bordes; un gameplay con letras (subtítulos, HUD) se mueve. La cámara del streamer no cuenta (se tapa).
MENU_MAX = 0.2           # fracción de fotogramas de menú a partir de la cual se descarta el momento
_MENU_QUIETO = 0.04      # cambio medio entre fotogramas (relativo al contraste) por debajo del cual está quieto
_MENU_BORDES = 1.2       # % de píxeles con borde muy marcado (|laplaciano| > 120) a partir del cual es nítido


# v1.6 (RC3, BUG #3): el MAPA del menú de pausa se mueve (se desplaza, hace zoom), así que no está quieto y la regla
# de arriba no lo ve. Se reconoce por su aspecto: arriba, la franja azul marino de pestañas con letras (MAP, BRIEF,
# PROGRESS…), y debajo, sobre todo colores claros (blanco, gris azulado y el turquesa del agua).
# Calibrado con fotogramas de 160x90 de 1022 trozos de stream ya bajados (unos 7000 fotogramas): todos los
# fotogramas marcados eran el mapa; el cielo azul o las barras de cine oscuras no tienen letras en la franja.
_MAPA_BANDA = 0.4        # fracción de la franja de arriba (5 % del alto, 60 % central) en azul marino
_MAPA_BANDA_LETRAS = 0.12  # fracción de esa franja con bordes marcados (las letras de las pestañas)
_MAPA_CLARO = 0.5        # fracción del resto de la imagen en blanco/gris claro o turquesa
_MAPA_CIAN = 0.15        # fracción del resto de la imagen en turquesa (el agua del mapa)


def _hsv(f):
    f = f.astype(np.float32) / 255
    r, g, b = f[..., 0], f[..., 1], f[..., 2]
    mx = f.max(-1)
    mn = f.min(-1)
    d = mx - mn + 1e-6
    h = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60
    return h, (mx - mn) / (mx + 1e-6), mx


def fotograma_mapa(f):
    """f: RGB 90x160 del vídeo original. True si es el mapa del menú de pausa de GTA a pantalla completa."""
    alto, ancho = f.shape[:2]
    h, s, v = _hsv(f)
    x0, x1 = int(ancho * 0.2), int(ancho * 0.8)
    top = max(2, int(alto * 0.05))
    bh, bs, bv = h[:top, x0:x1], s[:top, x0:x1], v[:top, x0:x1]
    if float(((bh >= 195) & (bh <= 255) & (bv < 0.5) & (bv > 0.08) & (bs > 0.2)).mean()) < _MAPA_BANDA:
        return False
    y0 = int(alto * 0.08)
    hh, ss, vv = h[y0:], s[y0:], v[y0:]
    cian = (hh >= 160) & (hh <= 210) & (ss >= 0.2) & (vv >= 0.6)
    if float(cian.mean()) < _MAPA_CIAN or float((cian | ((ss < 0.22) & (vv > 0.65))).mean()) < _MAPA_CLARO:
        return False
    g = f.astype(np.float32).mean(-1)
    hb = max(3, int(alto * 0.06))
    lap = np.abs(4 * g[1:hb, 1:-1] - g[0:hb - 1, 1:-1] - g[2:hb + 1, 1:-1] - g[1:hb, :-2] - g[1:hb, 2:])
    return float((lap[:, x0:x1] > 40).mean()) >= _MAPA_BANDA_LETRAS


def pantalla_menu(seg, desfase, dur, caja=None):
    """{'fraccion': fotogramas de menú/texto/mapa, 'al_principio': bool} o None si no se pudo mirar."""
    g = _fotogramas_crudos(seg, desfase, dur, "scale=640:360", 640, 360, "gray", fps=1.5)
    if g is None or len(g) < 4:
        return None
    try:
        c = _fotogramas_crudos(seg, desfase, dur, "scale=160:90", 160, 90, "rgb24", fps=1.5)
    except Exception:
        c = None
    g = g.astype(np.float32)
    n, h, w = g.shape
    m = np.ones((h, w), bool)
    if caja:
        x, y, cw, ch = caja
        m[max(0, int(y * h) - 4):int((y + ch) * h) + 5, max(0, int(x * w) - 4):int((x + cw) * w) + 5] = False
    if m.mean() < 0.3:
        return None
    m_lap = m[1:-1, 1:-1]
    menu = []
    for i in range(n):
        j = i - 1 if i > 0 else 1
        quieto = float(np.abs(g[i] - g[j])[m].mean()) / (float(g[i][m].std()) + 1.0) < _MENU_QUIETO
        nitido = float((np.abs(_laplaciano(g[i]))[m_lap] > 120).mean()) * 100 >= _MENU_BORDES
        mapa = c is not None and i < len(c) and fotograma_mapa(c[i])
        menu.append((quieto and nitido) or mapa)
    return {"fraccion": round(float(np.mean(menu)), 2), "al_principio": sum(menu[:4]) >= 2}


def _caras_por_fotograma(fr_bgr):
    """Para cada fotograma, la cara más grande como (x, y, w, h) en fracción de la imagen, o None."""
    cv2 = _cv2()
    h, w = fr_bgr.shape[1:3]
    det = cv2.FaceDetectorYN.create(_MODELO_CARAS, "", (w, h), 0.6, 0.3, 5000)
    res = []
    for f in fr_bgr:
        _, r = det.detect(np.ascontiguousarray(f))
        mejor = None
        if r is not None:
            for b in r:
                bx, by, bw, bh = [float(v) for v in b[:4]]
                if bw / w >= _CARA_MIN_ANCHO and (mejor is None or bw * bh > mejor[2] * mejor[3] * w * h):
                    mejor = (bx / w, by / h, bw / w, bh / h)
        res.append(mejor)
    return res


def _evaluar_ventana(caras, oy, wh, hook_arriba_px, cam_h):
    """Lista de bool (uno por fotograma): True = sin cara entera con la tira en [oy, oy+wh] (fracción de la
    región). Coordenadas ya como en el montaje: la tira recorta un 2 % por cada lado del recuadro."""
    vy0, vy1 = oy + 0.02 * wh, oy + 0.98 * wh
    malos = []
    for c in caras:
        if c is None:
            malos.append(True)
            continue
        fx, fy, fw, fh = c
        if fx < 0.02 or fx + fw > 0.98:
            malos.append(True)
            continue
        if fy - _CARA_ARRIBA * fh < vy0:                 # frente/pelo cortados por arriba
            malos.append(True)
            continue
        barbilla_px = (fy + _CARA_TAPADA_MAX_ABAJO * fh - vy0) / (vy1 - vy0) * cam_h
        limite = min(cam_h, hook_arriba_px - _CARA_MARGEN_GANCHO) if hook_arriba_px else cam_h
        malos.append(barbilla_px > limite)               # cortada por abajo o tapada por el gancho
    return malos


def revisar_camara(seg, desfase, dur, caja, amplia=None, hook=""):
    """Comprueba (y reencuadra en vertical) la tira de cámara de un clip. Devuelve un dict:
    {'ok': bool|None, 'caja': nueva caja, 'malos': fracción, 'caras': fracción de fotogramas con cara}
    ok=None: no se pudo comprobar (sin detector). Además de la fracción de fotogramas malos, la cara tiene que verse
    entera en el principio, la mitad y el final del clip (lo primero que ve quien revisa el clip)."""
    if not hay_detector_caras():
        return {"ok": None, "caja": caja, "malos": 0.0, "caras": None}
    ancho, alto = medidas_video(seg)
    reg = tuple(amplia) if amplia else tuple(caja)
    rx, ry, rw, rh = reg
    ow = 512
    oh = max(32, int(round(ow * (rh * alto) / max(1.0, rw * ancho))))
    vf = f"crop=iw*{rw:.5f}:ih*{rh:.5f}:iw*{rx:.5f}:ih*{ry:.5f},scale={ow}:{oh}"
    fps = 2.0
    fr = _fotogramas_crudos(seg, desfase, dur, vf, ow, oh, "bgr24", fps=fps)
    if fr is None or len(fr) < 4:
        return {"ok": None, "caja": caja, "malos": 0.0, "caras": None}
    caras = _caras_por_fotograma(fr)
    n = len(caras)
    clave = sorted({max(0, min(n - 1, int(round(t * fps)) + d)) for t in (1.0, float(dur) / 2, float(dur) - 1.5) for d in (-2, -1, 0, 1, 2)})
    wh = min(1.0, caja[3] / max(1e-6, rh))
    y_def = max(0.0, min(1.0 - wh, (caja[1] - ry) / max(1e-6, rh)))
    opciones = [y_def]
    if wh < 0.98:
        opciones += [float(v) for v in np.arange(0.0, 1.0 - wh + 1e-6, 0.02)]
    cam_h = medidas_split(caja, ancho, alto)
    gancho = textos.altura_gancho_split(hook, _fuente_anton(), cam_h) if hook else None
    arriba = gancho[0] if gancho else None

    def buscar(tope):
        mejor = None
        for oy in opciones:
            m = _evaluar_ventana(caras, oy, wh, tope, cam_h)
            puntos = (sum(1 for i in clave if m[i]), sum(m), abs(oy - y_def))
            if mejor is None or puntos < mejor[0]:
                mejor = (puntos, oy, m)
        (m_clave, m_tot, _), oy, _m = mejor
        return m_clave == 0 and m_tot / n <= CARA_MAX_MALOS, oy, m_tot / n

    ok, oy, malos = buscar(arriba)
    bajar = 0
    if not ok and arriba:
        # v1.6 (RC2): si la cara se ve entera y lo único que la tapa es el gancho, en ESTE clip el gancho se baja
        # lo justo (de 4 en 4 px) hacia el juego, sin cambiar su letra, color, tamaño ni texto.
        ok_sin, _, _ = buscar(None)
        if ok_sin:
            for b in range(4, int(cam_h - arriba + _CARA_MARGEN_GANCHO) + 8, 4):
                ok_b, oy_b, malos_b = buscar(arriba + b)
                if ok_b:
                    ok, oy, malos, bajar = True, oy_b, malos_b, b
                    break
    nueva = (caja[0], round(ry + oy * rh, 4), caja[2], caja[3])
    return {"ok": ok, "caja": nueva, "malos": round(malos, 2), "bajar": bajar,
            "caras": round(sum(1 for c in caras if c) / n, 2), "desplazada": abs(oy - y_def) > 0.005}


def revisar_clip(seg, desfase, dur, formato, facecam, amplia=None, hook=""):
    """Revisión previa de un clip. Devuelve {'ok', 'motivo', 'formato', 'facecam', 'rescatable', ...}:
    - ok: se puede montar tal cual (con la 'facecam' posiblemente reencuadrada).
    - rescatable: si no es ok pero solo falla la cámara y la imagen es buena -> se puede montar centrado."""
    res = {"ok": True, "motivo": "", "formato": formato, "facecam": facecam, "rescatable": False,
           "malos_imagen": 0.0, "malos_cara": 0.0}
    try:
        q = calidad_clip(seg, desfase, dur)
    except Exception:
        q = None
    if q:
        res["malos_imagen"] = q["malos"]
        if q["malos"] >= CALIDAD_MAX_MALOS:
            que = ", ".join(q["motivos"]) or "poco nítida"
            res.update(ok=False, motivo=f"imagen {que} en el {int(q['malos'] * 100)} % del clip")
            return res
    caja = texto_a_caja(facecam) if formato == "split" else None
    if caja:
        caja = normalizar_caja_camara(caja)
    try:
        mn = pantalla_menu(seg, desfase, dur, (tuple(amplia) if amplia else caja) if caja else None)
    except Exception:
        mn = None
    if mn:
        res["menu"] = mn["fraccion"]
        if mn["fraccion"] >= MENU_MAX or mn["al_principio"]:
            donde = "al principio del clip" if mn["fraccion"] < MENU_MAX else f"en el {int(mn['fraccion'] * 100)} % del clip"
            res.update(ok=False, motivo=f"pantalla de menú, mapa o texto {donde}")
            return res
    if formato == "split" and caja:
        try:
            r = revisar_camara(seg, desfase, dur, caja, amplia, hook)
        except Exception:
            r = {"ok": None, "caja": caja, "malos": 0.0, "caras": None}
        if r["ok"] is not None:
            res["malos_cara"] = r["malos"]
            if r["ok"]:
                res["facecam"] = caja_a_texto(r["caja"], "k:" if es_camara_sin_marco(facecam) else "c:")
                res["reencuadrada"] = bool(r.get("desplazada"))
                res["bajar_gancho"] = int(r.get("bajar") or 0)
                res["cara_ok"] = True
            else:
                que = "no sale la cara" if (r["caras"] or 0) < 0.5 else "la cara sale cortada o tapada"
                res.update(ok=False, rescatable=True,
                           motivo=f"en la tira de cámara {que} en el {int(r['malos'] * 100)} % del clip")
    return res



_CAM_FONDO_QUIETO = 0.2   # fracción mínima del recuadro que no cambia en el clip (fondo de la habitación)


def camara_en_clip(seg, desfase, dur, hook=""):
    """v1.6 (RC3, BUG #4): la tanda salió sin recuadro de cámara (se decide con fotogramas de todo el tramo, que pueden
    ser de IRL), pero en ESTE clip puede verse la cámara del streamer. Se busca el recuadro solo con fotogramas de este
    clip y se acepta únicamente si la cara se ve entera en la tira y sin taparla el gancho (revisar_camara).
    Devuelve los cambios para la revisión del clip, o None (se monta centrado, como antes)."""
    if not hay_detector_caras():
        return None
    ancho, alto = medidas_video(seg)
    if not ancho or not alto or float(ancho) / float(alto) < 1.3:
        return None
    ts = [float(desfase) + float(dur) * (i + 0.5) / 10 for i in range(10)]
    with _pool(4) as ex:
        fr = [f for f in ex.map(lambda t: _extraer_fotograma(seg, t), ts) if f is not None]
    if len(fr) < 6:
        return None
    formato, facecam, amplia = decidir_formato_facecam(fr, completo=True)
    caja = normalizar_caja_camara(texto_a_caja(facecam)) if formato == "split" else None
    if not caja:
        return None
    # Un recuadro de cámara de verdad tiene detrás la habitación del streamer, que casi no cambia. Si lo de detrás de
    # la cara se mueve (streamer recortado sobre el juego, sin marco), no se usa: en la tira saldría trozo de juego.
    # Medido: cámaras con marco 0,25-0,90 de fondo quieto; streamer sin marco sobre el juego 0,10.
    st = np.stack([f for f in fr if f.shape == fr[0].shape]).astype(np.float32).mean(-1)
    H, W = st.shape[1:3]
    x, y, w, h = caja
    b = st[:, int(y * H):max(int(y * H) + 1, int((y + h) * H)), int(x * W):max(int(x * W) + 1, int((x + w) * W))]
    if float((np.abs(b - np.median(b, axis=0)[None]).mean(0) < 12).mean()) < _CAM_FONDO_QUIETO:
        return None
    r = revisar_camara(seg, desfase, dur, caja, amplia, hook)
    if not r.get("ok"):
        return None
    return {"formato": "split", "facecam": caja_a_texto(r["caja"]), "bajar_gancho": int(r.get("bajar") or 0),
            "cara_ok": True, "malos_cara": r["malos"], "camara_del_clip": True}



def render_clip(seg, desfase, dur, salida, formato, facecam, hook="", palabras=None, bajar_gancho=0, cara_ok=False):
    """Monta el vertical 9:16 y pinta gancho + subtítulos con Pillow + overlay."""
    carpeta = os.path.dirname(salida)
    ancho, alto = medidas_video(seg)
    recorte = barras_juego = None
    caja = texto_a_caja(facecam) if formato == "split" else None
    if caja:
        caja = normalizar_caja_camara(caja, ancho, alto)
    sin_marco = es_camara_sin_marco(facecam)
    if formato != "split" or not caja:
        formato, facecam, caja = "centrado", "", None
    else:
        facecam = caja_a_texto(caja, "k:" if sin_marco else "c:")
    if caja and cara_ok:
        pass             # v1.6 (RC2): ya se ha visto la cara entera en la tira en ESTE clip: no hace falta adivinar
    elif caja and sin_marco:
        # cámara con fondo verde sin marco: ¿sigue la silueta del streamer en ESTE trozo?
        try:
            sigue = cara_sigue_en_caja(seg, desfase, dur, caja)
        except Exception:
            sigue = None
        if sigue is not True:            # sin poder comprobarlo, mejor centrado (lo seguro)
            formato, facecam, caja = "centrado", "", None
    elif caja:
        # comprobación por clip: si en ESTE trozo no está el recuadro de la cámara, pantalla completa
        try:
            cob = cobertura_caja(seg, desfase, dur, caja)
        except Exception:
            cob = None
        if cob is not None and cob < COBERTURA_MINIMA:
            formato, facecam, caja = "centrado", "", None
    if caja:
        # barras de cine sólo en la parte del juego (la cámara puede taparlas)
        cx0, cx1 = int(caja[0] * ancho), int((caja[0] + caja[2]) * ancho)
        zona = (cx1 + 4, ancho) if ancho - cx1 >= cx0 else (0, max(16, cx0 - 4))
        if zona[1] - zona[0] >= 0.3 * ancho:
            b = detectar_barras(seg, desfase, dur, ancho, alto, zona=zona)
            if b and b[3] < alto:
                barras_juego = (b[1], b[3])
    else:
        recorte = detectar_barras(seg, desfase, dur, ancho, alto)
    base_vf, costura = filtro_video(formato, facecam, ancho, alto, recorte=recorte, barras_juego=barras_juego)
    if not costura:
        formato = "centrado"
    prefijo = os.path.splitext(os.path.basename(salida))[0]
    capas = textos.crear_overlays(carpeta, hook or "", palabras or [], dur, formato, _fuente_anton(),
                                  prefijo=prefijo, costura=costura or 640,
                                  bajar_gancho=int(bajar_gancho or 0) if formato == "split" else 0)
    tmp_salida = prefijo + ".tmp.mp4"
    cmd = [ffmpeg_bin(), "-y", "-v", "error", "-ss", f"{desfase:.2f}", "-i", os.path.basename(seg)]
    partes = [base_vf + "[base]"]
    prev = "base"
    for i, capa in enumerate(capas):
        idx = i + 1
        if capa.get("concat"):
            cmd += ["-f", "concat", "-safe", "0", "-i", os.path.basename(capa["path"])]
            partes.append(f"[{idx}:v]fps=30,format=rgba,setpts=PTS-STARTPTS[t{i}]")
        else:
            cmd += ["-loop", "1", "-framerate", "30", "-t", f"{float(dur):.2f}", "-i", os.path.basename(capa["path"])]
            partes.append(f"[{idx}:v]format=rgba[t{i}]")
        out = f"o{i}"
        partes.append(f"[{prev}][t{i}]overlay=0:0:eof_action=pass:format=auto[{out}]")
        prev = out
    partes.append(f"[{prev}]format=yuv420p[v]")
    cmd += [
        "-t", f"{float(dur):.2f}",
        "-filter_complex", ";".join(partes),
        "-map", "[v]", "-map", "0:a:0?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-movflags", "+faststart",
        tmp_salida,
    ]
    try:
        run(cmd, timeout=900, cwd=carpeta)
        os.replace(os.path.join(carpeta, tmp_salida), salida)
    finally:
        for capa in capas:
            for p in [capa["path"]] + list(capa.get("pngs") or []):
                try:
                    os.remove(p)
                except OSError:
                    pass
        try:
            os.remove(os.path.join(carpeta, tmp_salida))
        except OSError:
            pass
    poster = salida[:-4] + ".jpg"
    run([ffmpeg_bin(), "-y", "-v", "error", "-ss", f"{min(2.0, max(0.1, dur / 2)):.2f}", "-i", salida,
         "-frames:v", "1", "-q:v", "4", "-vf", "scale=360:-2", poster], timeout=120)
    return formato, facecam


def probar_mp4(path):
    out = run([ffprobe_bin(), "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
               "-of", "json", path], timeout=60)
    d = json.loads(out)
    v = [s for s in d["streams"] if s["codec_type"] == "video"]
    a = [s for s in d["streams"] if s["codec_type"] == "audio"]
    return {"ancho": v[0]["width"] if v else 0, "alto": v[0]["height"] if v else 0,
            "duracion": round(float(d["format"]["duration"]), 2), "audio": bool(a)}


HOOK_MAX = 80


def recortar_gancho(hook):
    """Limpia el gancho (sin emojis) y lo deja en HOOK_MAX caracteres sin partir palabras."""
    h = textos.limpiar_texto(str(hook or "")).strip()
    if len(h) > HOOK_MAX:
        corte = h[:HOOK_MAX + 1].rsplit(" ", 1)[0]
        h = (corte if len(corte) >= HOOK_MAX * 0.6 else h[:HOOK_MAX]).rstrip(" ,;:-—")
    return h


def rerender(tid, cid, hook):
    est = leer_estado(tid)
    clip = next((c for c in est.get("clips") or [] if c["id"] == cid), None)
    if not clip:
        raise ValueError("No encuentro ese clip. Vuelve al Historial de clips y ábrelo otra vez.")
    hook = recortar_gancho(hook)
    carpeta = ruta(tid, "clips")
    seg = os.path.join(carpeta, f"{cid}_seg.mp4")
    if not os.path.exists(seg):
        raise ValueError("Este clip ya no tiene el vídeo original guardado y no se puede volver a montar. "
                         "Genera otra tanda de ese stream.")
    lock = _locks.setdefault(f"render-{tid}-{cid}", threading.Lock())
    if not lock.acquire(blocking=False):
        raise ValueError("Este clip ya se está volviendo a montar. Espera unos segundos.")
    try:
        palabras = [tuple(p) for p in clip.get("palabras", [])] if clip.get("subtitulos", True) else []
        salida = os.path.join(carpeta, f"{cid}.mp4")
        bajar = int(clip.get("bajar_gancho") or 0)
        if clip.get("formato") == "split" and clip.get("cara_ok") and texto_a_caja(clip.get("facecam")):
            # el gancho nuevo puede ser más alto o más bajo: se vuelve a calcular cuánto hay que bajarlo
            try:
                r = revisar_camara(seg, clip["desfase"], clip["duracion"],
                                   normalizar_caja_camara(texto_a_caja(clip.get("facecam"))), None, hook)
                if r.get("ok"):
                    bajar = int(r.get("bajar") or 0)
            except Exception:
                pass
        render_clip(seg, clip["desfase"], clip["duracion"], salida, clip.get("formato"), clip.get("facecam"),
                    hook=hook, palabras=palabras, bajar_gancho=bajar, cara_ok=bool(clip.get("cara_ok")))
        clip["bajar_gancho"] = bajar
        info_mp4 = probar_mp4(salida)
    finally:
        lock.release()
    v = int(time.time())

    def aplicar(c):
        viejo_titulo = c.get("titulo") or ""
        cap = c.get("caption") or ""
        lineas = cap.split("\n")
        # Si el texto de la publicación sigue siendo el automático (empieza por el título del gancho
        # anterior), lo actualizamos al gancho nuevo para que vídeo y texto digan lo mismo.
        if hook and hook != c.get("hook") and viejo_titulo and lineas and lineas[0].strip() == viejo_titulo.strip():
            idioma = (est.get("opciones") or {}).get("idioma_textos") or "en"
            if re.search(r"[ñáéíóúü¿¡]", hook.lower()):
                idioma = "es"
            nuevo = ia.titulo_bonito(hook.strip('"'), idioma, est.get("canal") or "")[:90]
            if nuevo:
                lineas[0] = nuevo
                c["titulo"] = nuevo
                c["caption"] = "\n".join(lineas)
        c.update(hook=hook, version=v, mp4=info_mp4)
    return modificar_clip(tid, cid, aplicar)
# ======================= mensajes de error amigables =======================

_TECNICO = re.compile(r"(ERROR:|Traceback|ffmpeg|ffprobe|yt-dlp|yt_dlp|\[youtube\]|\[twitch|\[kick|Errno|\.py\b|"
                      r"stderr|stdout|exit status|returned non-zero|Invalid data|codec|moov atom|"
                      r"KeyError|TypeError|ValueError|IndexError|AttributeError|JSON|json|https?://)", re.I)


def mensaje_amigable(e, contexto="este vídeo"):
    """Convierte cualquier error en una frase en español sin jerga técnica."""
    if isinstance(e, subprocess.TimeoutExpired):
        return "Tardó demasiado en responder. Comprueba tu conexión a internet y vuelve a intentarlo."
    t = str(e or "").strip()
    b = t.lower()
    # Quita rutas y números de tanda (p. ej. 20261129-040445-…): un «404» dentro no es un «no encontrado»
    b = re.sub(r"\d{8}-\d{6}(-[0-9a-f]+)?", " ", b)
    b = re.sub(r"[a-z]:\\[^\s'\"]*|(?<![\w/])/(?:users|home|tmp|private|var)/[^\s'\"]*", " ", b)
    es_kick = "[kick" in b or "kick.com" in b
    if "requires a channel subscription" in b or ("subscriber" in b and es_kick):
        return ("Ese vídeo de Kick es solo para suscriptores del canal y no se puede descargar. "
                "Prueba con otra grabación o con un clip.")
    if es_kick and ("not_found" in b or "requested resource not found" in b or re.search(r"\b404\b", b) or "not found" in b
                    or "has been deleted" in b):
        # v1.6.2: Kick cambió el identificador de las grabaciones. Si el enlace lleva el antiguo (el de la API vieja,
        # apps o webs de terceros), la grabación puede existir: no se dice que la han borrado.
        ids = re.findall(r"[0-9a-f]{8}-[0-9a-f]{4}-([0-9a-f])[0-9a-f]{3}-[0-9a-f]{4}-[0-9a-f]{12}", b)
        if "/clips/" not in b and "clip_" not in b and ids and any(i != "7" for i in ids):
            return ("Ese enlace de Kick es de un formato antiguo que Kick ya no abre (aunque la grabación puede seguir "
                    "existiendo). Abre la grabación en kick.com desde el canal del streamer y copia el enlace de la barra "
                    "del navegador (el identificador empieza por 01…).")
        if "/clips/" in b or "clip_" in b:
            return ("Ese clip de Kick ya no existe o es privado. Prueba con otro clip o con una grabación del canal.")
        return ("Kick dice que ese vídeo no existe: lo han borrado, es privado o ya ha caducado (Kick guarda las "
                "grabaciones unos 30 días). Abre otra grabación del canal en kick.com y copia su enlace.")
    if es_kick and ("private" in b or "not currently live" in b or "is offline" in b):
        return ("Ese enlace de Kick no es de un vídeo que se pueda descargar (es privado o es un canal sin grabación). "
                "Pega el enlace de una grabación (kick.com/canal/videos/…) o de un clip.")
    if es_kick and ("403" in b or "forbidden" in b or "429" in b or "too many requests" in b
                    or "cloudflare" in b or "impersonat" in b or "challenge" in b):
        return ("Kick ha frenado la descarga desde tu conexión. Espera unos minutos y vuelve a intentarlo "
                "(o prueba con otro vídeo o clip).")
    if "private video" in b or "video privado" in b:
        return "Ese vídeo es privado: solo lo puede ver su dueño. Prueba con otro stream."
    if "members-only" in b or "join this channel" in b or "miembros" in b:
        return "Ese vídeo es solo para miembros del canal. Prueba con otro stream."
    if "confirm your age" in b or "age-restricted" in b or "inappropriate for some users" in b:
        return "Ese vídeo tiene restricción de edad y no se puede descargar sin iniciar sesión. Prueba con otro stream."
    if "not a bot" in b or "429" in b or "too many requests" in b or "rate-limit" in b or "rate limit" in b:
        return ("YouTube está frenando las descargas desde tu conexión. Espera unos minutos y vuelve a "
                "intentarlo (o prueba con otro stream).")
    if "403" in b or "forbidden" in b or "requested format is not available" in b:
        return ("YouTube ha cortado la descarga de este vídeo. La app ya lo ha reintentado de varias formas; "
                "espera unos minutos y vuelve a probar, o elige otro stream.")
    if "premieres in" in b or "will begin in" in b or "this live event will begin" in b or "upcoming" in b:
        return "Ese directo todavía no ha empezado. Vuelve cuando haya terminado y usa la grabación."
    if "not currently live" in b or "is offline" in b:
        return ("Ese canal no está emitiendo y el enlace no es de una grabación. "
                "Pega el enlace de un vídeo guardado (twitch.tv/videos/… o kick.com/canal/videos/…).")
    if ("live stream recording is not available" in b or "livestream recording is not available" in b
            or "recording is not available" in b):
        return "Ese directo ya terminó y no tiene grabación. Prueba con otro directo o vídeo."
    if ("unavailable" in b or "has been removed" in b or "no longer available" in b or "does not exist" in b
            or re.search(r"\b404\b", b) or "not found" in b):
        return "Ese vídeo no está disponible (puede que lo hayan borrado o bloqueado en tu país). Prueba con otro."
    if "unsupported url" in b or "is not a valid url" in b or "incomplete youtube id" in b or "no video formats" in b:
        return "No encuentro ningún vídeo en ese enlace. Cópialo otra vez desde la barra del navegador."
    if any(s in b for s in ("getaddrinfo", "name or service not known", "temporary failure", "timed out",
                            "connection", "network", "urlopen", "nodename nor servname", "unreachable",
                            "ssl", "certificate")):
        return "No hay conexión con YouTube, Twitch o Kick. Comprueba tu conexión a internet y vuelve a intentarlo."
    if "no space left" in b:
        return "Tu ordenador se ha quedado sin espacio. Borra tandas antiguas en «Historial de clips» y vuelve a probar."
    if not t or _TECNICO.search(t) or len(t) > 300:
        return f"Algo falló al procesar {contexto}. Vuelve a intentarlo; si se repite, prueba con otro stream."
    return t


# ======================= orquestación =======================

_EN_MARCHA = set()
_crear_lock = threading.Lock()


def reparar_huerfano(est):
    """Una tanda que se quedó «trabajando» porque se cerró la app ya no avanzará: la marcamos."""
    try:
        if (est.get("estado") == "trabajando" and est.get("id") not in _EN_MARCHA
                and time.time() - float(est.get("creado") or 0) > 20):
            msg = "La app se cerró mientras se generaban estos clips. Vuelve a pegar el enlace para generarlos."
            if est.get("clips"):
                est.update(estado="listo", mensaje=f"Se cerró la app a mitad: quedaron {_plural(len(est['clips']), 'clip listo', 'clips listos')}.")
            else:
                est.update(estado="error", mensaje=msg)
            actualizar(est["id"], estado=est["estado"], mensaje=est["mensaje"])
    except Exception:
        pass
    return est


def _int(v, defecto=0, minimo=None, maximo=None):
    try:
        v = int(float(v))
    except (TypeError, ValueError):
        v = defecto
    if minimo is not None:
        v = max(minimo, v)
    if maximo is not None:
        v = min(maximo, v)
    return v


def crear_trabajo(url, opciones):
    url = normalizar_enlace(url)
    aj = cargar_ajustes()
    opciones = opciones or {}
    opts = {k: opciones.get(k, aj.get(k)) for k in
            ("num_clips", "duracion_clip", "minutos_max", "tramo_inicio", "tramo_fin", "subtitulos",
             "idioma_textos", "proveedor")}
    opts["num_clips"] = _int(opts.get("num_clips"), 4, 1, 25)
    opts["duracion_clip"] = _int(opts.get("duracion_clip"), 30, 12, 90)
    opts["minutos_max"] = _int(opts.get("minutos_max"), 0, 0, 24 * 60)
    opts["tramo_inicio"] = _int(opts.get("tramo_inicio"), 0, 0, 24 * 60)
    opts["tramo_fin"] = _int(opts.get("tramo_fin"), 0, 0, 24 * 60)
    if opts["tramo_fin"] and opts["tramo_fin"] <= opts["tramo_inicio"]:
        raise ValueError("En «Elegir tramo», el minuto final tiene que ser mayor que el inicial.")
    opts["subtitulos"] = opts.get("subtitulos") is not False
    opts["idioma_textos"] = "es" if opts.get("idioma_textos") == "es" else "en"
    # El formato y el recuadro los decide el detector sobre fotogramas reales.
    opts["formato"] = "auto"
    opts["facecam"] = "auto"
    with _crear_lock:
        # Doble clic o Intro repetido: si ese mismo stream ya se está generando, devolvemos esa tanda.
        clave = id_de_stream(url)
        for tid_vivo in list(_EN_MARCHA):
            try:
                e = leer_estado(tid_vivo)
            except Exception:
                continue
            if e.get("estado") == "trabajando" and id_de_stream(e.get("url") or "") == clave:
                e["repetido"] = True
                return e
        tid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        os.makedirs(ruta(tid, "clips"), exist_ok=True)
        est = {"id": tid, "url": url, "creado": time.time(), "estado": "trabajando", "fase": 0,
               "progreso": 0, "mensaje": "Preparando…", "opciones": opts, "clips": [], "avisos": [],
               "titulo": "", "canal": "", "miniatura": ""}
        guardar_estado(tid, est)
        _EN_MARCHA.add(tid)
    threading.Thread(target=_ejecutar, args=(tid,), daemon=True).start()
    return est


def _aviso(tid, txt):
    est = leer_estado(tid)
    if txt not in (est.get("avisos") or []):
        actualizar(tid, avisos=(est.get("avisos") or []) + [txt])


def cancelar_trabajo(tid):
    """Botón «Cancelar»: para la tanda en marcha sin cerrar la fábrica (los clips ya hechos se conservan)."""
    if not re.fullmatch(r"[\w\-]+", tid or ""):
        raise ValueError("No encuentro esa tanda de clips.")
    if tid not in _EN_MARCHA:
        raise ValueError("Esa tanda ya ha terminado, no hay nada que cancelar.")
    _CANCELADOS.add(tid)
    try:
        actualizar(tid, mensaje="Cancelando…")
    except Exception:
        pass
    matar_procesos(tid)
    return leer_estado(tid)


def _ejecutar(tid):
    contexto.tid = tid
    try:
        _pipeline(tid)
    except Exception as e:
        cancelada = isinstance(e, Cancelado) or tid in _CANCELADOS
        if not cancelada:
            traceback.print_exc()
        try:
            est = leer_estado(tid)
            if cancelada:
                if est.get("clips"):
                    n = len(est["clips"])
                    actualizar(tid, estado="listo", fase=4, progreso=100,
                               mensaje=f"Has cancelado la tanda: se {'ha guardado 1 clip que ya estaba listo' if n == 1 else f'han guardado {n} clips que ya estaban listos'}.")
                    _aviso(tid, "Cancelaste la tanda: " + ("1 clip ya estaba listo y se ha guardado." if n == 1 else f"{n} clips ya estaban listos y se han guardado."))
                else:
                    actualizar(tid, estado="cancelado", mensaje="Has cancelado esta tanda. No se ha guardado ningún clip.")
            elif est.get("clips"):
                actualizar(tid, estado="listo", fase=4, progreso=100,
                           mensaje=f"Listo: {_plural(len(est['clips']), 'clip', 'clips')} (algunos no se pudieron montar).")
                _aviso(tid, mensaje_amigable(e))
            else:
                actualizar(tid, estado="error", mensaje=mensaje_amigable(e))
        except Exception:
            pass
    finally:
        _EN_MARCHA.discard(tid)
        _CANCELADOS.discard(tid)
        # El audio descargado solo sirve para buscar momentos: no ocupar disco con él.
        for p in glob.glob(ruta(tid, "audio.*")) + glob.glob(ruta(tid, "clips", "cand*_seg.mp4")) + glob.glob(ruta(tid, "clips", "*.tmp.mp4")):
            if not p.endswith((".json", ".vtt")):
                try:
                    os.remove(p)
                except OSError:
                    pass


def _plural(n, uno, varios):
    return f"{n} {uno if n == 1 else varios}"


def _fmt_min(seg):
    """Duración legible. v1.6 (M-1): antes 1 min 57 s salía como «1 min» (se cortaba en vez de redondear)."""
    seg = int(round(seg or 0))
    if seg < 60:
        return f"{seg} s"
    if seg < 3600:
        m, x = divmod(seg, 60)
        return f"{m} min {x:02d} s" if x else f"{m} min"
    h, m = divmod(int(round(seg / 60.0)), 60)
    return f"{h} h {m:02d} min" if m else f"{h} h"


# v1.6 (RC3): Kick no da la miniatura a yt-dlp (la deja en «src» y no en «srcSet»), así que en el historial la
# tarjeta salía con la imagen rota. Se pide a la API pública de Kick y se guarda una copia en la carpeta de la tanda
# (el enlace de Kick caduca). Si no se puede, se usa un fotograma del propio vídeo. Nunca para la tanda.
def _guardar_miniatura(tid, datos):
    if not datos or not (datos[:3] == b"\xff\xd8\xff" or datos[:8] == b"\x89PNG\r\n\x1a\n"
                         or (datos[:4] == b"RIFF" and datos[8:12] == b"WEBP")):
        return False
    tmp = ruta(tid, "miniatura.jpg.tmp")
    with open(tmp, "wb") as f:
        f.write(datos)
    os.replace(tmp, ruta(tid, "miniatura.jpg"))
    actualizar(tid, miniatura=f"/media/{tid}/miniatura.jpg?v={int(time.time())}")
    return True


def miniatura_kick(tid, info):
    import urllib.request
    vid, canal = str(info.get("id") or ""), str(info.get("channel_id") or "")
    if not re.fullmatch(r"[0-9a-f-]{36}", vid) or not re.fullmatch(r"\d+", canal):
        return False
    cab = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/130.0 Safari/537.36", "Accept": "application/json"}
    with urllib.request.urlopen(urllib.request.Request(f"https://web.kick.com/api/v1/channels/{canal}/videos",
                                                       headers=cab), timeout=15) as r:
        datos = json.loads(r.read().decode("utf-8", "replace"))
    v = next((x for x in (datos.get("data") or []) if isinstance(x, dict) and x.get("id") == vid), None)
    mini = (v or {}).get("thumbnail") or {}
    src = mini.get("src") if isinstance(mini, dict) else None
    if not src and isinstance(mini, dict) and mini.get("srcSet"):
        src = str(mini["srcSet"]).split(",")[0].strip().split(" ")[0]
    if not src or not str(src).startswith("https://"):
        return False
    cab["Accept"] = "image/*"
    with urllib.request.urlopen(urllib.request.Request(src, headers=cab), timeout=20) as r:
        return _guardar_miniatura(tid, r.read(8 * 1024 * 1024))


def miniatura_de_fotograma(tid, fuente, t):
    f = _extraer_fotograma(fuente, t, w=640, h=360, timeout=60)
    if f is None:
        return False
    from PIL import Image
    b = io.BytesIO()
    Image.fromarray(f).save(b, "JPEG", quality=82)
    return _guardar_miniatura(tid, b.getvalue())


INTRO_SALTAR_S = 180   # en directos largos, nunca clipear los 3 primeros minutos (espera, menú, intro)
FINAL_SALTAR_S = 60    # ni el último minuto (despedida, pantalla final)


def candidatos_repartidos(largo, dur, n, offset=0.0, excluir=None):
    """Si no hay sonido aprovechable: ventanas repartidas por el tramo."""
    res = []
    if largo < dur:
        return res
    huecos = max(1, n)
    paso = (largo - dur) / huecos
    for k in range(huecos):
        ini = paso * (k + 0.5) if huecos > 1 else max(0.0, (largo - dur) / 2)
        ini = max(0.0, min(largo - dur, ini))
        if excluir and _solapa(ini + offset, ini + offset + dur, excluir, 5):
            continue
        res.append({"idx": len(res) + 1, "inicio": round(ini + offset, 2), "fin": round(ini + dur + offset, 2),
                    "pico": round(ini + dur / 2 + offset, 2), "score": 1.0 - k * 0.01, "audio": 0.0,
                    "motivos": ["momento repartido"]})
    return res


def _info_local(path):
    try:
        out = run([ffprobe_bin(), "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
                   "-of", "json", path], timeout=60)
        d = json.loads(out)
        v = [s for s in d.get("streams", []) if s.get("codec_type") == "video"]
        a = [s for s in d.get("streams", []) if s.get("codec_type") == "audio"]
        return {"duration": float(d.get("format", {}).get("duration") or 0), "audio": bool(a),
                "width": v[0].get("width") if v else None, "height": v[0].get("height") if v else None}
    except Exception:
        return {"duration": 0, "audio": True, "width": None, "height": None}


def _pipeline(tid):
    est = leer_estado(tid)
    url, o = est["url"], est["opciones"]
    aj = cargar_ajustes()
    t_ini = time.time()
    n_clips = _int(o.get("num_clips"), 4, 1, 25)
    dur = _int(o.get("duracion_clip"), 30, 12, 90)
    local = os.path.exists(url)

    # ---------- FASE 1: info + subtítulos + audio ----------
    progreso(tid, 1, 2, "Leyendo información del stream…")
    if local:
        li = _info_local(url)
        info = {"title": os.path.splitext(os.path.basename(url))[0], "channel": "", "duration": li["duration"],
                "width": li["width"], "height": li["height"], "_audio": li["audio"]}
    else:
        info = json.loads(run_yt(["-J", "--no-playlist", url], timeout=180))
        if info.get("_type") in ("playlist", "multi_video") and not info.get("duration"):
            raise RuntimeError("Ese enlace es de un canal o de una lista, no de un vídeo. Abre el directo grabado "
                               "y copia su enlace (o pulsa «Buscar streams de GTA 6 de hoy»).")
        if info.get("is_live") or info.get("live_status") == "is_live":
            raise RuntimeError("Ese directo aún no ha terminado. Usa la grabación cuando acabe (o un directo ya emitido).")
        if info.get("live_status") == "is_upcoming":
            raise RuntimeError("Ese directo todavía no ha empezado. Vuelve cuando haya terminado y usa la grabación.")
    meta = {"titulo": info.get("title", ""), "canal": info.get("channel") or info.get("uploader") or "",
            "duracion": info.get("duration") or 0}
    thumbs = info.get("thumbnails") or []
    vid = id_de_stream(url, None if local else info)
    actualizar(tid, titulo=meta["titulo"], canal=meta["canal"], duracion=meta["duracion"],
               miniatura=info.get("thumbnail") or (thumbs[-1]["url"] if thumbs else ""),
               video_id=vid)
    if not local and not (info.get("thumbnail") or thumbs) and _es_kick(url):
        try:
            miniatura_kick(tid, info)
        except Exception:
            pass

    # ---------- tramo a analizar ----------
    total = float(meta["duracion"] or 0)
    ini_tramo = float(o.get("tramo_inicio") or 0) * 60
    fin_tramo = float(o.get("tramo_fin") or 0) * 60
    if not fin_tramo and o.get("minutos_max"):
        fin_tramo = float(o["minutos_max"]) * 60
    if total and ini_tramo >= total - 5:
        raise RuntimeError(f"El tramo empieza en el minuto {int(ini_tramo // 60)}, pero el vídeo solo dura "
                           f"{_fmt_min(total)}. Elige un tramo dentro del vídeo.")
    if total and fin_tramo and fin_tramo > total:
        if o.get("tramo_fin"):
            _aviso(tid, f"El vídeo dura {_fmt_min(total)}: analizo hasta el final.")
        fin_tramo = 0
    largo_tramo = (fin_tramo or total) - ini_tramo if (fin_tramo or total) else 0
    limite = (fin_tramo - ini_tramo) if fin_tramo else None

    palabras = []
    if not local:
        progreso(tid, 1, 6, "Buscando subtítulos del stream…")
        palabras = descargar_subtitulos(tid, url, info)
    # RC6: si la plataforma no da el audio suelto (Kick), se baja el stream entero: se dice y se enseña el % real
    solo_audio = local or any((f.get("vcodec") in (None, "none")) and f.get("acodec") not in (None, "none")
                              for f in (info.get("formats") or []))
    txt_bajada = "Descargando solo el audio (rápido)…" if solo_audio else \
        "Descargando el stream entero para sacar el audio (en Kick tarda varios minutos)…"
    progreso(tid, 1, 10, txt_bajada)
    audio_off = 0.0  # segundo del stream en el que empieza el archivo de audio
    if local:
        audio = url
    else:
        base = ["-f", "wa[acodec^=opus]/wa/ba/worst", "--no-playlist", "--no-part",
                              "-o", ruta(tid, "audio.%(ext)s")]
        # Se baja el audio entero a propósito: con --download-sections YouTube lo sirve a ~0,2x
        # y llega incompleto (probado con un VOD de 3 h: 4 min para 40 s de audio).
        audio = None
        if not audio:
            for viejo in glob.glob(ruta(tid, "audio.*")):
                try:
                    os.remove(viejo)
                except OSError:
                    pass
            ultimo_pct = [-1]

            def _avance(l):
                m = re.search(r"FABPCT\s+([\d.]+)%", l)
                if not m:
                    return
                pct = min(100.0, float(m.group(1)))
                if int(pct) <= ultimo_pct[0]:
                    return
                ultimo_pct[0] = int(pct)
                progreso(tid, 1, 10 + 14 * pct / 100, f"{txt_bajada} {int(pct)} %")
            run_yt(base + ["--newline", "--progress-template", "download:FABPCT %(progress._percent_str)s"] + [url],
                   timeout=3600, linea=_avance)
            audio = next((p for p in glob.glob(ruta(tid, "audio.*")) if not p.endswith((".json", ".vtt"))), None)
        if not audio:
            raise RuntimeError("No pude descargar el audio de ese stream. Prueba otra vez en un rato.")
    fuente_txt = "con subtítulos de YouTube" if palabras else "sin subtítulos"
    progreso(tid, 1, 25, f"Audio listo ({fuente_txt}).")

    # ---------- FASE 2: picos ----------
    progreso(tid, 2, 28, "Escuchando el stream: buscando gritos y picos…")
    niveles, bloque = energia_audio(audio, limite, inicio=ini_tramo - audio_off)
    largo = len(niveles) * bloque if len(niveles) else (largo_tramo or 0)
    sin_audio = (not len(niveles)) or float(np.max(niveles)) < -70
    if not largo:
        raise RuntimeError("No pude leer este vídeo. Comprueba que el enlace o el archivo funcionan.")
    if largo < 10:
        raise RuntimeError(f"El vídeo es demasiado corto ({int(largo)} s). Necesito al menos 10 segundos.")
    if largo < dur * 2:
        nueva = max(8, min(dur, int(largo) - 1))
        n_nuevo = max(1, min(n_clips, int(largo // nueva)))
        if nueva != dur or n_nuevo != n_clips:
            que = "El tramo" if (ini_tramo or fin_tramo) else "El vídeo"
            _aviso(tid, f"{que} dura solo {int(largo)} s: saco {_plural(n_nuevo, 'clip', 'clips')} de {nueva} s.")
        dur, n_clips = nueva, n_nuevo
    if ini_tramo or fin_tramo:
        palabras = [p for p in palabras if ini_tramo <= p[0] <= ini_tramo + largo]
    usados = intervalos_previos(url, None if local else info, excluir_tid=tid)
    max_cand = max(n_clips * 3, 10) + len(usados)
    if sin_audio:
        _aviso(tid, "Este vídeo no tiene sonido: elijo momentos repartidos y los clips saldrán sin subtítulos.")
        candidatos = candidatos_repartidos(largo, dur, n_clips, offset=ini_tramo, excluir=usados or None)
    else:
        candidatos = detectar_candidatos(niveles, bloque, palabras, dur, max_cand, offset=ini_tramo,
                                         excluir=usados or None)
    if not candidatos and usados:
        raise RuntimeError(
            "No encontré momentos nuevos en este stream: los mejores ya salieron en tandas anteriores. "
            "Prueba otro tramo u otro directo."
        )
    if not candidatos:
        raise RuntimeError("No encontré momentos claros en este stream. Prueba con otro.")
    # Los primeros minutos de un directo suelen ser la espera, el menú de la consola o la intro:
    # si el usuario no ha elegido tramo, los saltamos (siempre que queden momentos suficientes).
    total_stream = float(meta.get("duracion") or largo or 0)
    if not ini_tramo and total_stream >= 20 * 60:
        sin_intro = [c for c in candidatos if c["inicio"] >= INTRO_SALTAR_S
                     and c["fin"] <= total_stream - FINAL_SALTAR_S]
        if len(sin_intro) >= n_clips:
            candidatos = sin_intro
    if usados:
        _aviso(tid, f"Este stream ya tenía {_plural(len(usados), 'clip', 'clips')} en tandas anteriores; "
                    "he sacado momentos nuevos sin repetir.")
    progreso(tid, 2, 42, f"{_plural(len(candidatos), 'momento candidato encontrado', 'momentos candidatos encontrados')}.")

    # transcripción de respaldo solo en las ventanas candidatas
    clave_oa = (aj.get("claves") or {}).get("openai")
    if palabras and _fraccion_legible(palabras) < 0.3 and not sin_audio and (hay_whisper_local() or clave_oa):
        # La pista de YouTube está en otro alfabeto (p. ej. hindi de un canal que habla inglés) y no hay pista
        # en inglés o español: se transcribe el audio de los momentos candidatos en vez de quedarse sin subtítulos.
        palabras = []
    if not palabras and not sin_audio:
        if hay_whisper_local() or clave_oa:
            progreso(tid, 2, 44, "No hay subtítulos: transcribiendo los momentos candidatos…")
            for c in candidatos[:max(n_clips * 2, 8)]:
                try:
                    if hay_whisper_local():
                        palabras += [(t + audio_off, w) for t, w in transcribir_whisper_local(audio, c["inicio"] - audio_off, c["fin"] - audio_off)]
                    else:
                        palabras += [(t + audio_off, w) for t, w in transcribir_whisper_openai(audio, c["inicio"] - audio_off, c["fin"] - audio_off, clave_oa)]
                except Exception:
                    _aviso(tid, "No pude transcribir algunos momentos: esos clips saldrán sin subtítulos.")
                    break
            palabras.sort()
        else:
            _aviso(tid, "Este stream no tiene subtítulos: los clips saldrán sin subtítulos en pantalla.")
    for c in candidatos:
        c["texto"] = texto_ventana(palabras, c["inicio"], c["fin"])
    subs_legibles = True
    if palabras:
        if _fraccion_legible(palabras) < 0.3:
            subs_legibles = False
            _aviso(tid, "Este stream está en un idioma cuyas letras no se pueden mostrar en los subtítulos: "
                        "los clips saldrán sin subtítulos. Para clips con subtítulos, elige un stream en inglés o en español.")

    # ---------- FASE 3: elección ----------
    prov = o.get("proveedor") or aj.get("proveedor") or "local"
    if prov not in ia.PROVEEDORES_UI:
        prov = "local"
    idioma = o.get("idioma_textos") or "en"
    elegidos = None
    if prov != "local":
        progreso(tid, 3, 48, f"{ia.NOMBRES.get(prov)} está eligiendo los mejores momentos…")
        try:
            elegidos = ia.elegir_con_ia(prov, "", None, candidatos[:max(n_clips * 2, 14)], n_clips, meta, idioma)
        except Exception as e:
            _aviso(tid, f"{ia.NOMBRES.get(prov)} no respondió ({ia.motivo_corto(e)}). He usado el modo Gratis.")
    if not elegidos:
        progreso(tid, 3, 50, "Modo gratis: puntuando momentos por picos de audio y reacciones…")
        elegidos = ia.elegir_heuristico(candidatos, n_clips, meta, idioma)
    if 0 < len(elegidos) < n_clips:
        _aviso(tid, f"Pediste {n_clips} clips, pero solo he encontrado {_plural(len(elegidos), 'momento bueno', 'momentos buenos')} "
                    "sin repetir. Prueba con clips más cortos o con un stream más largo.")
    progreso(tid, 3, 58, f"{_plural(len(elegidos), 'clip elegido', 'clips elegidos')}. Preparando montaje…")

    # ---------- FASE 4: render ----------
    progreso(tid, 4, 60, "Conectando con el vídeo del stream…")
    fuente = url if local else obtener_urls_media(url)
    if not local and not (leer_estado(tid).get("miniatura") or ""):
        try:
            miniatura_de_fotograma(tid, fuente, ini_tramo + max(5.0, (largo or 60) * 0.3))
        except Exception:
            pass
    progreso(tid, 4, 62, "Buscando el recuadro de la cámara del streamer…")
    tiempos_clip = []
    for e in elegidos[:6]:
        try:
            c0, c1 = float(e["cand"]["inicio"]), float(e["cand"]["fin"])
            tiempos_clip += [c0 + 2.0, c0 + (c1 - c0) * 0.65]
        except (KeyError, TypeError, ValueError):
            pass
    formato, facecam, amplia = detectar_formato_y_facecam(
        fuente, duracion=(fin_tramo or None) or meta.get("duracion") or est.get("duracion"), tiempos=tiempos_clip,
        ancho=info.get("width"), alto=info.get("height"), desde=ini_tramo, completo=True)
    o["formato"] = formato
    o["facecam"] = facecam
    o["facecam_amplia"] = caja_a_texto(amplia) if (amplia and formato == "split" and not es_camara_sin_marco(facecam)) else ""
    actualizar(tid, opciones=dict(o))
    if formato == "split":
        progreso(tid, 4, 64, "Cámara localizada: cámara arriba y juego abajo. Montando clips…")
    else:
        progreso(tid, 4, 64, "Sin recuadro de cámara: vertical a pantalla completa. Montando clips…")
    total_clips = len(elegidos)
    hechos = [0]
    carpeta = ruta(tid, "clips")
    usar_subs = bool(o.get("subtitulos", True)) and not sin_audio and subs_legibles
    lim_fin = (ini_tramo + largo) if largo else None
    amplia_caja = texto_a_caja(o.get("facecam_amplia")) if o.get("facecam_amplia") else None
    lock = _locks.setdefault(tid, threading.Lock())
    contador = {"aceptados": 0, "intentos": 0}
    descartes, rescatables = [], []
    rescatados = [0]

    # v1.6 (D-11): momentos de reserva (siguientes del ranking, sin pisar los elegidos) por si hay que descartar alguno
    reserva = []
    try:
        ocupados = [float(e["cand"]["inicio"]) for e in elegidos]
        for x in ia.elegir_heuristico(candidatos, len(candidatos), meta, idioma):
            ini_x = float(x["cand"]["inicio"])
            if all(abs(ini_x - a_) >= dur for a_ in ocupados):
                reserva.append(x)
                ocupados.append(ini_x)
        reserva = reserva[:max(6, n_clips * 2 + 2)]
    except Exception:
        reserva = []

    def hacer(e, rescate=False):
        c = e["cand"]
        ini = max(0.0, c["inicio"] + e["ajuste_inicio"])
        fin = max(ini + 8, c["fin"] + e["ajuste_fin"])
        if lim_fin:
            fin = min(fin, lim_fin)
            ini = max(0.0, min(ini, fin - 8))
        d = round(fin - ini, 2)
        comprobar_cancelado(tid)
        with lock:
            contador["intentos"] += 1
            k = contador["intentos"]
        seg_tmp = os.path.join(carpeta, f"cand{k:02d}_seg.mp4")
        gancho = recortar_gancho(e.get("hook"))
        try:
            desfase = descargar_segmento(fuente, ini, d, seg_tmp, fin_video=total or None)
            if rescate:
                rev = {"ok": True, "formato": "centrado", "facecam": ""}
            else:
                rev = revisar_clip(seg_tmp, desfase, d, o["formato"], o["facecam"], amplia_caja, gancho)
        except Exception:
            try:
                os.remove(seg_tmp)
            except OSError:
                pass
            raise
        if rev["ok"] and not rescate and o["formato"] != "split":
            try:
                extra = camara_en_clip(seg_tmp, desfase, d, gancho)
            except Exception:
                extra = None
            if extra:
                rev = dict(rev, **extra)
        if not rev["ok"] and rev.get("rescatable") and not rescate:
            # v1.6.1: en el recuadro de la tanda no sale la cara en ESTE clip (recuadro mal elegido o el streamer
            # cambió de escena). Antes se montaba directamente a pantalla completa (solo juego). Ahora se busca
            # la cámara otra vez solo con los fotogramas de este clip y, si ahí la cara se ve entera, se usa.
            try:
                extra = camara_en_clip(seg_tmp, desfase, d, gancho)
            except Exception:
                extra = None
            if extra:
                rev = dict(rev, ok=True, motivo="", rescatable=False, **extra)
        if not rev["ok"] and rev.get("rescatable"):
            # v1.6 (RC2): el momento es bueno y solo falla la cámara (cara cortada o tapada): se monta ESTE mismo
            # momento a pantalla completa en vez de cambiarlo por otro peor de la reserva.
            with lock:
                descartes.append({"inicio": round(ini, 2), "motivo": rev["motivo"] + " (sale a pantalla completa)"})
                rescatados[0] += 1
            rev = {"ok": True, "formato": "centrado", "facecam": ""}
        if not rev["ok"]:
            try:
                os.remove(seg_tmp)
            except OSError:
                pass
            with lock:
                descartes.append({"inicio": round(ini, 2), "motivo": rev["motivo"]})
                n_desc = len(descartes)
            # RC6: que se vea que sigue trabajando aunque la barra no suba (está cambiando momentos malos por otros)
            try:
                actualizar(tid, mensaje=f"Revisando momentos: {_plural(n_desc, 'descartado', 'descartados')} por la imagen. "
                                        "Probando con otros…")
            except Exception:
                pass
            return False
        with lock:
            contador["aceptados"] += 1
            cid = f"clip{contador['aceptados']:02d}"
        seg = os.path.join(carpeta, f"{cid}_seg.mp4")
        os.replace(seg_tmp, seg)
        pal = [(round(t - ini, 3), w) for t, w in palabras if ini <= t <= fin]
        salida = os.path.join(carpeta, f"{cid}.mp4")
        try:
            f_real, cam_real = render_clip(seg, desfase, d, salida, rev["formato"], rev["facecam"],
                                           hook=gancho, palabras=pal if usar_subs else [],
                                           bajar_gancho=rev.get("bajar_gancho", 0), cara_ok=bool(rev.get("cara_ok")))
            info_mp4 = probar_mp4(salida)
            # v1.6 (RC2): cada clip dura lo elegido (±1 s), salvo que el vídeo se acabe antes
            if float(info_mp4.get("duracion") or 0) < d - 1.0 and not (total and ini + d >= total - 2.0):
                raise RuntimeError(f"El clip salió más corto ({info_mp4.get('duracion')} s de {d} s): "
                                   "el vídeo del stream llegó cortado en ese momento.")
        except Exception:
            for sobrante in (seg, salida):
                try:
                    os.remove(sobrante)
                except OSError:
                    pass
            raise
        clip = {
            "id": cid, "archivo": f"clips/{cid}.mp4", "poster": f"clips/{cid}.jpg",
            "inicio": round(ini, 2), "fin": round(fin, 2), "duracion": d, "desfase": desfase,
            "puntuacion": e["puntuacion"], "hook": gancho, "titulo": e["titulo"],
            "caption": e["caption"], "motivo": e["motivo"], "sin_contexto": e["sin_contexto"],
            "estado": "pendiente", "formato": f_real, "facecam": cam_real,
            "subtitulos": usar_subs, "palabras": pal, "mp4": info_mp4, "version": int(time.time()),
            "bajar_gancho": int(rev.get("bajar_gancho") or 0) if f_real == "split" else 0,
            "cara_ok": bool(rev.get("cara_ok")) and f_real == "split",
            "publicaciones": [],
        }
        with lock:
            est2 = leer_estado_sin_lock(tid)
            est2["clips"].append(clip)
            est2["clips"].sort(key=lambda x: -x["puntuacion"])
            hechos[0] += 1
            est2["progreso"] = round(60 + 40 * min(1.0, hechos[0] / max(1, total_clips)), 1)
            est2["mensaje"] = f"Clip {hechos[0]} de {total_clips} listo"
            tmp = ruta(tid, "estado.json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(est2, f, ensure_ascii=False, indent=2)
            os.replace(tmp, ruta(tid, "estado.json"))
        return True

    cancelada = [False]

    def contexto_cancelado():
        return tid in _CANCELADOS

    def tanda(lote, rescate=False):
        """Monta un lote en paralelo; devuelve cuántos NO han salido (descartados o con error)."""
        fallos = 0
        with _pool(2) as ex:
            futs = [ex.submit(hacer, e, rescate) for e in lote]
            for f in futs:
                try:
                    if f.result() is False:
                        fallos += 1
                except Cancelado:
                    cancelada[0] = True
                except Exception as err:
                    traceback.print_exc()
                    errores.append(err)
                    fallos += 1
        if cancelada[0] or contexto_cancelado():
            raise Cancelado()
        return fallos

    errores = []
    lote = list(elegidos)
    while lote:
        faltan = tanda(lote)
        lote = [reserva.pop(0) for _ in range(min(faltan, len(reserva)))]
    if hechos[0] < total_clips and rescatables:
        # sin más candidatos: los momentos buenos de imagen pero con la cara mal en la tira salen a pantalla completa
        rescatables.sort(key=lambda x: -x["puntuacion"])
        nuevos = rescatables[:total_clips - hechos[0]]
        n0 = hechos[0]
        tanda(nuevos, rescate=True)
        if hechos[0] > n0:
            _aviso(tid, f"{_plural(hechos[0] - n0, 'clip sale', 'clips salen')} a pantalla completa: "
                        "en la cámara del streamer no se veía bien la cara.")
    if rescatados[0]:
        n_res = min(rescatados[0], hechos[0])
        if n_res:
            _aviso(tid, f"{_plural(n_res, 'clip sale', 'clips salen')} a pantalla completa: "
                        "en la cámara del streamer no se veía bien la cara.")
    if descartes:
        actualizar(tid, descartes=descartes)
    if hechos[0] < total_clips:
        if errores:
            _aviso(tid, f"{_plural(len(errores), 'clip no se pudo', 'clips no se pudieron')} montar: "
                        f"{mensaje_amigable(errores[0], 'ese clip')}")
        elif hechos[0] > 0:
            # RC6: con 0 clips no se dice «solo 0 momentos»: lo explica el mensaje final de error
            _aviso(tid, f"Pediste {total_clips} clips, pero solo {_plural(hechos[0], 'momento tiene', 'momentos tienen')} "
                        "buena imagen y la cara bien encuadrada. He descartado el resto; prueba con otro tramo u otro stream.")
    est = leer_estado(tid)
    if not est["clips"]:
        # v1.6 (RC3, BUG #5): si casi todos los momentos se descartaron por la imagen (oscura, menú, mapa…) y solo
        # alguno falló al bajarse, el motivo real es la imagen, no ese fallo suelto.
        raise RuntimeError(mensaje_amigable(errores[0]) if errores and len(errores) > len(descartes) else
                           f"Ninguno de los {_plural(len(descartes), 'momento revisado', 'momentos revisados')} tiene buena imagen "
                           "(salía oscuro, en un menú, en el mapa o sin la cara bien encuadrada). "
                           "Prueba con otro tramo u otro stream." if descartes else
                           "Ningún momento de este stream tiene buena imagen. Prueba con otro tramo u otro stream.")
    # limpiar audio pesado (los segmentos se guardan para re-montar con otro gancho)
    if not local:
        for p in glob.glob(ruta(tid, "audio.*")):
            try:
                os.remove(p)
            except OSError:
                pass
    n = len(est["clips"])
    actualizar(tid, estado="listo", fase=4, progreso=100,
               mensaje=f"¡Listo! {_plural(n, 'clip', 'clips')} en {_fmt_min(time.time() - t_ini)}",
               segundos=int(time.time() - t_ini))


def eliminar_trabajo(tid):
    """Borra una tanda anterior y todos sus clips del disco."""
    if not re.fullmatch(r"[\w\-]+", tid or ""):
        raise ValueError("No encuentro esa tanda de clips.")
    if tid in _EN_MARCHA:
        raise ValueError("Esta tanda todavía se está generando. Espera a que termine para eliminarla.")
    carpeta = os.path.join(TRABAJOS, tid)
    if not os.path.isdir(carpeta):
        raise FileNotFoundError("No encuentro esa tanda de clips.")
    shutil.rmtree(carpeta, ignore_errors=True)


def _nombre_seguro(texto, fallback="clip"):
    import unicodedata
    s = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")
    return (s[:40] or fallback)


def empaquetar_aprobados(tid):
    """Devuelve (bytes_zip, nombre) con los MP4 aprobados y un textos.txt."""
    est = leer_estado(tid)
    clips = []
    for c in est.get("clips") or []:
        if c.get("estado") != "aprobado":
            continue
        src = os.path.join(TRABAJOS, tid, c.get("archivo") or "")
        if os.path.isfile(src):
            clips.append((c, src))
    if not clips:
        raise ValueError("Aún no hay clips aprobados para descargar.")
    buf = io.BytesIO()
    lineas = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        usados = set()
        for i, (c, src) in enumerate(clips, 1):
            base = f"{i:02d}_{_nombre_seguro(c.get('hook') or c.get('id'))}"
            nombre = base + ".mp4"
            n = 2
            while nombre in usados:
                nombre = f"{base}_{n}.mp4"
                n += 1
            usados.add(nombre)
            z.write(src, nombre)
            lineas.append(
                f"=== {nombre} ===\n"
                f"Gancho: {c.get('hook') or ''}\n\n"
                f"Texto:\n{c.get('caption') or ''}\n"
            )
        z.writestr("textos.txt", "\n".join(lineas).strip() + "\n")
    canal = _nombre_seguro(est.get("canal") or "clips")
    return buf.getvalue(), f"aprobados-{canal}.zip"
