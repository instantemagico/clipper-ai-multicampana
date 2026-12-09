"""Rutas, ajustes y utilidades comunes de la Fábrica de Clips GTA 6."""
import json
import os
import shutil
import subprocess
import sys
import threading

APP_DIR = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(APP_DIR)
# FABRICA_DATOS permite apuntar la copia personal del dashboard a otro directorio.
DATOS = os.path.abspath(os.environ["FABRICA_DATOS"]) if os.environ.get("FABRICA_DATOS") else os.path.join(RAIZ, "datos")
TRABAJOS = os.path.join(DATOS, "trabajos")
FUENTES = os.path.join(APP_DIR, "fuentes")
STATIC = os.path.join(APP_DIR, "static")
AJUSTES_FILE = os.path.join(DATOS, "ajustes.json")

os.makedirs(TRABAJOS, exist_ok=True)


def _ampliar_path():
    """Las ventanas de doble clic no siempre conocen las carpetas donde Homebrew, winget o npm instalan
    FFmpeg, Deno o las apps de IA: las añadimos para que se encuentren solas."""
    casa = os.path.expanduser("~")
    extra = ["/opt/homebrew/bin", "/usr/local/bin", os.path.join(casa, ".deno", "bin"),
             os.path.join(casa, ".local", "bin"), os.path.join(casa, ".npm-global", "bin")]
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA", "")
        extra = [os.path.join(local, "Microsoft", "WinGet", "Links"), os.path.join(casa, ".deno", "bin"),
                 os.path.join(os.environ.get("APPDATA", ""), "npm"), r"C:\ffmpeg\bin",
                 os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "ffmpeg", "bin")]
    actual = os.environ.get("PATH", "").split(os.pathsep)
    # Lo que la propia fábrica se descarga va primero: su herramienta de vídeo (.motor/ffmpeg),
    # el Deno que trae su carpeta interna (.venv) y el Node que usa para las apps de IA (.motor/node).
    propios = [os.path.join(RAIZ, ".motor", "ffmpeg"), os.path.dirname(sys.executable),
               os.path.join(RAIZ, ".motor", "node", "bin"), os.path.join(RAIZ, ".motor", "node")]
    primero = [d for d in propios if d and os.path.isdir(d) and d not in actual]
    nuevos = [d for d in extra if d and os.path.isdir(d) and d not in actual and d not in primero]
    if primero or nuevos:
        os.environ["PATH"] = os.pathsep.join(primero + actual + nuevos)


_ampliar_path()

MODELOS_POR_DEFECTO = {
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-6.2-sol",
    "xai": "grok-4.7",
    "gemini": "gemini-3.8-flash",
}

AJUSTES_POR_DEFECTO = {
    "proveedor": "local",            # local | claude_cli | codex_cli | gemini_cli
    "claves": {"anthropic": "", "openai": "", "xai": "", "gemini": ""},
    "modelos": dict(MODELOS_POR_DEFECTO),
    "idioma_textos": "en",           # en | es
    "formato": "auto",               # lo decide el detector de recuadro de cámara
    "facecam": "auto",
    "num_clips": 4,
    "duracion_clip": 30,
    "minutos_max": 0,                # 0 = analizar todo el stream
    "tramo_inicio": 0,               # «Elegir tramo»: minuto inicial (0 = desde el principio)
    "tramo_fin": 0,                  # «Elegir tramo»: minuto final (0 = sin tramo personalizado)
    "subtitulos": True,
    "ingresos_cpm": 1.5,             # pago por cada 1.000 visitas
    "ingresos_moneda": "USD",        # USD ($) o EUR (€)
}

_lock = threading.Lock()


def cargar_ajustes():
    with _lock:
        datos = {}
        if os.path.exists(AJUSTES_FILE):
            try:
                with open(AJUSTES_FILE, "r", encoding="utf-8") as f:
                    datos = json.load(f)
            except Exception:
                datos = {}
        aj = json.loads(json.dumps(AJUSTES_POR_DEFECTO))
        for k, v in datos.items():
            if isinstance(v, dict) and isinstance(aj.get(k), dict):
                aj[k].update(v)
            else:
                aj[k] = v
        return aj


CAMPOS_EDITABLES = ("proveedor", "idioma_textos", "num_clips", "duracion_clip", "minutos_max",
                    "tramo_inicio", "tramo_fin", "subtitulos", "ingresos_cpm", "ingresos_moneda")


def guardar_ajustes(nuevos):
    aj = cargar_ajustes()
    if not isinstance(nuevos, dict):
        raise ValueError("No he entendido esos ajustes. Recarga la página e inténtalo de nuevo.")
    for k, v in nuevos.items():
        if k not in CAMPOS_EDITABLES:
            continue
        if k == "claves" and isinstance(v, dict):
            for p, clave in v.items():
                # "••••" significa "no cambiar"
                if clave is not None and "•" not in str(clave):
                    aj["claves"][p] = str(clave).strip()
        elif k == "num_clips":
            try:
                aj["num_clips"] = max(1, min(25, int(v)))
            except (TypeError, ValueError):
                pass
        elif k == "duracion_clip":
            try:
                v = int(v)
                aj["duracion_clip"] = min((20, 30, 45, 60), key=lambda x: abs(x - v))
            except (TypeError, ValueError):
                pass
        elif k in ("minutos_max", "tramo_inicio", "tramo_fin"):
            try:
                aj[k] = max(0, min(24 * 60, int(float(v or 0))))
            except (TypeError, ValueError):
                pass
        elif k == "subtitulos":
            aj[k] = v is not False and str(v).lower() not in ("false", "0", "no")
        elif k == "idioma_textos":
            aj[k] = "es" if str(v).lower().startswith("es") else "en"
        elif k == "proveedor":
            aj[k] = v if v in ("local", "claude_cli", "codex_cli", "gemini_cli") else "local"
        elif k == "ingresos_cpm":
            try:
                aj["ingresos_cpm"] = round(max(0.0, min(1000.0, float(str(v).replace(",", ".")))), 4)
            except (TypeError, ValueError):
                pass
        elif k == "ingresos_moneda":
            aj["ingresos_moneda"] = "EUR" if str(v).upper() in ("EUR", "€", "EURO") else "USD"
        elif isinstance(v, dict) and isinstance(aj.get(k), dict):
            aj[k].update(v)
        else:
            aj[k] = v
    with _lock:
        tmp = AJUSTES_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(aj, f, ensure_ascii=False, indent=2)
        os.replace(tmp, AJUSTES_FILE)
    return aj


def enmascarar(clave):
    if not clave:
        return ""
    return "••••" + clave[-4:]


def ajustes_publicos():
    """Ajustes visibles en la interfaz: sin claves ni campos internos."""
    aj = cargar_ajustes()
    campos = (
        "proveedor", "idioma_textos",
        "num_clips", "duracion_clip", "minutos_max", "tramo_inicio", "tramo_fin", "subtitulos",
        "ingresos_cpm", "ingresos_moneda",
    )
    out = {k: aj.get(k, AJUSTES_POR_DEFECTO[k]) for k in campos}
    # Asegura que la duración coincida con los chips de la interfaz
    try:
        v = int(out["duracion_clip"] or 30)
        out["duracion_clip"] = min((20, 30, 45, 60), key=lambda x: abs(x - v))
    except (TypeError, ValueError):
        out["duracion_clip"] = 30
    try:
        out["num_clips"] = max(1, min(25, int(out.get("num_clips") or 4)))
    except (TypeError, ValueError):
        out["num_clips"] = 4
    if out.get("proveedor") not in ("local", "claude_cli", "codex_cli", "gemini_cli"):
        out["proveedor"] = {"anthropic": "claude_cli", "openai": "codex_cli", "gemini": "gemini_cli"}.get(
            out.get("proveedor"), "local")
    out["idioma_textos"] = "es" if out.get("idioma_textos") == "es" else "en"
    for k in ("minutos_max", "tramo_inicio", "tramo_fin"):
        try:
            out[k] = max(0, int(float(out.get(k) or 0)))
        except (TypeError, ValueError):
            out[k] = 0
    try:
        out["ingresos_cpm"] = float(out.get("ingresos_cpm") or 0)
    except (TypeError, ValueError):
        out["ingresos_cpm"] = 1.5
    return out


# ---------- herramientas externas ----------

def ffmpeg_bin():
    return shutil.which("ffmpeg") or "ffmpeg"


def ffprobe_bin():
    return shutil.which("ffprobe") or "ffprobe"


def ytdlp_cmd():
    """Devuelve el comando base de yt-dlp (preferimos el módulo de este Python)."""
    try:
        import yt_dlp  # noqa: F401
        base = [sys.executable, "-m", "yt_dlp"]
    except Exception:
        base = [shutil.which("yt-dlp") or "yt-dlp"]
    extra = ["--no-warnings", "--encoding", "utf-8", "--remote-components", "ejs:github"]
    if not shutil.which("deno"):
        if shutil.which("node"):
            extra += ["--js-runtimes", "node"]
        elif shutil.which("bun"):
            extra += ["--js-runtimes", "bun"]
    return base + extra


def hay_whisper_local():
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        return False


def comprobar_dependencias():
    res = {}
    for nombre, cmd in (("ffmpeg", [ffmpeg_bin(), "-version"]),
                        ("yt-dlp", ytdlp_cmd()[:3] + ["--version"] if ytdlp_cmd()[0] == sys.executable else [ytdlp_cmd()[0], "--version"])):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
            linea = (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr) else ""
            res[nombre] = {"ok": out.returncode == 0, "version": linea[:60]}
        except Exception as e:
            res[nombre] = {"ok": False, "version": str(e)[:80]}
    try:
        import numpy  # noqa: F401
        res["numpy"] = {"ok": True, "version": numpy.__version__}
    except Exception:
        res["numpy"] = {"ok": False, "version": "no instalado"}
    res["whisper_local"] = {"ok": hay_whisper_local(), "version": "faster-whisper" if hay_whisper_local() else "opcional"}
    res["js_runtime"] = {"ok": bool(shutil.which("deno") or shutil.which("node") or shutil.which("bun")),
                         "version": "deno" if shutil.which("deno") else ("node" if shutil.which("node") else "falta")}
    return res


contexto = threading.local()          # contexto.tid: la tanda a la que pertenece lo que se ejecuta en este hilo
_PROCESOS = {}
CANCELADOS = set()                    # tandas a las que el usuario ha pulsado «Cancelar»
_lock_procesos = threading.Lock()


def _matar_arbol(p):
    """Para un proceso y sus hijos (yt-dlp lanza ffmpeg, etc.)."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, timeout=20,
                           creationflags=0x08000000)
        else:
            subprocess.run(["pkill", "-KILL", "-P", str(p.pid)], capture_output=True, timeout=20)
    except Exception:
        pass
    try:
        p.kill()
    except Exception:
        pass


def matar_procesos(tid):
    """v1.6: para todo lo que está ejecutando la tanda `tid` (botón «Cancelar»)."""
    with _lock_procesos:
        vivos = [p for p, t in _PROCESOS.values() if t == tid]
    for p in vivos:
        _matar_arbol(p)
    return len(vivos)


def _leer_en_vivo(p, timeout, linea):
    errores = []
    hilo = threading.Thread(target=lambda: errores.append(p.stderr.read()), daemon=True)
    hilo.start()
    caducado = [False]

    def _caducar():
        caducado[0] = True
        _matar_arbol(p)
    reloj = threading.Timer(timeout, _caducar) if timeout else None
    if reloj:
        reloj.daemon = True
        reloj.start()
    trozos = []
    try:
        for l in p.stdout:
            trozos.append(l)
            try:
                linea(l)
            except Exception:
                pass          # el progreso nunca debe romper la descarga (p. ej. si se cancela, run lo detecta)
        p.wait()
    finally:
        if reloj:
            reloj.cancel()
    hilo.join(5)
    if caducado[0]:
        raise subprocess.TimeoutExpired(p.args, timeout)
    return "".join(trozos[-200:]), "".join(errores)


def run(cmd, timeout=None, cwd=None, linea=None):
    """Ejecuta un comando y lanza excepción con el error legible si falla.
    RC6: con `linea`, cada línea de la salida se le pasa según llega (para enseñar el progreso real)."""
    if getattr(contexto, "tid", None) in CANCELADOS:
        raise RuntimeError("Cancelado por el usuario.")
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd,
                         encoding="utf-8", errors="replace", **kw)
    with _lock_procesos:
        _PROCESOS[id(p)] = (p, getattr(contexto, "tid", None))
    try:
        if linea is not None:
            salida, error = _leer_en_vivo(p, timeout, linea)
        else:
            try:
                salida, error = p.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                _matar_arbol(p)
                p.communicate()
                raise
    finally:
        with _lock_procesos:
            _PROCESOS.pop(id(p), None)
    if p.returncode != 0:
        err = (error or salida or "").strip().splitlines()
        err = [l for l in err if "WARNING" not in l][-3:]
        raise RuntimeError(" ".join(err)[:500] or "La herramienta de vídeo terminó con un error.")
    return salida
