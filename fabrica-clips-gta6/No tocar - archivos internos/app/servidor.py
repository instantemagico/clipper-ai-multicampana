"""Servidor web local de la Fábrica de Clips GTA 6 (solo librería estándar de Python)."""
import json
import mimetypes
import os
import re
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ia  # noqa: E402
import ingresos  # noqa: E402
import pipeline  # noqa: E402
from config import (STATIC, TRABAJOS, ajustes_publicos, cargar_ajustes,  # noqa: E402
                    comprobar_dependencias, guardar_ajustes)

VERSION = "1.6.2"
_deps_cache = {}


class Manejador(BaseHTTPRequestHandler):
    server_version = "FabricaClipsGTA6/" + VERSION

    def log_message(self, fmt, *args):
        # v1.6 (RC2): las peticiones normales (GET / HTTP/1.1 200…) no se enseñan en la ventana del usuario;
        # solo los errores del servidor
        try:
            codigo = int(str(args[1])) if len(args) > 1 else 0
        except (TypeError, ValueError):
            codigo = 0
        if codigo and codigo < 500:
            return
        sys.stderr.write("[fábrica] " + fmt % args + "\n")

    # ---------- seguridad (v1.6, BUG N4) ----------
    # Solo atendemos peticiones hechas a esta misma app desde este ordenador.
    # Una web cualquiera abierta en el navegador (o un truco de DNS) NO puede usar la fábrica:
    # si la cabecera Host u Origin no es 127.0.0.1/localhost con nuestro puerto, respondemos 403.
    def _peticion_permitida(self):
        puerto = self.server.server_address[1]
        hosts_ok = {f"127.0.0.1:{puerto}", f"localhost:{puerto}"}
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in hosts_ok:
            return False
        if "Origin" in self.headers:
            origen = (self.headers.get("Origin") or "").strip().lower().rstrip("/")
            if origen not in {"http://" + h for h in hosts_ok}:
                return False
        return True

    def parse_request(self):
        if not super().parse_request():
            return False
        if self._peticion_permitida():
            return True
        sys.stderr.write(f"[fábrica] petición bloqueada (Host={self.headers.get('Host')!r}, "
                         f"Origin={self.headers.get('Origin')!r})\n")
        cuerpo = json.dumps({"error": "Acceso bloqueado: abre la fábrica en esta dirección: "
                             f"http://127.0.0.1:{self.server.server_address[1]}"},
                            ensure_ascii=False).encode("utf-8")
        self.close_connection = True
        self.send_response(403)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(cuerpo)
        return False

    # ---------- utilidades ----------
    def _json(self, datos, code=200):
        cuerpo = json.dumps(datos, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _cuerpo(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if not n:
            return {}
        try:
            d = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            raise ValueError("No he entendido la petición. Recarga la página e inténtalo de nuevo.")
        if not isinstance(d, dict):
            raise ValueError("No he entendido la petición. Recarga la página e inténtalo de nuevo.")
        return d

    def _archivo(self, path, descarga=None):
        if not os.path.isfile(path):
            return self._json({"error": "No encontrado"}, 404)
        tam = os.path.getsize(path)
        tipo = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if path.endswith(".js"):
            tipo = "application/javascript; charset=utf-8"
        elif path.endswith(".css"):
            tipo = "text/css; charset=utf-8"
        elif path.endswith(".html"):
            tipo = "text/html; charset=utf-8"
        rango = self.headers.get("Range")
        ini, fin = 0, tam - 1
        code = 200
        if rango:
            m = re.match(r"bytes=(\d*)-(\d*)", rango)
            if m:
                if m.group(1):
                    ini = int(m.group(1))
                    if m.group(2):
                        fin = min(int(m.group(2)), tam - 1)
                elif m.group(2):
                    ini = max(0, tam - int(m.group(2)))
                code = 206
        self.send_response(code)
        self.send_header("Content-Type", tipo)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(fin - ini + 1))
        if code == 206:
            self.send_header("Content-Range", f"bytes {ini}-{fin}/{tam}")
        if descarga:
            self.send_header("Content-Disposition", _disposicion(descarga))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(ini)
            restante = fin - ini + 1
            try:
                while restante > 0:
                    trozo = f.read(min(256 * 1024, restante))
                    if not trozo:
                        break
                    self.wfile.write(trozo)
                    restante -= len(trozo)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _binario(self, cuerpo, tipo, nombre):
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Content-Disposition", _disposicion(nombre))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.end_headers()
        self.wfile.write(cuerpo)

    # ---------- GET ----------
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        p, qs = u.path, urllib.parse.parse_qs(u.query)
        try:
            if p in ("/", "/index.html"):
                return self._archivo(os.path.join(STATIC, "index.html"))
            if p.startswith("/static/"):
                f = os.path.normpath(os.path.join(STATIC, p[len("/static/"):]))
                if not f.startswith(STATIC):
                    return self._json({"error": "ruta no válida"}, 400)
                return self._archivo(f)
            if p.startswith("/media/"):
                partes = urllib.parse.unquote(p[len("/media/"):]).split("/", 1)
                if len(partes) < 2:
                    return self._json({"error": "No encontrado"}, 404)
                f = os.path.normpath(os.path.join(TRABAJOS, partes[0], partes[1]))
                if not f.startswith(os.path.join(TRABAJOS, "")):
                    return self._json({"error": "ruta no válida"}, 400)
                descarga = None
                if "descargar" in qs:
                    descarga = qs["descargar"][0] or os.path.basename(f)
                return self._archivo(f, descarga)
            if p == "/api/ping":
                return self._json({"ok": True})   # RC6: la página comprueba que la fábrica sigue abierta
            if p == "/api/estado":
                if not _deps_cache or time.time() - _deps_cache.get("t", 0) > 60:
                    _deps_cache.update(t=time.time(), deps=comprobar_dependencias())
                aj = cargar_ajustes()
                return self._json({
                    "version": VERSION,
                    "dependencias": _deps_cache["deps"],
                    "proveedores": {k: ia.NOMBRES[k] for k in ia.PROVEEDORES_UI},
                    "sesiones": ia.estado_sesiones(forzar="forzar" in qs),
                    "idioma": aj.get("idioma_textos") or "en",
                    "duracion_clip": int(aj.get("duracion_clip") or 30),
                })
            if p == "/api/ajustes":
                return self._json(ajustes_publicos())
            if p == "/api/ia/conectar":
                prov = (qs.get("proveedor") or [""])[0]
                if prov not in ia.PROVEEDORES_CLI:
                    return self._json({"error": "Elige Claude, ChatGPT o Gemini."}, 400)
                return self._json(ia.estado_conexion(prov))
            if p == "/api/buscar":
                q = (qs.get("q") or ["GTA 6 stream"])[0]
                periodo = (qs.get("periodo") or ["hoy"])[0]
                return self._json({"resultados": pipeline.buscar_streams(q, periodo)})
            if p == "/api/trabajos":
                return self._json({"trabajos": pipeline.listar_trabajos()})
            m = re.fullmatch(r"/api/trabajos/([\w\-]+)", p)
            if m:
                est = pipeline.reparar_huerfano(pipeline.leer_estado(m.group(1)))
                for c in est.get("clips", []):
                    c.pop("palabras", None)
                return self._json(est)
            if p == "/api/ingresos":
                return self._json(ingresos.estado())
            if p == "/api/ingresos/instagram/estado":
                return self._json(ingresos.instagram_estado())
            if p == "/api/clips-aprobados":
                return self._json({"clips": pipeline.listar_clips_aprobados()})
            m = re.fullmatch(r"/api/trabajos/([\w\-]+)/aprobados\.zip", p)
            if m:
                cuerpo, nombre = pipeline.empaquetar_aprobados(m.group(1))
                return self._binario(cuerpo, "application/zip", nombre)
            return self._json({"error": "No encontrado"}, 404)
        except FileNotFoundError:
            return self._json({"error": "No encuentro eso. Puede que se haya borrado: vuelve al Historial de clips."}, 404)
        except ValueError as e:
            return self._json({"error": pipeline.mensaje_amigable(e, "esa petición")}, 400)
        except Exception as e:
            sys.stderr.write(f"[fábrica] error: {e!r}\n")
            return self._json({"error": pipeline.mensaje_amigable(e, "esa petición")}, 500)

    # ---------- POST ----------
    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        try:
            datos = self._cuerpo()
            if p == "/api/ajustes":
                guardar_ajustes(datos)
                return self._json(ajustes_publicos())
            if p == "/api/ia/conectar":
                prov = datos.get("proveedor") or ""
                try:
                    return self._json(ia.conectar(prov))
                except ia.ErrorIA as e:
                    return self._json({"fase": "error", "mensaje": str(e), "error": str(e)}, 400)
            if p in ("/api/ia/probar", "/api/probar-ia"):
                aj = cargar_ajustes()
                prov = datos.get("proveedor") or aj["proveedor"]
                if prov == "local":
                    return self._json({"ok": True, "respuesta": "El modo Gratis ya está listo"})
                if prov not in ia.PROVEEDORES_CLI:
                    return self._json({"ok": False, "error": "Elige Gratis, Claude, ChatGPT o Gemini en Ajustes."}, 400)
                try:
                    r = ia.probar_conexion(prov)
                    return self._json({"ok": True, "respuesta": r, "sesiones": ia.estado_sesiones(forzar=True)})
                except ia.ErrorIA as e:
                    return self._json({"ok": False, "error": str(e), "accion": e.accion,
                                       "sesiones": ia.estado_sesiones(forzar=True)}, 400)
                except Exception as e:
                    sys.stderr.write(f"[fábrica] error IA: {e!r}\n")
                    return self._json({"ok": False, "error": f"{ia.NOMBRES.get(prov, 'La IA')} no ha podido responder ahora mismo. Inténtalo de nuevo en un momento."}, 400)
            if p == "/api/trabajos":
                url = pipeline.normalizar_enlace((datos.get("url") or "").strip())
                err = pipeline.validar_url(url)
                if err:
                    return self._json({"error": err}, 400)
                return self._json(pipeline.crear_trabajo(url, datos.get("opciones") or {}))
            m = re.fullmatch(r"/api/trabajos/([\w\-]+)/clips/(\w+)", p)
            if m:
                tid, cid = m.groups()
                if not any(c.get("id") == cid for c in pipeline.leer_estado(tid).get("clips") or []):
                    raise FileNotFoundError(cid)

                if "estado" in datos and datos["estado"] not in ("pendiente", "aprobado", "descartado"):
                    raise ValueError("Ese estado de clip no existe.")

                def cambiar(c):
                    for k in ("estado", "caption", "titulo"):
                        if k in datos:
                            c[k] = str(datos[k] if datos[k] is not None else "")[:4000]
                est = pipeline.modificar_clip(tid, cid, cambiar)
                return self._json({"ok": True, "clip": _sin_palabras(est, cid)})
            m = re.fullmatch(r"/api/trabajos/([\w\-]+)/clips/(\w+)/rehacer", p)
            if m:
                tid, cid = m.groups()
                est = pipeline.rerender(tid, cid, (datos.get("hook") or "").strip())
                return self._json({"ok": True, "clip": _sin_palabras(est, cid)})
            m = re.fullmatch(r"/api/trabajos/([\w\-]+)/cancelar", p)
            if m:
                return self._json({"ok": True, "trabajo": pipeline.cancelar_trabajo(m.group(1))})
            m = re.fullmatch(r"/api/trabajos/([\w\-]+)/eliminar", p)
            if m:
                pipeline.eliminar_trabajo(m.group(1))
                return self._json({"ok": True})
            if p == "/api/ingresos/items":
                item = ingresos.añadir(str(datos.get("url") or "").strip())
                return self._json({"ok": True, "item": item, **ingresos.estado()})
            if p == "/api/ingresos/eliminar":
                ingresos.eliminar(datos.get("id"))
                return self._json({"ok": True, **ingresos.estado()})
            if p == "/api/ingresos/recargar":
                ingresos.recargar_todas("instagram" if datos.get("plataforma") == "instagram" else None)
                return self._json({"ok": True, **ingresos.estado()})
            if p == "/api/ingresos/instagram/conectar":
                return self._json({"ok": True, **ingresos.instagram_conectar()})
            return self._json({"error": "No encontrado"}, 404)
        except FileNotFoundError:
            return self._json({"error": "No encuentro esa tanda o ese clip. Puede que se haya borrado: vuelve al Historial de clips."}, 404)
        except ValueError as e:
            return self._json({"error": pipeline.mensaje_amigable(e, "esa petición")}, 400)
        except Exception as e:
            sys.stderr.write(f"[fábrica] error: {e!r}\n")
            return self._json({"error": pipeline.mensaje_amigable(e, "esa petición")}, 500)


def _disposicion(nombre):
    """Cabecera de descarga segura aunque el nombre lleve tildes, ñ o emojis."""
    seguro = re.sub(r"[^A-Za-z0-9._-]+", "_", nombre or "archivo").strip("_") or "archivo"
    return f"attachment; filename=\"{seguro}\"; filename*=UTF-8''{urllib.parse.quote(nombre or seguro)}"


def _sin_palabras(est, cid):
    c = next(x for x in est["clips"] if x["id"] == cid)
    c = dict(c)
    c.pop("palabras", None)
    return c


def _fabrica_ya_abierta(puerto):
    """Si ya hay una fábrica abierta (doble clic dos veces), la reutilizamos en vez de abrir otra."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/api/estado", timeout=1.5) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
        return isinstance(d, dict) and "dependencias" in d and "proveedores" in d
    except Exception:
        return False


def arrancar(puerto=8765, abrir=True):
    if _fabrica_ya_abierta(puerto):
        url = f"http://127.0.0.1:{puerto}{os.environ.get('FABRICA_ABRIR_RUTA') or ''}"
        print(f"\n  🎬 La Fábrica de Clips GTA 6 ya estaba abierta: te la enseño en {url}\n"
              "  (puedes cerrar esta ventana; la otra sigue funcionando)\n", flush=True)
        if abrir:
            import webbrowser
            webbrowser.open(url)
        return
    srv = None
    for intento in range(10):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", puerto + intento), Manejador)
            puerto = puerto + intento
            break
        except OSError:
            continue
    if not srv:
        raise SystemExit("No he podido abrir la app: hay otros programas usando su sitio en el ordenador. Reinicia el ordenador y vuelve a abrirla.")
    url = f"http://127.0.0.1:{puerto}{os.environ.get('FABRICA_ABRIR_RUTA') or ''}"
    print(f"\n  🎬 Fábrica de Clips GTA 6 lista en {url}\n  (deja esta ventana abierta; ciérrala para apagar la fábrica)\n", flush=True)
    if abrir:
        import webbrowser
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    puerto = int(os.environ.get("FABRICA_PUERTO", "8765"))
    arrancar(puerto, abrir="--sin-navegador" not in sys.argv)
