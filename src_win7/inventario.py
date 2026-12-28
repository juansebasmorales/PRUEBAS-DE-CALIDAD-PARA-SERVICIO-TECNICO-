"""
Levantamiento de equipos de una empresa con póliza: qué se detecta, cómo se califica, dónde se guarda, los reportes y
el envío a la página. Sin ventanas (la ventana está en levantamiento.py).

    Levantamientos\\<Empresa>\\empresa.json           nombre y orden de la visita
    Levantamientos\\<Empresa>\\equipos\\<clave>.json    la ficha de cada equipo (se actualiza si se vuelve a levantar)
    Levantamientos\\<Empresa>\\fichas\\<clave>.pdf      la misma ficha para imprimir
    Levantamientos\\<Empresa>\\informes\\<clave>.pdf    el informe completo de hardware
    Levantamientos\\<Empresa>\\fotos\\<clave>\\   las fotos que agregó el técnico y las de discos, temperaturas y pruebas
    Levantamientos\\<Empresa>\\Reporte <Empresa>.pdf  e  Inventario <Empresa>.csv

No se guardan ni se mandan: claves de Windows u Office, usuarios (solo el nombre que quede en "responsable"), correos, IP, archivos ni capturas de pantalla:
las fotos de discos, temperaturas y pruebas las dibuja el programa propio en un archivo.
"""

from __future__ import annotations

import csv
import ctypes
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import detectar
import pagina
import pdf_simple
import programas
import reporte

PROGRAMA = "LEVANTAMIENTO"
TIPOS_PC = ("Portátil", "Escritorio", "Todo en uno", "Mini PC", "Tableta", "Servidor")
# los que no abren este programa: se agregan a mano con «Otro equipo»
TIPOS_OTROS = ("Router", "Módem", "ONT / fibra óptica", "Switch", "Punto de acceso WiFi", "Repetidor WiFi", "Firewall",
               "Controlador de red", "Convertidor de medios", "Antena / radioenlace", "Patch panel", "Rack / gabinete",
               "Almacenamiento en red (NAS)", "UPS", "Regulador / estabilizador", "PDU / multitoma", "Impresora", "Multifuncional",
               "Impresora térmica / POS", "Impresora de etiquetas", "Plotter", "Escáner", "Monitor", "Televisor", "Proyector",
               "Teléfono IP", "Planta telefónica", "Celular", "Cámara de seguridad", "Grabador DVR / NVR", "Control de acceso",
               "Lector de huella", "Lector de código de barras", "Cajón monedero", "Datáfono", "Terminal POS", "Cliente liviano",
               "Videoconferencia", "Base / docking", "Disco externo")
TIPOS = TIPOS_PC + TIPOS_OTROS + ("Otro",)
ESTADOS_FISICOS = ("Bueno", "Regular", "Malo")
# revisión que hace el técnico: (id, nombre, programa propio que la prueba o "")
REVISION = (("pantalla", "Pantalla", "pantalla"), ("teclado", "Teclado", "teclado"),
            ("mouse", "Mouse / touchpad", ""), ("sonido", "Sonido", "sonido"),
            ("red", "Internet / red", ""), ("cargador", "Cargador / cable", ""))
RESPUESTAS = ("Sin revisar", "Bien", "Falla", "No tiene")
FICHA = (("codigo", "Código o placa de inventario"), ("sede", "Sede"), ("area", "Área"),
         ("responsable", "Responsable o puesto"), ("nombre_red", "Nombre del equipo en la red"),
         ("tipo", "Tipo de equipo"), ("estado_fisico", "Estado físico"), ("observaciones", "Observaciones"))

_PS_EXTRA = r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$r=[ordered]@{}
$cs=Get-CimInstance Win32_ComputerSystem
$os=Get-CimInstance Win32_OperatingSystem
$r.nombre_red="$env:COMPUTERNAME"
$r.en_dominio=[bool]$cs.PartOfDomain
$r.chasis=[int](@(Get-CimInstance Win32_SystemEnclosure)[0].ChassisTypes[0])
$r.uuid="$((Get-CimInstance Win32_ComputerSystemProduct).UUID)"
$p=Get-CimInstance Win32_BaseBoard | select -First 1
$r.placa="$($p.Manufacturer) $($p.Product)".Trim()
$r.placa_serie="$($p.SerialNumber)".Trim()
$m=@(Get-CimInstance Win32_PhysicalMemory)
$r.ram_gb=[math]::Round((($m | Measure-Object Capacity -Sum).Sum)/1GB)
$r.ram_modulos=$m.Count
$r.ram_ranuras=[int](@(Get-CimInstance Win32_PhysicalMemoryArray) | Measure-Object MemoryDevices -Sum).Sum
$r.servidor=($os.ProductType -ne 1)
$r.compilacion=[int]$os.BuildNumber
$r.edicion="$((Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').EditionID)"
$r.version_windows="$((Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').DisplayVersion)"
$r.instalado=if($os.InstallDate){$os.InstallDate.ToString('yyyy-MM-dd')}else{''}
$h=Get-HotFix | ? { $_.InstalledOn } | sort InstalledOn -Descending | select -First 1
$r.ultima_actualizacion=if($h){$h.InstalledOn.ToString('yyyy-MM-dd')}else{''}
$c=Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$env:SystemDrive'"
$r.sistema_gb=[math]::Round($c.Size/1GB); $r.sistema_libre_gb=[math]::Round($c.FreeSpace/1GB)
$r.antivirus=@(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct | % { [ordered]@{nombre="$($_.displayName)"; estado=[int]$_.productState} })
$t=Get-CimInstance -Namespace root/cimv2/Security/MicrosoftTpm -ClassName Win32_Tpm
$r.tpm=if($t){("$($t.SpecVersion)" -split ',')[0].Trim()}else{''}
$b=Get-CimInstance -Namespace root/cimv2/Security/MicrosoftVolumeEncryption -ClassName Win32_EncryptableVolume -Filter "DriveLetter='$env:SystemDrive'"
$r.cifrado=if($b){[int]$b.ProtectionStatus}else{-1}
$txt={ param($a) (-join ($a | ? { $_ } | % { [char]$_ })).Trim() }
$r.monitores=@(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorID | % { [ordered]@{marca=(& $txt $_.ManufacturerName); modelo=(& $txt $_.UserFriendlyName); serie=(& $txt $_.SerialNumberID); ano=[int]$_.YearOfManufacture} })
$r.impresoras=@(Get-CimInstance Win32_Printer | ? { $_.PortName -notmatch '^(PORTPROMPT|nul|SHRFAX|FILE|XPSPort|Microsoft)' -and "$($_.Name) $($_.DriverName)" -notmatch 'PDF|XPS|OneNote|Fax|AnyDesk|Send To' } | % { "$($_.DriverName)" } | select -Unique)
$r | ConvertTo-Json -Depth 4 -Compress
"""

# lo que el PC sepa de la ficha. Aparte y con su propio límite: en un dominio sin conexión puede demorarse
_PS_FICHA = r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$r=[ordered]@{}
$cs=Get-CimInstance Win32_ComputerSystem
$r.etiqueta="$(@(Get-CimInstance Win32_SystemEnclosure)[0].SMBIOSAssetTag)"
$r.descripcion="$((Get-CimInstance Win32_OperatingSystem).Description)"
$dom,$usu="$($cs.UserName)" -split '\\',2
$r.usuario="$usu"
if($usu){ $r.nombre="$(([adsi]"WinNT://$dom/$usu,user").FullName)" }
if($cs.PartOfDomain){
 $r.sitio="$((Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\Netlogon\Parameters').DynamicSiteName)".Trim([char]0)
 if($usu -and $dom -ne $env:COMPUTERNAME){
  $b=[adsisearcher]"(&(objectCategory=person)(sAMAccountName=$usu))"; $b.ClientTimeout=[TimeSpan]::FromSeconds(5)
  'displayname','department','physicaldeliveryofficename','title' | % { [void]$b.PropertiesToLoad.Add($_) }
  $u=$b.FindOne()
  if($u){ $r.nombre="$($u.Properties['displayname'])"; $r.area="$($u.Properties['department'])"
          $r.oficina="$($u.Properties['physicaldeliveryofficename'])"; $r.cargo="$($u.Properties['title'])" }
 }
}
$r | ConvertTo-Json -Compress
"""


# ------------------------------------------------------------------------------------------- detección
def tipo_de_chasis(n: int, servidor: bool, bateria: bool) -> str:
    if servidor:
        return "Servidor"
    for tipo, codigos in (("Portátil", (8, 9, 10, 14, 31, 32)), ("Todo en uno", (13,)), ("Mini PC", (35, 36)),
                          ("Tableta", (30,)), ("Servidor", (17, 23, 28)), ("Escritorio", (3, 4, 5, 6, 7, 15, 16))):
        if n in codigos:
            return tipo
    return "Portátil" if bateria else "Escritorio"


def antivirus_activo(estado: int) -> bool:
    """productState del Centro de seguridad: el segundo byte dice si está encendido."""
    return (estado >> 8) & 0xFF in (0x10, 0x11)


def _bateria() -> dict:
    """Salud de la batería. El informe de Windows trae el historial de uso: se lee en una carpeta temporal y se borra."""
    with tempfile.TemporaryDirectory(prefix="levantamiento_") as d:
        r = detectar.reporte_bateria(os.path.join(d, "b.html"), os.path.join(d, "b.xml"))
    b = (r.get("baterias") or [{}])[0]
    return {k: b.get(k) for k in ("salud", "diseno_mwh", "actual_mwh", "ciclos")} if b else {}


def _jpeg(img, tope: int = 300_000) -> bytes:
    """JPEG que no pasa de 'tope': la página tiene poco espacio y cada equipo lleva hasta 10 archivos por visita."""
    while True:
        for calidad in (85, 75, 65, 55):
            b = io.BytesIO()
            img.save(b, "JPEG", quality=calidad, optimize=True)
            if b.tell() <= tope:
                return b.getvalue()
        img = img.resize((max(1, img.width * 3 // 4), max(1, img.height * 3 // 4)))


def captura(rutas: list[str]) -> bytes:
    """Las imágenes que dejó un programa propio, una debajo de otra, en un solo JPEG. b"" si no dejó ninguna."""
    from PIL import Image
    imgs = []
    for r in rutas:
        try:
            with Image.open(r) as img:
                imgs.append(img.convert("RGB"))
        except OSError:
            pass
    if not imgs:
        return b""
    todo = Image.new("RGB", (max(i.width for i in imgs), sum(i.height for i in imgs)), "white")
    y = 0
    for i in imgs:
        todo.paste(i, (0, y))
        y += i.height
    return _jpeg(todo, 300_000 * max(1, len(imgs) // 2))     # con muchos discos, que se siga leyendo


def informe_hardware(exe: str, titulo: str) -> bytes:
    """El informe completo de hardware (informe.exe) en PDF. b"" si no se pudo."""
    with tempfile.TemporaryDirectory(prefix="levantamiento_") as d:
        html, pdf = os.path.join(d, "i.html"), os.path.join(d, "i.pdf")
        try:
            subprocess.run([exe, "--salida", html], timeout=90, creationflags=detectar.SIN_VENTANA)
            pdf_simple.aida_pdf(titulo, pagina.tapar_claves(reporte._leer_html(html)), pdf)
            with open(pdf, "rb") as fh:
                return fh.read()
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return b""


def tiene_ssd(eq: dict) -> bool:
    return any(d["tipo"] == "SSD" and d["salud"] != "Malo" for d in eq.get("discos") or [])


def medir_ssd(exe: str, al_abrir=lambda proceso: None) -> bytes:
    """Prueba de lectura y escritura de los SSD (nunca HDD), en una foto. Si se corta, Windows borra solo su archivo temporal."""
    with tempfile.TemporaryDirectory(prefix="levantamiento_") as d:
        try:
            p = subprocess.Popen([exe, "--medir", d, "--sin-admin"], creationflags=detectar.SIN_VENTANA)
            al_abrir(p)
            try:
                p.wait(1800)     # 2 a 3 minutos por disco
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(10)
        except (OSError, subprocess.TimeoutExpired):
            return b""
        return captura([os.path.join(d, f"velocidad-{n}.bmp") for n in range(1, 9)])


def equipo_manual(tipo: str, marca: str, modelo: str, serie: str) -> dict:
    """Un equipo que no abre este programa (router, impresora...): los mismos campos, con lo que escribió el técnico."""
    return {"manual": True, "marca": marca.strip().upper(), "modelo": modelo.strip(), "serie": serie.strip().upper(), "huella": "",
            "tipo": tipo, "nombre_red": "", "en_dominio": False, "placa": "", "bios": "", "procesador": "",
            "ram": {"gb": 0, "modulos": 0, "ranuras": 0, "detalle": ""}, "video": [], "discos": [],
            "disco_sistema": {"gb": 0, "libre_gb": 0}, "bateria": {}, "temperaturas": {},
            "windows": {}, "office": {"resultado": "", "texto": ""},
            "seguridad": {"antivirus": [], "tpm": "", "cifrado": ""}, "software": {}, "red": {"cable": [], "wifi": []},
            "monitores": [], "impresoras": [], "controladores_error": []}


def detectar_equipo(discos_exe: str, aviso=lambda txt: None, temperaturas_exe: str = "", evidencias: dict | None = None) -> dict:
    """Todo lo que se puede saber del equipo sin tocar nada (solo lectura). En 'evidencias' deja las fotos de discos y temperaturas."""
    evidencias = {} if evidencias is None else evidencias
    aviso("Leyendo el equipo, los programas y las licencias...")
    with ThreadPoolExecutor(3) as p:
        # las de licencias van una tras otra: dos a la vez y Windows devuelve una vacía (parecería sin activar)
        t = [p.submit(f) for f in (detectar.hardware, lambda: detectar.powershell(_PS_EXTRA),
                                   lambda: (detectar.licencia(), detectar.office(), programas.leer()))]
        hw, x, (lic, ofi, sw) = (f.result() for f in t)
    if ofi.get("cuenta") and not ofi.get("activado"):
        programas.office_por_cuenta(sw)
    try:
        x = json.loads(x or "{}")
    except ValueError:
        x = {}
    for k in ("antivirus", "monitores", "impresoras"):
        x[k] = detectar._lista(x.get(k))
    tipo = tipo_de_chasis(x.get("chasis") or 0, bool(x.get("servidor")), bool(hw.get("bateria")))
    aviso("Revisando los discos...")
    propios = []
    if os.path.isfile(discos_exe):
        with tempfile.TemporaryDirectory(prefix="levantamiento_") as d:
            propios = detectar.discos_propios(discos_exe, fotos=d)
            evidencias["discos"] = captura([os.path.join(d, f"disco-{n}.bmp") for n in range(1, 9)])
    nombres = {"Healthy": "Bueno", "Warning": "En riesgo", "Unhealthy": "Malo"}
    if propios:
        for d in propios:   # sin administrador no se lee el SMART de los SATA: vale lo que diga Windows
            if d["salud"] == "Sin dato":
                w = next((w for w in hw["discos"] if w.get("modelo") == d["modelo"]), {})
                d["salud"] = nombres.get(w.get("salud", ""), "Sin dato")
        discos = [{"modelo": d["modelo"], "gb": d["gb"], "tipo": d["tipo"], "bus": d["bus"],
                   "unidades": d.get("unidades", ""), "salud": d["salud"], "vida": d.get("porcentaje"),
                   "horas": d.get("horas"), "temperatura": d.get("temperatura"),
                   "motivos": d.get("motivos") or []} for d in propios if d["bus"] not in ("USB", "Otro")]
    else:
        discos = [{"modelo": d.get("modelo", ""), "gb": d.get("gb"), "tipo": d.get("tipo", ""), "bus": d.get("bus", ""),
                   "unidades": "", "salud": nombres.get(d.get("salud", ""), "Sin dato"), "vida": None,
                   "horas": d.get("horas"), "temperatura": d.get("temp"), "motivos": []}
                  for d in hw["discos"] if d.get("bus") not in ("USB", "Spaces")]
    bateria = {}
    if tipo in ("Portátil", "Tableta") and hw.get("bateria"):
        aviso("Revisando la batería...")
        bateria = _bateria()
    temp = {}
    if os.path.isfile(temperaturas_exe):     # de último: ya no hay consultas cargando el procesador
        aviso("Midiendo temperaturas...")
        with tempfile.TemporaryDirectory(prefix="levantamiento_") as d:
            temp = detectar.temperaturas(temperaturas_exe, foto=os.path.join(d, "t.bmp"))
            evidencias["temperaturas"] = captura([os.path.join(d, "t.bmp")])
    uid = str(x.get("uuid") or "").upper()
    if re.fullmatch(r"[0F-]*|03000200-0400-0500-0006-000700080009", uid):
        uid = ""   # relleno de fábrica: se repite entre equipos distintos
    pserie = x.get("placa_serie") or ""
    base = uid or ("" if pagina.RELLENO.match(pserie) else f"{x.get('placa')}|{pserie}")
    return {
        "marca": hw.get("fabricante", ""), "modelo": hw.get("modelo", ""), "serie": pagina.serie_del_equipo(hw),
        # identifica la placa sin mandar el UUID: sirve para no repetir equipos armados, que no tienen serie
        "huella": hashlib.sha256(base.encode()).hexdigest()[:32] if base else "",
        "tipo": tipo, "nombre_red": x.get("nombre_red", ""), "en_dominio": bool(x.get("en_dominio")),
        "placa": x.get("placa", ""), "bios": hw.get("bios", ""), "procesador": hw.get("cpu", ""),
        "ram": {"gb": x.get("ram_gb") or 0, "modulos": x.get("ram_modulos") or 0, "ranuras": x.get("ram_ranuras") or 0,
                "detalle": hw.get("ram", "")},
        "video": [str(g) for g in hw["gpu"] if g], "discos": discos,
        "disco_sistema": {"gb": x.get("sistema_gb") or 0, "libre_gb": x.get("sistema_libre_gb") or 0},
        "bateria": bateria, "temperaturas": temp,
        "windows": {"nombre": hw.get("sistema", ""), "version": x.get("version_windows", ""),
                    "compilacion": x.get("compilacion") or 0, "edicion": x.get("edicion", ""),
                    "servidor": bool(x.get("servidor")), "activado": lic.get("estado") == 1,
                    "licencia": lic["texto"], "instalado": x.get("instalado", ""),
                    "ultima_actualizacion": x.get("ultima_actualizacion", "")},
        "office": {"resultado": ofi["resultado"], "texto": ofi["texto"]},
        "seguridad": {"antivirus": [{"nombre": a.get("nombre", ""), "activo": antivirus_activo(a.get("estado") or 0)}
                                    for a in x["antivirus"]],
                      "tpm": x.get("tpm", ""),
                      "cifrado": {0: "No", 1: "Sí"}.get(x.get("cifrado"), "Sin dato")},
        "software": sw,
        "red": {"cable": [r.get("nombre", "") for r in hw["ethernet"]], "wifi": [r.get("nombre", "") for r in hw["wifi"]]},
        "monitores": x["monitores"], "impresoras": [str(i) for i in x["impresoras"]],
        "controladores_error": [str(d.get("nombre", "")) for d in hw["dispositivos_error"]
                                if d.get("codigo") not in (22, 45)],   # 22: desactivado a propósito, 45: desconectado
    }


_ETIQUETA_VACIA = re.compile(r"(?i)no\s*asset|asset[\s-]*(tag|no|number|\d)|not?\s*(available|specified|applicable)|n/?a$|none|default|"
                             r"to be filled|chassis|unknown|invalid|system|(?P<c>.)(?P=c)*$|0?123456789")
_USUARIO_GENERICO = re.compile(r"(?i)(usuario?s?|users?|admin\w*|equipos?|pc|laptop|desktop|clientes?|invitado|guest|owner|propietario|"
                               r"windows|microsoft|hp|dell|lenovo|asus|acer|soporte|sistemas|test|prueba|default\w*|cuenta.*)"
                               r"[\s._-]*\d*$")


def ordenar_ficha(x: dict) -> dict:
    """Los campos de la ficha que el PC sabe, sin los rellenos de fábrica ni los usuarios genéricos."""
    x = {k: re.sub(r"\s+", " ", str(v or "")).strip()[:80] for k, v in x.items()}
    nombre = x.get("nombre") or ""
    if "@" in nombre or nombre.lower() == x.get("usuario", "").lower() and " " not in nombre or _USUARIO_GENERICO.match(nombre):
        nombre = ""     # solo sirve el nombre de la persona: ni el correo ni el usuario de Windows
    etiqueta = x.get("etiqueta") or ""
    sitio = x.get("sitio") or ""
    f = {"codigo": "" if len(etiqueta) < 3 or _ETIQUETA_VACIA.match(etiqueta) else etiqueta,
         "sede": x.get("oficina") or ("" if re.search(r"(?i)default|predeterminad", sitio) else sitio),
         "area": x.get("area") or "", "responsable": nombre or x.get("cargo") or "", "observaciones": x.get("descripcion") or ""}
    return {k: v for k, v in f.items() if v}


def ficha_del_pc() -> dict:
    try:
        return ordenar_ficha(json.loads(detectar.powershell(_PS_FICHA, 25) or "{}"))
    except (ValueError, AttributeError):
        return {}


# ------------------------------------------------------------------------------------------- calificación
def evaluar(eq: dict, revision: dict, fisico: str = "", umbral_bateria: int = 60) -> tuple[str, list[dict]]:
    """
    -> ('Bueno' | 'Requiere atención' | 'Crítico', hallazgos). Cada hallazgo: {nivel, texto, accion}, con nivel
    'critico', 'atencion' o 'sugerencia' (las sugerencias no bajan la calificación).
    """
    h: list[dict] = []

    def nota(nivel, texto, accion):
        h.append({"nivel": nivel, "texto": texto, "accion": accion})

    for d in eq.get("discos", []):
        nombre = f"{d['tipo']} {d['modelo']}".strip()
        if d["salud"] in ("Malo", "En riesgo"):
            motivo = f" ({'; '.join(d['motivos'])})" if d.get("motivos") else ""
            nota("critico", f"Disco en mal estado: {nombre}{motivo}", "Hacer copia de seguridad ya y cambiar el disco")
        elif d["salud"] not in ("Bueno", "Sin dato"):
            nota("atencion", f"Disco con salud «{d['salud']}»: {nombre}", "Vigilar y tener copia de seguridad")
        if isinstance(d.get("vida"), (int, float)) and d["vida"] <= 20 and d["salud"] == "Bueno":
            nota("atencion", f"Al SSD {d['modelo']} le queda {d['vida']} % de vida", "Programar el cambio del SSD")
        if d["tipo"] == "HDD" and "C:" in (d.get("unidades") or ""):
            nota("sugerencia", "Windows está en un disco mecánico (HDD)", "Cambiar a SSD: es lo que más acelera el equipo")
        t = d.get("temperatura")
        if isinstance(t, (int, float)) and t >= (55 if d["tipo"] == "HDD" else 70):
            nota("atencion", f"Disco caliente: {nombre}, {t} °C", "Revisar la ventilación del equipo")
    temp = eq.get("temperaturas") or {}
    quieto = temp.get("uso") is not None and temp["uso"] < 40     # ocupado se calienta y no es una falla
    if (temp.get("cpu") or 0) >= (75 if quieto else 92):
        nota("atencion", f"Procesador caliente: {temp['cpu']} °C" + (f" con solo {temp['uso']:.0f} % de uso" if quieto else ""), "Mantenimiento: limpieza y cambio de pasta térmica")
    elif temp.get("frenado"):
        nota("atencion", "El procesador se está frenando por calor", "Mantenimiento: limpieza y cambio de pasta térmica")
    if (temp.get("gpu") or 0) >= (75 if quieto else 88):
        nota("atencion", f"Tarjeta de video caliente: {temp['gpu']} °C", "Mantenimiento: limpieza de la tarjeta de video")
    ds = eq.get("disco_sistema") or {}
    if ds.get("gb") and ds.get("libre_gb", 0) / ds["gb"] < 0.10:
        nota("atencion", f"Disco de Windows casi lleno: {ds['libre_gb']} GB libres de {ds['gb']}",
             "Liberar espacio o ampliar el disco")
    ram = eq.get("ram") or {}
    if 0 < ram.get("gb", 0) < 8:
        libre = ram.get("ranuras", 0) > ram.get("modulos", 0)
        nota("sugerencia", f"Memoria RAM justa: {ram['gb']} GB" + (" (la BIOS informa ranura libre)" if libre else ""),
             "Ampliar a 8 GB o más")
    salud = (eq.get("bateria") or {}).get("salud")
    if salud is not None and salud < umbral_bateria:
        nota("atencion", f"Batería gastada: {salud} % de salud", "Cambiar la batería")
    w = eq.get("windows") or {}
    comp, edicion = w.get("compilacion") or 0, (w.get("edicion") or "").upper()
    if comp and not w.get("servidor"):
        if comp < 10240:
            nota("atencion", f"{w.get('nombre', 'Windows')} ya no tiene soporte de Microsoft", "Actualizar Windows o el equipo")
        elif comp < 22000 and not re.search(r"(ENTERPRISE|IOTENTERPRISE)S", edicion):   # las LTSC duran más
            nota("atencion", "Windows 10: el soporte normal de Microsoft terminó el 14/10/2025",
                 "Revisar si el equipo admite Windows 11")
    if w and not w.get("activado"):
        nota("atencion", f"Windows sin activar ({w.get('licencia') or 'sin dato'})", "Regularizar la licencia de Windows")
    if (eq.get("office") or {}).get("resultado") == "FALLA":
        nota("sugerencia", "No se pudo confirmar la activación de Office",
             "Revisarla con la cuenta de quien usa el equipo")
    av = (eq.get("seguridad") or {}).get("antivirus") or []
    if av and not any(a["activo"] for a in av):
        nota("atencion", "El antivirus está apagado", "Activar la protección")
    elif not av and w and not w.get("servidor"):
        nota("sugerencia", "Windows no informó ningún antivirus", "Comprobarlo a mano")
    for nivel, texto, accion in programas.hallazgos(eq.get("software") or {}, bool(eq.get("en_dominio")),
                                                    bool(w.get("servidor"))):
        nota(nivel, texto, accion)
    if eq.get("controladores_error"):
        nota("atencion", "Controladores con error: " + ", ".join(eq["controladores_error"][:5]), "Instalar los controladores")
    for k, nombre, _p in REVISION:
        if revision.get(k) == "Falla":
            nota("atencion", f"{nombre}: falla", f"Reparar o cambiar: {nombre.lower()}")
    if fisico == "Malo":
        nota("atencion", "Estado físico malo", "Evaluar reparación o cambio")
    orden = {"critico": 0, "atencion": 1, "sugerencia": 2}
    h.sort(key=lambda x: orden[x["nivel"]])
    niveles = {x["nivel"] for x in h}
    return ("Crítico" if "critico" in niveles else "Requiere atención" if "atencion" in niveles else "Bueno"), h


# ------------------------------------------------------------------------------------------- carpetas
def limpio(t: str) -> str:
    """Nombre que sirve como carpeta o archivo de Windows."""
    t = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", t or "")
    t = re.sub(r"\s+", " ", t).strip(" .")[:60].strip(" .")
    return f"{t}_" if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", t) else t


def _leer(ruta: str) -> dict:
    return pagina._leer_json(ruta)


def _escribir(ruta: str, datos: dict) -> None:
    """Se escribe aparte y se cambia de una vez: si sacan la memoria a la mitad no se daña la ficha anterior."""
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(datos, fh, ensure_ascii=False, indent=1)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(ruta + ".tmp", ruta)


MAX_ARCHIVOS = 10     # los que acepta la página por equipo
MAX_FOTOS = 9         # las del técnico: todas van dentro de la ficha, y aparte las que quepan
EVIDENCIAS = (("discos", "Estado de los discos"), ("velocidad", "Lectura y escritura del SSD"),
              ("temperaturas", "Temperaturas"), ("teclado", "Prueba de teclado"),
              ("sonido", "Prueba de sonido"))


def foto_liviana(ruta: str) -> bytes:
    """La foto derecha, reducida y sin los datos del celular (ubicación, fecha, modelo)."""
    from PIL import Image, ImageOps
    with Image.open(ruta) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((1600, 1600))
        limpia = Image.new("RGB", img.size)     # solo los puntos: nada de lo que traiga pegado el archivo
        limpia.paste(img)
    return _jpeg(limpia)


def _para_ficha(b: bytes) -> bytes:
    """Más pequeña: la foto completa ya sube aparte. La que no se pueda leer queda igual y la ficha lo dice."""
    from PIL import Image
    try:
        with Image.open(io.BytesIO(b)) as img:
            img = img.convert("RGB")
            img.thumbnail((1000, 1000))
            return _jpeg(img, 120_000)
    except OSError:
        return b


class Empresa:
    def __init__(self, raiz: str, nombre: str):
        self.nombre = limpio(nombre)
        if not self.nombre:
            raise ValueError("Escribe el nombre de la empresa")
        self.carpeta = os.path.join(raiz, self.nombre)
        self.datos = _leer(os.path.join(self.carpeta, "empresa.json"))

    @property
    def orden(self) -> dict:
        """La orden de la visita: {orden: 'OD-0012', id: el de la página o None si se escribió sin internet}"""
        return self.datos.get("orden") or {}

    def fijar_orden(self, numero: str, id_pagina: str | None = None) -> None:
        """La orden para lo que se guarde de aquí en adelante."""
        numero = numero_escrito(numero)
        if id_pagina is None and numero == self.orden.get("orden"):
            return   # es la misma: conserva el enlace
        self.datos.update(nombre=self.nombre, orden={"orden": numero, "id": id_pagina})

    def enlazar(self, numero: str, id_pagina: str) -> None:
        """Orden elegida en la página: la toman también los equipos sin orden, o que la página no aceptó en la suya."""
        self.fijar_orden(numero, id_pagina)
        _escribir(os.path.join(self.carpeta, "empresa.json"), self.datos)
        for f in self.pendientes():
            if not (f.get("orden") or {}).get("id") or f["envio"].get("error"):
                f["orden"], f["envio"] = self.orden, nuevo_envio()
                self._guardar_ficha(f)

    @property
    def cliente(self) -> dict:
        """La empresa en la página, para agregar equipos sin orden: {id}. Si hay orden, manda la orden."""
        return self.datos.get("cliente") or {}

    def enlazar_cliente(self, id_pagina: str) -> None:
        """Empresa elegida en la página: los equipos van directo a ella, sin orden."""
        self.datos.update(nombre=self.nombre, cliente={"id": id_pagina}, orden={})
        _escribir(os.path.join(self.carpeta, "empresa.json"), self.datos)
        for f in self.pendientes():
            if not (f.get("orden") or {}).get("id") or f["envio"].get("error"):
                f["orden"], f["cliente"], f["envio"] = {}, self.cliente, nuevo_envio()
                self._guardar_ficha(f)

    def fichas(self) -> list[dict]:
        d = os.path.join(self.carpeta, "equipos")
        res = [_leer(os.path.join(d, n)) for n in sorted(os.listdir(d)) if n.endswith(".json")] if os.path.isdir(d) else []
        return [f for f in res if f.get("clave")]

    def buscar(self, eq: dict) -> dict | None:
        """La ficha que ya tenga este equipo (misma serie; si no tiene serie, misma placa)."""
        for f in self.fichas():
            e = f["equipo"]
            if eq["serie"] and e.get("serie"):
                if eq["serie"].upper() == e["serie"].upper() and eq["marca"].upper() == e.get("marca", "").upper():
                    return f
            elif eq["huella"] and eq["huella"] == e.get("huella"):
                return f
        return None

    def pendientes(self) -> list[dict]:
        return [f for f in self.fichas() if (f.get("envio") or {}).get("estado") != "confirmado"]

    def ruta_foto(self, f: dict, nombre: str) -> str:
        return os.path.join(self.carpeta, "fotos", f["clave"], os.path.basename(nombre))

    def leer_fotos(self, f: dict) -> list[bytes]:
        res = []
        for n in f.get("fotos") or []:
            try:
                with open(self.ruta_foto(f, n), "rb") as fh:
                    res.append(fh.read())
            except OSError:
                pass
        return res

    def leer_evidencias(self, f: dict) -> dict[str, bytes]:
        res = {}
        for k, n in (f.get("evidencias") or {}).items():
            try:
                with open(self.ruta_foto(f, n), "rb") as fh:
                    res[k] = fh.read()
            except OSError:
                pass
        return res

    def ruta_informe(self, f: dict) -> str:
        return os.path.join(self.carpeta, "informes", f["clave"] + ".pdf")

    def imagenes(self, f: dict) -> list[tuple[str, bytes]]:
        """Todo lo que va en la ficha: la evidencia de las pruebas y las fotos del técnico."""
        ev = self.leer_evidencias(f)
        return ([(nombre, ev[k]) for k, nombre in EVIDENCIAS if k in ev]
                + [(f"Foto {n}", _para_ficha(b)) for n, b in enumerate(self.leer_fotos(f), 1)])

    def _guardar_fotos(self, f: dict, fotos: list[bytes], evidencias: dict[str, bytes]) -> None:
        for k, b in evidencias.items():
            if b:
                f["evidencias"][k] = f"{k}-{hashlib.sha256(b).hexdigest()[:12]}.jpg"
                self._guardar_foto(self.ruta_foto(f, f["evidencias"][k]), b)
        for b in fotos[:MAX_FOTOS]:
            n = hashlib.sha256(b).hexdigest()[:12] + ".jpg"
            if n in f["fotos"]:
                continue     # la misma foto dos veces
            self._guardar_foto(self.ruta_foto(f, n), b)
            f["fotos"].append(n)

    @staticmethod
    def _guardar_foto(ruta: str, b: bytes) -> None:
        if not os.path.isfile(ruta) or os.path.getsize(ruta) != len(b):
            os.makedirs(os.path.dirname(ruta), exist_ok=True)
            with open(ruta, "wb") as fh:
                fh.write(b)

    def _guardar_ficha(self, f: dict) -> None:
        _escribir(os.path.join(self.carpeta, "equipos", f["clave"] + ".json"), f)

    def guardar(self, eq: dict, ficha: dict, revision: dict, tecnico: str, version: str, umbral: int = 60,
                fotos: list[bytes] = (), evidencias: dict[str, bytes] | None = None, informe: bytes = b"") -> dict:
        """Guarda (o actualiza) el equipo y rehace su ficha en PDF."""
        codigo = (ficha.get("codigo") or "").strip()
        antes = self.buscar(eq)
        if not eq["serie"] and not eq["huella"]:     # sin nada que lo identifique: el mismo código en el mismo modelo
            antes = next((f for f in self.fichas() if codigo and not f["equipo"]["serie"] and not f["equipo"]["huella"]
                          and (f["ficha"].get("codigo") or "").upper() == codigo.upper()
                          and nombre_equipo(f).upper() == nombre_equipo({"equipo": eq}).upper()), None)
        otras = [f for f in self.fichas() if not antes or f["clave"] != antes["clave"]]
        if codigo and any((f["ficha"].get("codigo") or "").strip().upper() == codigo.upper() for f in otras):
            raise ValueError(f"El código «{codigo}» ya lo tiene otro equipo de esta empresa")
        if not eq["serie"] and not eq["huella"] and not codigo:
            raise ValueError("Este equipo no trae serie: ponle un código de inventario para poder identificarlo")
        if antes:
            clave = antes["clave"]
        else:
            base = clave = limpio(eq["serie"] or codigo or f"SIN-SERIE-{eq['huella'][:8]}").replace(" ", "-").upper()
            usadas = {f["clave"] for f in otras}
            n = 2
            while clave in usadas:   # dos marcas con la misma serie
                clave, n = f"{base}-{n}", n + 1
        estado, hallazgos = evaluar(eq, revision, ficha.get("estado_fisico", ""), umbral)
        f = {"clave": clave, "fecha": time.strftime("%Y-%m-%d %H:%M:%S"), "tecnico": tecnico, "version": version,
             "equipo": eq, "ficha": {k: str(ficha.get(k) or "").strip() for k, _n in FICHA}, "revision": revision,
             "calificacion": estado, "hallazgos": hallazgos, "orden": dict(self.orden), "cliente": dict(self.cliente),
             "fotos": [], "evidencias": {}, "informe": bool(informe), "envio": nuevo_envio()}
        self._guardar_fotos(f, list(fotos), evidencias or {})
        if informe:
            self._guardar_foto(self.ruta_informe(f), b"")     # siempre el último
            with open(self.ruta_informe(f), "wb") as fh:
                fh.write(informe)
        _escribir(os.path.join(self.carpeta, "empresa.json"), {**self.datos, "nombre": self.nombre})
        self._guardar_ficha(f)
        if antes and antes.get("orden") == f["orden"]:     # las que se quitaron de esta visita; las de otras se quedan
            for n in _archivos_de(antes) - _archivos_de(f):
                try:
                    os.remove(self.ruta_foto(f, n))
                except OSError:
                    pass
        ficha_pdf(self.nombre, f, os.path.join(self.carpeta, "fichas", clave + ".pdf"), self.imagenes(f))
        return f

    def reportes(self) -> tuple[str, str]:
        """Rehace el reporte general en PDF y el inventario para Excel."""
        fichas = self.fichas()
        pdf = os.path.join(self.carpeta, f"Reporte {self.nombre}.pdf")
        tabla = os.path.join(self.carpeta, f"Inventario {self.nombre}.csv")
        reporte_pdf(self.nombre, fichas, pdf)
        inventario_csv(fichas, tabla)
        programas_csv(fichas, os.path.join(self.carpeta, f"Programas {self.nombre}.csv"))
        return pdf, tabla


def _archivos_de(f: dict) -> set[str]:
    return set(f.get("fotos") or []) | set((f.get("evidencias") or {}).values())


def nuevo_envio() -> dict:
    return {"id": str(uuid.uuid4()), "estado": "pendiente"}


def empresas(raiz: str) -> list[str]:
    if not os.path.isdir(raiz):
        return []
    return sorted((n for n in os.listdir(raiz) if os.path.isdir(os.path.join(raiz, n))), key=str.lower)


# ------------------------------------------------------------------------------------------- reportes
_COLOR = {"Bueno": "verde", "Requiere atención": "azul", "Crítico": "rojo"}


def nombre_equipo(f: dict) -> str:
    e = f["equipo"]
    return " ".join(x for x in (e.get("marca"), e.get("modelo")) if x) or "Equipo sin marca"


def texto_disco(d: dict) -> str:
    vida = f", {d['vida']} % de vida" if d.get("vida") is not None else ""
    horas = f", {d['horas']} horas de uso" if d.get("horas") else ""
    grados = f", {d['temperatura']} °C" if d.get("temperatura") else ""
    return f"{d['tipo']} {d['modelo']} {d['gb']} GB: {d['salud']}{vida}{horas}{grados}"


def texto_temperaturas(eq: dict) -> str:
    t = eq.get("temperaturas") or {}
    v = [f"{n} {t[k]} °C" for k, n in (("cpu", "Procesador"), ("gpu", "video")) if t.get(k)]
    uso = f" (procesador al {t['uso']:.0f} % de uso)" if t.get("uso") is not None else ""
    return ", ".join(v) + uso if v else "Sin dato" if t else ""


def datos_equipo(eq: dict) -> list[tuple[str, str]]:
    """Los datos detectados, listos para mostrar (ventana y PDF)."""
    if eq.get("manual"):
        return [("Equipo", " ".join(x for x in (eq["marca"], eq["modelo"]) if x)), ("Tipo", eq["tipo"]),
                ("Marca", eq["marca"]), ("Modelo", eq["modelo"]), ("Serie", eq["serie"] or "No la trae")]
    ram, w, ds, b, s = eq["ram"], eq["windows"], eq["disco_sistema"], eq["bateria"], eq["seguridad"]
    filas = [("Equipo", " ".join(x for x in (eq["marca"], eq["modelo"]) if x)), ("Serie", eq["serie"] or "No la trae"),
             ("Procesador", eq["procesador"]),
             ("Memoria RAM", ram["detalle"] + (f" de {ram['ranuras']} ranuras" if ram["ranuras"] else "")),
             ("Placa base", eq["placa"]), ("BIOS", eq["bios"]), ("Video", ", ".join(eq["video"]))]
    filas += [("Disco", texto_disco(d)) for d in eq["discos"]]
    filas.append(("Temperaturas", texto_temperaturas(eq)))
    if ds["gb"]:
        filas.append(("Espacio de Windows", f"{ds['libre_gb']} GB libres de {ds['gb']}"))
    if b.get("salud") is not None:
        filas.append(("Batería", f"{b['salud']} % de salud"))
    filas += [("Windows", f"{w['nombre']} {w['version']}".strip()), ("Licencia de Windows", w["licencia"]),
              ("Última actualización", w["ultima_actualizacion"]), ("Office", eq["office"]["texto"]),
              ("Antivirus", ", ".join(f"{a['nombre']} ({'activo' if a['activo'] else 'apagado'})" for a in s["antivirus"])
               or "Sin dato"),
              ("Firewall", (eq.get("software") or {}).get("cortafuegos", "")),
              ("Disco cifrado", s["cifrado"]), ("TPM", s["tpm"] or "Sin dato"),
              ("Red", ", ".join(eq["red"]["cable"] + eq["red"]["wifi"]))]
    filas += [("Monitor", " ".join(str(x) for x in (m.get("marca"), m.get("modelo"),
                                                    f"S/N {m['serie']}" if m.get("serie") not in ("", "0", None) else "") if x))
              for m in eq["monitores"]]
    filas += [("Impresora", i) for i in eq["impresoras"]]
    return [(k, v) for k, v in filas if v]


def ficha_pdf(empresa: str, f: dict, ruta: str, imagenes: list[tuple[str, bytes]] = ()) -> str:
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    doc = pdf_simple.Documento()
    doc.escribir(f"FICHA DE EQUIPO - {empresa}", 14, True, "azul")
    doc.escribir(f"Levantamiento: {f['fecha'][:16]}    Técnico: {f['tecnico'] or '-'}    Ficha: {f['clave']}"
                 + (f"    Orden: {f['orden']['orden']}" if (f.get("orden") or {}).get("orden") else ""), 8, color="gris")
    doc.espacio(8)
    doc.escribir(f"{nombre_equipo(f)}: {f['calificacion'].upper()}", 12, True, _COLOR[f["calificacion"]])
    doc.espacio(8)
    doc.barra("Ubicación")
    for k, nombre in FICHA:
        if f["ficha"].get(k):
            doc.fila(nombre, f["ficha"][k], 9)
    doc.espacio(10)
    doc.barra("Datos del equipo")
    for k, v in datos_equipo(f["equipo"]):
        doc.fila(k, v, 9)
    doc.espacio(10)
    doc.barra("Revisión del técnico")
    for k, nombre, _p in REVISION:
        doc.fila(nombre, f["revision"].get(k) or RESPUESTAS[0], 9)
    doc.espacio(10)
    doc.barra("Hallazgos y recomendaciones")
    _hallazgos(doc, f)
    if imagenes:
        doc.nueva_pagina()
        doc.barra("Fotos y evidencia")
        for titulo, b in imagenes:
            doc.espacio(4)
            try:
                doc.imagen(b, titulo, 680 if titulo == EVIDENCIAS[0][1] else 330)     # con varios discos es una foto alta
            except (OSError, ValueError):     # dañada en la memoria: la ficha sale sin ella
                doc.escribir(f"{titulo}: no se pudo leer", 8, color="gris")
    _software(doc, f["equipo"].get("software") or {})
    return doc.guardar(ruta)


def _software(doc, sw: dict) -> None:
    lista = sw.get("programas") or []

    def seccion():     # que el título no quede solo al final de la hoja
        doc.nueva_pagina() if doc.y < 130 else doc.espacio(10)

    if sw.get("licencias") or sw.get("windows_de_fabrica"):
        seccion()
        doc.barra("Licencias")
        for x in sw.get("licencias") or []:
            vence = f", vence en {x['vence_dias']} días" if x.get("vence_dias") else ""
            doc.fila(x["producto"], f"{x['estado']} - {x['tipo']}{vence}", 8, ancho_campo=60)
        doc.fila("La placa trae licencia de Windows de fábrica", "Sí" if sw.get("windows_de_fabrica") else "No", 8,
                 ancho_campo=60)
    pago = programas.de_pago(sw)
    if pago:
        seccion()
        doc.barra("Programas que necesitan licencia (por confirmar)")
        for p in pago:
            doc.fila(p["nombre"], f"{p['uso']}: {p['licencia']}", 8, ancho_campo=60)
    if lista:
        seccion()
        doc.barra(f"Programas instalados ({sum(1 for p in lista if not p['componente'])})")
        for p in lista:
            if not p["componente"]:
                doc.fila(p["nombre"], "  ".join(v for v in (p["version"], p["editor"]) if v), 7, ancho_campo=66)
        comp = [p["nombre"] for p in lista if p["componente"]]
        if comp:
            doc.espacio(6)
            doc.escribir(f"Componentes y controladores ({len(comp)}): " + ", ".join(comp), 7, color="gris")
    if sw.get("arranque"):
        seccion()
        doc.barra("Arrancan con Windows")
        doc.escribir(", ".join(sw["arranque"]), 8)


def _hallazgos(doc, f: dict) -> None:
    if not f["hallazgos"]:
        doc.escribir("Sin novedades.", 9)
    for h in f["hallazgos"]:
        marca, color = {"critico": ("CRÍTICO", "rojo"), "atencion": ("ATENCIÓN", "azul"),
                        "sugerencia": ("SUGERENCIA", "gris")}[h["nivel"]]
        doc.escribir(f"{marca}: {h['texto']}", 9, True, color)
        doc.escribir(h["accion"], 9, sangria=12)


def reporte_pdf(empresa: str, fichas: list[dict], ruta: str, memoria: str = "") -> str:
    """'memoria': de quién son estos equipos, cuando varios llenan la misma orden."""
    doc = pdf_simple.Documento()
    doc.escribir("LEVANTAMIENTO DE EQUIPOS", 16, True, "azul")
    doc.escribir(empresa, 13, True)
    fechas = sorted(f["fecha"][:10] for f in fichas)
    if fechas:
        doc.escribir(f"Del {pagina.fecha_corta(fechas[0])} al {pagina.fecha_corta(fechas[-1])}", 9, color="gris")
    doc.espacio(10)
    doc.barra("Resumen")
    doc.fila("Equipos levantados", str(len(fichas)), 10)
    if memoria:
        doc.fila("Memoria", f"{memoria} (solo los equipos de esta memoria)", 10)
    for estado in _COLOR:
        doc.fila(estado, str(sum(1 for f in fichas if f["calificacion"] == estado)), 10)
    tipos = {t: sum(1 for f in fichas if (f["ficha"].get("tipo") or f["equipo"]["tipo"]) == t) for t in TIPOS}
    doc.fila("Por tipo", ", ".join(f"{t}: {n}" for t, n in tipos.items() if n) or "-", 10)
    cuenta: dict[tuple, int] = {}
    for f in fichas:
        for k in {(p["nombre"], p["licencia"]) for p in programas.de_pago(f["equipo"].get("software") or {})}:
            cuenta[k] = cuenta.get(k, 0) + 1
    if cuenta:
        doc.espacio(10)
        doc.barra("Programas que necesitan licencia (por confirmar)")
        for (nombre, revisar), n in sorted(cuenta.items(), key=lambda c: (-c[1], c[0])):
            doc.fila(nombre, f"{n} equipo(s). {revisar}", 8, ancho_campo=60)
    doc.espacio(10)
    doc.barra("Equipos")
    for n, f in enumerate(fichas, 1):
        if doc.y < 150:
            doc.nueva_pagina()
        doc.espacio(5)
        doc.escribir(f"{n}. {nombre_equipo(f)}: {f['calificacion']}", 10, True, _COLOR[f["calificacion"]])
        x, e = f["ficha"], f["equipo"]
        sitio = " / ".join(v for v in (x.get("sede"), x.get("area"), x.get("responsable")) if v)
        doc.escribir("   ".join(v for v in (f"Código: {x['codigo']}" if x.get("codigo") else "",
                                            f"Serie: {e['serie'] or 'no la trae'}", sitio) if v), 8, color="gris", sangria=12)
        doc.escribir(x.get("tipo") or e["tipo"] if e.get("manual") else f"{e['procesador']}, {e['ram']['gb']} GB de RAM, "
                     + (", ".join(f"{d['tipo']} {d['gb']} GB" for d in e["discos"]) or "disco sin dato"), 8, sangria=12)
        for h in f["hallazgos"]:
            doc.escribir(f"- {h['texto']}. {h['accion']}.", 8, sangria=12,
                         color="rojo" if h["nivel"] == "critico" else "negro")
    return doc.guardar(ruta)


def celda(v) -> str:
    v = re.sub(r"\s+", " ", str(v if v is not None else ""))
    return "'" + v if v[:1] in ("=", "+", "-", "@") else v   # Excel lo tomaría como fórmula


def programas_csv(fichas: list[dict], ruta: str) -> str:
    """Un renglón por programa y equipo: con los filtros de Excel se ve en cuáles está cada uno."""
    with open(ruta, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["Programa", "Versión", "Editor", "Instalado", "Uso", "Licencia por revisar", "Código", "Equipo", "Serie",
                    "Área", "Responsable o puesto"])
        for f in fichas:
            e, x = f["equipo"], f["ficha"]
            for p in (e.get("software") or {}).get("programas") or []:
                w.writerow([celda(v) for v in (p["nombre"], p["version"], p["editor"], p["fecha"],
                                               "Componente" if p["componente"] else p["uso"], p["licencia"], x.get("codigo"),
                                               nombre_equipo(f), e["serie"], x.get("area"), x.get("responsable"))])
    return ruta


def inventario_csv(fichas: list[dict], ruta: str) -> str:
    """Para Excel en español: punto y coma y UTF-8 con marca."""
    with open(ruta, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["Código", "Tipo", "Marca", "Modelo", "Serie", "Sede", "Área", "Responsable o puesto", "Nombre en la red",
                    "Procesador", "RAM (GB)", "Discos", "Batería (%)", "Windows", "Licencia de Windows", "Office", "Antivirus",
                    "Monitores", "Impresoras", "Estado físico", "Calificación", "Hallazgos", "Observaciones", "Técnico", "Fecha", "Orden",
                    "Temp. procesador (°C)"])
        for f in fichas:
            e, x = f["equipo"], f["ficha"]
            w.writerow([celda(v) for v in (
                x.get("codigo"), x.get("tipo") or e["tipo"], e["marca"], e["modelo"], e["serie"], x.get("sede"), x.get("area"),
                x.get("responsable"), x.get("nombre_red"), e["procesador"], e["ram"]["gb"] or "",
                " | ".join(texto_disco(d) for d in e["discos"]), e["bateria"].get("salud"), e["windows"].get("nombre"),
                e["windows"].get("licencia"), e["office"]["texto"], ", ".join(a["nombre"] for a in e["seguridad"]["antivirus"]),
                " | ".join(f"{m.get('marca', '')} {m.get('modelo', '')} {m.get('serie', '')}".strip() for m in e["monitores"]),
                " | ".join(e["impresoras"]), x.get("estado_fisico"), f["calificacion"],
                " | ".join(h["texto"] for h in f["hallazgos"]), x.get("observaciones"), f["tecnico"], f["fecha"][:10],
                (f.get("orden") or {}).get("orden"), (e.get("temperaturas") or {}).get("cpu"))])
    return ruta


# ------------------------------------------------------------------------------------------- página
RECHAZO = (200, 400, 404, 409, 413)     # la página dijo que no: repetir lo mismo no sirve
MAX_PROGRAMAS = 1000


def error_texto(e: pagina.ErrorPagina) -> str:
    """El motivo de la página tal cual; los errores de conexión, sin prometer que se reintenta solo."""
    if e.codigo == 0:
        return "Sin conexión con la página."
    if e.codigo >= 500:
        return "La página no respondió."
    return e.para_tecnico() if e.codigo in (-1, 401, 429) else e.motivo


def _buscar_ordenes(clave: str, accion: str, **campos) -> list[dict]:
    # con 'programa' la página manda una sola fila por visita (sin él, una por cada equipo)
    return pagina.llamar(clave, accion, programa=PROGRAMA, **campos).get("ordenes", [])


def ordenes(clave: str, texto: str = "") -> list[dict]:
    """Visitas (OD) abiertas; si se escribió un número que no sale en la lista, se busca directo."""
    texto = texto.strip()
    res = _buscar_ordenes(clave, "listar", texto=texto, solo_pruebas=False, limite=100)
    if not res and re.search(r"\d", texto):
        res = _buscar_ordenes(clave, "buscar", orden=texto)
    return [o for o in res if o.get("tipo_orden", "OD") == "OD"]


def clientes(clave: str, texto: str = "") -> list[dict]:
    """Empresas con póliza que tiene la página."""
    return pagina.llamar(clave, "poliza_clientes", texto=texto.strip()).get("clientes", [])


def buscar_en_pagina(clave: str, destino: dict, eq: dict) -> dict:
    """Lo que la página ya sabe del equipo (lo pudo levantar un compañero con otra memoria): {fecha, tecnico, ficha, revision,
    tiene}. {} si no está."""
    r = pagina.llamar(clave, "poliza_buscar", **destino, programa=PROGRAMA, serie=eq["serie"], marca=eq["marca"], huella=eq["huella"])
    return r.get("equipo") or {}


def falta_subir(tiene, ev: dict[str, bytes], informe: bytes) -> list[str]:
    """La evidencia que hay ahora y que el equipo no tenía."""
    nombres = {"discos": "foto de los discos", "velocidad": "prueba de lectura y escritura", "temperaturas": "foto de temperaturas"}
    return [n for k, n in nombres.items() if ev.get(k) and k not in tiene] + (
        ["informe de hardware"] if informe and "informe" not in tiene else [])


def con_destino(f: dict) -> bool:
    return bool((f.get("orden") or {}).get("orden") or (f.get("cliente") or {}).get("id"))


def numero_escrito(t: str) -> str:
    """'od 12' -> 'OD-0012', como la muestra la página."""
    t = limpio(t).upper()
    m = re.fullmatch(r"([A-Z]+)[\s-]*(\d+)", t)
    return f"{m[1]}-{int(m[2]):04}" if m else t


def misma_orden(escrita: str, de_la_pagina: str) -> bool:
    """'12', 'OD12' y 'od-0012' son la OD-0012; 'OS-12' no."""
    def partes(t):
        return re.sub(r"[^A-Z]", "", t.upper()), pagina.numero_orden(t)
    (a, n), (b, m) = partes(escrita), partes(de_la_pagina)
    return bool(n) and n == m and (not a or a == b)


def resolver_ordenes(clave: str, emp: Empresa) -> list[str]:
    """Enlaza las órdenes que se escribieron a mano (sin internet). -> los avisos de las que no se encontraron."""
    vistas: dict[str, dict] = {}
    avisos = []
    for f in emp.pendientes():
        o = f.get("orden") or {}
        if o.get("id") or not o.get("orden"):
            continue
        num = o["orden"]
        if num not in vistas:
            iguales = {x["id"]: x for x in _buscar_ordenes(clave, "buscar", orden=num) if misma_orden(num, x.get("orden", ""))}
            x = next(iter(iguales.values())) if len(iguales) == 1 else None
            vistas[num] = {"orden": x["orden"], "id": x["id"]} if x else {}
            if not x:
                avisos.append(f"No se encontró abierta la orden {num}: usa «Elegir en la página».")
        if vistas[num]:
            f["orden"] = vistas[num]
            emp._guardar_ficha(f)
    if vistas.get(emp.orden.get("orden")):
        emp.datos["orden"] = vistas[emp.orden["orden"]]
        _escribir(os.path.join(emp.carpeta, "empresa.json"), emp.datos)
    return avisos


def listos(emp: Empresa, solo_nuevos: bool = False) -> list[dict]:
    """Pendientes que ya tienen a dónde ir. 'solo_nuevos': sin los que la página rechazó (esos, solo con el botón)."""
    return [f for f in emp.pendientes() if con_destino(f) and not (solo_nuevos and f["envio"].get("rechazado"))]


def enviar(clave: str, emp: Empresa, f: dict, pc: str) -> dict:
    """Manda un equipo a su orden (o directo a la empresa), con su ficha en PDF. Reintentar usa el mismo envio_id: la página no lo repite."""
    orden = f.get("orden") or {}
    if not orden.get("id") and (orden.get("orden") or not con_destino(f)):
        raise ValueError("Primero elige la orden de la visita o la empresa en la página")
    destino = {"orden_id": orden["id"]} if orden.get("id") else {"cliente_id": f["cliente"]["id"]}
    pdf = os.path.join(emp.carpeta, "fichas", f["clave"] + ".pdf")
    if not os.path.isfile(pdf):
        ficha_pdf(emp.nombre, f, pdf, emp.imagenes(f))
    eq = f["equipo"]
    lista = (eq.get("software") or {}).get("programas") or []
    if len(lista) > MAX_PROGRAMAS:     # el tope de la página: salen primero los componentes
        eq = {**eq, "software": {**eq["software"], "programas": sorted(lista, key=lambda p: p["componente"])[:MAX_PROGRAMAS]}}
    archivos = [({"nombre": f"ficha-{f['clave']}.pdf", "tipo": "application/pdf", "tam": os.path.getsize(pdf)}, pdf)]
    if f.get("informe") and os.path.isfile(emp.ruta_informe(f)):
        archivos.append(({"nombre": f"informe-{f['clave']}.pdf", "tipo": "application/pdf",
                          "tam": os.path.getsize(emp.ruta_informe(f))}, emp.ruta_informe(f)))
    ev = f.get("evidencias") or {}
    for nombre, n in [(k, ev[k]) for k, _t in EVIDENCIAS if k in ev] + [(f"foto-{i}", n) for i, n in enumerate(f.get("fotos") or [], 1)]:
        ruta = emp.ruta_foto(f, n)
        if os.path.isfile(ruta) and len(archivos) < MAX_ARCHIVOS:     # las que no quepan ya van dentro de la ficha
            archivos.append(({"nombre": f"{nombre}-{f['clave']}.jpg", "tipo": "image/jpeg", "tam": os.path.getsize(ruta)}, ruta))
    try:
        r = pagina.llamar(clave, "poliza_equipo", **destino, empresa=emp.nombre, envio_id=f["envio"]["id"], pc=pc,
                          programa=PROGRAMA, version=f["version"], fecha=f["fecha"], tecnico=f["tecnico"],
                          equipo=eq, ficha=f["ficha"], revision=f["revision"], calificacion=f["calificacion"],
                          hallazgos=f["hallazgos"], archivos=[a for a, _r in archivos])
        c = _subir(clave, r, f["envio"]["id"], archivos)
    except pagina.ErrorPagina as e:
        f["envio"].update(estado="pendiente", error=error_texto(e), rechazado=e.codigo in RECHAZO)
        emp._guardar_ficha(f)
        raise
    f["envio"].update(estado="confirmado", equipo_id=r.get("equipo_id"), accion=r.get("resultado"),
                      fecha=time.strftime("%Y-%m-%d %H:%M:%S"))
    for k in ("error", "rechazado"):
        f["envio"].pop(k, None)
    if c.get("rechazados"):
        f["envio"]["aviso"] = "La página guardó el equipo, pero no aceptó su ficha o alguna foto."
    emp._guardar_ficha(f)
    anotar_reporte(emp, destino)
    return r


def _subir(clave: str, r: dict, envio_id: str, archivos: list) -> dict:
    for pos, url in (r.get("subir") or {}).items():
        pagina.subir(url, archivos[int(pos)][1], archivos[int(pos)][0]["tipo"])
    c = pagina.llamar(clave, "poliza_confirmar", envio_id=envio_id)
    if c.get("pendientes"):
        raise pagina.ErrorPagina(503, "Los reportes o las fotos no terminaron de llegar a la página")
    return c


# el reporte general de cada orden (o empresa) se rehace y se sube cuando cambian sus equipos. Van en su propio archivo:
# empresa.json lo puede estar cambiando la ventana mientras se envía
def reportes_pendientes(emp: Empresa, solo_nuevos: bool = False) -> list[dict]:
    """'solo_nuevos': sin los que la página rechazó (esos, solo con el botón o cuando cambien sus equipos)."""
    d = _leer(os.path.join(emp.carpeta, "reportes.json"))
    return (d.get("pendientes") or []) + ([] if solo_nuevos else d.get("rechazados") or [])


def anotar_reporte(emp: Empresa, destino: dict) -> None:
    nuevos = reportes_pendientes(emp, True)
    malos = [d for d in reportes_pendientes(emp) if d not in nuevos and d != destino]
    _escribir(os.path.join(emp.carpeta, "reportes.json"),
              {"pendientes": nuevos + [destino] * (destino not in nuevos), "rechazados": malos})


def del_destino(emp: Empresa, destino: dict) -> list[dict]:
    """Los equipos de esta memoria que son de esa orden ({orden_id}) o que van directo a esa empresa ({cliente_id})."""
    return [f for f in emp.fichas() if (f.get("orden") or {}).get("id") == destino.get("orden_id")
            and ("orden_id" in destino or (f.get("cliente") or {}).get("id") == destino["cliente_id"])]


def destino_actual(emp: Empresa) -> dict:
    """A dónde va lo que se guarde ahora. {} si no se ha elegido, o si la orden se escribió y no se ha enlazado."""
    if emp.orden.get("orden"):
        return {"orden_id": emp.orden["id"]} if emp.orden.get("id") else {}
    return {"cliente_id": emp.cliente["id"]} if emp.cliente.get("id") else {}


def cuenta_total(emp: Empresa) -> dict:
    """{n, hora}: cuántos equipos lleva la orden sumando todas las memorias, lo último que dijo la página. {} si no se sabe."""
    c = _leer(os.path.join(emp.carpeta, "cuenta.json"))
    d = destino_actual(emp)
    return c if d and c.get("destino") == d else {}


def anotar_cuenta(emp: Empresa, n) -> None:
    d = destino_actual(emp)
    if d and isinstance(n, int):
        _escribir(os.path.join(emp.carpeta, "cuenta.json"), {"destino": d, "n": n, "hora": time.strftime("%Y-%m-%d %H:%M")})


def consultar_cuenta(clave: str, emp: Empresa) -> None:
    """Varios compañeros llenan la misma orden con memorias distintas: el total solo lo sabe la página."""
    d = destino_actual(emp)
    if "orden_id" in d:
        filas = _buscar_ordenes(clave, "buscar", orden=emp.orden["orden"])
        anotar_cuenta(emp, next((o.get("levantados") for o in filas if o.get("id") == d["orden_id"]), None))
    elif d:
        filas = clientes(clave, "")
        anotar_cuenta(emp, next((c.get("equipos") for c in filas if c.get("id") == d["cliente_id"]), None))


def texto_cuenta(emp: Empresa) -> str:
    d = destino_actual(emp)
    fichas = del_destino(emp, d) if d else emp.fichas()
    falta = sum(1 for f in emp.fichas() if (f.get("envio") or {}).get("estado") != "confirmado")
    c = cuenta_total(emp)
    hora = "" if not c else c["hora"][11:] if c["hora"][:10] == time.strftime("%Y-%m-%d") else pagina.fecha_corta(c["hora"])
    return (f"Esta memoria: {len(fichas)}" + (f" ({falta} sin enviar)" if falta else "")
            + (f"   Todas: {c['n']} ({hora})" if c else ""))


def id_memoria(ruta: str) -> str:
    """Distingue las memorias de los compañeros aunque tengan el mismo nombre: el número que Windows le da a cada unidad."""
    n = ctypes.c_uint32()
    ctypes.windll.kernel32.GetVolumeInformationW(os.path.splitdrive(os.path.abspath(ruta))[0] + "\\", None, 0, ctypes.byref(n),
                                                 None, None, None, 0)
    return hashlib.sha256(f"memoria {n.value}".encode()).hexdigest()[:12] if n.value else ""


def enviar_reportes(clave: str, emp: Empresa, pc: str, tecnico: str, version: str, solo_nuevos: bool = False) -> list[str]:
    """Sube el reporte general y las tablas de Excel de cada orden con equipos nuevos. -> avisos; lo que falle sigue pendiente."""
    avisos, faltan = [], []
    enviar_ahora = reportes_pendientes(emp, solo_nuevos)
    malos = [d for d in reportes_pendientes(emp) if d not in enviar_ahora]
    for destino in enviar_ahora:
        fichas = del_destino(emp, destino)
        if not fichas:
            continue
        with tempfile.TemporaryDirectory(prefix="levantamiento_") as d:
            archivos = []
            for hacer, nombre, tipo in (
                    (lambda fs, r: reporte_pdf(emp.nombre, fs, r, " - ".join(x for x in (pc, tecnico) if x)), f"Reporte {emp.nombre}.pdf", "application/pdf"),
                    (inventario_csv, f"Inventario {emp.nombre}.csv", "text/csv"),
                    (programas_csv, f"Programas {emp.nombre}.csv", "text/csv")):
                ruta = hacer(fichas, os.path.join(d, nombre))
                archivos.append(({"nombre": nombre, "tipo": tipo, "tam": os.path.getsize(ruta)}, ruta))
            envio = str(uuid.uuid4())
            try:
                # la fecha es la del último equipo, no la del envío: así entra aunque ya hayan cerrado la orden
                r = pagina.llamar(clave, "poliza_reporte", **destino, empresa=emp.nombre, envio_id=envio, pc=pc, memoria=id_memoria(emp.carpeta), programa=PROGRAMA,
                                  version=version, fecha=max(f["fecha"] for f in fichas), tecnico=tecnico, equipos=len(fichas),
                                  archivos=[a for a, _r in archivos])
                if _subir(clave, r, envio, archivos).get("rechazados"):
                    avisos.append("La página no aceptó algún archivo del reporte general")
            except pagina.ErrorPagina as e:
                (malos if e.codigo in RECHAZO else faltan).append(destino)
                avisos.append(f"El reporte general no subió y queda pendiente ({error_texto(e).rstrip('.')})")
    _escribir(os.path.join(emp.carpeta, "reportes.json"), {"pendientes": faltan, "rechazados": malos})
    return avisos
