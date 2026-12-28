"""
Conexión con la página "Gestor de Órdenes de Servicio": buscar la orden del equipo, mandar los resultados,
subir el reporte PDF y las fotos de las fallas, y confirmar.

La clave tp_ nunca se escribe en registros, reportes ni mensajes de error: solo va en el cuerpo de cada petición.
"""

from __future__ import annotations

import functools
import json
import os
import re
import ssl
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import uuid

API = os.environ.get("PRUEBAS_API_URL") or \
    "https://yuapwlriaercxrbzwvum.supabase.co/functions/v1/pagos/taller/api/pruebas"
PROGRAMA = "PRUEBAS"
REINTENTOS = (30, 120, 600)          # segundos entre reintentos si no hay internet o el servidor no responde
MAX_ARCHIVOS = 10
MAX_BYTES = 15 * 1024 * 1024

# prueba del programa -> (id en la página, nombre por defecto en la página)
EQUIVALENCIAS = [
    ("teclado", "p01", "Prueba de teclado"),
    ("discos", "p02", "Prueba de disco (Hard Disk Sentinel)"),
    ("discos", "p03", "Prueba de disco (CrystalDiskInfo)"),
    ("hdtune", "p04", "Prueba de SSD (HD Tune Pro)"),
    ("temperatura", "p05", "Prueba de temperatura (HWiNFO)"),
    ("pantalla", "p06", "Prueba de pantalla (IsMyLcdOK)"),
    ("camara", "p07", "Prueba de cámara (aplicación de Windows)"),
    ("microfono", "p08", "Prueba de micrófono (AudioRecorder)"),
    ("hdmi", "p09", "Prueba de HDMI / VGA"),
    ("licencia+office", "p10", "Activación de licencias (Windows / Office)"),
    ("carga", "p11", "Carga de batería"),
    ("bateria", "p12", "Informe de batería"),
    ("red", "p13", "Prueba de cable de red"),
    ("wifi", "p14", "Verificación de WiFi (manual)"),
    ("bluetooth", "p15", "Prueba de Bluetooth"),
    ("usb", "p16", "Prueba de puertos USB"),
    ("aida", "p17", "AIDA64 (revisión de hardware)"),
    ("sonido", "p18", "Prueba de sonido (altavoces)"),
    ("jack", "p19", "Prueba de jack de audio (auriculares)"),
    ("dvd", "p20", "Prueba de unidad DVD / CD"),
    ("controladores", "p21", "Administrador de dispositivos (controladores)"),
    ("touchpad", "p22", "Prueba de touchpad"),
]
A_PAGINA = {"OK": "ok", "FALLA": "falla", "N/A": "na"}

RELLENO = re.compile(r"^(to be filled.*|default string|system serial number|not specified|none|n/?a|o\.?e\.?m\.?|"
                     r"0+|1234567890?|123456789|serial|chassis serial number|\s*)$", re.I)


@functools.lru_cache(maxsize=1)
def _contexto() -> ssl.SSLContext:
    """Se arma al conectar y no al abrir: un certificado dañado en el Windows del equipo tumbaba el programa entero.

    El Windows 7 puede no tener los certificados raíz de hoy: su compilación los lleva al lado (certificados.pem)."""
    try:
        c = ssl.create_default_context()
    except (OSError, ValueError):   # alguno está dañado (SSLError es un OSError): los demás, uno por uno
        c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)     # sigue exigiendo certificado y nombre
        for almacen in ("CA", "ROOT"):
            for cert, tipo, uso in ssl.enum_certificates(almacen):
                if tipo == "x509_asn" and (uso is True or ssl.Purpose.SERVER_AUTH.oid in uso):
                    try:
                        c.load_verify_locations(cadata=cert)
                    except (OSError, ValueError):
                        pass
    if sys.version_info < (3, 9):
        try:
            c.load_verify_locations(os.path.join(os.path.dirname(os.path.abspath(__file__)), "certificados.pem"))
        except OSError:
            pass
    return c


# ------------------------------------------------------------------------------------------- errores
class ErrorPagina(Exception):
    """codigo = HTTP (0 = sin conexión). 'reintentar' = vale la pena volver a intentar con el mismo envío."""

    def __init__(self, codigo: int, motivo: str, datos: dict | None = None):
        super().__init__(motivo)
        self.codigo, self.motivo, self.datos = codigo, motivo, datos or {}

    @property
    def reintentar(self) -> bool:
        return self.codigo in (0, 429, 500, 502, 503, 504)

    def para_tecnico(self) -> str:
        if self.codigo == -1:
            return "Ya se está enviando a la página: espera a que termine."
        if self.codigo == 401:
            return "La clave ya no sirve: pide una nueva al administrador."
        if self.codigo == 404:
            return "La orden no existe en esta empresa: vuelve a buscarla."
        if self.codigo == 409:
            return f"La página no lo aceptó: {self.motivo}"
        if self.codigo == 413:
            return "El envío es muy grande (comentarios muy largos)."
        if self.codigo == 429:
            return "Demasiadas peticiones: se reintenta en unos minutos."
        if self.codigo == 0:
            return "Sin conexión con la página: se reintentará solo."
        if self.codigo >= 500:
            return "La página no respondió: se reintentará solo."
        return f"Error de la página ({self.codigo}): {self.motivo}"


def llamar(clave: str, accion: str, **campos) -> dict:
    cuerpo = json.dumps({"v": 1, "clave": clave, "accion": accion, **campos}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(API, data=cuerpo, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": f"{PROGRAMA}"})
    try:
        with urllib.request.urlopen(req, timeout=45, context=_contexto()) as r:
            texto = r.read()
    except urllib.error.HTTPError as e:
        try:
            datos = json.loads(e.read() or b"{}")
        except ValueError:
            datos = {}
        raise ErrorPagina(e.code, str(datos.get("motivo") or datos.get("error") or e.reason), datos) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ErrorPagina(0, "Sin conexión con la página") from None
    try:
        datos = json.loads(texto or b"{}")
    except ValueError:
        raise ErrorPagina(502, "Respuesta no válida de la página") from None
    if not datos.get("ok"):
        raise ErrorPagina(200, str(datos.get("motivo") or datos.get("error") or "La página respondió sin ok"), datos)
    if isinstance(datos.get("limites"), dict):   # llega en probar, buscar y listar: el programa se ajusta solo
        LIMITES.clear()
        LIMITES.update(datos["limites"])
    return datos


LIMITES: dict = {}   # los últimos 'limites' que informó la página


def subir(url: str, ruta: str, tipo: str) -> None:
    with open(ruta, "rb") as fh:
        datos = fh.read()
    req = urllib.request.Request(url, data=datos, method="PUT", headers={"Content-Type": tipo})
    try:
        with urllib.request.urlopen(req, timeout=180, context=_contexto()) as r:
            if r.status not in (200, 201):
                raise ErrorPagina(r.status, "No se pudo subir el archivo")
    except urllib.error.HTTPError as e:
        raise ErrorPagina(e.code if e.code != 400 else 503, "No se pudo subir el archivo") from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ErrorPagina(0, "Sin conexión al subir el archivo") from None


# ------------------------------------------------------------------------------------------- orden
def serie_del_equipo(hw: dict) -> str:
    for s in (hw.get("serial", ""), hw.get("serial_producto", "")):
        s = (s or "").strip()
        if s and not RELLENO.match(s):
            return s
    return ""


def buscar(clave: str, texto: str = "", serie: str = "") -> list[dict]:
    """Por serie (automático), por número de orden ('OS-0012' / '12') o por el QR del comprobante (URL)."""
    texto = (texto or "").strip()
    if serie:
        campos = {"serie": serie}
    elif es_qr(texto):
        campos = {"codigo": texto}
    else:
        campos = {"orden": texto}
    return _con_pruebas(llamar(clave, "buscar", **campos).get("ordenes", []))


def _con_pruebas(ordenes: list[dict]) -> list[dict]:
    """Sin la fila de la visita completa (OD), que es de LEVANTAMIENTO y no tiene pruebas; quedan sus «equipo N»."""
    return [o for o in ordenes if o.get("lista") or "levantados" not in o]


def es_qr(texto: str) -> bool:
    return bool(re.match(r"^https?://", texto or "", re.I) or "?s=" in (texto or ""))


def listar(clave: str, texto: str = "", solo_pruebas: bool = False, limite: int = 50) -> list[dict]:
    """Órdenes abiertas de la empresa (primero las que están en pruebas). 'texto' filtra por número, nombre,
    marca, modelo o serie."""
    return _con_pruebas(llamar(clave, "listar", texto=(texto or "").strip(), solo_pruebas=bool(solo_pruebas),
                               limite=max(1, min(100, int(limite)))).get("ordenes", []))


def fecha_corta(valor) -> str:
    """'2026-11-13T15:05:00Z' -> '13/11/2026'."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(valor or ""))
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m else str(valor or "")


def describir(o: dict) -> str:
    eq = o.get("equipo") or {}
    partes = [o.get("orden", ""), o.get("cliente", ""),
              " ".join(x for x in (eq.get("marca"), eq.get("modelo")) if x),
              f"S/N {eq['serie']}" if eq.get("serie") else ""]
    return " · ".join(p for p in partes if p)


# ------------------------------------------------------------------------------------------- resultados
def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", t)


# palabras clave por prueba del programa, para listas de otras empresas o de torres (escritorio), donde los ids y
# nombres no son los de portátil. Se comparan sin tildes ni signos; la primera palabra que aparezca gana.
CLAVES = {
    "teclado": ("teclado", "keyboard"),
    "discos": ("sentinel", "crystal", "saluddedisco", "discoduro", "pruebadedisco", "disco", "hdd"),
    "hdtune": ("hdtune", "ssd", "velocidaddedisco"),
    "temperatura": ("temperatura", "hwinfo", "hwmonitor"),
    "pantalla": ("pantalla", "ismylcd", "display", "lcd"),
    "camara": ("camara", "webcam"),
    "microfono": ("microfono", "audiorecorder", "grabacion"),
    "hdmi": ("hdmi", "vga", "displayport", "salidadevideo", "monitor"),
    "licencia+office": ("licencia", "activacion", "windowsoffice"),
    "carga": ("cargadebateria", "cargador", "carga"),
    "bateria": ("informedebateria", "bateria"),
    "red": ("cablederede", "ethernet", "rj45", "redcableada", "puertodered", "lan"),
    "wifi": ("wifi", "inalambric", "wireless"),
    "bluetooth": ("bluetooth",),
    "usb": ("usb",),
    "aida": ("aida",),
    "sonido": ("altavoces", "parlante", "sonido", "speaker", "bocina"),
    "jack": ("jack", "auricular", "audifono", "headphone", "audiofrontal"),
    "dvd": ("dvd", "unidadoptica", "lectoracd", "quemador", "unidadcd"),
    "controladores": ("controlador", "driver", "administradordedispositivos"),
    "touchpad": ("touchpad", "mousepad", "panaltactil", "paneltactil"),
}


def _id_en_lista(lista: list[dict], pid: str, nombre: str, programa: str = "") -> str | None:
    """
    La lista de la orden manda: primero por id (si el nombre también se parece o no hay nombre), luego por nombre
    exacto (sin tildes, mayúsculas ni signos) y al final por palabras clave (listas de torres o de otras empresas).
    """
    n = _norm(nombre)
    por_id = next((x for x in lista if x.get("id") == pid), None)
    if por_id is not None:
        nom = _norm(por_id.get("nombre", ""))
        claves = CLAVES.get(programa, ())
        # en una lista de torre el p05 puede ser otra prueba: el id solo vale si el nombre no contradice
        if not nom or nom == n or not claves or any(c in nom for c in claves):
            return pid
    exacto = next((x.get("id") for x in lista if _norm(x.get("nombre", "")) == n), None)
    if exacto:
        return exacto
    for clave in CLAVES.get(programa, ()):
        for x in lista:
            if clave in _norm(x.get("nombre", "")):
                return x.get("id")
    return None


def _combinar(items: list[dict]) -> dict | None:
    """Varias pruebas del programa en una de la página (licencia de Windows + Office)."""
    hechos = [i for i in items if i.get("estado") in A_PAGINA]
    if not hechos:
        return None
    fallas = [i for i in hechos if i["estado"] == "FALLA"]
    if fallas:
        estado = "FALLA"
    elif all(i["estado"] == "N/A" for i in hechos):
        estado = "N/A"
    else:
        estado = "OK"
    detalle = " | ".join(x for x in (f"{i['nombre']}: {i.get('detalle') or i.get('comentario') or i['estado']}"
                                     for i in (fallas or hechos)) if x)
    return {"estado": estado, "detalle": detalle, "comentario": "",
            "fotos": [f for i in fallas for f in i.get("fotos", [])]}


def armar_resultados(pasos: list[dict], lista: list[dict], aida_existe: bool) -> tuple[list[dict], dict]:
    """
    -> (resultados para 'enviar', {id_pagina: paso del programa}) solo de las pruebas que están en la lista de la
    orden. Las pruebas del programa que no están en la página van solo en el reporte PDF.
    """
    por_id = {p["id"]: p for p in pasos}
    resultados, origen, usados = [], {}, set()
    for programa, pid, nombre in EQUIVALENCIAS:
        libres = [x for x in lista if x.get("id") not in usados]
        destino = _id_en_lista(libres, pid, nombre, programa)
        if not destino or destino in origen:
            continue
        usados.add(destino)   # aunque la prueba no se haya corrido: otra prueba no se la queda
        if programa == "aida":
            if not aida_existe:
                continue
            paso = {"nombre": "Informe de hardware", "estado": "OK", "detalle": "Informe de hardware adjunto", "fotos": []}
        elif "+" in programa:
            paso = _combinar([por_id[x] for x in programa.split("+") if x in por_id])
        else:
            paso = por_id.get(programa)
        if paso and programa == "discos" and len(paso.get("fotos", [])) >= 2:
            # 'Salud de discos' trae una foto por disco: la 1.ª va a una prueba y las demás a la otra
            paso = {**paso, "fotos": paso["fotos"][1:] if pid == "p02" else paso["fotos"][:1]}
        if not paso or paso.get("estado") not in A_PAGINA:
            continue  # pendiente o no se corrió: no se manda (se respeta lo que haya en la página)
        r = {"id": destino, "r": A_PAGINA[paso["estado"]]}
        c = paso.get("comentario") or ""
        if paso["estado"] == "FALLA":
            c = " · ".join(x for x in (c, paso.get("detalle", "")) if x) or "Falla detectada por el programa"
        elif paso.get("detalle"):
            c = " · ".join(x for x in (paso.get("detalle", ""), c) if x)
        if c:
            r["c"] = c[:240]
        resultados.append(r)
        origen[destino] = paso
    return resultados, origen


# ------------------------------------------------------------------------------------------- archivos
_CLAVE_PRODUCTO = re.compile(r"\b[A-Z0-9]{5}(?:-[A-Z0-9]{5}){4}\b")
_ID_PRODUCTO = re.compile(r"\b\d{5}-\d{5}-\d{5}-[A-Z0-9]{5}\b")


def tapar_claves(html: str) -> str:
    """Quita claves de Windows/Office e ids de producto (AIDA64 los muestra) antes de mandar el informe."""
    html = _CLAVE_PRODUCTO.sub("XXXXX-XXXXX-XXXXX-XXXXX-XXXXX", html)
    return _ID_PRODUCTO.sub("XXXXX-XXXXX-XXXXX-XXXXX", html)


def _foto_liviana(origen: str, destino: str) -> str:
    """Las fotos se mandan reducidas (máx. 1600 px) para no pasar de 15 MB."""
    try:
        from PIL import Image
        with Image.open(origen) as img:
            img = img.convert("RGB")
            img.thumbnail((1600, 1600))
            img.save(destino, "JPEG", quality=80, optimize=True)
        return destino
    except Exception:
        return origen


def huella(ruta: str) -> str:
    import hashlib
    with open(ruta, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def armar_archivos(carpeta: str, orden: str, origen: dict, datos: dict, limite: int = MAX_ARCHIVOS,
                   ya_subidos: set | None = None, notas: list | None = None,
                   extra: dict | None = None) -> list[tuple[dict, str]]:
    """
    [(datos del archivo para 'enviar', ruta local)], por prioridad hasta 'limite' (lo que acepte la página):
      1. el reporte del checklist en PDF, sin fotos (las fotos van sueltas en cada prueba),
      2. las fotos de las pruebas en falla (la página exige al menos una),
      3. los informes de batería (p12) y AIDA64 (p17) en PDF, con las claves de producto tapadas,
      4. una foto de cada prueba OK/N/A, y después las demás fotos.
    Lo que ya se subió a esta orden en un envío anterior ('ya_subidos', por huella) no se vuelve a mandar.
    """
    import pdf_simple
    from reporte import _leer_html
    salida = os.path.join(carpeta, "pagina")
    os.makedirs(salida, exist_ok=True)
    archivos: list[tuple[dict, str]] = []
    ya = ya_subidos or set()
    notas = notas if notas is not None else []
    try:
        max_bytes = int(float(LIMITES.get("mb_archivo") or 15) * 1024 * 1024)
    except (TypeError, ValueError):
        max_bytes = MAX_BYTES

    def agregar(meta: dict, ruta: str) -> bool:
        if not os.path.isfile(ruta) or os.path.getsize(ruta) == 0:
            notas.append(f"{meta['nombre']}: no se pudo crear")
            return False
        if os.path.getsize(ruta) > max_bytes:
            notas.append(f"{meta['nombre']}: pesa más de {max_bytes // 1048576} MB, no se envía")
            return False
        if not meta.get("reporte") and huella(ruta) in ya:
            return False   # ya está en la orden desde un envío anterior
        if len(archivos) >= limite:
            notas.append(f"{meta['nombre']}: no cupo (máximo {limite} archivos por envío)")
            return False
        archivos.append(({**meta, "tam": os.path.getsize(ruta)}, ruta))
        return True

    def foto(pid: str, rel: str, k: int, falla: bool):
        liviana = _foto_liviana(os.path.join(carpeta, rel.replace("/", os.sep)),
                                os.path.join(salida, f"{'falla' if falla else 'foto'}-{pid}-{k}.jpg"))
        agregar({"nombre": os.path.basename(liviana), "tipo": "image/jpeg", "prueba": pid}, liviana)

    pdf = os.path.join(salida, f"reporte-{orden}.pdf")
    # el mismo reporte (mismos resultados) no se sube dos veces: se compara su contenido sin la fecha
    import hashlib
    contenido = json.dumps({k: v for k, v in datos.items() if k not in ("fecha", "adjuntos")}, sort_keys=True,
                           ensure_ascii=False, default=str)
    clave_rep = "reporte:" + hashlib.sha256(contenido.encode("utf-8")).hexdigest()
    if extra is not None:
        extra["clave_reporte"] = clave_rep
    if clave_rep in ya:
        notas.append("reporte PDF: igual al que ya está en la página, no se vuelve a subir")
    else:
        try:
            pdf_simple.checklist_pdf(datos, pdf)
        except Exception as exc:  # noqa: BLE001
            notas.append(f"reporte PDF: {type(exc).__name__}: {exc}")
        agregar({"nombre": os.path.basename(pdf), "tipo": "application/pdf", "reporte": True}, pdf)

    for pid, paso in origen.items():
        if paso.get("estado") == "FALLA":
            for k, rel in enumerate(paso.get("fotos", []), 1):
                foto(pid, rel, k, True)

    from reporte import informe
    for pid, sufijo, nombre_pdf, titulo in (
            ("p12", "BATERIA", "informe-bateria.pdf", "Informe de batería (powercfg)"),
            ("p17", "AIDA", "informe-hardware.pdf", "Informe de hardware")):
        if pid not in origen:
            continue
        html = informe(carpeta, orden, sufijo)
        if not html:
            notas.append(f"{nombre_pdf}: no está el informe {orden}_{sufijo}")
            continue
        destino = os.path.join(salida, nombre_pdf)
        try:
            armar = pdf_simple.aida_pdf if sufijo == "AIDA" else pdf_simple.informe_pdf
            armar(f"{titulo} - {orden}", tapar_claves(_leer_html(html)), destino)
        except Exception as exc:  # noqa: BLE001
            notas.append(f"{nombre_pdf}: {type(exc).__name__}: {exc}")
            continue
        agregar({"nombre": nombre_pdf, "tipo": "application/pdf", "prueba": pid}, destino)

    for pid, paso in origen.items():  # primera foto de las demás pruebas
        if paso.get("estado") != "FALLA" and paso.get("fotos"):
            foto(pid, paso["fotos"][0], 1, False)
    for pid, paso in origen.items():  # el resto de fotos
        if paso.get("estado") != "FALLA":
            for k, rel in enumerate(paso.get("fotos", [])[1:], 2):
                foto(pid, rel, k, False)

    # fotos de pruebas que no están en la lista de la orden (p. ej. torres): van con las fotos generales
    puestas = {rel for paso in origen.values() for rel in paso.get("fotos", [])}
    for paso in datos.get("pasos") or []:
        sueltas = [rel for rel in paso.get("fotos", []) if rel not in puestas]
        for k, rel in enumerate(sueltas, 1):
            puestas.add(rel)
            liviana = _foto_liviana(os.path.join(carpeta, rel.replace("/", os.sep)),
                                    os.path.join(salida, f"general-{paso.get('id', 'prueba')}-{k}.jpg"))
            agregar({"nombre": os.path.basename(liviana), "tipo": "image/jpeg"}, liviana)
    return archivos


def limite_archivos(respuesta: dict) -> int:
    """Si la página informa su límite ('limites': {'archivos': N}), se usa; si no, 10."""
    try:
        lim = LIMITES or respuesta.get("limites") or {}
        return max(1, int(lim.get("archivos") or MAX_ARCHIVOS))
    except (TypeError, ValueError):
        return MAX_ARCHIVOS


# ------------------------------------------------------------------------------------------- envío con cola
def nuevo_envio(carpeta: str, enlace: dict, tipo: str, pc: str, version: str, resultados: list[dict],
                archivos: list[tuple[dict, str]]) -> dict:
    """Guarda el envío en Informes\\<orden>\\pagina_<tipo>.json (sin la clave) para poder reintentarlo."""
    envio = {"envio_id": str(uuid.uuid4()), "orden_id": enlace["id"], "orden": enlace.get("orden", ""),
             "tipo": tipo, "pc": pc, "programa": PROGRAMA, "version": version, "resultados": resultados,
             "archivos": [m for m, _r in archivos], "rutas": [r for _m, r in archivos],
             "estado": "pendiente", "intentos": 0, "creado": time.strftime("%Y-%m-%d %H:%M:%S")}
    guardar_envio(carpeta, envio)
    return envio


def ruta_envio(carpeta: str, tipo: str) -> str:
    return os.path.join(carpeta, f"pagina_{tipo}.json")


def guardar_envio(carpeta: str, envio: dict) -> None:
    with open(ruta_envio(carpeta, envio["tipo"]), "w", encoding="utf-8") as fh:
        json.dump(envio, fh, ensure_ascii=False, indent=1)


def pendientes(informes: str) -> list[tuple[str, dict]]:
    """Envíos sin confirmar de cualquier orden (por si se cerró el programa o no había internet)."""
    res = []
    if not os.path.isdir(informes):
        return res
    for orden in os.listdir(informes):
        for tipo in ("entrada", "salida"):
            ruta = os.path.join(informes, orden, f"pagina_{tipo}.json")
            try:
                with open(ruta, encoding="utf-8") as fh:
                    e = json.load(fh)
            except (OSError, ValueError):
                continue
            if e.get("estado") not in ("confirmado", "rechazado"):
                res.append((os.path.join(informes, orden), e))
    return res


def ejecutar_envio(clave: str, carpeta: str, envio: dict, aviso=lambda txt: None) -> dict:
    """
    enviar -> PUT de cada archivo -> confirmar. Si falla por red, lanza ErrorPagina con reintentar=True y el
    envío queda guardado: se reintenta con el MISMO envio_id (la página no duplica).
    """
    with _CANDADO:   # el envío automático, el botón y los reintentos no pueden mandar lo mismo a la vez
        if envio["envio_id"] in _EN_CURSO:
            raise ErrorPagina(-1, "Ese envío ya se está mandando")
        _EN_CURSO.add(envio["envio_id"])
    try:
        return _ejecutar_envio(clave, carpeta, envio, aviso)
    finally:
        with _CANDADO:
            _EN_CURSO.discard(envio["envio_id"])


_CANDADO = threading.Lock()
_EN_CURSO: set[str] = set()


def ruta_subidos(carpeta: str) -> str:
    return os.path.join(carpeta, "pagina_subidos.json")


def ya_subidos(carpeta: str, tipo: str) -> set[str]:
    """Huellas de los archivos que la página ya guardó en esta orden (para no mandarlos otra vez)."""
    try:
        with open(ruta_subidos(carpeta), encoding="utf-8") as fh:
            return set(json.load(fh).get(tipo, []))
    except (OSError, ValueError, AttributeError):
        return set()


def _anotar_subidos(carpeta: str, envio: dict, rechazados: dict) -> None:
    try:
        with open(ruta_subidos(carpeta), encoding="utf-8") as fh:
            todo = json.load(fh)
    except (OSError, ValueError):
        todo = {}
    lista = set(todo.get(envio["tipo"], []))
    for i, ruta in enumerate(envio.get("rutas", [])):
        if str(i) in rechazados:
            continue
        if envio["archivos"][i].get("reporte"):
            if envio.get("clave_reporte"):
                lista.add(envio["clave_reporte"])
        elif os.path.isfile(ruta):
            lista.add(huella(ruta))
    todo[envio["tipo"]] = sorted(lista)
    with open(ruta_subidos(carpeta), "w", encoding="utf-8") as fh:
        json.dump(todo, fh)


def _ejecutar_envio(clave: str, carpeta: str, envio: dict, aviso) -> dict:
    campos = {k: envio[k] for k in ("orden_id", "envio_id", "tipo", "pc", "programa", "version", "resultados",
                                    "archivos")}
    envio["intentos"] = envio.get("intentos", 0) + 1
    aviso(f"Enviando {len(envio['resultados'])} pruebas a {envio['orden']}...")
    try:
        resp = llamar(clave, "enviar", **campos)
    except ErrorPagina as e:
        if e.codigo == 413 and any("c" in r for r in envio["resultados"]):
            for r in envio["resultados"]:   # comentarios largos: se recortan y se reintenta una vez
                if r.get("r") != "falla":
                    r.pop("c", None)
                elif "c" in r:
                    r["c"] = r["c"][:80]
            guardar_envio(carpeta, envio)
            resp = llamar(clave, "enviar", **{**campos, "resultados": envio["resultados"]})
        else:
            if not e.reintentar:
                envio["estado"], envio["error"] = "rechazado", e.para_tecnico()
            guardar_envio(carpeta, envio)
            raise
    envio["estado"] = "enviado"
    envio["respuesta"] = {k: resp.get(k) for k in ("orden", "aplicadas", "cuenta", "ignorados", "faltan_evidencia")}
    guardar_envio(carpeta, envio)

    subir_urls = resp.get("subir") or {}
    for pos, url in sorted(subir_urls.items(), key=lambda kv: int(kv[0])):
        i = int(pos)
        aviso(f"Subiendo {envio['archivos'][i]['nombre']}...")
        subir(url, envio["rutas"][i], envio["archivos"][i]["tipo"])

    conf = llamar(clave, "confirmar", envio_id=envio["envio_id"])
    if conf.get("pendientes"):  # alguno no llegó: se vuelve a pedir la URL con el mismo envío
        raise ErrorPagina(503, "Faltan archivos por llegar a la página")
    envio["estado"] = "confirmado"
    envio["confirmacion"] = {k: conf.get(k) for k in ("guardados", "rechazados", "faltan_evidencia")}
    guardar_envio(carpeta, envio)
    try:
        _anotar_subidos(carpeta, envio, conf.get("rechazados") or {})
    except OSError:
        pass
    return envio


# ------------------------------------------------------------------------------------------- carpetas guardadas
def numero_orden(nombre: str) -> str:
    """'OS-2567', '2567', 'OS-2567_SALIDA' -> '2567' (para reconocer una carpeta hecha sin la página)."""
    base = re.sub(r"_SALIDA$", "", (nombre or "").upper())
    return re.sub(r"\D", "", base).lstrip("0")


def es_salida(nombre: str) -> bool:
    return (nombre or "").upper().endswith("_SALIDA")


def _leer_json(ruta: str) -> dict:
    try:
        with open(ruta, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def carpeta_orden(informes: str, nombre: str) -> dict | None:
    """Lo que hay guardado de una orden: pruebas hechas, enlace con la página y estado del envío."""
    carpeta = os.path.join(informes, nombre)
    estado = _leer_json(os.path.join(carpeta, "estado.json"))
    resultados = estado.get("resultados") or {}
    hechas = sum(1 for r in resultados.values() if (r or {}).get("estado"))
    if not hechas or estado.get("no_enviar"):
        return None   # sin pruebas, o el técnico la ocultó en 'Comprobar órdenes' (pruebas de ensayo)
    datos = _leer_json(os.path.join(carpeta, "resultado.json"))
    total = len(datos.get("pasos") or []) or None
    enlace = estado.get("enlace")
    envio = {}
    if enlace:
        envio = _leer_json(ruta_envio(carpeta, enlace.get("tipo") or ("salida" if es_salida(nombre) else "entrada")))
    if not enlace:
        situacion = "sin enlazar"
    elif not envio:
        situacion = "enlazada, sin enviar"
    elif envio.get("estado") == "confirmado":
        situacion = "enviada"
    elif envio.get("estado") == "rechazado":
        situacion = "la página la rechazó"
    else:
        situacion = "envío sin terminar"
    try:
        fecha = os.path.getmtime(os.path.join(carpeta, "estado.json"))
    except OSError:
        fecha = 0
    return {"nombre": nombre, "carpeta": carpeta, "hechas": hechas, "total": total, "enlace": enlace,
            "envio": envio, "situacion": situacion, "fecha": fecha, "tiene_datos": bool(datos.get("pasos"))}


def carpetas_guardadas(informes: str) -> list[dict]:
    """Todas las órdenes con pruebas en 'Informes' (menos las pruebas sueltas), las más nuevas primero."""
    res = []
    if os.path.isdir(informes):
        for nombre in os.listdir(informes):
            if nombre.upper().startswith("SUELTA_") or not os.path.isdir(os.path.join(informes, nombre)):
                continue
            c = carpeta_orden(informes, nombre)
            if c:
                res.append(c)
    return sorted(res, key=lambda c: -c["fecha"])


def resumen(envio: dict) -> str:
    c = (envio.get("respuesta") or {}).get("cuenta") or {}
    return (f"Listo: {envio.get('orden')} actualizada ({c.get('ok', 0)} funcionan, {c.get('falla', 0)} en falla, "
            f"{c.get('na', 0)} no aplica)")
