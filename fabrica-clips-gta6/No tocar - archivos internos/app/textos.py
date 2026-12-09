"""Gancho y subtítulos virales con Pillow + overlay (universal en Mac y Windows).

Nunca usa drawtext ni libass: cada texto se pinta en un PNG transparente de
1080x1920 y FFmpeg lo superpone con «overlay», que existe en cualquier FFmpeg.

Zonas seguras de Reels / TikTok / Shorts (lienzo 1080x1920):
  - arriba: la barra de «Siguiendo / Para ti» ocupa ~0-220 px
  - abajo: usuario, descripción y música ocupan ~1560-1920 px
  - derecha: la columna de iconos (me gusta, comentarios…) ocupa x > ~950
Por eso el gancho cabe en x 80-1000 y los subtítulos en x 130-950.
"""
import os
import re
import unicodedata

ANCHO, ALTO = 1080, 1920
GANCHO_MAX_ANCHO = 900          # 90 px de margen a cada lado
GANCHO_MAX_LINEAS = 2
SUBS_MAX_ANCHO = 860            # 140-940: lejos de la columna de iconos
SUBS_LIMITE_ABAJO = 1500        # nunca dentro de la zona de la descripción
SUBS_LIMITE_ARRIBA_CENTRADO = 1100

# letras, números, puntuación, símbolos de moneda y matemáticos sencillos
_CATEGORIAS_OK = ("L", "N", "P", "Zs", "Sc", "Sm")


_CACHE_GLIFOS = {}
_FUENTE_PRUEBA = []


def _tiene_glifo(ch):
    """True si la tipografía Anton tiene ese carácter (si no, saldría un cuadradito)."""
    if ch in _CACHE_GLIFOS:
        return _CACHE_GLIFOS[ch]
    ok = True
    try:
        from PIL import Image, ImageDraw, ImageFont

        def pinta(f, c):
            im = Image.new("L", (90, 90), 0)
            ImageDraw.Draw(im).text((20, 10), c, font=f, fill=255)
            return im.tobytes()

        if not _FUENTE_PRUEBA:
            ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fuentes", "Anton-Regular.ttf")
            f = ImageFont.truetype(ruta, 40)
            _FUENTE_PRUEBA.extend([f, pinta(f, "\U0010FFFD"), pinta])
        f, nada, pinta = _FUENTE_PRUEBA
        ok = pinta(f, ch) != nada
    except Exception:
        ok = True
    _CACHE_GLIFOS[ch] = ok
    return ok


def limpiar_texto(s):
    """Quita emojis y símbolos que la tipografía no tiene (saldrían como cuadraditos)."""
    s = (s or "").replace("\\", "").replace("{", "(").replace("}", ")")
    out = []
    for ch in s:
        if ch in "\n\r\t":
            out.append(" ")
            continue
        cat = unicodedata.category(ch)
        if cat == "Zs":
            out.append(" ")
        elif cat.startswith(_CATEGORIAS_OK) and _tiene_glifo(ch):
            out.append(ch)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _palabra_sub(w):
    w = re.sub(r"[^\w'’¿?¡!\-$%€]", "", w or "", flags=re.U)
    return limpiar_texto(w.upper()).replace(" ", "")


_FIN_FRASE = re.compile(r"[.?!…,;:]$")
PAUSA_CORTE = 0.45      # una pausa así separa frases: nunca mezclamos dos en el mismo bloque
MAX_PALABRAS = 3
MAX_LETRAS = 16         # bloques cortos = letras grandes y lectura de un vistazo


def _es_censura(w):
    """YouTube tapa los tacos como «[ __ ]»: eso no se puede enseñar en pantalla."""
    return not re.search(r"[0-9A-Za-zÀ-ÿ]", w or "")


def grupos_subtitulos(palabras_clip, dur):
    """Bloques de 1-3 palabras que respetan frases y pausas, con la palabra activa marcada."""
    ws = []
    for t, w in (palabras_clip or []):
        bruto = str(w or "").strip()
        if not bruto or bruto.startswith("[") or _es_censura(bruto):
            continue
        limpio = _palabra_sub(bruto)
        if not limpio or _es_censura(limpio):
            continue
        t = float(t)
        if 0 <= t < dur:
            ws.append((t, limpio, bool(_FIN_FRASE.search(bruto))))
    ws.sort(key=lambda x: x[0])
    # quita repeticiones pegadas («NOW NOW NOW» de los subtítulos automáticos)
    sin_rep = []
    for x in ws:
        if sin_rep and sin_rep[-1][1] == x[1] and x[0] - sin_rep[-1][0] < 0.6:
            continue
        sin_rep.append(x)
    ws = sin_rep
    trozos, actual = [], []
    for i, (t, w, fin_frase) in enumerate(ws):
        if actual:
            letras = sum(len(x[1]) for x in actual) + len(w)
            pausa = t - actual[-1][0] > (PAUSA_CORTE + 0.35)
            if len(actual) >= MAX_PALABRAS or letras > MAX_LETRAS or pausa or actual[-1][2]:
                trozos.append(actual)
                actual = []
        actual.append((t, w, fin_frase))
    if actual:
        trozos.append(actual)
    grupos = []
    for gi, g in enumerate(trozos):
        sig = trozos[gi + 1][0][0] if gi + 1 < len(trozos) else dur
        fin_grupo = min(sig, g[-1][0] + 0.9, dur)
        for wi, (t, w, _) in enumerate(g):
            t_fin = g[wi + 1][0] if wi + 1 < len(g) else fin_grupo
            if t_fin - t < 0.08:
                t_fin = t + 0.08
            grupos.append({
                "inicio": max(0.0, float(t)),
                "fin": min(float(dur), float(t_fin)),
                "palabras": [x[1] for x in g],
                "activo": wi,
            })
    return grupos


def _fuente(ruta_fuente, tamano):
    from PIL import ImageFont
    if not ruta_fuente or not os.path.isfile(ruta_fuente):
        raise RuntimeError("No encuentro la tipografía de los textos de los clips. Vuelve a descargar la app.")
    return ImageFont.truetype(ruta_fuente, int(tamano))


def _ancho(draw, txt, font, stroke):
    bb = draw.textbbox((0, 0), txt, font=font, stroke_width=stroke)
    return bb[2] - bb[0]


def _partir(draw, palabras, font, stroke, max_ancho):
    """Reparte las palabras en líneas que quepan en max_ancho (None si una palabra sola no cabe)."""
    lineas, actual = [], []
    for p in palabras:
        prueba = " ".join(actual + [p])
        if _ancho(draw, prueba, font, stroke) <= max_ancho:
            actual.append(p)
            continue
        if not actual:
            return None
        lineas.append(" ".join(actual))
        actual = [p]
        if _ancho(draw, p, font, stroke) > max_ancho:
            return None
    if actual:
        lineas.append(" ".join(actual))
    return lineas


def _equilibrar(draw, lineas, font, stroke, max_ancho):
    """Evita una última línea con una sola palabra suelta si se puede repartir mejor."""
    if len(lineas) < 2:
        return lineas
    palabras = " ".join(lineas).split()
    n = len(lineas)
    mejor, peor_mejor = lineas, None
    # prueba cortes que igualen el ancho de las líneas
    import itertools
    if len(palabras) > 14:
        return lineas
    for cortes in itertools.combinations(range(1, len(palabras)), n - 1):
        trozos, prev = [], 0
        for c in list(cortes) + [len(palabras)]:
            trozos.append(" ".join(palabras[prev:c]))
            prev = c
        anchos = [_ancho(draw, t, font, stroke) for t in trozos]
        if max(anchos) > max_ancho:
            continue
        peor = max(anchos) - min(anchos)
        if peor_mejor is None or peor < peor_mejor:
            mejor, peor_mejor = trozos, peor
    return mejor


def maquetar_gancho(draw, texto, ruta_fuente, max_ancho=GANCHO_MAX_ANCHO, max_lineas=GANCHO_MAX_LINEAS):
    """Devuelve (font, stroke, lineas, alto_linea) con el tamaño más grande que cabe."""
    palabras = texto.split()
    for size in range(84, 39, -4):
        font = _fuente(ruta_fuente, size)
        stroke = 0
        lineas = _partir(draw, palabras, font, stroke, max_ancho)
        if lineas and len(lineas) <= max_lineas:
            lineas = _equilibrar(draw, lineas, font, stroke, max_ancho)
            return font, stroke, lineas, int(size * 1.08)
    # Último recurso: tamaño mínimo y se corta con «…» para que nunca se salga.
    font = _fuente(ruta_fuente, 40)
    stroke = 0
    lineas = _partir(draw, palabras, font, stroke, max_ancho) or [texto]
    lineas = lineas[:max_lineas]
    while lineas and _ancho(draw, lineas[-1] + "…", font, stroke) > max_ancho and " " in lineas[-1]:
        lineas[-1] = lineas[-1].rsplit(" ", 1)[0]
    lineas[-1] = lineas[-1] + "…"
    return font, stroke, lineas, 44


def posiciones(formato, costura=640):
    """Centro vertical del gancho y línea base de los subtítulos según el montaje."""
    if formato == "split":
        costura = int(costura or 640)
        hook_y = costura
        subs_base = min(SUBS_LIMITE_ABAJO, max(1380, costura + 330))
    else:
        hook_y = 390
        subs_base = 1350
    return hook_y, subs_base


def _pintar_gancho(draw, hook, formato, ruta_fuente, costura, bajar=0):
    texto = limpiar_texto(hook).upper()
    if not texto:
        return None
    font, stroke, lineas, alto = maquetar_gancho(draw, texto, ruta_fuente)
    hook_y, _ = posiciones(formato, costura)
    if formato == "split" and bajar:
        # v1.6 (RC2): en ESTE clip el gancho taparía la cara del streamer: se baja lo justo hacia el juego
        hook_y += int(bajar)
    total = alto * len(lineas)
    y0 = hook_y - total / 2 + alto / 2
    # nunca por encima de la barra superior de las apps
    if y0 - alto / 2 < 230:
        y0 = 230 + alto / 2
    # caja blanca con letras negras (como los clips de referencia)
    cajas = []
    medidas = [draw.textbbox((ANCHO / 2, y0 + i * alto), ln, font=font, anchor="mm") for i, ln in enumerate(lineas)]
    pad_x, pad_y = 30, 16
    x0 = min(b[0] for b in medidas) - pad_x
    x1 = max(b[2] for b in medidas) + pad_x
    yy0 = y0 - alto / 2 - pad_y + 4
    yy1 = y0 + alto * (len(lineas) - 1) + alto / 2 + pad_y - 2
    draw.rounded_rectangle((x0, yy0, x1, yy1), radius=14, fill=(255, 255, 255, 255))
    for i, ln in enumerate(lineas):
        y = y0 + i * alto
        draw.text((ANCHO / 2, y), ln, font=font, fill=(0, 0, 0, 255), anchor="mm")
        cajas.append((int(x0), int(yy0), int(x1), int(yy1)))
    return {"lineas": lineas, "cajas": cajas}


def altura_gancho_split(hook, ruta_fuente, costura, bajar=0):
    """v1.6 (D-11): (arriba, abajo) en px del recuadro blanco del gancho cuando la cámara va arriba
    (0 = borde superior del vídeo vertical). None si no hay gancho. No dibuja nada en el vídeo."""
    try:
        from PIL import Image, ImageDraw
        draw = ImageDraw.Draw(Image.new("RGBA", (ANCHO, ALTO), (0, 0, 0, 0)))
        info = _pintar_gancho(draw, hook or "", "split", ruta_fuente, costura, bajar)
    except Exception:
        return None
    if not info or not info.get("cajas"):
        return None
    return (min(c[1] for c in info["cajas"]), max(c[3] for c in info["cajas"]))


def _pintar_sub(draw, sub, formato, ruta_fuente, costura):
    pals = sub.get("palabras") or []
    if not pals:
        return None
    activo = int(sub.get("activo") or 0)
    size, gap = 124, 26
    while True:
        font = _fuente(ruta_fuente, size)
        stroke = max(6, size // 10)
        anchos = [_ancho(draw, w, font, stroke) for w in pals]
        total = sum(anchos) + gap * max(0, len(pals) - 1)
        if total <= SUBS_MAX_ANCHO or size <= 48:
            break
        size -= 4
        gap = max(12, int(size * 0.22))
    _, bottom = posiciones(formato, costura)
    x = ANCHO / 2 - total / 2
    cajas = []
    for i, w in enumerate(pals):
        color = (255, 242, 0, 255) if i == activo else (255, 255, 255, 255)
        draw.text((x, bottom), w, font=font, fill=color, stroke_width=stroke,
                  stroke_fill=(0, 0, 0, 255), anchor="ls")
        cajas.append(draw.textbbox((x, bottom), w, font=font, stroke_width=stroke, anchor="ls"))
        x += anchos[i] + gap
    return {"cajas": cajas}


def _capa_png(path, hook, formato, sub, ruta_fuente, costura=640, bajar=0):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (ANCHO, ALTO), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    info = {}
    if hook:
        info["gancho"] = _pintar_gancho(draw, hook, formato, ruta_fuente, costura, bajar)
    if sub:
        info["sub"] = _pintar_sub(draw, sub, formato, ruta_fuente, costura)
    im.save(path, "PNG")
    return info


def _esc_concat(p):
    return p.replace("'", "'\\''")


def crear_overlays(carpeta, hook, palabras_clip, dur, formato, ruta_fuente, prefijo="txt", costura=640, bajar_gancho=0):
    """Capas para overlay: gancho fijo (PNG) + pista de subtítulos (lista de PNG temporizados).

    Devuelve una lista de dicts:
      {"path": png, "siempre": True}                       -> gancho
      {"path": lista.ffconcat, "concat": True, "pngs": []} -> subtítulos en una sola entrada
    """
    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        raise RuntimeError(
            "Falta un componente para poner los textos en los clips. "
            "Cierra esta ventana y vuelve a abrir la app para que se instale solo."
        )
    capas = []
    if hook and limpiar_texto(hook):
        path = os.path.join(carpeta, f"{prefijo}_gancho.png")
        _capa_png(path, hook, formato, None, ruta_fuente, costura, bajar_gancho)
        capas.append({"path": path, "siempre": True})
    grupos = [g for g in grupos_subtitulos(palabras_clip, dur) if g["fin"] > g["inicio"]]
    if grupos:
        from PIL import Image
        vacio = os.path.join(carpeta, f"{prefijo}_sub_vacio.png")
        Image.new("RGBA", (ANCHO, ALTO), (0, 0, 0, 0)).save(vacio, "PNG")
        pngs = [vacio]
        lineas = ["ffconcat version 1.0"]
        t = 0.0
        for i, g in enumerate(grupos):
            ini, fin = max(g["inicio"], t), g["fin"]
            if fin - ini < 0.034:
                continue
            if ini - t >= 0.034:
                lineas += [f"file '{_esc_concat(os.path.basename(vacio))}'", f"duration {ini - t:.3f}"]
            p = os.path.join(carpeta, f"{prefijo}_sub{i:03d}.png")
            _capa_png(p, "", formato, g, ruta_fuente, costura)
            pngs.append(p)
            lineas += [f"file '{_esc_concat(os.path.basename(p))}'", f"duration {fin - ini:.3f}"]
            t = fin
        if dur - t > 0.034:
            lineas += [f"file '{_esc_concat(os.path.basename(vacio))}'", f"duration {dur - t:.3f}"]
        # el demuxer concat necesita repetir el último archivo para respetar su duración
        lineas.append(f"file '{_esc_concat(os.path.basename(vacio))}'")
        lista = os.path.join(carpeta, f"{prefijo}_subs.ffconcat")
        with open(lista, "w", encoding="utf-8") as f:
            f.write("\n".join(lineas) + "\n")
        capas.append({"path": lista, "concat": True, "pngs": pngs})
    return capas
