"""
Windows 7 y 8: su PowerShell (2.0 en el 7) no tiene varias órdenes que usan los guiones de detectar, inventario y programas.
Aquí se definen esas órdenes con WMI, que está en todos, y los guiones quedan iguales para todos los Windows.

Reglas de PowerShell 2.0 que hay que respetar al tocar esto: no hay [ordered], ni -File, ni ConvertTo-Json; un foreach sobre
$null da una vuelta; y no se puede pedir una propiedad a toda una lista.
"""

from __future__ import annotations

import html
import json

_ORDENES = r"""
function _T($s){ [regex]::Replace("$s",'[^ !#-\[\]-~]',{param($m) '\u{0:x4}' -f [int][char]$m.Value}) }
function _J($v){
 if($null -eq $v){return 'null'}
 if($v -is [bool]){ if($v){return 'true'}else{return 'false'} }
 if($v -is [string] -or $v -is [char]){ return '"'+(_T $v)+'"' }
 if($v -is [Collections.IDictionary]){ $p=@(); foreach($k in @($v.Keys)){ $p+='"'+(_T $k)+'":'+(_J $v[$k]) }; return '{'+($p -join ',')+'}' }
 if($v -is [Collections.IEnumerable]){ $p=@(); foreach($x in $v){ $p+=(_J $x) }; return '['+($p -join ',')+']' }
 if($v -is [ValueType] -and $v -isnot [datetime] -and $v -isnot [enum]){ return ([IFormattable]$v).ToString($null,[Globalization.CultureInfo]::InvariantCulture) }
 return '"'+(_T $v)+'"'
}
function ConvertTo-Json { param([int]$Depth,[switch]$Compress) process { [Console]::Out.WriteLine((_J $_)) } }
function Get-CimInstance { param([string]$ClassName,[string]$Filter,[string]$Namespace='root/cimv2')
 $a=@{Class=$ClassName; Namespace=$Namespace.Replace('/','\'); ErrorAction='SilentlyContinue'}
 if($Filter -and $ClassName -ne 'Win32_PnPEntity'){ $a.Filter=$Filter }
 $o=Get-WmiObject @a
 if($null -eq $o){return}
 switch($ClassName){
  'Win32_OperatingSystem' { $o | Select-Object @{n='Caption';e={"$($_.Caption)".Trim()+$(if($_.CSDVersion){' '+$_.CSDVersion})}},OSArchitecture,BuildNumber,ProductType,Description,@{n='InstallDate';e={[Management.ManagementDateTimeConverter]::ToDateTime($_.InstallDate)}} }
  'Win32_PhysicalMemory' { $o | Select-Object Capacity,Speed,@{n='SMBIOSMemoryType';e={if($_.SMBIOSMemoryType){$_.SMBIOSMemoryType}else{$_.MemoryType}}} }
  'Win32_PnPEntity' { $o | Select-Object Name,DeviceID,PNPDeviceID,Status,ConfigManagerErrorCode,@{n='PNPClass';e={switch("$($_.ClassGuid)"){'{e0cbf06c-cd8b-4647-bb8a-263b43f0f974}'{'Bluetooth'} '{6bdd1fc6-810f-11d0-bec7-08002be2092f}'{'Image'} '{ca3e7ab9-b4c3-4ae6-8251-579ef933890f}'{'Camera'} default{''}}}} | Where-Object { $_.PNPClass -or $_.ConfigManagerErrorCode -ne 0 } }
  'SoftwareLicensingProduct' { $o | Select-Object Name,LicenseStatus,Description,GracePeriodRemaining,@{n='ProductKeyChannel';e={if($_.ProductKeyChannel){$_.ProductKeyChannel}elseif("$($_.Description)" -match '([\w:]+) channel'){$matches[1]}else{''}}} }
  default { $o }
 }
}
function Get-StorageReliabilityCounter { }
function Get-PhysicalDisk { Get-WmiObject Win32_DiskDrive | Select-Object @{n='FriendlyName';e={$_.Model}},Size,@{n='MediaType';e={''}},@{n='BusType';e={$_.InterfaceType}},@{n='HealthStatus';e={if($_.Status -eq 'OK'){'Healthy'}elseif($_.Status -eq 'Pred Fail'){'Warning'}else{''}}} }
function Get-NetAdapter { param([switch]$Physical)
 Get-WmiObject Win32_NetworkAdapter | Where-Object { "$($_.PNPDeviceID)" -match '^(PCI|USB|PCMCIA|SD|VMBUS)\\' } | ForEach-Object {
  $k=Get-ItemProperty ('HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e972-e325-11ce-bfc1-08002be10318}\{0:0000}'.Replace('\{0:0000}','\'+('{0:0000}' -f [int]$_.DeviceID)))
  $f=$k.'*PhysicalMediaType'; $w=($f -eq 9 -or $f -eq 1 -or ($null -eq $f -and "$($_.Name)" -match 'Wi-?Fi|Wireless|WLAN|802\.11|Inal')); $b=($f -eq 10 -or "$($_.Name)" -match 'Bluetooth')
  $v=''; if($_.Speed -and [double]$_.Speed -lt 1e12){ $v=if([double]$_.Speed -ge 1e9){"$([double]$_.Speed/1e9) Gbps"}else{"$([math]::Round([double]$_.Speed/1e6)) Mbps"} }
  New-Object PSObject -Property @{InterfaceDescription=$_.Name; Status=$(if($_.NetConnectionStatus -eq 2){'Up'}elseif($_.NetConnectionStatus -eq 7){'Disconnected'}else{'Disabled'}); LinkSpeed=$v; MediaType=''; PhysicalMediaType=$(if($b){'Bluetooth'}elseif($w){'Native 802.11'}else{'802.3'})}
 }
}
function Get-NetFirewallProfile { param($PolicyStore)
 $fw=New-Object -ComObject HNetCfg.FwPolicy2
 if($fw){ foreach($p in 1,2,4){ New-Object PSObject -Property @{Enabled=[string][bool]$fw.FirewallEnabled($p)} } }
}
function Get-HotFix { Get-WmiObject Win32_QuickFixEngineering | ForEach-Object {
 $t="$($_.GetPropertyValue('InstalledOn'))"; $d=$null
 try { if($t -match '^[0-9a-fA-F]{16}$'){ $d=[datetime]::FromFileTime([Convert]::ToInt64($t,16)) } elseif($t){ $d=[datetime]$t } } catch { }
 New-Object PSObject -Property @{InstalledOn=$d} } }
"""

_BATERIAS = r"""
$ErrorActionPreference='SilentlyContinue'
$llena=@{}; $ciclos=@{}
Get-WmiObject -Namespace root\wmi -Class BatteryFullChargedCapacity | ForEach-Object { $llena[$_.InstanceName]=$_.FullChargedCapacity }
Get-WmiObject -Namespace root\wmi -Class BatteryCycleCount | ForEach-Object { $ciclos[$_.InstanceName]=$_.CycleCount }
$l=@(Get-WmiObject -Namespace root\wmi -Class BatteryStaticData | ForEach-Object { @{modelo="$($_.DeviceName)".Trim(); fabricante="$($_.ManufactureName)".Trim(); diseno=$_.DesignedCapacity; llena=$llena[$_.InstanceName]; ciclos=$ciclos[$_.InstanceName]} })
@{baterias=$l} | ConvertTo-Json
"""


def adaptar(guion: str) -> str:
    """El guion de PowerShell, para un Windows anterior al 10."""
    return "$ErrorActionPreference='SilentlyContinue'" + _ORDENES + guion.replace("[ordered]@{", "@{")


def baterias(powershell) -> list[dict]:
    """Lo mismo que se saca del informe de batería de Windows, que en el 7 no existe."""
    try:
        lista = json.loads(powershell(_BATERIAS, 40) or "{}").get("baterias") or []
    except ValueError:
        return []
    res = []
    for b in lista:
        diseno, llena = int(b.get("diseno") or 0), int(b.get("llena") or 0)
        if diseno > 0 and llena > 0:
            res.append({"modelo": b.get("modelo", ""), "fabricante": b.get("fabricante", ""), "diseno_mwh": diseno, "actual_mwh": llena,
                        "salud": round(llena * 100 / diseno), "ciclos": str(b.get("ciclos") or "")})
    return res


def informe_bateria(bats: list[dict], ruta: str) -> None:
    filas = "".join(f"<tr><td>{html.escape(k)}</td><td>{html.escape(str(v))}</td></tr>" for b in bats for k, v in (
        ("Batería", f"{b['fabricante']} {b['modelo']}".strip()), ("Capacidad de diseño", f"{b['diseno_mwh']} mWh"),
        ("Capacidad a carga completa", f"{b['actual_mwh']} mWh"), ("Salud", f"{b['salud']} %"),
        ("Ciclos", b["ciclos"] or "Sin dato")))
    with open(ruta, "w", encoding="utf-8") as fh:
        fh.write('<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><title>Informe de batería</title><style>body{font:15px '
                 "'Segoe UI',sans-serif;margin:24px}td{padding:4px 14px;border-bottom:1px solid #ddd}</style></head><body>"
                 f"<h1>Informe de batería</h1><table>{filas}</table></body></html>")
