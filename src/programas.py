"""
Programas instalados y licencias de un equipo (para el levantamiento). Solo lectura.

Nunca se leen ni se guardan claves de producto: de cada licencia queda el producto, el tipo (OEM, Retail, volumen...) y el
estado. De la que trae la placa de fábrica solo se anota si existe. Tampoco se guardan usuarios ni rutas.
"""

from __future__ import annotations

import json
import re

import detectar

_PS = r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$r=[ordered]@{}
$u='Microsoft\Windows\CurrentVersion\Uninstall\*'
$rutas=@("Registry::HKEY_LOCAL_MACHINE\SOFTWARE\$u","Registry::HKEY_LOCAL_MACHINE\SOFTWARE\WOW6432Node\$u")
# los instalados solo para una persona (Chrome, Zoom...): los de las sesiones abiertas, sin anotar de quién son
$rutas+=@(Get-ChildItem Registry::HKEY_USERS | ? { $_.PSChildName -match '^S-1-(5-21|12-1)-[\d-]+$' } | % { "Registry::HKEY_USERS\$($_.PSChildName)\Software\$u" })
$r.programas=@(Get-ItemProperty $rutas | ? { $_.DisplayName -and $_.SystemComponent -ne 1 -and -not $_.ParentKeyName -and $_.ReleaseType -notmatch 'Update|Hotfix' } |
  % { [ordered]@{nombre="$($_.DisplayName)".Trim(); version="$($_.DisplayVersion)".Trim(); editor="$($_.Publisher)".Trim(); fecha="$($_.InstallDate)".Trim()} })
$l=@(Get-CimInstance SoftwareLicensingProduct -Filter "PartialProductKey IS NOT NULL")
$l+=@(Get-CimInstance OfficeSoftwareProtectionProduct -Filter "PartialProductKey IS NOT NULL")
$r.licencias=@($l | % { [ordered]@{producto="$($_.Name)"; estado=[int]$_.LicenseStatus; canal="$($_.ProductKeyChannel)"; detalle="$($_.Description)"; minutos=[long]$_.GracePeriodRemaining} })
$s=Get-CimInstance SoftwareLicensingService
$r.de_fabrica=[bool]$s.OA3xOriginalProductKey
$r.arranque=@(Get-CimInstance Win32_StartupCommand | % { "$($_.Name)" } | sort -Unique)
$f=@(Get-NetFirewallProfile -PolicyStore ActiveStore)
$r.cortafuegos=if($f.Count){[int](@($f | ? { "$($_.Enabled)" -ne 'True' }).Count -eq 0)}else{-1}
$r.reinicio=[bool]((Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') -or (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired'))
$r | ConvertTo-Json -Depth 4 -Compress
"""

COMPONENTE = re.compile(r"redistributable|runtime|\.net (framework|core|host|sdk)|webview2|directx|vulkan|windows sdk|"
                        r"visual c\+\+|update health|language pack|paquete de idioma|driver|controlador|chipset|"
                        r"click-to-run|prerequisites|\bodbc\b|ole db|native client", re.I)
# (patrón, uso, qué revisar de la licencia). El primero que coincida manda; "" = no necesita licencia de pago
CON_LICENCIA = [
    (r"acrobat.*reader|adobe reader|reader dc|sql server.*express|express edition|visual studio (code|installer)|"
     r"add-?in\b|complemento|free (physical )?viewer|\bfree\b", "", ""),
    (r"microsoft 365|aplicaciones de microsoft 365|microsoft office|\boffice (hogar|home|prof|standard|estándar|ltsc)|"
     r"microsoft (visio|project)|\b(visio|project) (prof|standard)", "Oficina", "Licencia de Microsoft"),
    (r"acrobat|photoshop|illustrator|indesign|premiere|after effects|lightroom|adobe creative", "Diseño", "Suscripción de Adobe"),
    (r"autocad|autodesk|revit|\binventor\b|solidworks|sketchup|coreldraw|archicad|rhinoceros|lumion", "Diseño",
     "Licencia del fabricante"),
    (r"\bmatlab\b|proteus|altium|labview|multisim|\bansys\b|orcad", "Ingeniería", "Licencia del fabricante"),
    (r"siigo|world ?office|helisa|contapyme|\bsap\b|\bodoo\b|novasoft|zeus|trident|ofimática|ofimatica|apolo|sysplus",
     "Contable", "Contrato con el proveedor"),
    (r"microsoft sql server \d+(?! .*(client|browser|writer|setup|types|policies|t-sql|management|shared|batch|xevent|"
     r"dmf|rsfx|common))", "Base de datos", "Licencia de SQL Server (la edición Express es gratis)"),
    (r"teamviewer|anydesk", "Acceso remoto", "El uso en empresas es de pago"),
    (r"winrar|winzip|nitro p|foxit.*(editor|phantom)|pdfelement|vmware workstation|parallels|nero\b|camtasia|snagit",
     "Utilidad", "Licencia de pago"),
    (r"kaspersky|eset|bitdefender|norton|mcafee|sophos|trend micro|panda|avast business|webroot", "Antivirus",
     "Suscripción"),
]
_REMOTO = re.compile(r"teamviewer|anydesk|rustdesk|ultravnc|tightvnc|realvnc|vnc server|supremo|logmein|splashtop|"
                     r"screenconnect|ammyy|aeroadmin|chrome remote desktop|dwservice|ultraviewer|getscreen", re.I)
_ACTIVADOR = re.compile(r"kms ?pico|kms ?auto|kms[ _-]?activat|re-?loader|hwidgen|microsoft toolkit|windows loader|"
                        r"aact\b|activador", re.I)
_SIN_SOPORTE = [
    (re.compile(r"microsoft office.*\b(2007|2010|2013)\b", re.I), "sin soporte hace años"),
    (re.compile(r"microsoft (office|visio|project).*\b(2016|2019)\b", re.I), "soporte terminado el 14/10/2025"),
    (re.compile(r"microsoft (office|visio|project).*\b2021\b", re.I), "soporte terminado el 13/10/2026"),
    (re.compile(r"adobe flash|shockwave", re.I), "retirado por Adobe"),
    (re.compile(r"microsoft silverlight", re.I), "retirado por Microsoft"),
    (re.compile(r"^python 2\.", re.I), "sin soporte desde 2020"),
    (re.compile(r"java(\(tm\))? (se )?[67]\b", re.I), "versión muy vieja"),
]
CANALES = (("VOLUME_KMS", "Volumen (KMS)"), ("VOLUME_MAK", "Volumen (MAK)"), ("OEM", "OEM (de fábrica)"),
           ("RETAIL", "Retail (comprada)"))


def tipo_licencia(canal: str, detalle: str = "") -> str:
    t = f"{canal} {detalle}".upper().replace(":", "_")
    if "TRIAL" in t or "EVAL" in t or "GRACE" in t:
        return "Prueba o evaluación"
    if re.search(r"(^|_| )SUB\b|SUBSCRIPTION", t):
        return "Suscripción"
    if "KMSCLIENT" in t or "KMS_CLIENT" in t:
        return "Volumen (KMS)"
    return next((n for c, n in CANALES if c in t), canal or "Sin dato")


def _fecha(f: str) -> str:
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", f or "")
    return f"{m[1]}-{m[2]}-{m[3]}" if m else ""


def ordenar(crudo: dict) -> dict:
    """La salida del script, sin repetidos y con lo que hay que revisar ya marcado."""
    vistos, lista = set(), []
    for p in detectar._lista(crudo.get("programas")):
        nombre = re.sub(r"\s+", " ", p.get("nombre") or "").strip()[:120]
        clave = (nombre.lower(), p.get("version") or "")
        if not nombre or clave in vistos or re.search(r"\(KB\d+\)", nombre):
            continue
        vistos.add(clave)
        componente = bool(COMPONENTE.search(nombre))
        uso, revisar = "", ""
        if not componente:
            uso, revisar = next(((u, r) for pat, u, r in CON_LICENCIA if re.search(pat, nombre, re.I)), ("", ""))
        lista.append({"nombre": nombre, "version": (p.get("version") or "")[:40], "editor": (p.get("editor") or "")[:80],
                      "fecha": _fecha(p.get("fecha")), "componente": componente, "uso": uso, "licencia": revisar})
    lista.sort(key=lambda p: (p["componente"], p["nombre"].lower()))
    licencias, ya = [], set()
    for x in detectar._lista(crudo.get("licencias")):
        lic = {"producto": (x.get("producto") or "").replace("(R)", ""), "tipo": tipo_licencia(x.get("canal") or "", x.get("detalle") or ""),
               "estado": detectar.ESTADO_LICENCIA.get(x.get("estado"), "Desconocido"),
               "vence_dias": round((x.get("minutos") or 0) / 1440) or None}
        clave = tuple(lic.values())
        if lic["producto"] and clave not in ya:
            ya.add(clave)
            licencias.append(lic)
    return {"programas": lista, "licencias": licencias, "windows_de_fabrica": bool(crudo.get("de_fabrica")),
            "arranque": [re.sub(r"_[0-9A-F]{16,}$", "", str(a))[:80] for a in detectar._lista(crudo.get("arranque")) if a],
            "cortafuegos": {0: "Apagado", 1: "Activo"}.get(crudo.get("cortafuegos"), "Sin dato"),
            "reinicio_pendiente": bool(crudo.get("reinicio"))}


def office_por_cuenta(sw: dict) -> None:
    """Microsoft 365 se activa con la cuenta: el registro clásico dice «no activado» aunque funcione."""
    sw["licencias"] = [x for x in sw["licencias"] if not (x["producto"].startswith("Office") and "Grace" in x["producto"])]
    for x in sw["licencias"]:
        if x["producto"].startswith("Office"):
            x["estado"] = "Por cuenta de Microsoft 365"


def leer() -> dict:
    try:
        crudo = json.loads(detectar.powershell(_PS, timeout=120) or "{}")
    except ValueError:
        crudo = {}
    return ordenar(crudo)


def hallazgos(sw: dict, en_dominio: bool, servidor: bool = False) -> list[tuple[str, str, str]]:
    """[(nivel, texto, acción)] para la calificación del equipo."""
    res = []
    nombres = [p["nombre"] for p in sw.get("programas") or []]
    act = [n for n in nombres if _ACTIVADOR.search(n)]
    if act:
        res.append(("atencion", "Activador no oficial instalado: " + ", ".join(act[:3]),
                    "Quitarlo y regularizar las licencias"))
    for n in nombres:
        motivo = next((m for pat, m in _SIN_SOPORTE if pat.search(n)), "")
        if motivo:
            res.append(("atencion", f"{n}: {motivo}", "Actualizarlo o quitarlo"))
    remotos = sorted({_REMOTO.search(n).group(0).lower() for n in nombres if _REMOTO.search(n)})
    if remotos:
        res.append(("sugerencia", "Acceso remoto instalado: " + ", ".join(remotos), "Confirmar que la empresa lo autoriza"))
    if any(x["tipo"] == "Volumen (KMS)" for x in sw.get("licencias") or []) and not en_dominio and not servidor:
        res.append(("sugerencia", "Licencia por volumen (KMS) en un equipo fuera de dominio",
                    "Confirmar con la empresa que tiene ese contrato"))
    if sw.get("cortafuegos") == "Apagado":
        res.append(("atencion", "El firewall de Windows está apagado (todo o en parte)", "Activarlo"))
    if sw.get("reinicio_pendiente"):
        res.append(("sugerencia", "Windows tiene un reinicio pendiente", "Reiniciar para terminar las actualizaciones"))
    return res


def de_pago(sw: dict) -> list[dict]:
    return [p for p in sw.get("programas") or [] if p.get("licencia")]
