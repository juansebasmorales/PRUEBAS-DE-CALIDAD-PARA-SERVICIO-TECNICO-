"""
PDF de texto hecho a mano (sin Edge ni librerías): el reporte del checklist sin fotos y los informes de batería y
AIDA64 pasados a texto. Courier (ancho fijo, así las tablas quedan alineadas), A4, páginas automáticas.
"""

from __future__ import annotations

import re
import textwrap
import zlib
from html.parser import HTMLParser

ANCHO, ALTO, MARGEN = 595, 842, 40
COLORES = {"verde": (0.12, 0.56, 0.24), "rojo": (0.85, 0.19, 0.15), "gris": (0.37, 0.42, 0.48),
           "azul": (0.04, 0.37, 0.84), "negro": (0, 0, 0)}


def _esc(t: str) -> bytes:
    b = t.encode("cp1252", errors="replace")
    return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


class Documento:
    """Líneas de texto: escribir(texto, tamaño, negrita, color). Parte las líneas largas y las páginas."""

    def __init__(self):
        self.paginas: list[list[bytes]] = [[]]
        self.y = ALTO - MARGEN
        self.marcas: list[tuple[str, int, float]] = []          # marcadores del PDF: (título, hoja, y)
        self.enlaces: list[tuple[int, tuple, tuple]] = []       # (hoja, rectángulo, (hoja destino, y))
        self.imagenes: list[tuple[bytes, int, int]] = []        # (JPEG, ancho, alto)

    def nueva_pagina(self):
        self.paginas.append([])
        self.y = ALTO - MARGEN

    def _sitio(self, alto: float):
        if self.y - alto < MARGEN:
            self.nueva_pagina()
        self.y -= alto

    def marcador(self, titulo: str) -> tuple[int, float]:
        """Marca el punto actual (marcador del PDF) y lo devuelve para enlazarlo desde el índice."""
        if self.y - 40 < MARGEN:
            self.nueva_pagina()
        destino = (len(self.paginas) - 1, self.y + 4)
        self.marcas.append((titulo, *destino))
        return destino

    def barra(self, titulo: str):
        """Título de sección: franja azul con el texto en blanco."""
        self._sitio(18)
        self.paginas[-1].append(b"0.04 0.37 0.84 rg %d %.1f %d 16 re f" % (MARGEN, self.y - 4, ANCHO - 2 * MARGEN))
        self.paginas[-1].append(b"BT /F2 10 Tf 1 1 1 rg %d %.1f Td (%s) Tj ET" % (MARGEN + 5, self.y + 1,
                                                                                _esc(titulo.upper())))
        self.y -= 4

    def fila(self, campo: str, valor: str, tam: float = 8, sangria: int = 0, ancho_campo: int = 32):
        """Dos columnas: el campo (gris, recortado) y el valor (negro), que se parte con sangría colgante."""
        letra = tam * 0.6
        total = max(30, int((ANCHO - 2 * MARGEN - sangria) / letra))
        ancho_campo = min(ancho_campo, total // 2)
        campo = campo.strip()
        if len(campo) > ancho_campo - 1:   # nombre largo: completo en su renglón y el valor debajo
            for ln in textwrap.wrap(campo, total, break_long_words=True):
                self._sitio(tam * 1.3)
                self.paginas[-1].append(b"BT /F1 %.1f Tf 0.37 0.42 0.48 rg %.1f %.1f Td (%s) Tj ET" % (
                    tam, MARGEN + sangria, self.y, _esc(ln)))
            campo = ""
        partes = textwrap.wrap(valor, total - ancho_campo, break_long_words=True) or [""]
        for k, ln in enumerate(partes):
            self._sitio(tam * 1.3)
            x = MARGEN + sangria
            if k == 0:
                self.paginas[-1].append(b"BT /F1 %.1f Tf 0.37 0.42 0.48 rg %.1f %.1f Td (%s) Tj ET" % (
                    tam, x, self.y, _esc(campo)))
            self.paginas[-1].append(b"BT /F1 %.1f Tf 0 0 0 rg %.1f %.1f Td (%s) Tj ET" % (
                tam, x + ancho_campo * letra, self.y, _esc(ln)))

    def enlace(self, texto: str, numero: str, destino: tuple[int, float], tam: float = 10):
        """Renglón del índice: 'texto ........ número', con clic que lleva al destino."""
        letra = tam * 0.6
        total = int((ANCHO - 2 * MARGEN) / letra)
        puntos = "." * max(2, total - len(texto) - len(numero))
        self._sitio(tam * 1.6)
        self.paginas[-1].append(b"BT /F1 %.1f Tf 0.04 0.37 0.84 rg %d %.1f Td (%s) Tj ET" % (
            tam, MARGEN, self.y, _esc(texto + puntos + numero)))
        self.enlaces.append((len(self.paginas) - 1, (MARGEN, self.y - 3, ANCHO - MARGEN, self.y + tam), destino))

    def con_portada(self, portada: "Documento") -> "Documento":
        """Pone las hojas de 'portada' delante y corre marcadores y enlaces."""
        n = len(portada.paginas)
        self.paginas = portada.paginas + self.paginas
        self.marcas = portada.marcas + [(t, p + n, y) for t, p, y in self.marcas]
        self.enlaces = portada.enlaces + [(p + n, r, (d[0] + n, d[1])) for p, r, d in self.enlaces]
        return self

    def escribir(self, texto: str = "", tam: float = 9, negrita: bool = False, color: str = "negro",
                 sangria: int = 0):
        ancho_chars = max(20, int((ANCHO - 2 * MARGEN - sangria) / (tam * 0.6)))
        lineas = textwrap.wrap(texto, ancho_chars, replace_whitespace=False, drop_whitespace=True,
                               break_long_words=True) if texto.strip() else [""]
        r, g, b = COLORES.get(color, COLORES["negro"])
        for ln in lineas:
            alto = tam * 1.35
            if self.y - alto < MARGEN:
                self.paginas.append([])
                self.y = ALTO - MARGEN
            self.y -= alto
            fuente = b"/F2" if negrita else b"/F1"
            self.paginas[-1].append(b"BT %s %.1f Tf %.2f %.2f %.2f rg %d %.1f Td (%s) Tj ET" % (
                fuente, tam, r, g, b, MARGEN + sangria, self.y, _esc(ln)))

    def imagen(self, jpeg: bytes, titulo: str = "", alto_maximo: float = 330):
        """Una foto JPEG en color, a lo ancho de la hoja. Error si el archivo no es una imagen."""
        import io

        from PIL import Image
        with Image.open(io.BytesIO(jpeg)) as img:
            if img.format != "JPEG" or img.mode != "RGB":
                raise ValueError("La imagen no es un JPEG en color")
            w, h = img.size
        k = min((ANCHO - 2 * MARGEN) / w, alto_maximo / h)
        if self.y - h * k - 30 < MARGEN:     # el título y la foto, juntos
            self.nueva_pagina()
        if titulo:
            self.escribir(titulo, 9, True)
            self.espacio(4)
        self.y -= h * k
        self.imagenes.append((jpeg, w, h))
        self.paginas[-1].append(b"q %.2f 0 0 %.2f %d %.1f cm /Im%d Do Q" % (w * k, h * k, MARGEN, self.y, len(self.imagenes)))
        self.espacio(12)

    def espacio(self, puntos: float = 6):
        self.y -= puntos

    def guardar(self, ruta: str) -> str:
        objetos: list[bytes] = []

        def nuevo(contenido: bytes) -> int:
            objetos.append(contenido)
            return len(objetos)

        catalogo = nuevo(b"")   # se llena al final
        raiz_paginas = nuevo(b"")
        f1 = nuevo(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")
        f2 = nuevo(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold /Encoding /WinAnsiEncoding >>")
        fotos = b"".join(b"/Im%d %d 0 R " % (k, nuevo(
            b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB /BitsPerComponent 8 "
            b"/Filter /DCTDecode /Length %d >>\nstream\n%s\nendstream" % (w, h, len(b), b)))
            for k, (b, w, h) in enumerate(self.imagenes, 1))
        total = len(self.paginas)
        hojas = [nuevo(b"") for _ in range(total)]   # los números de las hojas hacen falta para enlaces y marcadores
        for n, ops in enumerate(self.paginas, 1):
            ops = ops + [b"BT /F1 7 Tf 0.5 0.5 0.5 rg %d %d Td (%s) Tj ET" % (ANCHO - MARGEN - 60, 20,
                                                                               _esc(f"Página {n} de {total}"))]
            datos = zlib.compress(b"\n".join(ops))
            cont = nuevo(b"<< /Length %d /Filter /FlateDecode >>\nstream\n%s\nendstream" % (len(datos), datos))
            anots = [nuevo(b"<< /Type /Annot /Subtype /Link /Rect [%.1f %.1f %.1f %.1f] /Border [0 0 0] "
                           b"/Dest [%d 0 R /XYZ 0 %.1f 0] >>" % (*r, hojas[min(d[0], total - 1)], d[1]))
                     for p, r, d in self.enlaces if p == n - 1]
            extra = b" /Annots [%s]" % b" ".join(b"%d 0 R" % a for a in anots) if anots else b""
            objetos[hojas[n - 1] - 1] = (b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] /Contents %d 0 R "
                                         b"/Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> /XObject << %s >> >>%s >>"
                                         % (raiz_paginas, ANCHO, ALTO, cont, f1, f2, fotos, extra))
        esquema = b""
        if self.marcas:
            raiz_marcas = nuevo(b"")
            ids = [nuevo(b"") for _ in self.marcas]
            for k, (titulo, pag, y) in enumerate(self.marcas):
                titulo_pdf = b"<FEFF" + titulo.encode("utf-16-be").hex().upper().encode() + b">"
                partes = b"/Title %s /Parent %d 0 R /Dest [%d 0 R /XYZ 0 %.1f 0]" % (
                    titulo_pdf, raiz_marcas, hojas[min(pag, total - 1)], y)
                if k:
                    partes += b" /Prev %d 0 R" % ids[k - 1]
                if k < len(ids) - 1:
                    partes += b" /Next %d 0 R" % ids[k + 1]
                objetos[ids[k] - 1] = b"<< %s >>" % partes
            objetos[raiz_marcas - 1] = b"<< /Type /Outlines /First %d 0 R /Last %d 0 R /Count %d >>" % (
                ids[0], ids[-1], len(ids))
            esquema = b" /Outlines %d 0 R /PageMode /UseOutlines" % raiz_marcas
        objetos[catalogo - 1] = b"<< /Type /Catalog /Pages %d 0 R%s >>" % (raiz_paginas, esquema)
        objetos[raiz_paginas - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
            b" ".join(b"%d 0 R" % h for h in hojas), len(hojas))
        salida = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        posiciones = []
        for i, obj in enumerate(objetos, 1):
            posiciones.append(len(salida))
            salida += b"%d 0 obj\n%s\nendobj\n" % (i, obj)
        xref = len(salida)
        salida += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
        salida += b"".join(b"%010d 00000 n \n" % p for p in posiciones)
        salida += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objetos) + 1, catalogo,
                                                                                      xref)
        with open(ruta, "wb") as fh:
            fh.write(salida)
        return ruta


# ------------------------------------------------------------------------------------------- HTML -> texto
class _ATexto(HTMLParser):
    BLOQUE = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section", "hr", "title"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lineas: list[str] = []
        self.actual: list[str] = []
        self.saltar = 0

    def _cortar(self):
        txt = re.sub(r"[ \t\r\n\xa0]+", " ", "".join(self.actual)).strip(" |")
        if txt:
            self.lineas.append(txt)
        self.actual = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.saltar += 1
        elif tag in self.BLOQUE:
            self._cortar()
        elif tag in ("td", "th") and self.actual and "".join(self.actual).strip():
            self.actual.append(" | ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            self.saltar = max(0, self.saltar - 1)
        elif tag in self.BLOQUE:
            self._cortar()

    def handle_data(self, data):
        if not self.saltar:
            self.actual.append(data)


def html_a_lineas(html: str) -> list[str]:
    p = _ATexto()
    p.feed(html)
    p.close()
    p._cortar()
    return p.lineas


# ------------------------------------------------------------------------------------------- AIDA64
# solo las secciones de hardware, en este orden (ancla de AIDA64 -> título). Lo demás (usuarios, procesos,
# programas instalados, licencias, historial del navegador, registros...) es del cliente y no se manda.
SECCIONES_AIDA = [
    ("summary", "Resumen general (Summary)"),
    ("dmi", "Fabricante, modelo y serie (DMI)"),
    ("cpu", "Procesador (CPU)"),
    ("motherboard", "Placa base (Motherboard)"),
    ("memory", "Memoria (Memory)"),
    ("spd", "Módulos de memoria (SPD)"),
    ("bios", "BIOS"),
    ("power management", "Energía y batería (Power Management)"),
    ("portable computer", "Portátil (Portable Computer)"),
    ("sensor", "Sensores: temperaturas, ventiladores y voltajes (Sensor)"),
    ("windows video", "Video en Windows (Windows Video)"),
    ("gpu", "Tarjeta de video (GPU)"),
    ("monitor", "Pantalla / monitor (Monitor)"),
    ("windows audio", "Audio (Windows Audio)"),
    ("hd audio", "Audio HD (HD Audio)"),
    ("windows storage", "Almacenamiento (Windows Storage)"),
    ("physical drives", "Discos físicos (Physical Drives)"),
    ("logical drives", "Particiones (Logical Drives)"),
    ("ata", "Discos ATA (ATA)"),
    ("smart", "Salud de discos (SMART)"),
    ("pci / pnp network", "Tarjetas de red (PCI / PnP Network)"),
    ("usb devices", "Dispositivos USB (USB Devices)"),
    ("input", "Teclado, mouse y touchpad (Input)"),
    ("problemas", "Dispositivos con problemas de controlador"),   # solo el informe propio
]
# filas que no se mandan aunque estén en una sección de hardware (datos del cliente o de su red)
_FILA_PRIVADA = re.compile(r"user name|logon domain|computer name|registered (owner|organization)|product (key|id)|"
                           r"ssid|ip address|ip / subnet|gateway|dhcp|dns server|wins|domain|e-?mail|"
                           r"usuario|propietario", re.I)
# lo que va en la hoja de resumen (campo del 'Summary' de AIDA64 -> nombre en español)
_RESUMEN = [
    (r"^dmi system manufacturer$", "Fabricante"), (r"^dmi system product$", "Modelo"),
    (r"^dmi system serial number$", "Serie"), (r"^operating system$", "Sistema operativo"),
    (r"^cpu type$", "Procesador"), (r"^motherboard name$", "Placa base"),
    (r"^motherboard chipset$", "Chipset"), (r"^system memory$", "Memoria total"),
    (r"^dimm\d+:", "Módulo de memoria"), (r"^bios type$", "BIOS"),
    (r"^video adapter$", "Video"), (r"^monitor$", "Monitor"), (r"^disk drive$", "Disco"),
    (r"^optical drive$", "Unidad óptica"), (r"^smart hard disks status$", "Salud SMART"),
    (r"^network adapter$", "Red"), (r"^audio adapter$", "Audio"),
    (r"^battery status$", "Batería"), (r"^design capacity$", "Capacidad de diseño"),
    (r"^full(y)? charged capacity$", "Capacidad a carga completa"), (r"^wear level$", "Desgaste de batería"),
]
_RED_VIRTUAL = re.compile(r"virtual|bluetooth device|wan miniport|loopback|tap-|vpn", re.I)
_IP = re.compile(r"\s*\(\d{1,3}(?:\.\d{1,3}){3}\)")


class _Aida(HTMLParser):
    """Recorre el HTML de AIDA64: secciones (<A NAME>), grupos (<B>…:</B>) y filas campo / valor."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.secciones: dict[str, list[tuple]] = {}
        self.actual: list[tuple] | None = None
        self.celdas: list[list[str]] = []
        self.negrita = False
        self.saltar = 0
        self.ancla = None

    def _fila(self):
        if self.actual is not None and self.celdas:
            textos = [re.sub(r"[ \t\r\n\xa0]+", " ", "".join(c)).strip() for c in self.celdas]
            vacias = 0
            while vacias < len(textos) and not textos[vacias]:
                vacias += 1
            llenas = [t for t in textos if t]
            if len(llenas) == 1 and self.negrita_fila:
                self.actual.append(("grupo", llenas[0].rstrip(":"), vacias))
            elif len(llenas) >= 3:   # tabla de varias columnas (SMART...): todas, con '-' en las vacías
                cols = textos[vacias:]
                while cols and not cols[-1]:
                    cols.pop()
                self.actual.append(("tabla", [c or "-" for c in cols], vacias))
            elif len(llenas) == 2:
                self.actual.append(("fila", llenas[0], llenas[1], vacias))
            elif len(llenas) == 1:
                self.actual.append(("texto", llenas[0], vacias))
        self.celdas = []
        self.negrita_fila = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.saltar += 1
        elif tag == "a":
            nombre = dict(attrs).get("name")
            if nombre:
                self._fila()
                self.ancla = nombre.lower()
                self.actual = self.secciones.setdefault(self.ancla, []) if \
                    any(self.ancla == a for a, _ in SECCIONES_AIDA) else None
        elif tag == "tr":
            self._fila()
        elif tag in ("td", "th"):
            self.celdas.append([])
        elif tag == "b":
            self.negrita = True
            self.negrita_fila = True
        elif tag == "br" and self.celdas:
            self.celdas[-1].append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            self.saltar = max(0, self.saltar - 1)
        elif tag == "table":
            self._fila()
        elif tag == "b":
            self.negrita = False

    def handle_data(self, data):
        if self.saltar or not self.celdas:
            return
        if self.ancla and self.actual is not None and data.strip() and len(self.celdas) == 1 and \
                not self.celdas[0] and data.strip().lower() == self.ancla:
            return   # el título de la sección
        self.celdas[-1].append(data)

    negrita_fila = False


def leer_aida(html: str) -> dict[str, list[tuple]]:
    p = _Aida()
    p.feed(html)
    p.close()
    p._fila()
    return p.secciones


def _corto(valor: str) -> str:
    # las memorias traen 10 juegos de tiempos: en el resumen basta el primero
    return re.sub(r"(\(\d+-\d+-\d+-\d+ @ \d+ MHz\))(\s+\(\d+-\d+-\d+-\d+ @ \d+ MHz\))+", r"\1", valor)


def aida_pdf(titulo: str, html: str, ruta: str) -> str:
    """
    Informe de AIDA64 fácil de leer: hoja de resumen, índice con enlaces, cada sección de hardware con su título y
    los datos en dos columnas (campo / valor), y marcadores del PDF para saltar a cada sección.
    """
    secciones = leer_aida(html)
    cuerpo = Documento()
    # resumen
    cuerpo.marcador("Resumen del equipo")
    cuerpo.escribir("RESUMEN DEL EQUIPO", 12, True, "azul")
    cuerpo.espacio(4)
    grupos: list[list[tuple[str, str]]] = [[] for _ in _RESUMEN]   # en el orden de _RESUMEN
    vistos = set()
    for clave in ("summary", "power management", "portable computer"):
        for item in secciones.get(clave, []):
            if item[0] != "fila" or _FILA_PRIVADA.search(item[1]):
                continue
            campo, valor = item[1].strip(), item[2]
            for k, (patron, nombre) in enumerate(_RESUMEN):
                if campo == nombre or re.search(patron, campo, re.I):   # el informe propio ya trae el nombre en español
                    if nombre == "Red":
                        if _RED_VIRTUAL.search(valor):
                            break
                        valor = _IP.sub("", valor)
                    etiqueta = campo.rstrip(":") if nombre == "Módulo de memoria" else nombre
                    if (etiqueta, valor) not in vistos:
                        vistos.add((etiqueta, valor))
                        grupos[k].append((etiqueta, _corto(valor)))
                    break
    for grupo in grupos:
        for etiqueta, valor in grupo:
            cuerpo.fila(etiqueta, valor, 9)
    destinos = []
    for ancla, nombre in SECCIONES_AIDA:
        filas = [x for x in secciones.get(ancla, []) if not (x[0] == "fila" and _FILA_PRIVADA.search(x[1]))]
        if not any(x[0] in ("fila", "tabla") for x in filas):
            continue
        cuerpo.nueva_pagina() if cuerpo.y < 160 else cuerpo.espacio(14)
        destinos.append((nombre, cuerpo.marcador(nombre)))
        cuerpo.barra(nombre)
        # tablas de varias columnas (SMART): anchos por bloque de filas seguidas, para que queden alineadas
        anchos: dict[int, list[int]] = {}
        inicio = None
        for k, item in enumerate(filas + [("fin",)]):
            if item[0] == "tabla":
                inicio = k if inicio is None else inicio
                continue
            if inicio is not None:
                n = max(len(filas[j][1]) for j in range(inicio, k))
                w = [max((len(filas[j][1][c]) if c < len(filas[j][1]) else 0) for j in range(inicio, k))
                     for c in range(n)]
                w[1:2] = [min(w[1], 30)] if len(w) > 1 else []
                for j in range(inicio, k):
                    anchos[j] = w
                inicio = None
        for k, item in enumerate(filas):
            if item[0] == "tabla":
                w = anchos[k]
                celdas = [(c[:w[i] - 1] + "…") if len(c) > w[i] else c.ljust(w[i]) for i, c in enumerate(item[1])]
                linea = "  ".join(celdas).rstrip()
                cuerpo.escribir(linea, 8 if len(linea) <= 107 else 7, negrita=(item[1][0] == "ID"))
            elif item[0] == "texto" and item[1].startswith("["):
                cuerpo.espacio(3)
                cuerpo.escribir(item[1].strip("[] "), 9, True)
            elif item[0] == "grupo":
                cuerpo.espacio(3)
                cuerpo.escribir(item[1], 9, True, "azul", sangria=min(item[2], 4) * 6)
            elif item[0] == "fila":
                cuerpo.fila(item[1], item[2], 8, sangria=min(max(item[3] - 2, 0), 4) * 6)
            else:
                cuerpo.escribir(item[1], 8, color="gris", sangria=min(item[2], 4) * 6)
    if not destinos:   # no se reconoció el formato: el texto tal cual, como antes
        return informe_pdf(titulo, html, ruta)

    # portada con índice (enlaces a cada sección); se calcula cuántas hojas ocupa para numerar bien
    indice = Documento()
    indice.escribir(titulo, 14, True, "azul")
    indice.escribir("Solo datos de hardware. Las claves de producto van tapadas y no se incluyen usuarios, "
                    "programas, historial ni datos de red del cliente. Usa los marcadores del PDF o haz clic en "
                    "una sección para ir a ella; Ctrl+F busca cualquier dato.", 8, color="gris")
    indice.espacio(10)
    indice.escribir("CONTENIDO", 11, True)
    indice.espacio(4)
    hojas_indice = 1
    entradas = [("Resumen del equipo", (0, ALTO - MARGEN))] + destinos
    for nombre, (pag, _y) in entradas:
        indice.enlace(f"{nombre} ", f" {pag + 1 + hojas_indice}", (pag + hojas_indice, _y))
    if len(indice.paginas) != hojas_indice:   # índice de más de una hoja (no pasa con AIDA64)
        return informe_pdf(titulo, html, ruta)
    return cuerpo.con_portada(indice).guardar(ruta)


def informe_pdf(titulo: str, html: str, ruta: str, maximo_lineas: int = 20000) -> str:
    """Un informe HTML de otro programa (powercfg, AIDA64) pasado a PDF de texto."""
    doc = Documento()
    doc.escribir(titulo, 13, True, "azul")
    doc.espacio()
    for ln in html_a_lineas(html)[:maximo_lineas]:
        doc.escribir(ln, 8)
    return doc.guardar(ruta)


def checklist_pdf(datos: dict, ruta: str) -> str:
    """Reporte del recorrido (sin fotos): equipo, licencias, batería y cada prueba con su resultado."""
    doc = Documento()
    hw = datos.get("hardware") or {}
    doc.escribir(f"REPORTE DE PRUEBAS - ORDEN {datos.get('orden', '')}", 14, True, "azul")
    doc.escribir(f"Fecha: {datos.get('fecha', '')}    Técnico: {datos.get('tecnico', '') or '-'}    "
                 f"PRUEBAS v{datos.get('version', '')}", 8, color="gris")
    doc.espacio(8)
    equipo = [("Equipo", " ".join(x for x in (hw.get("fabricante"), hw.get("modelo")) if x)),
              ("Serie", hw.get("serial", "")), ("Procesador", hw.get("cpu", "")),
              ("Memoria RAM", hw.get("ram", "")), ("Sistema", hw.get("sistema", "")),
              ("Video", ", ".join(g.get("nombre", "") if isinstance(g, dict) else str(g) for g in hw.get("gpu") or [])),
              ("Discos", ", ".join(f"{d.get('modelo', '')} {d.get('gb', '')} GB".strip()
                                   for d in hw.get("discos") or [] if isinstance(d, dict))),
              ("Windows", datos.get("licencia_texto", "")), ("Office", datos.get("office_texto", "")),
              ("Batería", datos.get("bateria_texto", ""))]
    for k, v in equipo:
        if v:
            doc.escribir(f"{k + ':':<13}{v}", 9)
    doc.espacio(8)
    pasos = datos.get("pasos") or []
    cuenta = {e: sum(1 for p in pasos if p.get("estado") == e) for e in ("OK", "FALLA", "N/A")}
    doc.escribir(f"Resultado: {cuenta['OK']} funcionan, {cuenta['FALLA']} en falla, {cuenta['N/A']} no aplica, "
                 f"{len(pasos) - sum(cuenta.values())} pendientes", 10, True)
    doc.espacio(4)
    color = {"OK": "verde", "FALLA": "rojo", "N/A": "gris"}
    for n, p in enumerate(pasos, 1):
        estado = p.get("estado") or "PENDIENTE"
        doc.escribir(f"{n:>2}. {p.get('nombre', ''):<38} {estado}", 9, True, color.get(estado, "negro"))
        for extra in (p.get("detalle"), p.get("comentario")):
            if extra:
                doc.escribir(str(extra), 8, sangria=26)
    doc.espacio(10)
    doc.escribir("Las fotos de cada prueba están en la orden, en su prueba.", 8, color="gris")
    return doc.guardar(ruta)
