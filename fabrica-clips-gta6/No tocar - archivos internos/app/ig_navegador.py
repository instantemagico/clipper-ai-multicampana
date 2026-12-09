"""Visitas de Instagram leyendo la propia página de reels de la cuenta, como la ves tú en tu navegador.

La fábrica tiene su propia sesión de Instagram, guardada en una carpeta suya (no toca tu navegador de siempre):
  · «Conectar Instagram» abre una ventana para que entres con tu cuenta una sola vez (conectar).
  · Después, para leer, abre por un momento esa misma carpeta sin ventana (leer_reels).
Carga la pestaña de reels de la cuenta y lee:
  1) las reproducciones exactas que la propia página recibe al cargarse, y si no,
  2) el número que la cuadrícula enseña debajo de cada reel (p. ej. «96,4 M»).
Nada se escribe a mano y no se inventa ninguna petición: solo se mira lo que la página ya carga.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import threading
import time
import urllib.request


class IGSinSesion(Exception):
    """Instagram enseña la pantalla de iniciar sesión."""


class IGEspera(Exception):
    """Instagram ha pedido esperar."""


class IGNoExiste(Exception):
    """La cuenta no existe."""


class SinNavegador(Exception):
    """No hay Chrome, Edge ni Brave instalado."""


class NavegadorOcupado(Exception):
    """La carpeta de la sesión de Instagram la está usando otra ventana (p. ej. la de «Conectar Instagram»)."""


# Solo puede haber UN navegador a la vez sobre la carpeta de la sesión: lo comparten conectar() y leer_reels().
_lock_carpeta = threading.Lock()
_MARCA = "fabrica-instagram.json"       # dentro de la carpeta: apunta que ya se entró con una cuenta
_NAV = "fabrica-navegador.txt"          # dentro de la carpeta: con qué navegador se abrió (siempre el mismo)
_PID = "fabrica-navegador-pid.txt"      # dentro de la carpeta (Windows): el navegador que la tiene abierta
_SIN_VENTANA = 0x08000000               # Windows: que un programa de apoyo no abra una ventana negra


def carpeta_sesion():
    from config import DATOS
    return os.path.join(DATOS, "navegador-instagram")


def sesion_guardada(carpeta=None):
    """True si ya se hizo «Conectar Instagram» y la sesión no ha caducado (que se sepa)."""
    return os.path.isfile(os.path.join(carpeta or carpeta_sesion(), _MARCA))


def marcar_sesion(hay, carpeta=None):
    ruta = os.path.join(carpeta or carpeta_sesion(), _MARCA)
    try:
        if hay:
            os.makedirs(os.path.dirname(ruta), exist_ok=True)
            with open(ruta, "w", encoding="utf-8") as f:
                json.dump({"conectado": time.time()}, f)
        elif os.path.exists(ruta):
            os.remove(ruta)
    except OSError:
        pass


def _del_registro():
    """Windows: dónde dice el propio sistema que están Chrome, Edge y Brave (por si no están en su sitio de siempre)."""
    try:
        import winreg
    except ImportError:
        return
    for exe in ("chrome.exe", "msedge.exe", "brave.exe"):
        for raiz in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(raiz, "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\" + exe) as k:
                    v = winreg.QueryValueEx(k, "")[0]
                if v:
                    yield str(v).strip('"')
            except OSError:
                continue


def _candidatos():
    """Por orden de preferencia: Chrome, Edge, Brave (y Chromium), en cada sitio donde pueden estar instalados."""
    if sys.platform == "darwin":
        nombres = ["Google Chrome.app/Contents/MacOS/Google Chrome", "Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                   "Brave Browser.app/Contents/MacOS/Brave Browser", "Chromium.app/Contents/MacOS/Chromium"]
        for n in nombres:
            for base in ("/Applications", os.path.expanduser("~/Applications")):
                yield os.path.join(base, n)
    elif os.name == "nt":
        rutas = [r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe",
                 r"BraveSoftware\Brave-Browser\Application\brave.exe"]
        bases = []
        for var, defecto in (("PROGRAMFILES", r"C:\Program Files"), ("PROGRAMW6432", ""),
                             ("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                             ("LOCALAPPDATA", os.path.join(os.path.expanduser("~"), "AppData", "Local"))):
            base = os.environ.get(var) or defecto
            if base and base not in bases:
                bases.append(base)
        for r in rutas:
            for base in bases:
                yield os.path.join(base, r)
        yield from _del_registro()
    else:
        for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
            p = shutil.which(n)
            if p:
                yield p


def buscar_navegador(carpeta=None):
    """El navegador con el que se abre la carpeta de la sesión. Si ya se abrió con uno y sigue instalado, ese mismo:
    lo que guarda un navegador no siempre lo puede leer otro."""
    try:
        with open(os.path.join(carpeta or carpeta_sesion(), _NAV), encoding="utf-8") as f:
            p = f.read().strip()
        if p and os.path.isfile(p):
            return p
    except Exception:
        pass
    for p in _candidatos():
        if os.path.isfile(p):
            return p
    return None


def _apuntar_navegador(carpeta, exe):
    try:
        with open(os.path.join(carpeta, _NAV), "w", encoding="utf-8") as f:
            f.write(exe)
    except OSError:
        pass


class _CDP:
    def __init__(self, ws_url):
        from websockets.sync.client import connect
        # Se entra «a mano» en la conexión: vale igual con las versiones de la librería que la devuelven ya
        # abierta y con las que la devuelven por abrir.
        self._conexion = connect(ws_url, max_size=64 * 1024 * 1024, open_timeout=15)
        self.ws = self._conexion.__enter__()
        self.n = 0
        self.eventos = []
        self.respuestas = {}

    def enviar(self, metodo, params=None):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": metodo, "params": params or {}}))
        return self.n

    def _recibir(self, timeout):
        try:
            m = json.loads(self.ws.recv(timeout=timeout))
        except TimeoutError:
            return False
        if "id" in m:
            self.respuestas[m["id"]] = m
        else:
            self.eventos.append(m)
        return True

    def llamar(self, metodo, params=None, timeout=20):
        i = self.enviar(metodo, params)
        fin = time.time() + timeout
        while i not in self.respuestas and time.time() < fin:
            self._recibir(max(0.05, fin - time.time()))
        r = self.respuestas.pop(i, {})
        return r.get("result", {})

    def bombear(self, segundos):
        fin = time.time() + segundos
        while time.time() < fin:
            self._recibir(max(0.05, fin - time.time()))

    def cerrar(self):
        try:
            self.ws.close()
        except Exception:
            pass
        try:
            self._conexion.__exit__(None, None, None)
        except Exception:
            pass


def _args_base(exe, carpeta):
    """Opciones comunes a la ventana de «Conectar Instagram» y a la lectura sin ventana. Tienen que ser las MISMAS
    en las dos (sobre todo dónde se guarda la clave de la sesión) para que lo guardado al conectar se lea después."""
    args = [exe, f"--user-data-dir={carpeta}", "--remote-debugging-port=0", "--no-first-run",
            "--no-default-browser-check", "--disable-search-engine-choice-screen"]
    if sys.platform == "darwin":
        args.append("--use-mock-keychain")        # sin avisos del Llavero
    elif os.name != "nt":
        args.append("--password-store=basic")
    return args


def _pid_vivo(pid):
    if os.name == "nt":
        return True                                # en Windows os.kill(pid, 0) no pregunta: cierra el programa
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except Exception:
        return True


class _PorNumero:
    """Un navegador que no ha arrancado como hijo de la fábrica (en el Mac lo abre el sistema para que salga
    delante): se le sigue por su número de proceso."""

    def __init__(self, pid):
        self.pid = pid

    def poll(self):
        return None if _pid_vivo(self.pid) else 0

    def wait(self, timeout=None):
        fin = None if timeout is None else time.time() + timeout
        while _pid_vivo(self.pid):
            if fin is not None and time.time() >= fin:
                raise subprocess.TimeoutExpired("navegador", timeout)
            time.sleep(0.1)
        return 0

    def terminate(self):
        os.kill(self.pid, 15)

    def kill(self):
        os.kill(self.pid, 9)


def _pid_en_uso(carpeta):
    """En Mac/Linux: el número del navegador que tiene abierta la carpeta (o None). En Windows: True/None."""
    if os.name == "nt":
        ruta = os.path.join(carpeta, "lockfile")   # el navegador lo tiene cogido en exclusiva mientras está abierto
        if not os.path.exists(ruta):
            return None
        try:
            with open(ruta, "r+b"):
                return None                        # se deja abrir: nadie lo tiene cogido
        except OSError:
            return True
    ruta = os.path.join(carpeta, "SingletonLock")
    try:
        destino = os.readlink(ruta)                # «equipo-1234»
    except OSError:
        return None
    try:
        pid = int(destino.rsplit("-", 1)[1])
    except (IndexError, ValueError):
        return None
    return pid if _pid_vivo(pid) else None


def _orden_de(pid):
    """La orden completa con la que arrancó ese proceso («» si no se puede saber)."""
    if os.name == "nt":
        guion = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                 f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine")
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", guion], capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=20, creationflags=_SIN_VENTANA)
        return r.stdout.decode("utf-8", "replace")
    if os.path.exists(f"/proc/{pid}/cmdline"):
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return f.read().decode("utf-8", "replace")
    r = subprocess.run(["ps", "-ww", "-p", str(int(pid)), "-o", "command="], capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=5)
    return r.stdout.decode("utf-8", "replace")


def _es_nuestro(pid, carpeta):
    """Comprueba que ese proceso es de verdad un navegador abierto sobre nuestra carpeta (no otro programa)."""
    try:
        orden = unicodedata.normalize("NFC", _orden_de(pid))
        if "--user-data-dir" not in orden:
            return False
        carpeta = unicodedata.normalize("NFC", carpeta)
        # (si el nombre de usuario lleva acentos puede llegar cambiado: basta el final de la ruta, que es solo nuestro)
        return carpeta in orden or os.sep.join(carpeta.rstrip(os.sep).split(os.sep)[-2:]) in orden
    except Exception:
        return False


def _pid_apuntado(carpeta):
    try:
        with open(os.path.join(carpeta, _PID), encoding="utf-8") as f:
            return int(f.read().strip())
    except Exception:
        return None


def _matar(pid):
    """Cierra por las malas un navegador (y lo que cuelga de él)."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(int(pid))], capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=20, creationflags=_SIN_VENTANA)
        else:
            os.kill(pid, 15)
    except Exception:
        pass


def _leer_puerto(carpeta):
    """(puerto, dirección de control) que el navegador deja apuntados al arrancar, o (None, None)."""
    try:
        with open(os.path.join(carpeta, "DevToolsActivePort"), encoding="utf-8") as f:
            lineas = f.read().split("\n")
        puerto = int(lineas[0].strip())
        ruta = lineas[1].strip() if len(lineas) > 1 else ""
        return puerto, (f"ws://127.0.0.1:{puerto}{ruta}" if ruta else None)
    except Exception:
        return None, None


def _liberar_carpeta(carpeta, espera=8):
    """Si quedó un navegador a medias sobre la carpeta (p. ej. la fábrica se cerró de golpe), se le pide que se
    cierre y se espera. Si no hay manera, NavegadorOcupado."""
    en_uso = _pid_en_uso(carpeta)
    if en_uso:
        _, ws = _leer_puerto(carpeta)
        if ws:
            try:
                c = _CDP(ws)
                c.llamar("Browser.close", timeout=3)
                c.cerrar()
            except Exception:
                pass
        fin = time.time() + espera
        while time.time() < fin and _pid_en_uso(carpeta):
            time.sleep(0.3)
        en_uso = _pid_en_uso(carpeta)
        if en_uso is True:                         # Windows: el número lo apuntó la fábrica al abrirlo
            en_uso = _pid_apuntado(carpeta) or True
        if en_uso and en_uso is not True and _es_nuestro(en_uso, carpeta):
            _matar(en_uso)
            fin = time.time() + 5
            while time.time() < fin and _pid_en_uso(carpeta):
                time.sleep(0.3)
        if _pid_en_uso(carpeta):
            raise NavegadorOcupado()
    for nombre in ("DevToolsActivePort", _PID):   # los de la vez anterior ya no valen
        try:
            os.remove(os.path.join(carpeta, nombre))
        except OSError:
            pass


def _lanzar(args, carpeta, oculto=True):
    """Arranca el navegador y espera a que esté listo. Devuelve (proceso, puerto, dirección de control)."""
    # Se arranca SIEMPRE el programa del navegador directamente, nunca a través del sistema (el comando «open»
    # del Mac ni scripts que manden a otras apps): con Chrome/Edge/Brave ya abierto, el sistema cuela la página
    # como una pestaña del navegador de siempre, y mandar a otras apps hace que el Mac pida permisos al usuario.
    # Con su propia --user-data-dir es otro navegador aparte: Chrome solo junta en uno los que usan la MISMA
    # carpeta de usuario, así que el Chrome de siempre (que usa la suya) no recibe nada.
    kw = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}
    if os.name == "nt" and oculto:
        kw["creationflags"] = _SIN_VENTANA         # solo en la lectura sin ventana
    proc = subprocess.Popen(args, **kw)
    if os.name == "nt":
        try:
            with open(os.path.join(carpeta, _PID), "w", encoding="utf-8") as f:
                f.write(str(proc.pid))
        except OSError:
            pass
    fin = time.time() + 30
    while time.time() < fin:
        puerto, ws = _leer_puerto(carpeta)
        if puerto and ws:
            return proc, puerto, ws
        if proc.poll() is not None:
            break
        time.sleep(0.2)
    _parar(proc, espera=0)
    raise RuntimeError("el navegador no ha arrancado")


def _parar(proc, cdp=None, espera=8):
    """Cierra el navegador por las buenas (para que guarde la sesión) y, si no responde, por las malas."""
    if cdp:
        try:
            cdp.llamar("Browser.close", timeout=3)
        except Exception:
            pass
        cdp.cerrar()
    if not proc:
        return
    try:
        proc.wait(timeout=espera)
        return
    except Exception:
        pass
    try:
        if os.name == "nt":
            _matar(proc.pid)                       # en Windows, terminate() deja vivos los procesos que cuelgan de él
        else:
            proc.terminate()
        proc.wait(timeout=4)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=4)
        except Exception:
            pass


def _delante_windows(pid):
    """Windows: una ventana que abre un programa que no es el que se está usando puede salir detrás. Se sube arriba."""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        u.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
        u.GetWindow.restype = wintypes.HWND
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, wintypes.UINT]
        u.SetForegroundWindow.argtypes = [wintypes.HWND]
        tipo = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        u.EnumWindows.argtypes = [tipo, wintypes.LPARAM]
        ventanas = []

        def mirar(h, _):
            de = wintypes.DWORD(0)
            u.GetWindowThreadProcessId(h, ctypes.byref(de))
            if de.value == pid and u.IsWindowVisible(h) and not u.GetWindow(h, 4):   # ventana principal, sin dueña
                ventanas.append(h)
            return True

        fin = time.time() + 4
        while not ventanas and time.time() < fin:
            u.EnumWindows(tipo(mirar), 0)
            if not ventanas:
                time.sleep(0.3)
        for h in ventanas:
            u.SetWindowPos(h, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)   # arriba del todo…
            u.SetWindowPos(h, wintypes.HWND(-2), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)   # …sin quedarse fija
            u.SetForegroundWindow(h)
    except Exception:
        pass


def _traer_delante(cdp, proc):
    """Que la ventana de «Conectar Instagram» no se quede detrás de la fábrica."""
    try:
        r = cdp.llamar("Target.getTargets", timeout=5)
        for t in r.get("targetInfos", []):
            if t.get("type") == "page":
                cdp.llamar("Target.activateTarget", {"targetId": t["targetId"]}, timeout=5)
                break
    except Exception:
        pass
    if os.name == "nt":
        _delante_windows(proc.pid)
    # En el Mac no se hace nada más: la ventana nueva sale delante sola al arrancar el navegador, y cualquier
    # otra forma de subirla (mandar a otras apps con un script) haría que el Mac pidiera permisos al usuario.


def _galleta_sesion(cdp):
    """True si el navegador tiene guardada la sesión de Instagram. None si no ha contestado."""
    r = cdp.llamar("Storage.getCookies", timeout=10)
    if "cookies" not in r:
        return None
    return any(g.get("name") == "sessionid" and "instagram.com" in (g.get("domain") or "") and g.get("value")
               for g in r["cookies"])


URL_ENTRAR = "https://www.instagram.com/accounts/login/"


def conectar(max_segundos=600, carpeta=None, cancelar=None, visible=True, al_abrir=None):
    """«Conectar Instagram»: abre una ventana del navegador con la carpeta propia de la fábrica en la página de
    entrar de Instagram y espera a que el usuario entre con su cuenta. Cuando ve la sesión, espera 3 s, cierra la
    ventana sola y devuelve True. Devuelve False si se cierra la ventana antes o pasan max_segundos.
    cancelar: un threading.Event para pararlo desde fuera. visible=False solo se usa en pruebas."""
    carpeta = carpeta or carpeta_sesion()
    exe = buscar_navegador(carpeta)
    if not exe:
        raise SinNavegador()
    if not _lock_carpeta.acquire(timeout=120):
        raise NavegadorOcupado()
    proc = cdp = None
    try:
        os.makedirs(carpeta, exist_ok=True)
        _liberar_carpeta(carpeta)
        _apuntar_navegador(carpeta, exe)
        args = _args_base(exe, carpeta)
        if visible:
            # Ventana pequeña «de app»: sin pestañas ni barra de direcciones, con la página de entrar de
            # Instagram. Misma carpeta (_args_base) que la lectura sin ventana, para que la sesión se lea luego.
            args += [f"--app={URL_ENTRAR}", "--window-size=520,760"]
        else:
            args += ["--headless=new", URL_ENTRAR]
        proc, _, ws = _lanzar(args, carpeta, oculto=not visible)
        cdp = _CDP(ws)
        if visible:
            _traer_delante(cdp, proc)
        if al_abrir:
            al_abrir()
        fin = time.time() + max_segundos
        sin_ventana = 0
        while time.time() < fin:
            if cancelar is not None and cancelar.is_set():
                return False
            if proc.poll() is not None:
                return False                       # han cerrado la ventana
            try:
                hay = _galleta_sesion(cdp)
                if hay:
                    cdp.bombear(3)                 # un momento para que termine de guardarse todo
                    if _galleta_sesion(cdp):       # sigue ahí (Instagram no la ha rechazado): conectado
                        marcar_sesion(True, carpeta)
                        return True
                    continue
                # En el Mac, cerrar la ventana no cierra el navegador: si ya no queda ninguna, se da por cerrado
                r = cdp.llamar("Target.getTargets", timeout=10)
                if "targetInfos" in r:
                    paginas = [t for t in r["targetInfos"] if t.get("type") == "page"]
                    sin_ventana = 0 if paginas else sin_ventana + 1
                    if sin_ventana >= 3:
                        return False
                cdp.bombear(1.0)
            except Exception:
                return False                       # se ha cortado la conexión con la ventana: la han cerrado
        return False
    finally:
        _parar(proc, cdp)
        _lock_carpeta.release()


def numero_de_texto(t):
    """«96,4 M» → 96400000 · «1,2 mil» → 1200 · «12.345» → 12345 · «1.2M» → 1200000 · «5K» → 5000."""
    t = (t or "").strip().lower().replace("\xa0", " ")
    m = re.search(r"(\d[\d.,]*)\s*(mil\s*m|mm|m|k|mil|b)?\b", t)
    if not m:
        return None
    num, suf = m.group(1), (m.group(2) or "").replace(" ", "")
    mult = {"": 1, "k": 1e3, "mil": 1e3, "m": 1e6, "mm": 1e9, "milm": 1e9, "b": 1e9}[suf]
    if suf:
        num = num.replace(",", ".")
        if num.count(".") > 1:
            num = num.replace(".", "", num.count(".") - 1)
        try:
            return int(round(float(num) * mult))
        except ValueError:
            return None
    try:
        return int(re.sub(r"[.,]", "", num))
    except ValueError:
        return None


def _cuentas_de_json(o, res, duenos=None, campos=None):
    if isinstance(o, dict):
        code = o.get("code") or o.get("shortcode")
        if isinstance(code, str):
            for k in ("play_count", "ig_play_count", "view_count", "video_view_count", "video_play_count"):
                v = o.get(k)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    res[code] = max(int(v), res.get(code, 0))
                    if campos is not None:
                        campos[k] = campos.get(k, 0) + 1
                    break
            if duenos is not None:
                u = (o.get("user") or o.get("owner") or {})
                if isinstance(u, dict) and isinstance(u.get("username"), str):
                    duenos[code] = u["username"]
        for v in o.values():
            _cuentas_de_json(v, res, duenos, campos)
    elif isinstance(o, list):
        for v in o:
            _cuentas_de_json(v, res, duenos, campos)


def _json_de_cuerpo(txt):
    txt = (txt or "").strip()
    if txt.startswith("for (;;);"):
        txt = txt[9:]
    out = []
    for parte in ([txt] + txt.split("\n")):
        parte = parte.strip()
        if parte.startswith("{") or parte.startswith("["):
            try:
                out.append(json.loads(parte))
            except ValueError:
                pass
    return out


_JS_LEER = r"""(() => {
  const p = location.pathname;
  const login = p.startsWith('/accounts/login') || !!document.querySelector('input[name="password"]');
  const t = (document.body && document.body.innerText || '').slice(0, 4000);
  const reels = [...document.querySelectorAll('a[href*="/reel/"]')].map(a => {
    const m = (a.getAttribute('href') || '').match(/\/reel\/([\w-]+)/);
    return m ? [m[1], (a.innerText || '').replace(/\n/g, ' ').trim()] : null;
  }).filter(Boolean);
  const reservado = /^\/(explore|reels|direct|accounts|stories|p|reel|tv|about|legal|developer|web|challenge)\/$/;
  const zona = document.querySelector('main') || document;
  const perfiles = [...zona.querySelectorAll('a[href]')].map(a => a.getAttribute('href') || '')
    .filter(h => /^\/[\w.]+\/$/.test(h) && !reservado.test(h)).map(h => h.slice(1, -1));
  const md = (document.querySelector('meta[name="description"]') || {}).content || '';
  const mp = md.match(/([\d.,]+\s*(?:mil|k|m)?)\s*(?:publicaciones|posts)/i);
  return JSON.stringify({p, login, reels, perfiles: perfiles.slice(0, 10), publicaciones: mp ? mp[1] : null,
    alto: document.documentElement.scrollHeight, y: Math.round(window.scrollY),
    noexiste: /Esta página no está disponible|Sorry, this page isn't available/i.test(t),
    espera: /Espera unos minutos|Please wait a few minutes|Try again later|Inténtalo de nuevo más tarde/i.test(t)});
})()"""


_MAX_REELS = 600          # tope de reels por cuenta en una lectura (los más nuevos primero)
_JS_BAJAR = r"""(() => {
  const a = [...document.querySelectorAll('a[href*="/reel/"]')].pop();
  if (a) a.scrollIntoView({block: 'end'});
  window.scrollBy(0, 1500);
  window.scrollTo(0, document.documentElement.scrollHeight);
  return 1;
})()"""


def leer_reels(usuario, galletas=None, max_segundos=90, codigo=None, carpeta=None, _exigir_sesion=True):
    """Devuelve {"reels": {code: visitas}, "exactas": n_exactas, "aproximadas": n_de_cuadricula}.
    · galletas=None (lo normal): usa la sesión propia de la fábrica (la de «Conectar Instagram»), guardada en
      `carpeta`. Si ahí no hay sesión o ha caducado → IGSinSesion. Si la carpeta está ocupada → NavegadorOcupado.
    · galletas=[{name, value, domain, path, secure, httpOnly}…] (respaldo): navegador de usar y tirar al que se le
      pasa esa sesión."""
    propia = galletas is None
    if propia:
        carpeta = carpeta or carpeta_sesion()
    exe = buscar_navegador(carpeta) if propia else next((p for p in _candidatos() if os.path.isfile(p)), None)
    if not exe:
        raise SinNavegador()
    if propia:
        if not _lock_carpeta.acquire(timeout=5):
            raise NavegadorOcupado()
    else:
        carpeta = tempfile.mkdtemp(prefix="fabrica-ig-")
    proc = None
    cdp = None
    nav = None
    try:
        if propia:
            os.makedirs(carpeta, exist_ok=True)
            _liberar_carpeta(carpeta)
            _apuntar_navegador(carpeta, exe)
        args = _args_base(exe, carpeta) + ["--headless=new", "--disable-extensions", "--mute-audio",
                                           "--disable-background-networking", "--window-size=1280,2200", "about:blank"]
        proc, puerto, ws_nav = _lanzar(args, carpeta)
        if propia:
            nav = _CDP(ws_nav)
            if _exigir_sesion and _galleta_sesion(nav) is False:
                raise IGSinSesion()                # no hay sesión guardada: ni se llama a Instagram
        paginas = []
        for _ in range(30):
            try:
                paginas = json.load(urllib.request.urlopen(f"http://127.0.0.1:{puerto}/json/list", timeout=5))
                paginas = [p for p in paginas if p.get("type") == "page"]
                if paginas:
                    break
            except Exception:
                pass
            time.sleep(0.3)
        cdp = _CDP(paginas[0]["webSocketDebuggerUrl"])
        ua = cdp.llamar("Browser.getVersion").get("userAgent", "").replace("HeadlessChrome", "Chrome")
        cdp.llamar("Network.enable", {"maxTotalBufferSize": 64 * 1024 * 1024, "maxResourceBufferSize": 16 * 1024 * 1024})
        cdp.llamar("Page.enable")
        if ua:
            cdp.llamar("Network.setUserAgentOverride", {"userAgent": ua, "acceptLanguage": "es-ES,es;q=0.9"})
        caduca = time.time() + 30 * 86400
        for g in (galletas or []):
            cdp.llamar("Network.setCookie", {"name": g["name"], "value": g["value"], "domain": g.get("domain") or ".instagram.com",
                                             "path": g.get("path") or "/", "secure": bool(g.get("secure", True)),
                                             "httpOnly": bool(g.get("httpOnly", False)), "expires": caduca})
        url = f"https://www.instagram.com/{usuario}/reels/" if not codigo else f"https://www.instagram.com/reel/{codigo}/"
        cdp.llamar("Page.navigate", {"url": url})
        exactas, cuadricula, vistos_ids, estado_http, duenos, campos = {}, {}, set(), {}, {}, {}
        pasos = []
        fin = {"natural": False}

        def procesar():
            evs, cdp.eventos = cdp.eventos, []
            for e in evs:
                m, p = e.get("method"), e.get("params", {})
                if m == "Network.responseReceived":
                    u = p.get("response", {}).get("url", "")
                    if p.get("type") == "Document" and "instagram.com" in u:
                        estado_http["doc"] = p["response"].get("status")
                    if "/graphql" in u or "/api/v1/" in u or (p.get("type") == "Document" and "instagram.com" in u):
                        vistos_ids.add(p.get("requestId"))
                        if p["response"].get("status") == 429:
                            estado_http["429"] = True
                elif m == "Network.loadingFinished" and p.get("requestId") in vistos_ids:
                    r = cdp.llamar("Network.getResponseBody", {"requestId": p["requestId"]}, timeout=10)
                    cuerpo = r.get("body", "")
                    if r.get("base64Encoded"):
                        import base64
                        cuerpo = base64.b64decode(cuerpo).decode("utf-8", "replace")
                    if ('"play_count"' in cuerpo or '"view_count"' in cuerpo or '"ig_play_count"' in cuerpo
                            or (codigo and codigo in cuerpo and '"username"' in cuerpo)):
                        for j in _json_de_cuerpo(cuerpo):
                            _cuentas_de_json(j, exactas, duenos, campos)
                        # también los bloques de datos que trae la propia página
                        for bloque in re.findall(r'<script type="application/json"[^>]*>(.*?)</script>', cuerpo, re.S):
                            if "play_count" in bloque or "view_count" in bloque or (codigo and codigo in bloque):
                                for j in _json_de_cuerpo(bloque):
                                    _cuentas_de_json(j, exactas, duenos, campos)

        def leer_dom():
            r = cdp.llamar("Runtime.evaluate", {"expression": _JS_LEER, "returnByValue": True})
            try:
                return json.loads(r["result"]["value"])
            except Exception:
                return {}

        def mirar():
            info = leer_dom()
            if estado_http.get("429") or info.get("espera"):
                raise IGEspera()
            if info.get("login"):
                raise IGSinSesion()
            if nav is not None and _exigir_sesion and _galleta_sesion(nav) is False:
                raise IGSinSesion()                # Instagram ha cerrado la sesión guardada (ha caducado)
            if info.get("noexiste") or estado_http.get("doc") == 404:
                raise IGNoExiste()
            for code, txt in info.get("reels", []):
                n = numero_de_texto(txt)
                if n is not None:
                    cuadricula[code] = n
            return info

        def vistos():
            return len(set(cuadricula) | set(exactas))

        def recorrer(segundos, buscar=None):
            """Va bajando la cuadrícula sin parar (como quien hace scroll) hasta que deja de cargar reels nuevos
            durante 15 s, se llega a _MAX_REELS o se acaba el tiempo."""
            for _ in range(8):
                cdp.bombear(1.0)
                procesar()
            info = mirar()
            pasos.append(vistos())
            inicio = ultimo_nuevo = time.time()
            n_antes = vistos()
            while time.time() - inicio < segundos:
                if buscar and (buscar in exactas or buscar in cuadricula):
                    break
                if vistos() >= _MAX_REELS:
                    break
                parado = time.time() - ultimo_nuevo
                if parado > 15:
                    fin["natural"] = True         # 15 s sin reels nuevos: se ha llegado al final de la cuadrícula
                    break
                if parado > 4 and int(parado) % 4 == 0:
                    # Si tarda en cargar, se sube un poco y se vuelve a bajar (como quien insiste con el dedo)
                    cdp.llamar("Runtime.evaluate", {"expression": "window.scrollBy(0, -1200)"})
                    cdp.bombear(0.4)
                cdp.llamar("Runtime.evaluate", {"expression": _JS_BAJAR})
                cdp.bombear(0.7)
                procesar()
                info = mirar()
                if vistos() > n_antes:
                    n_antes, ultimo_nuevo = vistos(), time.time()
                    pasos.append(n_antes)
            cdp.bombear(1.0)
            procesar()
            return mirar()

        if codigo:
            info = recorrer(0, buscar=codigo)
            if not duenos.get(codigo) and info.get("perfiles"):
                duenos[codigo] = max(set(info["perfiles"]), key=info["perfiles"].count)
            if codigo not in exactas and duenos.get(codigo):
                # La página del reel no trae sus reproducciones: se miran en la cuadrícula de reels de su cuenta
                estado_http.pop("doc", None)
                cdp.llamar("Page.navigate", {"url": f"https://www.instagram.com/{duenos[codigo]}/reels/"})
                info = recorrer(90, buscar=codigo)
            v = exactas.get(codigo, cuadricula.get(codigo))
            return {"reels": {codigo: v} if v is not None else {}, "exactas": int(codigo in exactas),
                    "aproximadas": int(codigo not in exactas and v is not None), "ruta": info.get("p", ""),
                    "campos": campos}
        info = recorrer(max_segundos)
        reels = dict(cuadricula)
        reels.update(exactas)
        if cuadricula:     # solo los reels de la cuadrícula de esa cuenta (no recomendaciones)
            reels = {c: v for c, v in reels.items() if c in cuadricula}
        return {"reels": reels, "exactas": len([c for c in reels if c in exactas]),
                "aproximadas": len([c for c in reels if c not in exactas]), "ruta": info.get("p", ""),
                "campos": campos, "pasos": pasos, "completa": fin["natural"], "publicaciones": numero_de_texto(info.get("publicaciones") or ""),
                "alto": info.get("alto"), "y": info.get("y")}
    finally:
        if nav:
            if cdp:
                cdp.cerrar()
            _parar(proc, nav)
        else:
            _parar(proc, cdp)
        if propia:
            _lock_carpeta.release()                # la carpeta de la sesión propia NO se borra
        else:
            shutil.rmtree(carpeta, ignore_errors=True)
