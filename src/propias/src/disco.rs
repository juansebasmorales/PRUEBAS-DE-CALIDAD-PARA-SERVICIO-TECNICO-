//! Discos: identificación, SMART (SATA, NVMe y USB con puente SAT) y lectura directa. Aquí nada escribe.

use crate::util::{ancho, json_num, json_txt};
use std::ffi::c_void;
use std::ptr::{null, null_mut};
use windows_sys::Win32::Foundation::*;
use windows_sys::Win32::Storage::FileSystem::*;
use windows_sys::Win32::System::Memory::*;
use windows_sys::Win32::System::IO::DeviceIoControl;

const QUERY_PROPERTY: u32 = 0x002D_1400;
const GEOMETRY_EX: u32 = 0x0007_00A0;
const DEVICE_NUMBER: u32 = 0x002D_1080;
const ATA_PASS: u32 = 0x0004_D02C;
const SCSI_PASS: u32 = 0x0004_D004;
/// Los punteros de las dos estructuras de abajo miden 4 bytes en la versión de 32 bits, y corren lo que sigue.
const CORTO: bool = cfg!(target_pointer_width = "32");

pub struct Mano(HANDLE);
unsafe impl Send for Mano {}

impl Drop for Mano {
    fn drop(&mut self) {
        unsafe { CloseHandle(self.0) };
    }
}

fn abrir(ruta: &str, acceso: u32, banderas: u32) -> Option<Mano> {
    let h = unsafe {
        CreateFileW(ancho(ruta).as_ptr(), acceso, FILE_SHARE_READ | FILE_SHARE_WRITE, null(), OPEN_EXISTING, banderas,
                    null_mut())
    };
    (h != INVALID_HANDLE_VALUE).then_some(Mano(h))
}

fn ioctl(h: &Mano, codigo: u32, entrada: &[u8], salida: &mut [u8]) -> Option<usize> {
    let mut n = 0u32;
    let r = unsafe {
        DeviceIoControl(h.0, codigo, entrada.as_ptr() as *const c_void, entrada.len() as u32,
                        salida.as_mut_ptr() as *mut c_void, salida.len() as u32, &mut n, null_mut())
    };
    (r != 0).then_some(n as usize)
}

fn u16en(b: &[u8], i: usize) -> u16 {
    u16::from_le_bytes([b[i], b[i + 1]])
}
fn u32en(b: &[u8], i: usize) -> u32 {
    u32::from_le_bytes(b[i..i + 4].try_into().unwrap())
}
fn u64en(b: &[u8], i: usize) -> u64 {
    u64::from_le_bytes(b[i..i + 8].try_into().unwrap())
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Salud {
    Bueno,
    Riesgo,
    Malo,
    /// no se pudo leer el SMART
    SinDato,
}

impl Salud {
    pub fn texto(self) -> &'static str {
        match self {
            Salud::Bueno => "Bueno",
            Salud::Riesgo => "En riesgo",
            Salud::Malo => "Malo",
            Salud::SinDato => "Sin dato",
        }
    }
}

#[derive(Clone, Debug)]
pub struct Atributo {
    pub id: u8,
    pub nombre: String,
    pub valor: Option<u8>,
    pub peor: Option<u8>,
    pub umbral: Option<u8>,
    pub dato: String,
    pub salud: Salud,
}

#[derive(Clone, Debug)]
pub struct Disco {
    pub numero: u32,
    pub modelo: String,
    pub serie: String,
    pub firmware: String,
    pub bytes: u64,
    pub sector: u32,
    pub bus: &'static str,
    pub ssd: Option<bool>,
    pub unidades: String,
    pub salud: Salud,
    /// % de vida que le queda al SSD según el propio disco (los HDD no lo dan: no se inventa)
    pub vida: Option<u8>,
    pub temperatura: Option<i32>,
    pub horas: Option<u64>,
    pub encendidos: Option<u64>,
    pub escrito_gb: Option<u64>,
    pub motivos: Vec<String>,
    pub atributos: Vec<Atributo>,
}

impl Disco {
    pub fn gb(&self) -> u64 {
        (self.bytes as f64 / 1e9).round() as u64
    }

    pub fn tipo(&self) -> &'static str {
        match (self.bus, self.ssd) {
            ("NVMe", _) | (_, Some(true)) => "SSD",
            (_, Some(false)) => "HDD",
            _ => "Disco",
        }
    }

    pub fn json(&self) -> String {
        let motivos: Vec<String> = self.motivos.iter().map(|m| json_txt(m)).collect();
        format!("{{\"numero\":{},\"modelo\":{},\"firmware\":{},\"gb\":{},\"bus\":{},\"tipo\":{},\"unidades\":{},\
                 \"salud\":{},\"porcentaje\":{},\"temperatura\":{},\"horas\":{},\"encendidos\":{},\"escrito_gb\":{},\
                 \"motivos\":[{}],\"atributos\":{}}}",
                self.numero, json_txt(&self.modelo), json_txt(&self.firmware), self.gb(), json_txt(self.bus),
                json_txt(self.tipo()), json_txt(&self.unidades), json_txt(self.salud.texto()), json_num(self.vida),
                json_num(self.temperatura), json_num(self.horas), json_num(self.encendidos),
                json_num(self.escrito_gb), motivos.join(","), self.atributos.len())
    }
}

fn propiedad(h: &Mano, id: u32) -> Option<Vec<u8>> {
    let mut q = [0u8; 12];
    q[..4].copy_from_slice(&id.to_le_bytes());
    let mut s = vec![0u8; 1024];
    let n = ioctl(h, QUERY_PROPERTY, &q, &mut s)?;
    s.truncate(n);
    Some(s)
}

fn cadena(b: &[u8], pos: u32) -> String {
    let i = pos as usize;
    if i == 0 || i >= b.len() {
        return String::new();
    }
    let fin = b[i..].iter().position(|&c| c == 0).map_or(b.len(), |k| i + k);
    String::from_utf8_lossy(&b[i..fin]).split_whitespace().collect::<Vec<_>>().join(" ")
}

/// Letras de unidad (C:, D:...) de cada disco físico.
fn letras() -> Vec<(u32, char)> {
    let mask = unsafe { GetLogicalDrives() };
    (0..26u8).filter(|i| mask >> i & 1 == 1).filter_map(|i| {
        let c = (b'A' + i) as char;
        let tipo = unsafe { GetDriveTypeW(ancho(&format!("{c}:\\")).as_ptr()) };
        if tipo != 2 && tipo != 3 {
            return None; // red, CD: no son discos físicos
        }
        let h = abrir(&format!("\\\\.\\{c}:"), 0, 0)?;
        let mut s = [0u8; 12];
        ioctl(&h, DEVICE_NUMBER, &[], &mut s)?;
        (u32en(&s, 0) == 7).then(|| (u32en(&s, 4), c))
    }).collect()
}

pub fn listar() -> Vec<Disco> {
    let letras = letras();
    (0..32).filter_map(|n| leer(n, &letras)).collect()
}

fn leer(n: u32, letras: &[(u32, char)]) -> Option<Disco> {
    let ruta = format!("\\\\.\\PhysicalDrive{n}");
    // con administrador se abre para mandar órdenes SMART; sin él, solo para identificar (el NVMe igual responde)
    let h = abrir(&ruta, GENERIC_READ | GENERIC_WRITE, 0).or_else(|| abrir(&ruta, 0, 0))?;
    let d = propiedad(&h, 0).filter(|b| b.len() >= 32)?;
    let bus_n = u32en(&d, 28);
    let (marca, modelo) = (cadena(&d, u32en(&d, 12)), cadena(&d, u32en(&d, 16)));
    let mut geo = [0u8; 256];
    let hay = ioctl(&h, GEOMETRY_EX, &[], &mut geo).is_some();
    let (sector, bytes) = if hay { (u32en(&geo, 20).max(512), u64en(&geo, 24)) } else { (512, 0) };
    if bytes == 0 {
        return None; // lector de tarjetas vacío
    }
    let mut disco = Disco {
        numero: n,
        modelo: if marca.is_empty() || modelo.starts_with(&marca) || marca == "ATA" || marca == "NVMe" { modelo }
                else { format!("{marca} {modelo}") },
        serie: cadena(&d, u32en(&d, 24)),
        firmware: cadena(&d, u32en(&d, 20)),
        bytes,
        sector,
        bus: match bus_n { 3 => "ATA", 7 => "USB", 8 => "RAID", 10 => "SAS", 11 => "SATA", 12 => "SD", 13 => "eMMC",
                           17 => "NVMe", 1 => "SCSI", 14 | 15 => "Virtual", 19 => "UFS", _ => "Otro" },
        ssd: propiedad(&h, 7).filter(|b| b.len() >= 9).map(|b| b[8] == 0),
        unidades: letras.iter().filter(|l| l.0 == n).map(|l| format!("{}:", l.1)).collect::<Vec<_>>().join(" "),
        salud: Salud::SinDato,
        vida: None,
        temperatura: None,
        horas: None,
        encendidos: None,
        escrito_gb: None,
        motivos: Vec::new(),
        atributos: Vec::new(),
    };
    if let Some(b) = nvme_smart(&h) {
        interpretar_nvme(&mut disco, &b);
    } else if let Some((datos, umbrales)) = ata_smart(&h, disco.bus == "USB") {
        interpretar_ata(&mut disco, &datos, umbrales.as_deref());
    }
    Some(disco)
}

// ------------------------------------------------------------------------------------------- NVMe
fn nvme_smart(h: &Mano) -> Option<Vec<u8>> {
    // STORAGE_PROPERTY_QUERY + STORAGE_PROTOCOL_SPECIFIC_DATA: registro 0x02 (SMART / Health Information)
    for (propiedad, sub) in [(50u32, 0u32), (49, 0)] {
        let mut q = vec![0u8; 48 + 512];
        for (i, v) in [propiedad, 0, 3, 2, 0x02, sub, 40, 512].iter().enumerate() {
            q[i * 4..i * 4 + 4].copy_from_slice(&v.to_le_bytes());
        }
        let mut s = vec![0u8; 48 + 512];
        if ioctl(h, QUERY_PROPERTY, &q, &mut s).is_some_and(|n| n >= 48 + 512) {
            let b = s[48..].to_vec();
            if b.iter().any(|&x| x != 0) {
                return Some(b);
            }
        }
    }
    None
}

pub fn interpretar_nvme(d: &mut Disco, b: &[u8]) {
    let n = |i: usize| u64en(b, i); // son de 128 bits; con 64 sobra
    let aviso = b[0];
    let temp = u16en(b, 1) as i32 - 273;
    let (repuesto, minimo, usado) = (b[3], b[4], b[5]);
    let errores = n(160);
    let mut s = Salud::Bueno;
    let vida = 100u8.saturating_sub(usado);
    if vida <= 10 {
        s = Salud::Riesgo;
        d.motivos.push(format!("Vida útil casi agotada: queda {vida} %"));
    }
    if errores > 0 {
        s = Salud::Riesgo;
        d.motivos.push(format!("Errores de datos sin corregir: {errores}"));
    }
    if repuesto < minimo {
        s = Salud::Malo;
        d.motivos.push(format!("Bloques de repuesto por debajo del mínimo: {repuesto} %"));
    }
    for (bit, t) in [(1u8, "el repuesto está por debajo del mínimo"), (4, "la confiabilidad está degradada"),
                     (8, "el disco quedó en solo lectura"), (16, "falló el respaldo de la memoria volátil")] {
        if aviso & bit != 0 {
            s = Salud::Malo;
            d.motivos.push(format!("El disco avisa que {t}"));
        }
    }
    if aviso & 2 != 0 && s == Salud::Bueno {
        s = Salud::Riesgo;
        d.motivos.push("El disco avisa temperatura fuera de rango".into());
    }
    d.salud = s;
    d.vida = Some(vida);
    d.temperatura = (-40..150).contains(&temp).then_some(temp);
    d.horas = Some(n(128));
    d.encendidos = Some(n(112));
    let gb = |u: u64| (u as f64 * 512_000.0 / 1e9) as u64;
    d.escrito_gb = Some(gb(n(48)));
    let mal = |c: bool, s: Salud| if c { s } else { Salud::Bueno };
    let fila = |id: u8, nombre: &str, dato: String, salud: Salud| Atributo {
        id, nombre: nombre.into(), valor: None, peor: None, umbral: None, dato, salud };
    d.atributos = vec![
        fila(1, "Aviso crítico", format!("{aviso}"), mal(aviso != 0, Salud::Malo)),
        fila(2, "Temperatura", format!("{temp} °C"), Salud::Bueno),
        fila(3, "Repuesto disponible", format!("{repuesto} % (mínimo {minimo} %)"), mal(repuesto < minimo, Salud::Malo)),
        fila(4, "Vida usada", format!("{usado} %"), mal(vida <= 10, Salud::Riesgo)),
        fila(5, "Datos leídos", format!("{} GB", crate::util::miles(gb(n(32)))), Salud::Bueno),
        fila(6, "Datos escritos", format!("{} GB", crate::util::miles(gb(n(48)))), Salud::Bueno),
        fila(7, "Encendidos", crate::util::miles(n(112)), Salud::Bueno),
        fila(8, "Horas de uso", crate::util::miles(n(128)), Salud::Bueno),
        fila(9, "Apagones sin aviso", crate::util::miles(n(144)), Salud::Bueno),
        fila(10, "Errores de datos sin corregir", errores.to_string(), mal(errores > 0, Salud::Riesgo)),
        fila(11, "Entradas del registro de errores", crate::util::miles(n(176)), Salud::Bueno),
    ];
}

// ------------------------------------------------------------------------------------------- SATA / USB
fn ata(h: &Mano, usb: bool, funcion: u8, orden: u8) -> Option<Vec<u8>> {
    let (medio, alto) = if orden == 0xB0 { (0x4F, 0xC2) } else { (0, 0) };
    if !usb {
        // ATA_PASS_THROUGH_EX (48 bytes; 40 en 32 bits) + 512 de datos
        let (largo, donde, tarea) = if CORTO { (40, 20, 32) } else { (48, 24, 40) };
        let mut b = vec![0u8; largo + 512];
        b[0] = largo as u8;
        b[2] = 1 | 2; // DRDY + entrada de datos
        b[8..12].copy_from_slice(&512u32.to_le_bytes());
        b[12..16].copy_from_slice(&5u32.to_le_bytes());
        b[donde..donde + 4].copy_from_slice(&(largo as u32).to_le_bytes());
        b[tarea..tarea + 8].copy_from_slice(&[funcion, 1, 1, medio, alto, 0xA0, orden, 0]);
        let e = b.clone();
        let n = ioctl(h, ATA_PASS, &e, &mut b)?;
        // el registro de estado vuelve en el penúltimo byte: bit 0 = la orden falló
        return (n >= largo + 512 && b[tarea + 6] & 1 == 0).then(|| b[largo..].to_vec());
    }
    // USB: la misma orden dentro de un ATA PASS-THROUGH(16) de SCSI (SAT)
    // SCSI_PASS_THROUGH: largo, dónde va el desplazamiento de los datos, el del aviso y la orden
    let (largo, donde, aviso, cdb) = if CORTO { (44, 20, 24, 28) } else { (56, 24, 32, 36) };
    let mut b = vec![0u8; 88 + 512];
    b[0] = largo;
    b[6] = 16;
    b[7] = 32;
    b[8] = 1; // entrada de datos
    b[12..16].copy_from_slice(&512u32.to_le_bytes());
    b[16..20].copy_from_slice(&5u32.to_le_bytes());
    b[donde..donde + 4].copy_from_slice(&88u32.to_le_bytes());
    b[aviso..aviso + 4].copy_from_slice(&(largo as u32).to_le_bytes());
    b[cdb..cdb + 16].copy_from_slice(&[0x85, 4 << 1, 0x0E, 0, funcion, 0, 1, 0, 1, 0, medio, 0, alto, 0xA0, orden, 0]);
    let e = b.clone();
    let n = ioctl(h, SCSI_PASS, &e, &mut b)?;
    (n >= 88 + 512 && b[2] == 0).then(|| b[88..].to_vec())
}

fn suma_bien(b: &[u8]) -> bool {
    b.iter().fold(0u8, |a, &x| a.wrapping_add(x)) == 0 && b.iter().any(|&x| x != 0)
}

fn ata_smart(h: &Mano, usb: bool) -> Option<(Vec<u8>, Option<Vec<u8>>)> {
    let d = ata(h, usb, 0xD0, 0xB0).filter(|b| suma_bien(b))?;
    Some((d, ata(h, usb, 0xD1, 0xB0).filter(|b| suma_bien(b))))
}

fn nombre_atributo(id: u8, ssd: bool) -> &'static str {
    match id {
        0x01 => "Errores de lectura", 0x02 => "Rendimiento", 0x03 => "Tiempo de arranque del motor",
        0x04 => "Arranques y paradas", 0x05 => "Sectores reasignados", 0x07 => "Errores de búsqueda",
        0x08 => "Tiempo de búsqueda", 0x09 => "Horas de uso", 0x0A => "Reintentos de arranque del motor",
        0x0B => "Reintentos de calibración", 0x0C => "Encendidos", 0xA9 if ssd => "Vida restante",
        0xAB => "Fallos al programar", 0xAC => "Fallos al borrar", 0xAD => "Desgaste (borrados promedio)",
        0xAE => "Apagones sin aviso", 0xB1 => "Desgaste de las celdas", 0xB3 => "Bloques de repuesto usados",
        0xB4 => "Bloques de repuesto libres", 0xB5 => "Fallos al programar (total)", 0xB6 => "Fallos al borrar (total)",
        0xB7 => "Bajadas de velocidad SATA", 0xB8 => "Errores de extremo a extremo",
        0xBB => "Errores no corregidos", 0xBC => "Órdenes sin respuesta", 0xBD => "Escrituras a mala altura",
        0xBE => "Temperatura del aire", 0xBF => "Golpes detectados", 0xC0 => "Apagados de emergencia",
        0xC1 => "Ciclos de carga del cabezal", 0xC2 => "Temperatura", 0xC3 => "Errores corregidos por ECC",
        0xC4 => "Eventos de reasignación", 0xC5 => "Sectores pendientes", 0xC6 => "Sectores no corregibles",
        0xC7 => "Errores del cable (CRC)", 0xC8 => "Errores de escritura", 0xCA if ssd => "Vida restante",
        0xE1 => "Ciclos de carga", 0xE6 => "Desgaste del medio", 0xE7 if ssd => "Vida restante",
        0xE8 => "Espacio de reserva", 0xE9 if ssd => "Indicador de desgaste", 0xF0 => "Horas de vuelo del cabezal",
        0xF1 => "Total escrito", 0xF2 => "Total leído", 0xFE => "Caídas libres detectadas", _ => "Propio del fabricante",
    }
}

pub fn interpretar_ata(d: &mut Disco, datos: &[u8], umbrales: Option<&[u8]>) {
    let ssd = d.ssd == Some(true);
    let umbral = |id: u8| umbrales.and_then(|u| (0..30).map(|k| 2 + k * 12).find(|&i| u[i] == id).map(|i| u[i + 1]));
    let mut s = Salud::Bueno;
    let mut vidas: Vec<(u8, u8, u64)> = Vec::new();
    for i in (0..30).map(|k| 2 + k * 12) {
        let id = datos[i];
        if id == 0 {
            continue;
        }
        let (falla_previa, valor, peor) = (datos[i + 1] & 1 == 1, datos[i + 3], datos[i + 4]);
        let mut crudo = [0u8; 8];
        crudo[..6].copy_from_slice(&datos[i + 5..i + 11]);
        let raw = u64::from_le_bytes(crudo);
        let bajo = raw & 0xffff_ffff;
        let u = umbral(id);
        let nombre = nombre_atributo(id, ssd);
        let mut est = Salud::Bueno;
        if u.is_some_and(|u| u > 0 && valor > 0 && valor <= u) {
            // el fabricante dice que por debajo del umbral va a fallar; en los informativos solo es desgaste
            est = if falla_previa { Salud::Malo } else { Salud::Riesgo };
            d.motivos.push(format!("{nombre}: {valor} (el mínimo del fabricante es {})", u.unwrap()));
        } else if matches!(id, 0x05 | 0xC5 | 0xC6) && bajo > 0 && !(ssd && id != 0x05) {
            est = Salud::Riesgo;
            d.motivos.push(format!("{nombre}: {bajo}"));
        }
        s = match (s, est) {
            (Salud::Malo, _) | (_, Salud::Malo) => Salud::Malo,
            (Salud::Riesgo, _) | (_, Salud::Riesgo) => Salud::Riesgo,
            _ => Salud::Bueno,
        };
        match id {
            0x09 => d.horas = Some(bajo),
            0x0C => d.encendidos = Some(bajo),
            0xC2 | 0xBE => {
                let t = (raw & 0xff) as i32;
                if (1..100).contains(&t) && (id == 0xC2 || d.temperatura.is_none()) {
                    d.temperatura = Some(t);
                }
            }
            _ => {}
        }
        if ssd {
            vidas.push((id, valor, raw));
        }
        let dato = if matches!(id, 0xC2 | 0xBE) { format!("{} °C", raw & 0xff) }
                   else if id == 0x09 { crate::util::miles(bajo) } else { crate::util::miles(raw) };
        d.atributos.push(Atributo { id, nombre: nombre.into(), valor: Some(valor), peor: Some(peor), umbral: u, dato,
                                    salud: est });
    }
    d.vida = vida_ssd(&d.modelo, &vidas);
    if d.vida.is_some_and(|v| v <= 10) && s == Salud::Bueno {
        s = Salud::Riesgo;
        d.motivos.push(format!("Vida útil casi agotada: queda {} %", d.vida.unwrap()));
    }
    d.salud = s;
}

/// Cada marca guarda la vida del SSD en otro atributo. Si no se reconoce, no se da ningún número.
fn vida_ssd(modelo: &str, a: &[(u8, u8, u64)]) -> Option<u8> {
    let m = modelo.to_uppercase();
    let valor = |id: u8| a.iter().find(|x| x.0 == id).map(|x| x.1).filter(|v| (1..=100).contains(v));
    let crudo = |id: u8| a.iter().find(|x| x.0 == id).map(|x| x.2).filter(|v| (1..=100).contains(v)).map(|v| v as u8);
    if m.starts_with("CT") || m.contains("CRUCIAL") || m.contains("MICRON") || m.contains("MTFD") {
        return valor(0xCA);
    }
    if m.contains("SAMSUNG") || m.starts_with("MZ") {
        return valor(0xB1);
    }
    if m.contains("INTEL") || m.starts_with("SSDSC") {
        return valor(0xE9);
    }
    valor(0xE7).or_else(|| crudo(0xA9))
}

// ------------------------------------------------------------------------------------------- lectura directa
/// Memoria alineada a página, como exige leer y escribir sin caché.
pub struct Buf {
    pub p: *mut u8,
    pub largo: usize,
}
unsafe impl Send for Buf {}

impl Buf {
    pub fn nuevo(largo: usize) -> Option<Buf> {
        let p = unsafe { VirtualAlloc(null(), largo, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE) } as *mut u8;
        (!p.is_null()).then_some(Buf { p, largo })
    }
}

impl Drop for Buf {
    fn drop(&mut self) {
        unsafe { VirtualFree(self.p as *mut c_void, 0, MEM_RELEASE) };
    }
}

/// Lee el disco sin pasar por la memoria caché de Windows (para medir velocidad y revisar la superficie).
/// Se abre SOLO con permiso de lectura: por aquí es imposible escribir.
pub struct Lector {
    h: Mano,
    b: Buf,
}

impl Lector {
    pub fn abrir(numero: u32, bloque: usize) -> Option<Lector> {
        let h = abrir(&format!("\\\\.\\PhysicalDrive{numero}"), GENERIC_READ, FILE_FLAG_NO_BUFFERING)?;
        Some(Lector { h, b: Buf::nuevo(bloque)? })
    }

    /// Bytes leídos y escritos en el disco por TODOS los programas desde que se encendió el equipo.
    pub fn movidos(&self) -> Option<u64> {
        let mut s = [0u8; 88]; // DISK_PERFORMANCE: BytesRead en +0, BytesWritten en +8
        ioctl(&self.h, 0x0007_0020, &[], &mut s)?;
        Some(u64en(&s, 0) + u64en(&s, 8))
    }

    /// Lee 'n' bytes en 'pos' (múltiplos del sector). Err(código de Windows) si el disco no pudo.
    pub fn leer(&mut self, pos: u64, n: usize) -> Result<(), u32> {
        let mut leidos = 0u32;
        unsafe {
            if SetFilePointerEx(self.h.0, pos as i64, null_mut(), FILE_BEGIN) == 0 {
                return Err(GetLastError());
            }
            if ReadFile(self.h.0, self.b.p, n.min(self.b.largo) as u32, &mut leidos, null_mut()) == 0 {
                return Err(GetLastError());
            }
        }
        if leidos == 0 { Err(38) } else { Ok(()) }
    }
}

#[cfg(test)]
mod pruebas {
    use super::*;

    fn vacio(modelo: &str, ssd: bool) -> Disco {
        Disco { numero: 0, modelo: modelo.into(), serie: String::new(), firmware: String::new(), bytes: 1, sector: 512,
                bus: "SATA", ssd: Some(ssd), unidades: String::new(), salud: Salud::SinDato, vida: None,
                temperatura: None, horas: None, encendidos: None, escrito_gb: None, motivos: vec![], atributos: vec![] }
    }

    fn tabla(filas: &[(u8, u8, u8, u64)]) -> Vec<u8> {
        let mut b = vec![0u8; 512];
        for (k, &(id, previa, valor, raw)) in filas.iter().enumerate() {
            let i = 2 + k * 12;
            b[i] = id;
            b[i + 1] = previa;
            b[i + 3] = valor;
            b[i + 4] = valor;
            b[i + 5..i + 11].copy_from_slice(&raw.to_le_bytes()[..6]);
        }
        b
    }

    fn limites(filas: &[(u8, u8)]) -> Vec<u8> {
        let mut b = vec![0u8; 512];
        for (k, &(id, u)) in filas.iter().enumerate() {
            b[2 + k * 12] = id;
            b[3 + k * 12] = u;
        }
        b
    }

    #[test]
    fn hdd_sano() {
        let mut d = vacio("ST1000LM035", false);
        // Seagate guarda otras cosas en los bytes altos de las horas y la temperatura
        interpretar_ata(&mut d, &tabla(&[(5, 1, 100, 0), (9, 0, 97, 0x1234_0000_0BDD), (0xC2, 0, 53, 0x15_0000_0035),
                                         (0xC5, 0, 100, 0)]), Some(&limites(&[(5, 36)])));
        assert_eq!((d.salud, d.horas, d.temperatura, d.vida), (Salud::Bueno, Some(3037), Some(53), None));
    }

    #[test]
    fn hdd_con_sectores_pendientes() {
        let mut d = vacio("ST1000LM035", false);
        interpretar_ata(&mut d, &tabla(&[(5, 1, 100, 0), (0xC5, 0, 100, 8)]), None);
        assert_eq!(d.salud, Salud::Riesgo);
        assert_eq!(d.motivos, ["Sectores pendientes: 8"]);
    }

    #[test]
    fn hdd_bajo_el_umbral_es_malo() {
        let mut d = vacio("WDC", false);
        interpretar_ata(&mut d, &tabla(&[(5, 1, 10, 4000)]), Some(&limites(&[(5, 36)])));
        assert_eq!(d.salud, Salud::Malo);
    }

    #[test]
    fn ssd_crucial_lee_su_vida() {
        let mut d = vacio("CT480BX500SSD1", true);
        interpretar_ata(&mut d, &tabla(&[(9, 0, 100, 3024), (0xCA, 0, 85, 15)]), None);
        assert_eq!((d.salud, d.vida, d.horas), (Salud::Bueno, Some(85), Some(3024)));
    }

    #[test]
    fn nvme_bueno_y_malo() {
        let mut b = vec![0u8; 512];
        b[1..3].copy_from_slice(&319u16.to_le_bytes());
        b[3] = 100;
        b[4] = 10;
        b[5] = 9;
        b[128] = 200;
        let mut d = vacio("INTEL SSDPEKNW512G8H", true);
        interpretar_nvme(&mut d, &b);
        assert_eq!((d.salud, d.vida, d.temperatura, d.horas), (Salud::Bueno, Some(91), Some(46), Some(200)));
        b[0] = 8;
        let mut d = vacio("X", true);
        interpretar_nvme(&mut d, &b);
        assert_eq!(d.salud, Salud::Malo);
    }
}
