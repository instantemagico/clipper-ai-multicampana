#!/bin/bash
# Fábrica de Clips GTA 6 — doble clic para abrirla en un Mac.
# La primera vez se descarga sola lo que necesita dentro de su carpeta (.motor), sin contraseñas.
cd "$(dirname "$0")" || exit 1
chmod +x "$0" 2>/dev/null || true
# Todo lo de la fábrica vive en la carpeta «No tocar - archivos internos»
if [ -f "No tocar - archivos internos/iniciar.py" ]; then cd "No tocar - archivos internos" || exit 1; fi
if [ ! -f iniciar.py ]; then
  echo
  echo "  😕 Falta la carpeta «No tocar - archivos internos» junto a este archivo."
  echo "     Vuelve a descomprimir el zip de la fábrica y abre la carpeta que sale."
  echo; echo "  Pulsa Intro para cerrar esta ventana."; read -r _; exit 1
fi
AQUI="$(pwd)"
chmod +x iniciar.py 2>/dev/null || true
export PATH="$AQUI/.motor/python/bin:$AQUI/.motor/ffmpeg:/opt/homebrew/bin:/usr/local/bin:$HOME/.deno/bin:$HOME/.local/bin:$PATH"
clear 2>/dev/null

pausa() { echo; echo "  Pulsa Intro para cerrar esta ventana."; read -r _; }

# Python portátil fijado (python-build-standalone 20261124, Python 3.12.16)
PBS="https://github.com/astral-sh/python-build-standalone/releases/download/20261124"
if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ] || [ "$(uname -m)" = "arm64" ]; then
  PY_URL="$PBS/cpython-3.12.16%2B20261124-aarch64-apple-darwin-install_only.tar.gz"
  PY_SHA="431b99a9c2cdd37ad9b06e425be0e520d2dbce0552abe454257abef592fe3634"
else
  PY_URL="$PBS/cpython-3.12.16%2B20261124-x86_64-apple-darwin-install_only.tar.gz"
  PY_SHA="ccce24cfd3f56f62561d2c9480fcc567ca3a9bac68450cd73e11aeb631befa1f"
fi

# Vale un Python de la 3.11 a la 3.15 (con menos, las piezas de la fábrica no se instalan).
sirve() { "$1" -c 'import sys, venv, ensurepip; sys.exit(0 if (3, 11) <= sys.version_info[:2] < (3, 16) else 1)' >/dev/null 2>&1; }

PY=""
if [ -x "$AQUI/.motor/python/bin/python3" ] && sirve "$AQUI/.motor/python/bin/python3"; then
  PY="$AQUI/.motor/python/bin/python3"
else
  # Ojo: /usr/bin/python3 de Apple es 3.9 y, en un Mac sin herramientas de desarrollo, abre un aviso
  # para instalarlas. No lo tocamos.
  for c in python3.13 python3.12 python3.14 python3.11 python3; do
    r="$(command -v "$c" 2>/dev/null)" || continue
    case "$r" in /usr/bin/*) continue ;; esac
    if sirve "$r"; then PY="$r"; break; fi
  done
fi

if [ -z "$PY" ]; then
  echo
  echo "  👋 ¡Hola! Preparando la fábrica (la primera vez puede tardar unos minutos)."
  echo "     No cierres esta ventana."
  echo
  rm -rf "$AQUI/.motor/python" "$AQUI/.motor/descarga"
  mkdir -p "$AQUI/.motor/descarga"
  if ! curl -fL --retry 3 --connect-timeout 20 --progress-bar -o "$AQUI/.motor/descarga/python.tar.gz" "$PY_URL"; then
    rm -rf "$AQUI/.motor/descarga"
    echo
    echo "  😕 No he podido descargar lo que necesita la fábrica."
    echo "     Comprueba que tienes internet y vuelve a hacer doble clic en «Abrir fabrica (Mac)»."
    pausa; exit 1
  fi
  SUMA="$(shasum -a 256 "$AQUI/.motor/descarga/python.tar.gz" 2>/dev/null | cut -d' ' -f1)"
  if [ -n "$SUMA" ] && [ "$SUMA" != "$PY_SHA" ]; then
    rm -rf "$AQUI/.motor/descarga"
    echo
    echo "  😕 La descarga ha llegado incompleta."
    echo "     Vuelve a hacer doble clic en «Abrir fabrica (Mac)» para intentarlo otra vez."
    pausa; exit 1
  fi
  if ! tar -xzf "$AQUI/.motor/descarga/python.tar.gz" -C "$AQUI/.motor/descarga" \
     || ! mv "$AQUI/.motor/descarga/python" "$AQUI/.motor/python"; then
    rm -rf "$AQUI/.motor/descarga" "$AQUI/.motor/python"
    echo
    echo "  😕 No he podido preparar la fábrica. ¿Queda espacio libre en el ordenador?"
    echo "     Libera algo de espacio y vuelve a hacer doble clic en «Abrir fabrica (Mac)»."
    pausa; exit 1
  fi
  rm -rf "$AQUI/.motor/descarga"
  PY="$AQUI/.motor/python/bin/python3"
fi

"$PY" iniciar.py "$@"
status=$?
# 130/143 = cierre a propósito; 0 = apagado limpio
if [ "$status" -ne 0 ] && [ "$status" -ne 130 ] && [ "$status" -ne 143 ]; then
  echo
  echo "  😕 La fábrica no ha podido arrancar. Lee el mensaje de arriba."
  echo "     Si no sabes qué hacer, vuelve a hacer doble clic en «Abrir fabrica (Mac)»."
  pausa
  exit "$status"
fi
