"""Arranca la Fábrica de Clips GTA 6: crea un entorno virtual local, instala dependencias y abre el navegador."""
import os
import shutil
import subprocess
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
VENV_DIR = os.path.join(AQUI, ".venv")
MOTOR = os.path.join(AQUI, ".motor")
FFMPEG_DIR = os.path.join(MOTOR, "ffmpeg")

# Herramienta de vídeo portátil (ffmpeg + ffprobe estáticos), fijada a un commit concreto y comprobada con SHA-256.
_FF_BASE = "https://github.com/zackees/ffmpeg_bins/raw/df95abcb0ce6efff710dda5ef28a2f6f1dc21493/v8.0/"
FFMPEG_ZIPS = {
    "darwin_arm64": ("darwin_arm64.zip", "b2da44a8169c4d09a97db996250690c3346f72e4795521d23d3dbb1e72421207", 42),
    "darwin": ("darwin.zip", "70fd5b21cb37b6ea97c8b584cf76b3cc6a90179831c9c269811b9716c28605fb", 53),
    "win32": ("win32.zip", "92662c2241e93fe71b3f3a01e94a0b0dc8cfad726019f96b83bc109ce44c5d0b", 72),
    "linux": ("linux.zip", "ca75b05e887c7a97676632f673031875847be83daa9794298fed9cef8cac14ad", 142),
}


def decir(msg=""):
    print(msg, flush=True)


def venv_python():
    if os.name == "nt":
        return os.path.join(VENV_DIR, "Scripts", "python.exe")
    return os.path.join(VENV_DIR, "bin", "python")


def estamos_en_venv():
    try:
        return os.path.realpath(sys.prefix) == os.path.realpath(VENV_DIR)
    except Exception:
        return False


def asegurar_venv():
    """Usa siempre un entorno virtual local (.venv) para evitar errores PEP 668 en Mac/Homebrew y Linux."""
    if estamos_en_venv():
        return
    py = venv_python()
    if os.path.isdir(VENV_DIR):
        # Si se actualizó Python del ordenador, la carpeta interna puede quedar rota: la rehacemos
        try:
            # (también si la carpeta interna se hizo con un Python más antiguo del que hace falta ahora)
            ok = os.path.exists(py) and subprocess.call(
                [py, "-c", "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
        except OSError:
            ok = False
        if not ok:
            shutil.rmtree(VENV_DIR, ignore_errors=True)
    if not os.path.exists(py):
        decir("⚙️  Preparando la fábrica (solo la primera vez)…")
        codigo = subprocess.call([sys.executable, "-m", "venv", VENV_DIR])
        if codigo != 0 or not os.path.exists(py):
            decir("⚠️  No he podido preparar la carpeta interna; lo intento de otra forma.")
            shutil.rmtree(VENV_DIR, ignore_errors=True)   # que no quede a medias para la próxima vez
            return
    # Re-ejecutar este mismo script usando el Python del entorno virtual.
    # En Windows, os.execv rompe las rutas con espacios (C:\Users\Nombre Apellido\...): usamos subprocess.
    if os.name == "nt":
        try:
            sys.exit(subprocess.call([py, os.path.abspath(__file__), *sys.argv[1:]]))
        except KeyboardInterrupt:
            sys.exit(0)
    os.execv(py, [py, os.path.abspath(__file__), *sys.argv[1:]])


def pip_instalar(obligatorio=True):
    decir("📦 Descargando las piezas de la fábrica (solo la primera vez; puede tardar unos minutos)…")
    req = os.path.join(AQUI, "requirements.txt")
    # --prefer-binary: si la última versión de una pieza no trae binario para este sistema (pasa en Mac con
    # procesador Intel y macOS 13), se usa la anterior que sí lo trae en vez de intentar compilarla (fallaría).
    cmd = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--prefer-binary",
           "--upgrade", "-r", req]
    codigo = subprocess.call(cmd)
    if codigo != 0 and not estamos_en_venv():
        # Último recurso si no hubo venv y el sistema aplica PEP 668
        codigo = subprocess.call([sys.executable, "-m", "pip", "install", "--break-system-packages", "--prefer-binary",
                                  "--upgrade", "-r", req])
    if codigo == 0 and estamos_en_venv():
        try:  # recién instalado: no hace falta comprobar actualizaciones hoy
            with open(os.path.join(VENV_DIR, ".ultima-actualizacion"), "w") as f:
                f.write("instalado")
        except OSError:
            pass
    if codigo != 0 and obligatorio:
        sys.exit(
            "\n😕 No he podido descargar las piezas de la fábrica.\n"
            "   Comprueba que tienes internet y vuelve a hacer doble clic para abrirla."
        )


def actualizar_descargador():
    """YouTube cambia a menudo y el descargador deja de funcionar si no se actualiza.
    Una vez al día, en silencio y sin bloquear: si falla (sin internet…), seguimos igual."""
    import time
    marca = os.path.join(VENV_DIR if estamos_en_venv() else AQUI, ".ultima-actualizacion")
    try:
        if time.time() - os.path.getmtime(marca) < 20 * 3600:
            return
    except OSError:
        pass
    decir("🔄 Comprobando actualizaciones (unos segundos)…")
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                        "--prefer-binary", "--upgrade", "yt-dlp[default,deno]"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        with open(marca, "w") as f:
            f.write(str(time.time()))
    except Exception:
        pass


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


def _contexto_ssl():
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def asegurar_ffmpeg():
    """La herramienta que monta los vídeos: si el ordenador no la tiene, la bajamos a .motor/ffmpeg (sin permisos)."""
    exe = ".exe" if os.name == "nt" else ""
    if os.path.isdir(FFMPEG_DIR) and FFMPEG_DIR not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = FFMPEG_DIR + os.pathsep + os.environ.get("PATH", "")
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return
    clave = _clave_plataforma()
    if clave not in FFMPEG_ZIPS:
        decir("⚠️  Este ordenador no es compatible con el montaje automático de vídeos.")
        return
    nombre, sha, mb = FFMPEG_ZIPS[clave]
    import hashlib
    import urllib.request
    import zipfile
    decir("🎬 Descargando la herramienta que monta los vídeos (solo la primera vez; puede tardar unos minutos)…")
    tmp = os.path.join(MOTOR, "ffmpeg-descarga.zip")
    os.makedirs(MOTOR, exist_ok=True)
    try:
        h = hashlib.sha256()
        req = urllib.request.Request(_FF_BASE + nombre, headers={"User-Agent": "fabrica-clips-gta6"})
        with urllib.request.urlopen(req, timeout=60, context=_contexto_ssl()) as r, open(tmp, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            hecho, ultimo = 0, -1
            while True:
                trozo = r.read(1 << 20)
                if not trozo:
                    break
                f.write(trozo)
                h.update(trozo)
                hecho += len(trozo)
                if total:
                    pct = hecho * 100 // total
                    if pct // 10 != ultimo:
                        ultimo = pct // 10
                        print(f"   {pct}%", flush=True)
        if h.hexdigest() != sha:
            raise ValueError("descarga incompleta")
        nuevo = FFMPEG_DIR + ".nuevo"
        shutil.rmtree(nuevo, ignore_errors=True)
        os.makedirs(nuevo)
        with zipfile.ZipFile(tmp) as z:
            for info in z.infolist():
                base = os.path.basename(info.filename)
                if base in ("ffmpeg" + exe, "ffprobe" + exe):
                    with z.open(info) as src, open(os.path.join(nuevo, base), "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    os.chmod(os.path.join(nuevo, base), 0o755)
        shutil.rmtree(FFMPEG_DIR, ignore_errors=True)
        os.replace(nuevo, FFMPEG_DIR)
        if FFMPEG_DIR not in os.environ.get("PATH", "").split(os.pathsep):
            os.environ["PATH"] = FFMPEG_DIR + os.pathsep + os.environ.get("PATH", "")
        decir("   ✅ Lista.")
    except Exception:
        decir("⚠️  No he podido descargar la herramienta que monta los vídeos (¿hay internet?).")
        decir("   La fábrica se abre igual; cierra esta ventana y vuelve a abrirla con internet para terminar.\n")
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(errors="replace")
        except Exception:
            pass
    if sys.version_info < (3, 11):
        sys.exit(
            "\n😕 Así no se puede abrir la fábrica.\n"
            "   Ábrela con doble clic en «Abrir fabrica (Mac)» o «Abrir fabrica (Windows)»:\n"
            "   la primera vez prepara sola todo lo que necesita."
        )
    asegurar_venv()
    try:
        import numpy  # noqa: F401
        import yt_dlp  # noqa: F401
        import PIL  # noqa: F401
        falta_lo_basico = False
    except ImportError:
        falta_lo_basico = True
    try:
        import deno  # noqa: F401  (ayuda a descargar de YouTube; si falta y no hay internet, se abre igual)
        falta_deno = False
    except ImportError:
        falta_deno = True
    try:
        import cv2  # noqa: F401  (comprueba las caras de la cámara; si falta y no hay internet, se abre igual)
        falta_cv2 = False
    except ImportError:
        falta_cv2 = True
    try:
        import websockets.sync.client  # noqa: F401  (lee las visitas de Instagram; si falta y no hay internet, se abre igual)
        falta_ws = False
    except ImportError:
        falta_ws = True
    if falta_lo_basico or falta_deno or falta_cv2 or falta_ws:
        pip_instalar(obligatorio=falta_lo_basico)
        import importlib
        importlib.invalidate_caches()
        try:
            import numpy  # noqa: F401
            import yt_dlp  # noqa: F401
            import PIL  # noqa: F401
        except ImportError:
            sys.exit(
                "\n😕 La fábrica no ha terminado de prepararse.\n"
                "   Cierra esta ventana y vuelve a hacer doble clic para abrirla."
            )

    if estamos_en_venv():
        actualizar_descargador()

    sys.path.insert(0, os.path.join(AQUI, "app"))
    try:
        import config  # noqa: F401  (añade al PATH las carpetas típicas de Homebrew, WinGet, npm…)
    except Exception:
        pass
    asegurar_ffmpeg()
    import servidor
    servidor.arrancar(int(os.environ.get("FABRICA_PUERTO", "8765")), abrir="--sin-navegador" not in sys.argv)


if __name__ == "__main__":
    main()
