"""Elección de momentos y textos con la IA que ya usas (Claude, ChatGPT o Gemini) o en modo Gratis.

Se conecta con la SUSCRIPCIÓN del usuario a través de la app oficial de cada IA
instalada en su ordenador (sin claves ni configuraciones raras). El usuario solo
pulsa «Conectar» en Ajustes; si hace falta iniciar sesión, la app le abre la
ventana de inicio de sesión de esa IA.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from config import DATOS

NOMBRES = {
    "local": "Gratis",
    "claude_cli": "Claude",
    "codex_cli": "ChatGPT",
    "gemini_cli": "Gemini",
}

# Las que salen en la interfaz: todas con la cuenta del usuario, sin claves.
PROVEEDORES_UI = ("local", "claude_cli", "codex_cli", "gemini_cli")
PROVEEDORES_CLI = ("claude_cli", "codex_cli", "gemini_cli")

_CLI = {
    "claude_cli": {"cmd": "claude", "nombre": "Claude", "login": "claude", "estado": ["auth", "status"]},
    "codex_cli": {"cmd": "codex", "nombre": "ChatGPT", "login": "codex login", "estado": ["login", "status"]},
    "gemini_cli": {"cmd": "gemini", "nombre": "Gemini", "login": "gemini", "estado": None},
}

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_CONEXIONES = os.path.join(DATOS, "ia_conexiones.json")
_lock = threading.Lock()
_cache_estado = {"t": 0.0, "datos": None}


class ErrorIA(RuntimeError):
    """Error con un mensaje ya listo para enseñar al usuario."""

    def __init__(self, mensaje, accion=""):
        super().__init__(mensaje)
        self.accion = accion


# ---------------- utilidades ----------------

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOTOR = os.path.join(RAIZ, ".motor")

# Node portátil oficial (LTS) para instalar la app oficial de cada IA dentro de .motor, sin permisos.
_NODE_V = "v24.22.3"
_NODE = {
    "darwin_arm64": ("node-v24.22.3-darwin-arm64.tar.gz", "ff6e17d4874b76d272212b908cc020d6e815fba5a6c7eaaa06add725840307fd"),
    "darwin": ("node-v24.22.3-darwin-x64.tar.gz", "977614af0504c81045e7fd85596dbca0e5f951b96681516dadafedcca8c447f7"),
    "win32": ("node-v24.22.3-win-x64.zip", "e612af99f626ab415ea225af6bce5c971feb448cb5cae250bb1c3fa50c5f7d9f"),
    "linux": ("node-v24.22.3-linux-x64.tar.gz", "061ec3e3062115705b56b51fa9cc330ab50d34b6969387d4e4b1a50c6809acc2"),
}
# Paquete oficial de cada IA y su programa principal dentro del paquete
_PAQUETES = {
    "claude_cli": ("@anthropic-ai/claude-code", os.path.join("bin", "claude.exe"), "nativo"),
    "codex_cli": ("@openai/codex", os.path.join("bin", "codex.js"), "node"),
    "gemini_cli": ("@google/gemini-cli", os.path.join("bundle", "gemini.js"), "node"),
}


def _which(cmd):
    ruta = shutil.which(cmd)
    if ruta:
        return ruta
    # Mac/Linux: las apps de IA suelen instalarse en carpetas que la ventana de doble clic no conoce
    casa = os.path.expanduser("~")
    for d in (os.path.join(casa, ".local", "bin"), os.path.join(casa, ".npm-global", "bin"),
              os.path.join(casa, ".claude", "local"), "/opt/homebrew/bin", "/usr/local/bin",
              os.path.join(casa, "AppData", "Roaming", "npm")):
        for nombre in (cmd, cmd + ".cmd", cmd + ".exe"):
            p = os.path.join(d, nombre)
            if os.path.isfile(p) and os.access(p, os.X_OK):
                return p
    return None


def _clave_plataforma():
    import platform
    maq = platform.machine().lower()
    if sys.platform == "darwin":
        return "darwin_arm64" if maq in ("arm64", "aarch64") else "darwin"
    if os.name == "nt":
        return "win32"
    if sys.platform.startswith("linux") and maq in ("x86_64", "amd64"):
        return "linux"
    return None


def _node_propio():
    base = os.path.join(MOTOR, "node")
    exe = os.path.join(base, "node.exe") if os.name == "nt" else os.path.join(base, "bin", "node")
    npm = (os.path.join(base, "node_modules", "npm", "bin", "npm-cli.js") if os.name == "nt"
           else os.path.join(base, "lib", "node_modules", "npm", "bin", "npm-cli.js"))
    return (exe, npm) if os.path.isfile(exe) and os.path.isfile(npm) else (None, None)


def _comando(proveedor):
    """Cómo abrir la app de esa IA: la que instaló la propia fábrica o la que ya hubiera en el ordenador."""
    pkg, rel, tipo = _PAQUETES[proveedor]
    script = os.path.join(MOTOR, "ia", proveedor, "node_modules", *pkg.split("/"), rel)
    if os.path.isfile(script):
        if tipo == "nativo":
            return [script]
        node = _node_propio()[0] or shutil.which("node")
        if node:
            return [node, script]
    ruta = _which(_CLI[proveedor]["cmd"])
    return [ruta] if ruta else None


def _entorno():
    env = dict(os.environ)
    node = _node_propio()[0]
    if node:
        env["PATH"] = os.path.dirname(node) + os.pathsep + env.get("PATH", "")
    env.setdefault("NO_UPDATE_NOTIFIER", "1")
    env.pop("CI", None)
    env.pop("DEBIAN_FRONTEND", None)
    return env


def _kw(timeout, entrada=None, cwd=None):
    kw = dict(capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if entrada is not None:
        kw["input"] = entrada
    else:
        kw["stdin"] = subprocess.DEVNULL
    if cwd:
        kw["cwd"] = cwd
    kw["env"] = _entorno()
    if _CREATE_NO_WINDOW:
        kw["creationflags"] = _CREATE_NO_WINDOW
    return kw


def _run_cli(argv, prompt, timeout):
    """Ejecuta la app de IA en una carpeta vacía, pasando el texto por la entrada estándar."""
    cwd = tempfile.mkdtemp(prefix="fabrica-ia-")
    try:
        return subprocess.run(argv, **_kw(timeout, entrada=prompt, cwd=cwd))
    finally:
        shutil.rmtree(cwd, ignore_errors=True)


def _texto_cli(p):
    return ((p.stderr or "") + "\n" + (p.stdout or "")).strip()


def _parece_sin_sesion(texto):
    t = (texto or "").lower()
    marcas = (
        "not logged in", "not signed in", "please log in", "please login", "please run /login",
        "auth login", "claude login", "codex login", "not authenticated", "unauthenticated",
        "authentication required", "authentication_error", "unauthorized", "missing authentication",
        "no account", "sign in to", "auth method", "gemini_api_key", "login required", "invalid api key",
        "iniciar sesión",
    )
    return any(m in t for m in marcas)


def _motivo_sin_cupo(texto):
    """v1.6: 'saldo' si la cuenta se ha quedado sin crédito (p. ej. Claude: «Credit balance is too low»),
    'cuota' si ha agotado su límite de uso (p. ej. ChatGPT: «exceeded your current quota», «usage limit»), o ''."""
    t = (texto or "").lower()
    if any(m in t for m in ("credit balance", "balance is too low", "insufficient credit", "out of credits",
                            "payment required", "add credits", "purchase credits", "insufficient funds")):
        return "saldo"
    if any(m in t for m in ("exceeded your current quota", "insufficient_quota", "quota exceeded", "usage limit",
                            "rate limit", "rate_limit", "ratelimit", "too many requests", "resource_exhausted",
                            "limit reached", "hit your limit", "reached your limit", "try again later", " 429")):
        return "cuota"
    return ""


def _error_sin_cupo(info, motivo):
    n = info["nombre"]
    if motivo == "saldo":
        return ErrorIA(
            f"Tu cuenta de {n} se ha quedado sin saldo, así que no puede elegir los momentos ahora. "
            f"Los clips se hacen igualmente en modo Gratis. Si quieres usar {n}, recarga saldo en tu cuenta de {n} "
            f"y vuelve a probar; mientras tanto puedes dejar elegido el modo Gratis en Ajustes.",
            accion="saldo")
    return ErrorIA(
        f"Tu cuenta de {n} ha llegado al límite de uso por ahora, así que no puede elegir los momentos. "
        f"Los clips se hacen igualmente en modo Gratis. Espera un rato (suele renovarse en unas horas) o amplía el "
        f"plan de tu cuenta de {n}, y vuelve a probar.",
        accion="cuota")


def _flag_desconocida(texto):
    t = (texto or "").lower()
    return any(s in t for s in (
        "unknown option", "unknown flag", "unrecognized", "unexpected argument",
        "no such option", "unexpected flag",
    ))


def _leer_conexiones():
    try:
        with open(_CONEXIONES, "r", encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _apuntar_conexion(proveedor, ok):
    with _lock:
        d = _leer_conexiones()
        if ok:
            d[proveedor] = time.time()
        else:
            d.pop(proveedor, None)
        try:
            os.makedirs(DATOS, exist_ok=True)
            tmp = _CONEXIONES + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f)
            os.replace(tmp, _CONEXIONES)
        except OSError:
            pass
    _cache_estado["t"] = 0.0


def _binario_cli(proveedor):
    info = _CLI[proveedor]
    cmd = _comando(proveedor)
    if not cmd:
        raise ErrorIA(
            f"{info['nombre']} aún no está preparada en este ordenador. Ve a Ajustes y pulsa «Conectar {info['nombre']}»: "
            f"se prepara sola y solo tendrás que entrar con tu cuenta. Mientras tanto, el modo Gratis funciona igual.",
            accion="instalar",
        )
    return cmd, info


def _hay_sesion(proveedor, binario):
    """True / False si se puede saber; None si esa app no lo dice."""
    info = _CLI[proveedor]
    if proveedor == "gemini_cli":
        casa = os.path.expanduser("~")
        if os.environ.get("GEMINI_API_KEY") or os.path.isfile(os.path.join(casa, ".gemini", "oauth_creds.json")):
            return True
        return False if not os.path.isdir(os.path.join(casa, ".gemini")) else None
    try:
        p = subprocess.run(binario + info["estado"], **_kw(20))
    except Exception:
        return None
    mezcla = _texto_cli(p).lower()
    if _flag_desconocida(mezcla) or "no such command" in mezcla or "unknown command" in mezcla:
        return None
    if re.search(r'"loggedIn"\s*:\s*false', p.stdout or "", re.I) or re.search(r'"authMethod"\s*:\s*"none"', p.stdout or "", re.I):
        return False
    if re.search(r'"loggedIn"\s*:\s*true', p.stdout or "", re.I):
        return True
    if "not logged in" in mezcla:
        return False
    return p.returncode == 0


def _error_sesion(info, proveedor):
    return ErrorIA(
        f"Falta entrar con tu cuenta de {info['nombre']}. Ve a Ajustes y pulsa «Conectar {info['nombre']}»: "
        f"se abrirá {info['nombre']} en tu navegador para que inicies sesión.",
        accion="login",
    )


def _error_sesion_o_fallo(info, p, proveedor):
    detalle = _texto_cli(p)
    if p.returncode != 0 or len((p.stdout or "").strip()) < 400:
        cupo = _motivo_sin_cupo(detalle)
        if cupo:
            raise _error_sin_cupo(info, cupo)
    if _parece_sin_sesion(detalle):
        _apuntar_conexion(proveedor, False)
        raise _error_sesion(info, proveedor)
    if p.returncode != 0:
        raise ErrorIA(f"{info['nombre']} no ha podido responder ahora mismo. Inténtalo de nuevo en un momento.")
    out = (p.stdout or "").strip()
    if not out:
        raise ErrorIA(f"{info['nombre']} no devolvió ninguna respuesta. Inténtalo de nuevo en un momento.")
    return out


def _llamar_con_reintentos(proveedor, variantes, prompt, timeout):
    binario, info = _binario_cli(proveedor)
    ultimo = None
    for argv in variantes:
        try:
            p = _run_cli(binario + argv, prompt, timeout)
        except subprocess.TimeoutExpired:
            raise ErrorIA(f"{info['nombre']} tardó demasiado en responder. Inténtalo de nuevo en un momento.")
        except OSError:
            raise ErrorIA(f"No he podido abrir {info['nombre']} en este ordenador. Ve a Ajustes y pulsa «Conectar {info['nombre']}» otra vez.")
        ultimo = p
        if p.returncode != 0 and _flag_desconocida(_texto_cli(p)):
            continue
        return _error_sesion_o_fallo(info, p, proveedor)
    return _error_sesion_o_fallo(info, ultimo, proveedor)


_VARIANTES = {
    "claude_cli": [["-p", "--tools", "", "--output-format", "text"], ["-p", "--output-format", "text"], ["-p"]],
    "codex_cli": [["exec", "--skip-git-repo-check", "-"], ["exec", "-"]],
    "gemini_cli": [["-p", "Sigue exactamente las instrucciones del texto anterior."]],
}


def estado_sesiones(forzar=False):
    """Estado de cada IA: instalada y con sesión iniciada (cacheado 30 s: no ralentiza la app)."""
    if not forzar and _cache_estado["datos"] is not None and time.time() - _cache_estado["t"] < 30:
        return _cache_estado["datos"]
    out = {}
    probadas = _leer_conexiones()
    for k, info in _CLI.items():
        ruta = _comando(k)
        if not ruta:
            out[k] = {"instalado": False, "conectada": False}
            continue
        ses = _hay_sesion(k, ruta)
        if ses is None:
            ses = k in probadas
        out[k] = {"instalado": True, "conectada": bool(ses)}
    _cache_estado.update(t=time.time(), datos=out)
    return out


def llamar_ia(proveedor, clave, modelo, sistema, usuario, timeout=240):
    if proveedor not in PROVEEDORES_CLI:
        raise ErrorIA("Elige Gratis, Claude, ChatGPT o Gemini en Ajustes.")
    return _llamar_con_reintentos(proveedor, _VARIANTES[proveedor], f"{sistema}\n\n{usuario}", timeout)


def probar_conexion(proveedor, clave=None, modelo=None):
    """Botón «Conectar»: comprueba instalación + sesión y hace una pregunta mínima."""
    if proveedor not in PROVEEDORES_CLI:
        raise ErrorIA("Elige Gratis, Claude, ChatGPT o Gemini en Ajustes.")
    binario, info = _binario_cli(proveedor)
    if _hay_sesion(proveedor, binario) is False:
        _apuntar_conexion(proveedor, False)
        raise _error_sesion(info, proveedor)
    txt = llamar_ia(proveedor, "", None, "Responde solo con la palabra OK.", "Di OK", timeout=120)
    _apuntar_conexion(proveedor, True)
    return txt.strip()[:40]


# ---------------- Botón «Conectar»: prepara la IA y abre su inicio de sesión ----------------
# Todo dentro de .motor (sin permisos ni comandos). El usuario solo entra con su cuenta en el navegador.

_conectar = {}          # proveedor -> {"fase": ..., "mensaje": ..., "t": ...}
_conectar_lock = threading.Lock()


def _fase(proveedor, fase, mensaje):
    _conectar[proveedor] = {"fase": fase, "mensaje": mensaje, "t": time.time()}


def estado_conexion(proveedor):
    d = dict(_conectar.get(proveedor) or {"fase": "nada", "mensaje": ""})
    d["sesiones"] = estado_sesiones()
    return d


def _ssl():
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _preparar_node():
    exe, npm = _node_propio()
    if exe:
        return exe, npm
    clave = _clave_plataforma()
    if clave not in _NODE:
        raise ErrorIA("Este ordenador no es compatible con la conexión automática. El modo Gratis funciona igual.")
    nombre, sha = _NODE[clave]
    import hashlib
    import tarfile
    import urllib.request
    import zipfile
    os.makedirs(MOTOR, exist_ok=True)
    tmp = os.path.join(MOTOR, "node-descarga")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    archivo = os.path.join(tmp, nombre)
    try:
        h = hashlib.sha256()
        req = urllib.request.Request(f"https://nodejs.org/dist/{_NODE_V}/{nombre}",
                                     headers={"User-Agent": "fabrica-clips-gta6"})
        with urllib.request.urlopen(req, timeout=60, context=_ssl()) as r, open(archivo, "wb") as f:
            while True:
                trozo = r.read(1 << 20)
                if not trozo:
                    break
                f.write(trozo)
                h.update(trozo)
        if h.hexdigest() != sha:
            raise ValueError("descarga incompleta")
        if nombre.endswith(".zip"):
            with zipfile.ZipFile(archivo) as z:
                z.extractall(tmp)
        else:
            with tarfile.open(archivo) as t:
                try:
                    t.extractall(tmp, filter="tar")
                except TypeError:
                    t.extractall(tmp)
        carpeta = os.path.join(tmp, nombre.replace(".tar.gz", "").replace(".zip", ""))
        destino = os.path.join(MOTOR, "node")
        shutil.rmtree(destino, ignore_errors=True)
        os.replace(carpeta, destino)
    except ErrorIA:
        raise
    except Exception:
        raise ErrorIA("No he podido descargar lo necesario (¿hay internet?). Comprueba tu conexión y vuelve a pulsar Conectar.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    exe, npm = _node_propio()
    if not exe:
        raise ErrorIA("No he podido preparar la conexión. Vuelve a pulsar Conectar.")
    return exe, npm


def _instalar_app_ia(proveedor):
    pkg = _PAQUETES[proveedor][0]
    exe, npm = _preparar_node()
    carpeta = os.path.join(MOTOR, "ia", proveedor)
    os.makedirs(carpeta, exist_ok=True)
    try:
        p = subprocess.run([exe, npm, "install", "--prefix", carpeta, "--no-audit", "--no-fund",
                            "--loglevel=error", "--update-notifier=false", pkg + "@latest"],
                           **_kw(900, cwd=carpeta))
    except subprocess.TimeoutExpired:
        raise ErrorIA("La preparación ha tardado demasiado. Comprueba tu conexión y vuelve a pulsar Conectar.")
    if p.returncode != 0 or not _comando(proveedor):
        sys.stderr.write(f"[fabrica] instalación de {pkg} falló: {_texto_cli(p)[-800:]}\n")
        raise ErrorIA("No he podido terminar de prepararla (¿hay internet?). Vuelve a pulsar Conectar.")


def _lanzar_login(proveedor, cmd):
    """Abre el inicio de sesión oficial en el navegador. Devuelve el proceso (sigue vivo hasta que entras)."""
    kw = dict(stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_entorno(),
              cwd=tempfile.mkdtemp(prefix="fabrica-login-"))
    if _CREATE_NO_WINDOW:
        kw["creationflags"] = _CREATE_NO_WINDOW
    if proveedor == "claude_cli":
        return subprocess.Popen(cmd + ["auth", "login", "--claudeai"], **kw)
    if proveedor == "codex_cli":
        return subprocess.Popen(cmd + ["login"], **kw)
    # Gemini: se elige «Iniciar sesión con Google» y se lanza una pregunta mínima, que abre el navegador
    casa = os.path.expanduser("~")
    ajustes = os.path.join(casa, ".gemini", "settings.json")
    try:
        os.makedirs(os.path.dirname(ajustes), exist_ok=True)
        try:
            with open(ajustes, "r", encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        auth = d.setdefault("security", {}).setdefault("auth", {})
        if not auth.get("selectedType"):
            auth["selectedType"] = "oauth-personal"
            with open(ajustes, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=2)
    except OSError:
        pass
    proc = subprocess.Popen(cmd + ["-p", "Responde solo con la palabra OK."], **kw)
    try:
        proc.stdin.write(b"Y\n")   # «¿Abrir la página de inicio de sesión en el navegador?» -> sí
        proc.stdin.close()
    except OSError:
        pass
    return proc


def _hilo_conectar(proveedor):
    info = _CLI[proveedor]
    nom = info["nombre"]
    proc = None
    try:
        cmd = _comando(proveedor)
        if not cmd:
            _fase(proveedor, "instalando", f"Preparando {nom} en tu ordenador (solo la primera vez; puede tardar unos minutos)…")
            _instalar_app_ia(proveedor)
            cmd = _comando(proveedor)
        _cache_estado["t"] = 0.0
        if _hay_sesion(proveedor, cmd) is not True:
            _fase(proveedor, "login", f"Te he abierto {nom} en el navegador. Entra con tu cuenta y vuelve aquí: "
                                      f"esto se completa solo.")
            proc = _lanzar_login(proveedor, cmd)
            fin = time.time() + 600
            while time.time() < fin:
                time.sleep(3)
                if _hay_sesion(proveedor, cmd) is True:
                    break
                if proc.poll() is not None:
                    # El inicio de sesión ha terminado: si salió bien, la prueba de abajo lo confirma
                    if proc.returncode == 0:
                        break
                    raise ErrorIA(f"No se ha completado el inicio de sesión en {nom}. Vuelve a pulsar «Conectar {nom}».")
            else:
                raise ErrorIA(f"No se ha completado el inicio de sesión en {nom}. Vuelve a pulsar «Conectar {nom}».")
        _fase(proveedor, "probando", f"Comprobando {nom}…")
        probar_conexion(proveedor)
        _fase(proveedor, "lista", f"{nom} conectada ✓")
    except ErrorIA as e:
        _fase(proveedor, "error", str(e))
    except Exception as e:
        sys.stderr.write(f"[fabrica] conectar {proveedor}: {e!r}\n")
        _fase(proveedor, "error", f"{nom} no ha podido conectarse ahora mismo. Vuelve a pulsar «Conectar {nom}».")
    finally:
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
        _cache_estado["t"] = 0.0


def conectar(proveedor):
    """Arranca (o sigue) la conexión de esa IA en segundo plano. La interfaz pregunta su estado cada 2 s."""
    if proveedor not in PROVEEDORES_CLI:
        raise ErrorIA("Elige Gratis, Claude, ChatGPT o Gemini en Ajustes.")
    with _conectar_lock:
        actual = _conectar.get(proveedor) or {}
        if actual.get("fase") in ("instalando", "login", "probando"):
            return estado_conexion(proveedor)
        _fase(proveedor, "empezando", "Conectando…")
        threading.Thread(target=_hilo_conectar, args=(proveedor,), daemon=True).start()
    return estado_conexion(proveedor)


def motivo_corto(e):
    """Motivo breve y sin jerga para el aviso «X no respondió (…)»."""
    t = str(e or "").lower()
    if "no está preparada" in t or "no está instalado" in t:
        return "aún no está conectada en Ajustes"
    if "falta entrar" in t:
        return "falta entrar con tu cuenta en Ajustes"
    if "iniciar sesión" in t or "inicia sesión" in t:
        return "falta iniciar sesión en Ajustes"
    if "tardó demasiado" in t:
        return "tardó demasiado"
    if getattr(e, "accion", "") == "saldo":
        return "su cuenta se ha quedado sin saldo: recárgala o deja el modo Gratis"
    if getattr(e, "accion", "") == "cuota":
        return "su cuenta ha llegado al límite de uso: espera unas horas o amplía el plan"
    if isinstance(e, ErrorIA):
        return "no ha podido responder ahora mismo"
    return "su respuesta no se pudo leer"


def _extraer_json(texto):
    texto = texto.strip()
    texto = re.sub(r"^```(?:json)?|```$", "", texto, flags=re.M).strip()
    i, j = texto.find("["), texto.rfind("]")
    if i == -1 or j == -1:
        raise ErrorIA("La IA no devolvió una respuesta válida")
    return json.loads(texto[i:j + 1])


SISTEMA = """Eres un editor experto en clips virales de streams de videojuegos (GTA 6) para TikTok, YouTube Shorts e Instagram Reels.
Tu trabajo: de una lista de momentos candidatos de un directo, elegir los mejores para clips verticales que funcionen SIN CONTEXTO
(alguien que no conoce el stream tiene que entender qué pasa y reaccionar), y escribir un gancho brutal para cada uno.
Prioriza: reacciones fuertes (gritos, risas, sustos), algo inesperado, fails épicos, momentos graciosos o polémicos, frases memorables.
Penaliza: conversaciones lentas, momentos que dependen de algo de antes, partes sin acción, menús, pantallas de carga, publicidad.
Devuelve SOLO un array JSON válido, sin texto adicional."""


def construir_prompt(candidatos, n, meta, idioma):
    lang = "español de España" if idioma == "es" else "inglés (EE. UU.)"
    lineas = []
    for c in candidatos:
        lineas.append(json.dumps({
            "candidato": c["idx"],
            "inicio_seg": round(c["inicio"], 1),
            "fin_seg": round(c["fin"], 1),
            "intensidad_audio": round(c["audio"], 2),
            "señales": c["motivos"],
            "transcripcion": (c.get("texto") or "(sin transcripción)")[:700],
        }, ensure_ascii=False))
    canal = (meta.get("canal") or "").strip()
    credito = (f'+ crédito "🎥 {canal}" ' if canal else "(sin línea de crédito: es un vídeo propio) ")
    return f"""Stream: "{meta.get('titulo','')}"{(' de ' + canal) if canal else ''}.
Candidatos ({len(candidatos)}):
{chr(10).join(lineas)}

Criterios virales (aprendidos de clips reales que ya han funcionado):
- Prioriza momentos con reacción fuerte del streamer (grito, risa, susto, enfado) Y algo visual que se entienda sin sonido en los 3 primeros segundos (animal raro, persecución, choque, robo, NPC loco, policía).
- Descarta charla tranquila, menús, pantallas de carga, anuncios de la radio del juego y momentos que necesiten contexto.
- El gancho nombra lo concreto que se ve o al streamer («WAS THAT A HAMMERHEAD SHARK?!», «KAI GOT ROBBED BY AN NPC»), nunca algo genérico («THIS IS CRAZY»). 3-7 palabras, una pregunta o una frase con tensión.
- Empieza el clip justo antes de la acción (sin segundos muertos) y córtalo justo después del remate.

Elige los {n} mejores. Para cada uno devuelve un objeto con:
- "candidato": número del candidato
- "puntuacion": 0-100 (potencial viral)
- "se_entiende_sin_contexto": true/false
- "ajuste_inicio": segundos a sumar al inicio (entre -8 y 8) para empezar justo antes de la acción
- "ajuste_fin": segundos a sumar al final (entre -8 y 8) para cortar justo después del remate
- "hook": gancho en MAYÚSCULAS en {lang}, máximo 7 palabras, SIN emojis (se pinta en el vídeo y los emojis no salen)
- "titulo": título corto del clip en {lang} (máx. 80 caracteres)
- "caption": texto del post en {lang} (1-2 frases {credito}+ 4-6 hashtags incluyendo #gta6)
- "motivo": por qué funciona, en español, 1 frase
Ordena de mejor a peor."""


def elegir_con_ia(proveedor, clave, modelo, candidatos, n, meta, idioma):
    txt = llamar_ia(proveedor, clave, modelo, SISTEMA, construir_prompt(candidatos, n, meta, idioma))
    try:
        datos = _extraer_json(txt)
    except ValueError:
        raise ErrorIA("La IA no devolvió una respuesta válida")
    if not isinstance(datos, list):
        raise ErrorIA("La IA no devolvió una respuesta válida")
    por_idx = {c["idx"]: c for c in candidatos}
    sin_canal = not (meta.get("canal") or "").strip()
    elegidos = []
    for d in datos:
        if not isinstance(d, dict):
            continue
        try:
            c = por_idx.get(int(d.get("candidato", -1)))
        except (TypeError, ValueError):
            continue
        if not c or c in [e["cand"] for e in elegidos]:
            continue
        elegidos.append({
            "cand": c,
            "puntuacion": int(max(0, min(100, float(d.get("puntuacion", 50))))),
            "ajuste_inicio": max(-8.0, min(8.0, float(d.get("ajuste_inicio", 0) or 0))),
            "ajuste_fin": max(-8.0, min(8.0, float(d.get("ajuste_fin", 0) or 0))),
            "hook": str(d.get("hook", "")).strip()[:80],
            "titulo": str(d.get("titulo", "")).strip()[:100],
            "caption": "\n".join(l for l in str(d.get("caption", "")).strip()[:2000].splitlines()
                                 if not (sin_canal and l.strip().startswith("🎥"))),
            "motivo": str(d.get("motivo", "")).strip()[:300],
            "sin_contexto": bool(d.get("se_entiende_sin_contexto", True)),
        })
        if len(elegidos) >= n:
            break
    if not elegidos:
        raise ErrorIA("La IA no eligió ningún momento válido")
    return elegidos


# ---------------- Modo gratis (picos de audio y plantillas) ----------------

TEMAS = [
    (r"\b(tiger|tigers|tigre)\b", {"es": ["¿UN TIGRE SUELTO EN GTA 6?", "{c} SE ENCONTRÓ UN TIGRE"], "en": ["WHY IS THERE A TIGER IN GTA 6?", "{c} FOUND A TIGER"]}),
    (r"\b(alligator|gator|crocodile|cocodrilo|caim[aá]n)\b", {"es": ["EL CAIMÁN NO PERDONA", "{c} CONTRA UN CAIMÁN"], "en": ["THE GATOR CAME OUT OF NOWHERE", "{c} VS A GATOR"]}),
    (r"\b(shark|tibur[oó]n)\b", {"es": ["¿ESO ERA UN TIBURÓN?", "UN TIBURÓN EN PLENA PARTIDA"], "en": ["WAS THAT A SHARK?!", "A SHARK OUT OF NOWHERE"]}),
    (r"\b(dog|dogs|perro|chop)\b", {"es": ["EL PERRO HIZO LO QUE QUISO", "NADIE ESPERABA AL PERRO"], "en": ["THE DOG HAD OTHER PLANS", "NOBODY EXPECTED THE DOG"]}),
    (r"\b(horse|horses|caballo|iguana|monkey|mono)\b", {"es": ["LOS ANIMALES DE GTA 6 ESTÁN LOCOS", "¿QUÉ HACE ESE ANIMAL AHÍ?"], "en": ["GTA 6 ANIMALS ARE UNHINGED", "WHAT IS THAT ANIMAL DOING?"]}),
    (r"\b(cops?|police|polic[ií]a|wanted|swat|sheriff|arrest|arrested|detenido)\b", {"es": ["LA POLICÍA NO LE DEJA EN PAZ", "{c} HUYENDO DE LA POLICÍA", "¿POR QUÉ LE PERSIGUE LA POLICÍA?"], "en": ["THE COPS WOULD NOT LET HIM GO", "{c} RUNNING FROM THE COPS", "WHY ARE THE COPS AFTER HIM?"]}),
    (r"\b(jail|prison|c[aá]rcel)\b", {"es": ["DE CABEZA A LA CÁRCEL", "ACABÓ ENTRE REJAS"], "en": ["STRAIGHT TO JAIL", "HE ENDED UP BEHIND BARS"]}),
    (r"\b(crash|crashed|choque|chocar|wreck|accident)\b", {"es": ["EL PEOR ACCIDENTE DE GTA 6", "ESE CHOQUE NO TIENE SENTIDO"], "en": ["THE WORST CRASH IN GTA 6", "THAT CRASH MAKES NO SENSE"]}),
    (r"\b(heli|helicopter|helic[oó]ptero|plane|jet|avi[oó]n|parachute)\b", {"es": ["ESTO SALIÓ FATAL EN EL AIRE", "{c} Y EL AVIÓN: DESASTRE"], "en": ["THIS WENT SO WRONG IN THE AIR", "{c} SHOULD NOT FLY"]}),
    (r"\b(rob|robbing|robbery|heist|bank|banco|atraco|robar|store|cashier)\b", {"es": ["EL ATRACO QUE SALIÓ MAL", "{c} INTENTA UN ATRACO"], "en": ["THE ROBBERY THAT WENT WRONG", "{c} TRIES TO ROB THE STORE"]}),
    (r"\b(money|cash|dinero|million|millones|broke)\b", {"es": ["TODO POR EL DINERO", "{c} SE QUEDÓ SIN UN DURO"], "en": ["ALL FOR THE MONEY", "{c} WENT BROKE"]}),
    (r"\b(died|dead|die|killed|kill|muerto|morir|mat[oó])\b", {"es": ["NO SE ESPERABA ESTA MUERTE", "MURIÓ DE LA FORMA MÁS TONTA"], "en": ["HE DID NOT SEE THAT DEATH COMING", "THE DUMBEST DEATH IN GTA 6"]}),
    (r"\b(npc|npcs|grandma|abuela|guy|lady|señora)\b", {"es": ["ESTE NPC SE HA PASADO", "LOS NPC DE GTA 6 ESTÁN FATAL"], "en": ["THIS NPC WENT TOO FAR", "GTA 6 NPCS ARE UNHINGED"]}),
    (r"\b(club|strip|party|fiesta|discoteca)\b", {"es": ["LA FIESTA SE DESCONTROLÓ", "{c} LA LÍA EN LA DISCOTECA"], "en": ["THE PARTY GOT OUT OF HAND", "{c} STARTED CHAOS IN THE CLUB"]}),
    (r"\b(lucia|luc[ií]a|jason)\b", {"es": ["LUCÍA Y JASON SE PASARON", "¿QUÉ HA HECHO LUCÍA?"], "en": ["LUCIA AND JASON WENT TOO FAR", "WHAT DID LUCIA JUST DO?"]}),
    (r"\b(boat|barco|lancha|jet ?ski|water|agua|swim)\b", {"es": ["ESTO EN EL AGUA FUE UNA LOCURA", "NUNCA TE FÍES DEL AGUA EN GTA 6"], "en": ["THIS ON THE WATER WAS INSANE", "NEVER TRUST THE WATER IN GTA 6"]}),
    (r"\b(car|cars|lambo|ferrari|coche|supercar)\b", {"es": ["ESE COCHE NO DURÓ NI UN MINUTO", "{c} Y SU NUEVO COCHE"], "en": ["THAT CAR DID NOT LAST A MINUTE", "{c} AND HIS NEW CAR"]}),
]
REACCIONES = {
    "grito": {"es": ["{c} PIERDE LA CABEZA", "NO SE LO PODÍA CREER", "SU REACCIÓN LO DICE TODO", "{c} GRITÓ DE VERDAD"],
              "en": ["{c} LOSES IT", "HE COULD NOT BELIEVE IT", "HIS REACTION SAYS IT ALL", "{c} SCREAMED FOR REAL"]},
    "risa": {"es": ["NO PUEDE PARAR DE REÍR", "{c} LLORANDO DE RISA", "ESTO LE MATÓ DE RISA"],
             "en": ["HE CANNOT STOP LAUGHING", "{c} IN TEARS", "THIS BROKE {c}"]},
    "general": {"es": ["{c} NO ESTABA PREPARADO", "NADIE VIO VENIR ESTO", "¿QUÉ ACABA DE PASAR?"],
                "en": ["{c} WAS NOT READY", "NOBODY SAW THIS COMING", "WHAT JUST HAPPENED?"]},
}
_GENERICOS_VIEJOS = {"THIS ONLY HAPPENS IN GTA 6", "ESTO SOLO PASA EN GTA 6", "WAIT FOR THE END", "MIRA HASTA EL FINAL"}

_FUERTES = {
    "en": ["no way", "what", "why", "bro", "oh my god", "stop", "run", "help", "crazy", "insane", "dead", "kill",
           "cops", "police", "he just", "she just", "look at", "wait", "are you serious", "get out", "let's go",
           "never", "broke", "chat", "who", "how", "yo", "nah", "dude", "please", "hell"],
    "es": ["qué", "no puede ser", "madre mía", "tío", "corre", "para", "ayuda", "policía", "increíble", "mira",
           "espera", "por qué", "cómo", "venga", "hostia", "no no", "dios", "chaval", "en serio"],
}
_RELLENO = {"and", "the", "um", "uh", "like", "so", "but", "or", "a", "to", "of", "y", "pero", "o", "de", "que", "eh", "pues", "bueno"}
_INICIO_OK = {
    "en": {"i", "i'm", "he", "she", "you", "we", "they", "bro", "what", "why", "how", "who", "no", "oh", "yo", "look",
           "wait", "stop", "get", "this", "that", "chat", "nah", "dude", "are", "is", "did", "don't", "let's", "where", "he's", "she's", "it's"},
    "es": {"qué", "que", "por", "cómo", "no", "mira", "espera", "para", "tío", "madre", "venga", "esto", "eso", "me",
           "te", "le", "dónde", "quién", "chaval", "hostia", "en", "corre", "ayuda", "dios"},
}
_FIN_MAL = {"is", "are", "was", "in", "on", "at", "my", "your", "his", "her", "the", "a", "an", "to", "of", "and",
            "with", "for", "it's", "i", "we", "you", "he", "she", "el", "la", "los", "las", "un", "una", "de", "en",
            "con", "por", "mi", "tu", "su", "y", "que", "a", "there", "so", "like", "just", "gonna", "about", "very", "really", "it", "if", "but", "or", "when", "because", "cuz", "pero", "si", "cuando", "porque"}
_ES_COMUNES = {"que", "de", "no", "la", "el", "es", "y", "en", "lo", "un", "por", "qué", "me", "una", "pero", "tío", "esto", "está"}


def idioma_texto(texto):
    ws = re.findall(r"[a-záéíóúñü]+", (texto or "").lower())
    if not ws:
        return None
    es = sum(1 for w in ws if w in _ES_COMUNES)
    return "es" if es / len(ws) > 0.12 else "en"


def gancho_cita(texto, idioma):
    """Frase real del clip (3-6 palabras) con más gancho: preguntas, exclamaciones, palabras fuertes."""
    if not texto or idioma_texto(texto) != idioma:
        return None, 0
    trozos = re.split(r"(?<=[.!?…])\s+", texto.strip())
    mejor, mejor_p = None, 0
    fuertes = _FUERTES[idioma]
    for tr in trozos:
        ws = [w for w in re.findall(r"[\w'’¿¡?!]+", tr) if w.strip("¿¡?!") and "_" not in w]
        for n in range(3, 8):
            for i in range(0, max(0, len(ws) - n) + 1):
                v = ws[i:i + n]
                frase = " ".join(v)
                limpio = frase.strip("¿¡?!").lower()
                if not 8 <= len(frase) <= 36:
                    continue
                if v[0].lower().strip("¿¡") not in _INICIO_OK[idioma] or v[-1].lower().strip("?!") in _FIN_MAL:
                    continue
                if len({w.lower().strip("¿¡?!") for w in v}) < len(v):
                    continue
                p = sum(3 for f in fuertes if re.search(r"\b" + re.escape(f) + r"\b", limpio))
                if tr.rstrip().endswith("?") and i + n == len(ws):
                    p += 3
                if tr.rstrip().endswith("!") and i + n == len(ws):
                    p += 2
                p += 1 if n in (4, 5) else 0
                if p > mejor_p:
                    mejor, mejor_p = frase, p
    if not mejor:
        return None, 0
    mejor = mejor.upper().replace("’", "'")
    if trozos and mejor.endswith(("?", "!")) is False and any(t.rstrip().endswith("?") and mejor.lower().strip() in t.lower() for t in trozos):
        mejor += "?"
    if idioma == "es" and mejor.split()[0].strip("¿").lower() in ("qué", "cómo", "dónde", "quién", "por") and not mejor.startswith("¿"):
        mejor = "¿" + mejor.rstrip("?") + "?"
    return f'"{mejor}"', mejor_p


def _hashtag(canal):
    import unicodedata
    base = unicodedata.normalize("NFKD", canal or "")
    limpio = re.sub(r"[^A-Za-z0-9]", "", base.encode("ascii", "ignore").decode()).lower()
    return ("#" + limpio) if limpio else ""


_SIEMPRE_MAYUS = {"GTA", "VI", "NPC", "NPCS", "OMG", "WTF", "UFO", "UFOS", "FBI", "CIA", "LSPD", "SWAT", "USA", "POV", "RIP", "LOL", "LMAO", "OK", "IA", "AI", "VIP", "ATM", "GPS", "DJ", "TV", "KO", "MVP", "GOAT"}


def titulo_bonito(hook, idioma, canal=""):
    """'THIS ONLY HAPPENS IN GTA 6' -> 'This Only Happens In GTA 6' (en) / 'Esto solo pasa en GTA 6' (es).
    El nombre del canal conserva su forma original (DjMaRiiO, xQc…)."""
    palabras = (hook or "").split()
    propios = {re.sub(r"[^\w]", "", t).upper(): re.sub(r"[^\w]", "", t) for t in (canal or "").split()}
    out = []
    for i, w in enumerate(palabras):
        n = re.sub(r"[^\w]", "", w).upper()
        if n and n in propios and len(n) > 2:
            out.append(w.upper().replace(n, propios[n]))
        elif n in _SIEMPRE_MAYUS or any(ch.isdigit() for ch in n):
            out.append(w.upper())
        elif idioma == "en" or i == 0 or n in ("LUCÍA", "LUCIA", "JASON", "VICE", "CITY", "LEONIDA"):
            k = next((j for j, ch in enumerate(w) if ch.isalpha()), 0)  # salta comillas, ¿, ¡…
            out.append(w[:k] + w[k:k + 1].upper() + w[k + 1:].lower())
        else:
            out.append(w.lower())
    return " ".join(out)


def nombre_corto(canal):
    """'MoistCr1TiKaL Gaming' -> 'MOISTCR1TIKAL' (para que el gancho quepa)."""
    limpio = re.sub(r"\b(gaming|games|tv|live|official|oficial|plays|yt|clips|stream|streams|channel|gtavi|gtav|gta6|gta)\b", "", canal or "", flags=re.I)
    limpio = re.sub(r"\s+", " ", limpio).strip() or (canal or "STREAMER")
    if len(limpio) > 16:
        limpio = limpio.split(" ")[0]
    return limpio.upper()


def textos_heuristicos(cand, meta, idioma, usados, indice=0):
    """Modo gratis: gancho específico del clip. Primero una frase real dicha en el clip; si no hay,
    el tema que se detecta en la transcripción (tigre, policía, atraco…); y solo al final una reacción."""
    texto_orig = cand.get("texto") or ""
    texto = texto_orig.lower()
    canal = nombre_corto(meta.get("canal"))
    con_canal = bool((meta.get("canal") or "").strip())

    def fmt(opciones):
        out = []
        for h in opciones:
            if "{c}" in h and not con_canal:
                continue
            h = h.format(c=canal)
            if len(h) <= 40 and h not in usados:
                out.append(h)
        return out

    hook = None
    cita, puntos = gancho_cita(texto_orig, idioma)
    tema = None
    for patron, hooks in TEMAS:
        if re.search(patron, texto):
            libres = fmt(hooks[idioma])
            if libres:
                tema = libres[(indice + len(texto)) % len(libres)]
                break
    # alterna cita real / tema para que la tanda no suene a plantilla
    if cita and cita not in usados and puntos >= 8 and (indice % 2 == 0 or not tema):
        hook = cita
    elif tema:
        hook = tema
    elif cita and cita not in usados and (puntos >= 8 or (puntos >= 6 and cita.rstrip('"').endswith(("?", "!")))):
        hook = cita
    if not hook:
        tipo = "risa" if "risa" in cand["motivos"] else ("grito" if "grito" in cand["motivos"] else "general")
        libres = fmt(REACCIONES[tipo][idioma] + REACCIONES["general"][idioma]) or fmt(REACCIONES["general"][idioma]) \
            or ["¿QUÉ ACABA DE PASAR?" if idioma == "es" else "WHAT JUST HAPPENED?"]
        hook = libres[indice % len(libres)]
    usados.add(hook)
    frase = titulo_bonito(hook.strip('"'), idioma, meta.get("canal") or "")
    canal_real = (meta.get("canal") or "").strip()
    credito = f"🎥 {canal_real}" if canal_real else ""
    tags = " ".join(t for t in ["#gta6", "#gtavi", _hashtag(canal_real), "#clips", "#gaming", "#shorts"] if t)
    caption = "\n".join(x for x in (frase, credito, tags) if x)
    return hook, frase[:90], caption


SEPARACION_S = 180  # en modo Gratis, clips de momentos distintos del stream (3 min de separación)


def elegir_heuristico(candidatos, n, meta, idioma):
    # Variedad: no coger 3 clips de la misma escena. Primero los mejores separados al menos
    # SEPARACION_S entre sí; si no llegan, se completa con los siguientes mejores.
    todos = sorted(candidatos, key=lambda c: c["score"], reverse=True)
    orden = []
    for c in todos:
        if len(orden) >= n:
            break
        if all(abs(float(c["inicio"]) - float(o["inicio"])) >= SEPARACION_S for o in orden):
            orden.append(c)
    for c in todos:
        if len(orden) >= n:
            break
        if c not in orden:
            orden.append(c)
    if not orden:
        return []
    maxs = max(c["score"] for c in orden) or 1
    usados = set()
    res = []
    for c in orden:
        hook, titulo, caption = textos_heuristicos(c, meta, idioma, usados, len(res))
        res.append({
            "cand": c,
            "puntuacion": int(55 + 40 * (c["score"] / maxs)),
            "ajuste_inicio": 0.0, "ajuste_fin": 0.0,
            "hook": hook, "titulo": titulo, "caption": caption,
            "motivo": "Elegido por " + ", ".join(c["motivos"]) + " (modo gratis)",
            "sin_contexto": True,
        })
    return res
