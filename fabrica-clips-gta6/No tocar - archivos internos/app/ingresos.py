"""Seguimiento de visitas e ingresos estimados (YouTube, TikTok, Instagram)."""
import json
import os
import re
import threading
import time
import urllib.parse
import uuid

from config import DATOS, cargar_ajustes, run, ytdlp_cmd

ARCHIVO = os.path.join(DATOS, "ingresos.json")
_lock = threading.Lock()
_recarga_lock = threading.Lock()


def _vacio():
    return {"items": []}


def cargar():
    with _lock:
        if not os.path.exists(ARCHIVO):
            return _vacio()
        try:
            with open(ARCHIVO, "r", encoding="utf-8") as f:
                d = json.load(f)
            if not isinstance(d, dict):
                return _vacio()
            d.setdefault("items", [])
            for it in d["items"]:
                if isinstance(it, dict) and it.pop("vistas_manual", None):
                    # RC6: las visitas escritas a mano en la RC5 no valen; se leen de verdad en la próxima recarga
                    it.update(vistas=0, historial=[], ultima_recarga=0,
                              aviso="Pulsa «↻ Recargar visitas» para leer sus visitas.")
                if not isinstance(it, dict):
                    continue
                if "vistas_base" not in it and it.get("ultima_recarga"):
                    # RC6g: cuentas añadidas con una versión anterior. Su última lectura pasa a ser el punto de
                    # partida: lo que ya tenían no cuenta como ingresos, solo lo que suban desde ahora.
                    it["vistas_base"] = int(it.get("vistas") or 0)
                    it["base_t"] = it.get("ultima_recarga")
                aviso = str(it.get("aviso") or "")
                if aviso.startswith(_AVISO_IG_ANTIGUO):
                    it["aviso"] = AVISO_IG_CONECTAR
                elif aviso.startswith(_AVISOS_INFORMATIVOS):
                    # RC6g: lo informativo («Suma de 100 shorts…») ya no va en el aviso: se guarda aparte y no se pinta
                    it["detalle"] = aviso
                    it["aviso"] = ""
            return d
        except Exception:
            return _vacio()


def guardar(datos):
    os.makedirs(DATOS, exist_ok=True)
    with _lock:
        tmp = ARCHIVO + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
        os.replace(tmp, ARCHIVO)


def normalizar_url(url):
    return re.sub(r"[#?].*$", "", (url or "").strip()).rstrip("/").lower()


def detectar_plataforma(url):
    u = (url or "").lower()
    if "youtu.be" in u or "youtube.com" in u or "youtube-nocookie.com" in u:
        return "youtube"
    if "tiktok.com" in u or "vm.tiktok.com" in u:
        return "tiktok"
    if "instagram.com" in u or "instagr.am" in u:
        return "instagram"
    return ""


def es_cuenta(url, plataforma):
    u = normalizar_url(url)
    if plataforma == "youtube":
        if "watch" in u or "youtu.be/" in u:
            return False
        if re.search(r"/shorts/[\w-]{8,}$", u):
            return False
        return True
    if plataforma == "tiktok":
        return "/video/" not in u and "/photo/" not in u
    if plataforma == "instagram":
        return not any(x in u for x in ("/p/", "/reel/", "/reels/", "/tv/", "/stories/"))
    return False


def _aviso_fallo(plataforma, err):
    t = str(err).lower()
    if plataforma == "instagram":
        return AVISO_IG_FALLO
    if "login" in t or "sign in" in t or "private" in t:
        return ("Esa cuenta no deja ver sus visitas sin iniciar sesión (puede ser privada). "
                "Prueba a recargar más tarde o revisa las visitas en la propia red.")
    if "timed out" in t or "timeout" in t:
        return "La consulta tardó demasiado. Prueba a recargar las visitas otra vez."
    if "network" in t or "connection" in t or "resolve" in t:
        return "No pude conectar. Comprueba tu conexión a internet y pulsa «Recargar visitas» otra vez."
    if "private" in t or "unavailable" in t or "not found" in t or "404" in t or "does not exist" in t:
        return "No encuentro esa cuenta o ese vídeo (puede ser privado o estar mal copiado). Revisa el enlace."
    if "no encontré vídeos" in t:
        return "Esa cuenta todavía no tiene vídeos públicos. Cuando publiques, pulsa «Recargar visitas»."
    return "No pude leer las visitas automáticamente. Prueba a recargarlas en un rato."


# ---------- Instagram (RC6g) ----------
# Las visitas de Instagram se leen SOLAS con una sesión de Instagram propia de la fábrica: el usuario pulsa
# «Conectar Instagram» una vez, entra con su cuenta en la ventana que se abre y desde entonces la fábrica abre un
# momento (sin ventana) la pestaña de reels de la cuenta y lee las reproducciones que la propia página carga
# (ver ig_navegador.py). Nunca se escriben a mano. Si Instagram pide esperar, se para.
AVISO_IG_CONECTAR = ("Para leer las visitas de Instagram, pulsa «Conectar Instagram» y entra con tu cuenta en la "
                     "ventana que se abre. Solo hace falta una vez.")
AVISO_IG_FALLO = AVISO_IG_CONECTAR
# RC6g: en `aviso` solo va un fallo real de la última lectura (la pantalla lo dice una vez, al añadir o al recargar).
# Lo informativo de una lectura buena va en `detalle`, que se guarda en el ordenador y no se enseña.
_AVISOS_INFORMATIVOS = ("Suma de ", "Visitas del único ", "Visitas del periodo", "Pulsa «↻ Recargar visitas» para leer")
_AVISO_IG_ANTIGUO = "No he podido leer las visitas de Instagram. Abre instagram.com"   # el de versiones anteriores
AVISO_IG_REINTENTA = ("No he podido leer las visitas de Instagram esta vez. Pulsa «↻ Recargar visitas» "
                      "dentro de un rato.")
AVISO_IG_OCUPADO = ("Instagram está ocupado ahora mismo. Espera un momento y pulsa «↻ Recargar visitas» otra vez.")
AVISO_IG_ESPERA = ("Instagram ha pedido esperar un poco antes de volver a mirar las visitas. "
                   "Pulsa «↻ Recargar visitas» dentro de unos 15 minutos.")
AVISO_IG_SIN_REELS = ("Esa cuenta de Instagram todavía no tiene reels públicos. Cuando publiques, "
                      "pulsa «↻ Recargar visitas».")
AVISO_IG_NO_EXISTE = ("No encuentro esa cuenta o esa publicación de Instagram (puede estar mal copiada o "
                      "haberse borrado). Revisa el enlace.")
_IG_ESPERA_429 = 15 * 60                 # si Instagram pide esperar, no se le vuelve a preguntar en 15 minutos
_IG_RESPALDO_NAVEGADOR = False           # sin sesión propia, probar con la del navegador de siempre (si no da error)
_IG_MAX_SEGUNDOS = 100                   # baja la cuadrícula de reels hasta el final, 100 s como mucho por cuenta
AVISO_IG_SIN_NAVEGADOR = ("Para leer las visitas de Instagram necesito Google Chrome, Microsoft Edge o Brave "
                          "instalado en el ordenador (no hace falta usarlo, basta con tenerlo).")
_ig_lock = threading.Lock()
_ig_sesion = {"clave": None, "ydl": None}   # navegador que funcionó (se recuerda mientras la fábrica esté abierta)
_ig_espera = {"hasta": 0.0}


class _Silencio:
    """Para que la herramienta de descargas no escriba nada en la ventana de inicio."""
    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg, only_once=False):
        pass

    def error(self, msg):
        pass


def _hay_sesion_sqlite(ruta, consulta):
    """Mira si en la base de galletas del navegador existe la de la sesión de Instagram.
    Solo se mira el nombre (que no va cifrado): así no salta ningún permiso del sistema."""
    import shutil
    import sqlite3
    import tempfile
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(suffix=".sqlite")
        os.close(fd)
        shutil.copyfile(ruta, tmp)
        con = sqlite3.connect(tmp)
        try:
            return bool(con.execute(consulta).fetchone())
        finally:
            con.close()
    except Exception:
        return None          # no se pudo mirar (archivo bloqueado, etc.): se intenta igualmente
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass


def _navegadores_ig():
    """Lista de (navegador, perfil, fecha) con sesión de Instagram, la más reciente primero."""
    import sys
    try:
        from yt_dlp import cookies as yc
    except Exception:
        return []
    res = []
    q_chromium = ("SELECT 1 FROM cookies WHERE host_key LIKE '%instagram.com' AND name='sessionid' LIMIT 1")
    q_firefox = ("SELECT 1 FROM moz_cookies WHERE host LIKE '%instagram.com' AND name='sessionid' LIMIT 1")
    for nav in ("chrome", "edge", "brave", "chromium", "opera", "vivaldi", "whale"):
        try:
            base = yc._get_chromium_based_browser_settings(nav)["browser_dir"]
        except Exception:
            continue
        if not os.path.isdir(base):
            continue
        for raiz, dirs, archivos in os.walk(base):
            prof = os.path.relpath(raiz, base).count(os.sep)
            if prof >= 2:
                dirs[:] = []
            if "Cookies" in archivos:
                ruta = os.path.join(raiz, "Cookies")
                perfil = os.path.dirname(raiz) if os.path.basename(raiz) == "Network" else raiz
                hay = _hay_sesion_sqlite(ruta, q_chromium)
                if hay is not False:
                    res.append((nav, perfil, os.path.getmtime(ruta), hay))
    try:
        for base in yc._firefox_browser_dirs():
            if not os.path.isdir(base):
                continue
            for raiz, dirs, archivos in os.walk(base):
                if os.path.relpath(raiz, base).count(os.sep) >= 2:
                    dirs[:] = []
                if "cookies.sqlite" in archivos:
                    ruta = os.path.join(raiz, "cookies.sqlite")
                    hay = _hay_sesion_sqlite(ruta, q_firefox)
                    if hay is not False:
                        res.append(("firefox", raiz, os.path.getmtime(ruta), hay))
    except Exception:
        pass
    if sys.platform == "darwin":
        for ruta in ("~/Library/Containers/com.apple.Safari/Data/Library/Cookies/Cookies.binarycookies",
                     "~/Library/Cookies/Cookies.binarycookies"):
            ruta = os.path.expanduser(ruta)
            try:
                with open(ruta, "rb") as f:
                    datos = f.read()
                if b"instagram.com" in datos and b"sessionid" in datos:
                    res.append(("safari", ruta, os.path.getmtime(ruta), True))
                    break
            except Exception:
                continue          # sin permiso para leer Safari: se prueban los demás
    # Primero los que seguro tienen sesión; dentro, el navegador usado más recientemente
    res.sort(key=lambda r: (r[3] is True, r[2]), reverse=True)
    return [(n, p) for n, p, _, _ in res]


def _ydl_navegador(nav, perfil):
    from yt_dlp import YoutubeDL
    return YoutubeDL({"quiet": True, "no_warnings": True, "noprogress": True, "logger": _Silencio(),
                      "cookiesfrombrowser": (nav, perfil, None, None), "socket_timeout": 20})


def _ig_tiene_sesion(ydl):
    try:
        return any(c.name == "sessionid" and "instagram.com" in (c.domain or "") and c.value
                   for c in ydl.cookiejar)
    except Exception:
        return False


def _ig_galleta(ydl, nombre):
    try:
        return next((c.value for c in ydl.cookiejar if c.name == nombre and "instagram.com" in (c.domain or "")
                     and c.value), "")
    except Exception:
        return ""


def _ig_usuario(url):
    m = re.search(r"(?i)instagram\.com/([\w.]+)", url or "")
    return m.group(1).rstrip(".") if m else ""


def _plural_reels(n):
    return "1 reel" if n == 1 else f"{n} reels"


def _ig_archivo_espera():
    return os.path.join(DATOS, "instagram_espera.json")


def _ig_en_espera():
    hasta = _ig_espera["hasta"]
    if not hasta:
        try:
            with open(_ig_archivo_espera(), "r", encoding="utf-8") as f:
                hasta = float(json.load(f).get("hasta") or 0)
            _ig_espera["hasta"] = hasta
        except Exception:
            hasta = 0.0
    return time.time() < hasta


def _ig_marcar_espera():
    _ig_espera["hasta"] = time.time() + _IG_ESPERA_429
    try:
        os.makedirs(DATOS, exist_ok=True)
        with open(_ig_archivo_espera(), "w", encoding="utf-8") as f:
            json.dump({"hasta": _ig_espera["hasta"]}, f)
    except Exception:
        pass


def _ig_galletas(ydl):
    """La sesión de Instagram del navegador, para pasársela a la copia aparte que lee la página."""
    res = []
    try:
        for c in ydl.cookiejar:
            if "instagram.com" in (c.domain or "") and c.value:
                res.append({"name": c.name, "value": c.value, "domain": c.domain, "path": c.path or "/",
                            "secure": bool(c.secure), "httpOnly": c.name in ("sessionid", "ds_user_id", "rur")})
    except Exception:
        pass
    return res


def _ig_codigo(url):
    m = re.search(r"(?i)instagram\.com/(?:[\w.]+/)?(?:p|reel|reels|tv)/([\w-]+)", url or "")
    return m.group(1) if m else ""


def _ig_leer_cuenta(ydl, url):
    """Abre la pestaña de reels de la cuenta (sin ventana) y lee las reproducciones de cada reel.
    ydl=None: con la sesión propia de la fábrica. Si no: con la sesión de ese navegador (respaldo)."""
    import ig_navegador
    usuario = _ig_usuario(url)
    if not usuario:
        raise ig_navegador.IGNoExiste()
    r = ig_navegador.leer_reels(usuario, None if ydl is None else _ig_galletas(ydl), max_segundos=_IG_MAX_SEGUNDOS)
    reels = r["reels"]
    nombre = "@" + usuario
    n = len(reels)
    if n == 0:
        return {"ok": False, "plataforma": "instagram", "tipo": "cuenta", "vistas": None, "nombre": nombre,
                "aviso": AVISO_IG_SIN_REELS}
    total = sum(reels.values())
    return {"ok": True, "plataforma": "instagram", "tipo": "cuenta", "vistas": total, "nombre": nombre,
            "aviso": "", "detalle": _aviso_suma(n, "instagram"), "por_video": dict(reels),
            "aproximadas": r.get("aproximadas", 0)}


def _ig_leer_clip(ydl, url):
    """Abre la página del reel (sin ventana) y lee sus reproducciones."""
    import ig_navegador
    codigo = _ig_codigo(url)
    if not codigo:
        raise ig_navegador.IGNoExiste()
    r = ig_navegador.leer_reels(None, None if ydl is None else _ig_galletas(ydl), codigo=codigo)
    vistas = r["reels"].get(codigo)
    if vistas is None:
        raise RuntimeError("sin vistas")
    return {"ok": True, "plataforma": "instagram", "tipo": "clip", "vistas": vistas,
            "nombre": nombre_de_url(url), "aviso": ""}


def _vistas_instagram(url, tipo):
    """1) Con la sesión propia de la fábrica («Conectar Instagram»). 2) Si no la hay, como respaldo, con la sesión
    del navegador de siempre, solo si sale a la primera. 3) Si no, se pide pulsar «Conectar Instagram»."""
    import ig_navegador
    leer = _ig_leer_cuenta if tipo == "cuenta" else _ig_leer_clip
    fallo = {"ok": False, "plataforma": "instagram", "tipo": tipo, "vistas": None,
             "nombre": nombre_de_url(url), "aviso": AVISO_IG_CONECTAR}
    with _ig_lock:
        if _ig_en_espera():
            return dict(fallo, aviso=AVISO_IG_ESPERA)
        if _ig_conexion["en_curso"]:
            return dict(fallo, aviso=AVISO_IG_OCUPADO)    # la ventana de «Conectar Instagram» sigue abierta
        if ig_navegador.sesion_guardada():
            try:
                return leer(None, url)
            except ig_navegador.IGEspera:
                _ig_marcar_espera()
                return dict(fallo, aviso=AVISO_IG_ESPERA)
            except ig_navegador.IGNoExiste:
                return dict(fallo, aviso=AVISO_IG_NO_EXISTE)
            except ig_navegador.SinNavegador:
                return dict(fallo, aviso=AVISO_IG_SIN_NAVEGADOR)
            except ig_navegador.NavegadorOcupado:
                return dict(fallo, aviso=AVISO_IG_OCUPADO)
            except ig_navegador.IGSinSesion:
                ig_navegador.marcar_sesion(False)         # ha caducado: hay que volver a conectar
            except Exception:
                return dict(fallo, aviso=AVISO_IG_REINTENTA)
        if not _IG_RESPALDO_NAVEGADOR:
            return fallo
        try:
            candidatos = _navegadores_ig()
        except Exception:
            return fallo
        if _ig_sesion["clave"] in candidatos:
            candidatos.remove(_ig_sesion["clave"])
            candidatos.insert(0, _ig_sesion["clave"])
        for clave in candidatos[:3]:             # como mucho 3 navegadores: nada de ir probando sin fin
            ydl = None
            try:
                ydl = _ig_sesion["ydl"] if clave == _ig_sesion["clave"] and _ig_sesion["ydl"] else _ydl_navegador(*clave)
                if not _ig_tiene_sesion(ydl):
                    continue
                res = leer(ydl, url)
                _ig_sesion.update(clave=clave, ydl=ydl)   # se recuerda: la próxima vez no se vuelve a pedir permiso
                return res
            except ig_navegador.IGEspera:
                _ig_marcar_espera()
                return dict(fallo, aviso=AVISO_IG_ESPERA)
            except ig_navegador.IGNoExiste:
                return dict(fallo, aviso=AVISO_IG_NO_EXISTE)
            except ig_navegador.SinNavegador:
                return dict(fallo, aviso=AVISO_IG_SIN_NAVEGADOR)
            except ig_navegador.IGSinSesion:
                if clave == _ig_sesion["clave"]:
                    _ig_sesion.update(clave=None, ydl=None)
                continue                      # la sesión de ese navegador ya no vale: se prueba el siguiente
            except Exception:
                if clave == _ig_sesion["clave"]:
                    _ig_sesion.update(clave=None, ydl=None)
                # La sesión de este navegador se leyó pero Instagram no dio los datos: no se martillea con los demás
                if ydl is not None and _ig_tiene_sesion(ydl):
                    return fallo
                continue
    return fallo


# ---------- «Conectar Instagram» ----------
_ig_conexion = {"en_curso": False, "error": "", "ultimo_ok": False}
_ig_conexion_lock = threading.Lock()


def instagram_estado():
    import ig_navegador
    return {"conectado": ig_navegador.sesion_guardada(), "en_curso": bool(_ig_conexion["en_curso"]),
            "error": _ig_conexion["error"], "ultimo_ok": bool(_ig_conexion["ultimo_ok"])}


def instagram_conectar():
    """Abre la ventana para entrar en Instagram y vuelve enseguida: el resto va en segundo plano.
    La pantalla pregunta cada poco con instagram_estado()."""
    import ig_navegador
    with _ig_conexion_lock:
        if _ig_conexion["en_curso"]:
            return instagram_estado()
        if not ig_navegador.buscar_navegador():
            raise ValueError(AVISO_IG_SIN_NAVEGADOR)
        _ig_conexion.update(en_curso=True, error="", ultimo_ok=False)

    def tarea():
        try:
            with _ig_lock:                       # espera a que acabe una lectura de Instagram que esté a medias
                pass
            _ig_conexion["ultimo_ok"] = bool(ig_navegador.conectar(max_segundos=_IG_CONECTAR_MAX))
        except ig_navegador.NavegadorOcupado:
            _ig_conexion["error"] = AVISO_IG_OCUPADO
        except ig_navegador.SinNavegador:
            _ig_conexion["error"] = AVISO_IG_SIN_NAVEGADOR
        except Exception:
            _ig_conexion["error"] = "No he podido abrir la ventana de Instagram. Vuelve a pulsar «Conectar Instagram»."
        finally:
            _ig_conexion["en_curso"] = False

    threading.Thread(target=tarea, daemon=True).start()
    return instagram_estado()


_IG_CONECTAR_MAX = 600                   # 10 minutos para entrar con la cuenta


def _ytdlp(url, extra, timeout=180):
    cmd = ytdlp_cmd() + ["-J", "--skip-download", "--no-warnings"] + extra + [url]
    return json.loads(run(cmd, timeout=timeout) or "{}")


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _vistas_de(info):
    return _int(info.get("view_count")) if info.get("view_count") is not None else _int(info.get("play_count"))


def extraer_vistas(url):
    """Consulta vistas públicas con yt-dlp. No lanza: devuelve ok/aviso."""
    url = (url or "").strip()
    plat = detectar_plataforma(url)
    if not plat:
        return {"ok": False, "plataforma": "", "tipo": "clip", "vistas": None, "nombre": url,
                "aviso": "Solo puedo leer enlaces de YouTube, TikTok o Instagram."}
    tipo = "cuenta" if es_cuenta(url, plat) else "clip"
    if plat == "instagram":
        return _vistas_instagram(url, tipo)
    try:
        if tipo == "cuenta":
            return _vistas_cuenta(url, plat)
        info = _ytdlp(url, ["--no-playlist"])
        vistas = _vistas_de(info)
        nombre = info.get("title") or info.get("fulltitle") or info.get("uploader") or url
        if vistas is None:
            return {"ok": False, "plataforma": plat, "tipo": tipo, "vistas": None, "nombre": nombre,
                    "aviso": _aviso_fallo(plat, "sin view_count")}
        return {"ok": True, "plataforma": plat, "tipo": tipo, "vistas": vistas, "nombre": nombre, "aviso": ""}
    except Exception as e:
        return {"ok": False, "plataforma": plat, "tipo": tipo, "vistas": None, "nombre": url,
                "aviso": _aviso_fallo(plat, e)}


_TOPE_VIDEOS = 1000          # RC6f: se lee la lista entera de la cuenta (los más nuevos primero), con este tope
_TOPE_VIDEOS_LENTO = 50      # si la lista no trae visitas, se miran uno a uno los 50 más nuevos (más lento)


def _url_cuenta(url, plat):
    """Pestañas de la cuenta que se leen. En YouTube, solo los Shorts (es lo que publican las cuentas de clips):
    da igual que peguen la cuenta sola, /videos o /shorts."""
    if plat == "youtube":
        u = url.split("?")[0].split("#")[0].rstrip("/")
        u = re.sub(r"/(videos|shorts|streams|featured|playlists|community|about|live)$", "", u, flags=re.I)
        return [u + "/shorts"]
    return [url]


def _vistas_cuenta(url, plat):
    destinos = _url_cuenta(url, plat)
    entradas, vistos, nombre, error = [], set(), None, None

    def juntar(lista):
        for e in lista:
            clave = str(e.get("id") or e.get("url") or "")
            if clave and clave in vistos:
                continue
            vistos.add(clave)
            entradas.append(e)

    for destino in destinos:
        try:
            info = _ytdlp(destino, ["--flat-playlist", "--playlist-end", str(_TOPE_VIDEOS)], timeout=300)
        except Exception as e:      # p. ej. un canal sin pestaña de Shorts
            error = e
            continue
        juntar([e for e in (info.get("entries") or []) if e])
        nombre = nombre or info.get("channel") or info.get("uploader") or info.get("title")
    if not entradas and error is not None:
        raise error
    nombre = nombre or url
    total, faltan = 0, 0
    for e in entradas:
        v = _vistas_de(e)
        if v is None:
            faltan += 1
        else:
            total += v
    if faltan and (not total or faltan > len(entradas) // 2):
        # La lista a veces no trae las visitas: se miran uno a uno los más nuevos (más lento, pero real).
        try:
            entradas2, vistos2 = [], set()
            for destino in destinos:
                try:
                    info2 = _ytdlp(destino, ["--playlist-end", str(_TOPE_VIDEOS_LENTO)], timeout=600)
                except Exception:
                    continue
                for e in ([e for e in (info2.get("entries") or []) if e] or ([info2] if info2.get("id") else [])):
                    if str(e.get("id")) not in vistos2:
                        vistos2.add(str(e.get("id")))
                        entradas2.append(e)
                nombre = info2.get("channel") or info2.get("uploader") or nombre
            if entradas2:
                total, faltan, entradas = 0, 0, entradas2
                for e in entradas:
                    v = _vistas_de(e)
                    if v is None:
                        faltan += 1
                    else:
                        total += v
        except Exception:
            pass
    if plat in ("tiktok", "instagram") and nombre and nombre != url and re.fullmatch(r"[\w.\-]+", nombre):
        nombre = "@" + nombre   # mismo formato que Instagram: «@cuenta»
    if not entradas and total == 0:
        raise RuntimeError("no encontré vídeos en esa cuenta")
    n = len(entradas)
    por_video = {}
    for e in entradas:
        v = _vistas_de(e)
        clave = str(e.get("id") or e.get("url") or e.get("webpage_url") or "")
        if v is not None and clave:
            por_video[clave] = v
    detalle = _aviso_suma(n - faltan, plat, sin_leer=faltan)
    if n >= _TOPE_VIDEOS:
        detalle += f" Son los {_TOPE_VIDEOS} más nuevos: los anteriores no se han leído."
    if total == 0 and faltan:
        return {"ok": False, "plataforma": plat, "tipo": "cuenta", "vistas": None, "nombre": nombre,
                "aviso": _aviso_fallo(plat, "sin vistas")}
    return {"ok": True, "plataforma": plat, "tipo": "cuenta", "vistas": total, "nombre": nombre, "aviso": "",
            "detalle": detalle, "por_video": por_video, "sin_leer": faltan, "tope": n >= _TOPE_VIDEOS}


def nombre_de_url(url):
    """Nombre legible mientras no se pueda leer el real: '@ibai', '@micuenta'…"""
    u = (url or "").strip()
    m = re.search(r"(?i)(?:tiktok\.com|youtube\.com)/(@[\w.\-]+)", u)
    if m:
        return m.group(1)
    m = re.search(r"(?i)instagram\.com/(?!p/|reel/|reels/|tv/|stories/)([\w.]+)", u)
    if m:
        return "@" + m.group(1).rstrip(".")
    return u


def _nuevo_item(url, origen="ajustes", nombre="", extra=None):
    plat = detectar_plataforma(url)
    item = {
        "id": uuid.uuid4().hex[:10],
        "tipo": "cuenta" if (plat and es_cuenta(url, plat)) else "clip",
        "plataforma": plat or "otro",
        "url": url.strip(),
        "nombre": nombre or nombre_de_url(url),
        "origen": origen,
        "vistas": 0,
        "aviso": "",
        "ultima_recarga": 0,
        "historial": [],
    }
    if extra:
        item.update(extra)
    return item


_RE_ENLACE_RED = re.compile(r"(?i)(?:https?://)?(?:www\.|m\.|vm\.)?(?:youtube\.com|youtu\.be|tiktok\.com|"
                            r"instagram\.com|instagr\.am)\S*")


def extraer_enlace(texto):
    """RC6: si pegan «mira mi cuenta https://… gracias», se queda con el primer enlace de YouTube, TikTok o Instagram."""
    texto = (texto or "").strip()
    m = _RE_ENLACE_RED.search(texto)
    if not m:
        return texto
    return m.group(0).strip("<>()[]\"'“”‘’,;").rstrip(".!?…")


def añadir(url, origen="ajustes"):
    url = extraer_enlace(url)
    if url and not url.lower().startswith(("http://", "https://")):
        if re.match(r"(?i)^(www\.)?(m\.|vm\.)?(youtube\.com|youtu\.be|tiktok\.com|instagram\.com|instagr\.am)\b", url):
            url = "https://" + url.lstrip("/")
    if not url:
        raise ValueError("Pega el enlace de una cuenta o de un clip publicado (YouTube, TikTok o Instagram).")
    baja = url.lower()
    if not (baja.startswith("http://") or baja.startswith("https://")):
        raise ValueError("Eso no parece un enlace de YouTube, TikTok o Instagram.")
    if not detectar_plataforma(url):
        raise ValueError("Solo acepto enlaces de YouTube, TikTok o Instagram.")
    datos = cargar()
    if any(normalizar_url(i.get("url")) == normalizar_url(url) for i in datos["items"]):
        raise ValueError("Ese enlace ya está en la lista.")
    item = _nuevo_item(url, origen=origen)
    info = extraer_vistas(url)
    item["plataforma"] = info.get("plataforma") or item["plataforma"]
    item["tipo"] = info.get("tipo") or item["tipo"]
    if info.get("nombre") and info.get("nombre") != url:
        item["nombre"] = info["nombre"]
    if info.get("ok"):
        _apuntar_lectura(item, info)
    else:
        item["aviso"] = info.get("aviso") or "No pude leer las visitas. Prueba a recargarlas en un rato."
    datos["items"].append(item)
    guardar(datos)
    return _item_publico(item)


def eliminar(iid):
    datos = cargar()
    if not any(i.get("id") == iid for i in datos["items"]):
        raise ValueError("Esa cuenta ya no estaba en la lista.")
    datos["items"] = [i for i in datos["items"] if i.get("id") != iid]
    guardar(datos)
    return datos


def _aviso_suma(n, plataforma, conservados=0, aproximadas=0, sin_leer=0):
    """Texto llano de lo que se ha sumado en una cuenta."""
    uno, varios = {"instagram": ("reel", "reels"), "youtube": ("short", "shorts")}.get(plataforma, ("vídeo", "vídeos"))
    texto = f"Visitas del único {uno} de la cuenta." if n == 1 else f"Suma de {n} {varios} de la cuenta."
    if conservados:
        texto += (f" Algunos {varios} conservan la cifra de la última vez que se pudieron leer." if conservados > 1
                  else f" Un {uno} conserva la cifra de la última vez que se pudo leer.")
    if sin_leer:
        texto += f" En {sin_leer} no pude leer las visitas." if sin_leer > 1 else " En 1 no pude leer las visitas."
    if aproximadas:
        texto += " Algunas cifras son aproximadas, tal como las enseña Instagram."
    return texto


def _fusionar(item, info, ahora=None):
    """RC6e: cada cuenta guarda las visitas de CADA publicación. Al recargar, las que se leen se actualizan, las
    nuevas entran y las que esta vez no se alcanzan a leer se quedan con su última cifra. Así el total es de todo
    lo publicado y no baja solo porque los vídeos antiguos ya no salgan en la lectura.
    Devuelve (total, detalle): el detalle es informativo, se guarda y no se enseña."""
    ahora = ahora or time.time()
    leidos = info.get("por_video") or {}
    guardados = item.setdefault("videos", {})
    for clave, v in leidos.items():
        try:
            guardados[str(clave)] = {"v": int(v), "t": ahora}
        except (TypeError, ValueError):
            continue
    total = sum(int(d.get("v") or 0) for d in guardados.values())
    conservados = len([c for c in guardados if c not in leidos])
    detalle = _aviso_suma(len(guardados), item.get("plataforma") or info.get("plataforma") or "",
                          conservados=conservados, aproximadas=info.get("aproximadas") or 0,
                          sin_leer=info.get("sin_leer") or 0)
    if info.get("tope"):
        detalle += " Cada vez se leen los más nuevos (hasta 1000); los anteriores conservan su última cifra."
    return total, detalle


def _apuntar_lectura(item, info):
    """Apunta una lectura buena: por publicación si la hay (cuentas), o tal cual (un clip suelto)."""
    if info.get("tipo") == "cuenta" and info.get("por_video"):
        total, detalle = _fusionar(item, info)
        _apuntar(item, total, detalle=detalle)
    else:
        _apuntar(item, info["vistas"], detalle=info.get("detalle") or "")


def _apuntar(item, vistas, detalle=""):
    item["vistas"] = int(vistas)
    item.pop("vistas_manual", None)   # restos de la v1.6 RC5: ya no se escribe nada a mano
    item["aviso"] = ""                # lectura buena: no queda ningún fallo apuntado
    item["detalle"] = detalle or ""
    item["ultima_recarga"] = time.time()
    if "vistas_base" not in item:
        # RC6g: la primera lectura buena es el punto de partida. Los ingresos cuentan solo lo que suba desde aquí.
        item["vistas_base"] = item["vistas"]
        item["base_t"] = item["ultima_recarga"]
    hist = item.setdefault("historial", [])
    # Evita dos puntos idénticos en menos de 30 s
    if not hist or hist[-1].get("t", 0) < item["ultima_recarga"] - 30:
        hist.append({"t": item["ultima_recarga"], "vistas": item["vistas"]})
    else:
        hist[-1] = {"t": item["ultima_recarga"], "vistas": item["vistas"]}
    item["historial"] = hist[-60:]


def recargar_todas(plataforma=None):
    """Recarga en vivo las vistas de todos los ítems. Uno a uno, no se pisa.
    Todas se vuelven a leer siempre, también las de Instagram. Con `plataforma`, solo las de esa red
    (p. ej. "instagram" justo después de «Conectar Instagram»)."""
    if not _recarga_lock.acquire(blocking=False):
        raise ValueError("Ya hay una recarga en marcha. Espera a que termine.")
    try:
        from concurrent.futures import ThreadPoolExecutor
        items = [i for i in cargar()["items"] if not plataforma or i.get("plataforma") == plataforma]
        # Varias cuentas a la vez: con 9 cuentas no hay que esperar minutos
        with ThreadPoolExecutor(max_workers=4) as ex:
            res = list(ex.map(lambda it: extraer_vistas(it.get("url") or ""), items))
        lecturas = {it.get("id"): r for it, r in zip(items, res)}
        # Volvemos a leer la lista: si mientras tanto añadiste o quitaste una cuenta, se respeta.
        datos = cargar()
        for item in datos["items"]:
            info = lecturas.get(item.get("id"))
            if not info:
                continue
            nombre = info.get("nombre")
            if nombre and nombre != item.get("url") and (info.get("ok") or not item.get("nombre")):
                item["nombre"] = nombre   # RC6b: si la lectura falla, se queda el nombre que ya tenía
            elif not item.get("nombre") or item.get("nombre") == item.get("url"):
                item["nombre"] = nombre_de_url(item.get("url"))
            item["plataforma"] = info.get("plataforma") or item.get("plataforma")
            item["tipo"] = info.get("tipo") or item.get("tipo")
            if info.get("ok"):
                _apuntar_lectura(item, info)
            else:
                # Si falla, se quedan las últimas visitas buenas y se apunta el fallo: la pantalla lo dice al recargar.
                item["aviso"] = info.get("aviso") or "No pude leer las visitas. Prueba a recargarlas en un rato."
        guardar(datos)
        return datos
    finally:
        _recarga_lock.release()


def _delta_diaria(item, ahora):
    """Vistas/día estimadas a partir del historial, o None si aún no hay datos."""
    hist = item.get("historial") or []
    if len(hist) < 2:
        return None
    actual = hist[-1]
    objetivo = ahora - 24 * 3600
    anteriores = [h for h in hist if h.get("t", 0) <= objetivo + 3600]
    base = anteriores[-1] if anteriores else hist[0]
    horas = (actual.get("t", ahora) - base.get("t", ahora)) / 3600
    if horas < 12:
        # Con pocas horas el ritmo sale disparatado (p. ej. el primer día de una cuenta).
        return None
    delta = max(0, int(actual.get("vistas") or 0) - int(base.get("vistas") or 0))
    return delta / horas * 24


def _vistas_nuevas(item):
    """Visitas ganadas desde el punto de partida (la primera lectura). Nunca negativo."""
    if "vistas_base" not in item:
        return 0
    return max(0, int(item.get("vistas") or 0) - int(item.get("vistas_base") or 0))


def _item_publico(item, cpm=None, conectado=None):
    """Lo que ve la pantalla de un ítem: sin la lista de visitas por publicación y con sus ingresos ya calculados."""
    if cpm is None:
        cpm = float(cargar_ajustes().get("ingresos_cpm") or 0)
    out = {k: v for k, v in item.items() if k not in ("videos", "detalle")}
    out["vistas_nuevas"] = _vistas_nuevas(item)
    out["ingresos"] = round(out["vistas_nuevas"] / 1000.0 * cpm, 2)
    # El botón «Conectar Instagram» solo se ve si Instagram no está conectado (o la sesión ha caducado).
    # Si ya hay sesión, no se enseña aunque el aviso de «pulsa Conectar» se hubiera guardado al añadir la cuenta.
    if conectado is None:
        conectado = _ig_conectado()
    out["conectar_instagram"] = bool(item.get("plataforma") == "instagram" and not conectado)
    return out


def _ig_conectado():
    try:
        import ig_navegador
        return bool(ig_navegador.sesion_guardada())
    except Exception:
        return False


def resumen(datos=None):
    aj = cargar_ajustes()
    cpm = float(aj.get("ingresos_cpm") or 0)
    moneda = aj.get("ingresos_moneda") or "USD"
    datos = datos or cargar()
    items = datos.get("items") or []
    total = sum(int(i.get("vistas") or 0) for i in items)
    nuevas = sum(_vistas_nuevas(i) for i in items)
    # Ingresos = solo las visitas ganadas desde que se añadió cada cuenta (su primera lectura es el punto de partida)
    ingresos = nuevas / 1000.0 * cpm
    ahora = time.time()
    diarias, n = 0.0, 0
    for i in items:
        d = _delta_diaria(i, ahora)
        if d is not None:
            diarias += d
            n += 1
    if n:
        proy_vistas = diarias * 30
        proy_ingresos = proy_vistas / 1000.0 * cpm
        vistas_24h = diarias  # media diaria ≈ lo de las últimas ~24 h
    else:
        proy_vistas = proy_ingresos = vistas_24h = None
    return {
        "cpm": cpm,
        "moneda": moneda,
        "vistas_totales": total,
        "vistas_nuevas": nuevas,
        "ingresos_estimados": round(ingresos, 2),
        "vistas_24h": None if vistas_24h is None else int(round(vistas_24h)),
        "proyeccion_30d_vistas": None if proy_vistas is None else int(round(proy_vistas)),
        "proyeccion_30d_ingresos": None if proy_ingresos is None else round(proy_ingresos, 2),
        "items": len(items),
    }


def estado():
    datos = cargar()
    res = resumen(datos)
    # La lista de visitas por publicación se queda guardada en el ordenador; la pantalla solo necesita los totales.
    ig = instagram_estado()
    items = [_item_publico(i, res["cpm"], ig["conectado"]) for i in (datos.get("items") or [])]
    return {"items": items, "resumen": res, "instagram": ig}
