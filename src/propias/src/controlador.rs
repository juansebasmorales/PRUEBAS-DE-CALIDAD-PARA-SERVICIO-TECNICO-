//! Temperatura del procesador y del chipset. Windows no deja leer esos registros sin un controlador firmado: se usa
//! PawnIO (código abierto, https://pawnio.eu). Si el equipo no lo tenía, se instala en silencio y se quita al terminar;
//! si ya estaba (lo usa otro programa), no se toca. Aquí solo se LEE: ninguna función escribe registros.

use crate::util::{ancho, es_admin, Clave};
#[cfg(target_arch = "x86")]
use std::arch::x86::{__cpuid, __cpuid_count};
#[cfg(target_arch = "x86_64")]
use std::arch::x86_64::{__cpuid, __cpuid_count};
use std::ffi::c_void;
use std::os::windows::process::CommandExt;
use std::path::PathBuf;
use std::process::Command;
use std::ptr::{null, null_mut};
use windows_sys::Win32::Foundation::*;
use windows_sys::Win32::Storage::FileSystem::*;
use windows_sys::Win32::System::Threading::*;
use windows_sys::Win32::System::IO::DeviceIoControl;

const CARGAR: u32 = 41394 << 16 | 0x821 << 2;
const EJECUTAR: u32 = 41394 << 16 | 0x841 << 2;
const INTEL: &[u8] = include_bytes!("../modulos/IntelMSR.bin");
const CHIPSET: &[u8] = include_bytes!("../modulos/IntelPCHThermal.bin");
const RYZEN: &[u8] = include_bytes!("../modulos/AMDFamily17.bin");
const AMD10: &[u8] = include_bytes!("../modulos/AMDFamily10.bin");

struct Modulo(HANDLE);
unsafe impl Send for Modulo {}

impl Drop for Modulo {
    fn drop(&mut self) {
        unsafe { CloseHandle(self.0) };
    }
}

impl Modulo {
    fn abrir() -> Option<Modulo> {
        let h = unsafe {
            CreateFileW(ancho("\\\\.\\GLOBALROOT\\Device\\PawnIO").as_ptr(), GENERIC_READ | GENERIC_WRITE,
                        FILE_SHARE_READ | FILE_SHARE_WRITE, null(), OPEN_EXISTING, 0, null_mut())
        };
        (h != INVALID_HANDLE_VALUE).then_some(Modulo(h))
    }

    fn cargar(codigo: &[u8]) -> Option<Modulo> {
        let m = Modulo::abrir()?;
        let mut n = 0u32;
        let r = unsafe {
            DeviceIoControl(m.0, CARGAR, codigo.as_ptr() as *const c_void, codigo.len() as u32, null_mut(), 0, &mut n,
                            null_mut())
        };
        (r != 0).then_some(m)
    }

    fn llamar<const N: usize>(&self, funcion: &str, entrada: &[u64]) -> Option<[u64; N]> {
        let mut b = vec![0u8; 32];
        b[..funcion.len()].copy_from_slice(funcion.as_bytes());
        entrada.iter().for_each(|v| b.extend(v.to_le_bytes()));
        let (mut s, mut n) = ([0u64; N], 0u32);
        let r = unsafe {
            DeviceIoControl(self.0, EJECUTAR, b.as_ptr() as *const c_void, b.len() as u32,
                            s.as_mut_ptr() as *mut c_void, (N * 8) as u32, &mut n, null_mut())
        };
        (r != 0).then_some(s)
    }
}

// ------------------------------------------------------------------------------------------- poner y quitar PawnIO
fn marca() -> PathBuf {
    PathBuf::from(std::env::var("ProgramData").unwrap_or("C:\\ProgramData".into())).join("PRUEBAS_controlador.txt")
}

fn carpeta() -> PathBuf {
    PathBuf::from(std::env::var("ProgramFiles").unwrap_or("C:\\Program Files".into())).join("PawnIO")
}

fn instalador() -> Option<PathBuf> {
    let r = std::env::current_exe().ok()?.parent()?.join("controlador").join("PawnIO_setup.exe");
    r.is_file().then_some(r)
}

fn correr_instalador(orden: &str) -> bool {
    instalador().and_then(|r| Command::new(r).args([orden, "-silent"]).creation_flags(0x0800_0000).status().ok())
        .is_some_and(|s| matches!(s.code(), Some(0 | 3010)))
}

/// Deja el controlador listo. Err: por qué no se pudo (para mostrarlo en la ventana).
pub fn preparar() -> Result<(), String> {
    if cfg!(target_pointer_width = "32") {
        return Err("en la versión de 32 bits se ve con HWMonitor".into()); // PawnIO es solo de 64 bits
    }
    if !es_admin() {
        return Err("abre el programa como administrador".into());
    }
    if Modulo::abrir().is_some() {
        return Ok(());
    }
    if carpeta().exists() && !marca().exists() {
        return Err("PawnIO está instalado pero no responde: reinicia el equipo".into());
    }
    if instalador().is_none() {
        return Err("falta controlador\\PawnIO_setup.exe junto al programa".into());
    }
    // la marca va antes de instalar: si se corta la luz, la próxima vez se sabe que lo pusimos nosotros
    std::fs::write(marca(), "PawnIO instalado por PRUEBAS: se quita al terminar.\r\n").map_err(|e| e.to_string())?;
    let bien = correr_instalador("-install");
    for _ in 0..20 {
        if Modulo::abrir().is_some() {
            return Ok(());
        }
        std::thread::sleep(std::time::Duration::from_millis(250));
    }
    quitar();
    Err(if bien { "el controlador se instaló pero no arrancó".into() } else { "Windows no dejó instalar el controlador".into() })
}

/// Lo quita solo si lo puso PRUEBAS.
pub fn quitar() {
    if marca().exists() && es_admin() && correr_instalador("-uninstall") {
        // su desinstalador deja el servicio registrado y vacío: se borra también, para no dejar rastro
        if !carpeta().exists() {
            let _ = Command::new("sc.exe").args(["delete", "PawnIO"]).creation_flags(0x0800_0000).output();
        }
        let _ = std::fs::remove_file(marca());
    }
}

// ------------------------------------------------------------------------------------------- procesador
fn cpuid(h: u32) -> [u32; 4] {
    #[allow(unused_unsafe)]
    let r = unsafe { __cpuid(h) };
    [r.eax, r.ebx, r.ecx, r.edx]
}

/// (es Intel, es AMD, familia, modelo)
fn procesador() -> (bool, bool, u32, u32) {
    let v = cpuid(0);
    let a = cpuid(1)[0];
    let base = a >> 8 & 15;
    let fam = if base == 15 { base + (a >> 20 & 255) } else { base };
    let modelo = (a >> 4 & 15) | if base == 15 || base == 6 { a >> 12 & 0xF0 } else { 0 };
    (v[1] == 0x756e_6547, v[1] == 0x6874_7541, fam, modelo)
}

pub fn nombre_cpu() -> String {
    Clave::abrir("HARDWARE\\DESCRIPTION\\System\\CentralProcessor\\0").and_then(|k| k.texto("ProcessorNameString"))
        .map(|t| t.split_whitespace().collect::<Vec<_>>().join(" ")).unwrap_or_default()
}

#[derive(Clone, Default, Debug)]
pub struct Cpu {
    /// ("Procesador", 54.0), ("Núcleo 1", 52.0)...
    pub temperaturas: Vec<(String, f32)>,
    /// tope que admite el procesador, en °C
    pub tope: Option<f32>,
    /// se está frenando por calor ahora mismo
    pub frenando: bool,
    pub chipset: Option<f32>,
}

enum Tipo {
    Intel { tope: f32, hilos: Vec<usize>, paquete: bool },
    Ryzen { resta: f32, ccd: Option<u64> },
    Amd10 { smu: bool },
}

pub struct Lectura {
    m: Modulo,
    chipset: Option<Modulo>,
    tipo: Tipo,
    turno: HANDLE,
}
unsafe impl Send for Lectura {}

impl Drop for Lectura {
    fn drop(&mut self) {
        unsafe { CloseHandle(self.turno) };
    }
}

/// Hace algo en un hilo concreto del procesador (cada núcleo tiene su propio sensor).
fn en_hilo<T>(i: usize, f: impl FnOnce() -> T) -> T {
    unsafe {
        let antes = SetThreadAffinityMask(GetCurrentThread(), 1 << i);
        let r = f();
        if antes != 0 {
            SetThreadAffinityMask(GetCurrentThread(), antes);
        }
        r
    }
}

/// Un hilo por cada núcleo físico: dos hilos del mismo núcleo comparten el identificador salvo los bits de abajo.
fn hilos_por_nucleo() -> Vec<usize> {
    let n = std::thread::available_parallelism().map_or(1, |n| n.get()).min(usize::BITS as usize);
    let (mut vistos, mut v) = (Vec::new(), Vec::new());
    for i in 0..n {
        let id = en_hilo(i, || {
            if cpuid(0)[0] < 0xB {
                return (i as u32, 0);
            }
            #[allow(unused_unsafe)]
            let r = unsafe { __cpuid_count(0xB, 0) };
            (r.edx >> (r.eax & 31), 1)
        });
        if !vistos.contains(&id) {
            vistos.push(id);
            v.push(i);
        }
    }
    v
}

/// Registro THERM_STATUS de Intel: grados que faltan para el tope (bits 22:16) y si es válido (bit 31).
pub fn intel_grados(estado: u64, tope: f32) -> Option<f32> {
    (estado >> 31 & 1 == 1).then(|| tope - (estado >> 16 & 0x7F) as f32)
}

/// Registro THM_TCON_CUR_TMP de los Ryzen: bits 31:21 en pasos de 0,125 °C; el bit 19 indica que empieza en -49.
pub fn ryzen_grados(v: u64, resta: f32) -> f32 {
    let t = (v >> 21 & 0x7FF) as f32 * 0.125;
    t - if v & 0x80000 != 0 || v & 0x30000 == 0x30000 { 49.0 } else { 0.0 } - resta
}

impl Lectura {
    pub fn abrir() -> Result<Lectura, String> {
        let (intel, amd, fam, modelo) = procesador();
        let nada = |t: &str| Err(t.to_string());
        let nombre = nombre_cpu();
        let (m, tipo) = if intel {
            let hojas = cpuid(0)[0];
            let sensor = if hojas >= 6 { cpuid(6)[0] } else { 0 };
            if sensor & 1 == 0 {
                return nada("este procesador no trae sensor de temperatura");
            }
            let Some(m) = Modulo::cargar(INTEL) else { return nada("el controlador no aceptó el módulo de Intel") };
            let tope = m.llamar::<1>("ioctl_read_msr", &[0x1A2]).map(|v| (v[0] >> 16 & 0xFF) as f32)
                .filter(|t| (50.0..=125.0).contains(t)).unwrap_or(100.0);
            (m, Tipo::Intel { tope, hilos: hilos_por_nucleo(), paquete: sensor >> 6 & 1 == 1 })
        } else if amd && (0x17..=0x1A).contains(&fam) {
            let Some(m) = Modulo::cargar(RYZEN) else { return nada("el controlador no aceptó el módulo de AMD") };
            // los primeros Ryzen "X" publican la temperatura con un sumado para el ventilador
            let resta = if nombre.contains("Threadripper 19") || nombre.contains("Threadripper 29") { 27.0 }
                        else if ["1600X", "1700X", "1800X"].iter().any(|x| nombre.contains(x)) { 20.0 }
                        else if nombre.contains("2700X") { 10.0 } else { 0.0 };
            let ccd = match (fam, modelo) {
                (0x17, 0x31 | 0x71) | (0x19, 0x00..=0x0F | 0x20..=0x2F) => Some(0x59954),
                (0x19, 0x60..=0x6F) | (0x1A, 0x40..=0x4F) => Some(0x59B08),
                _ => None,
            };
            (m, Tipo::Ryzen { resta, ccd })
        } else if amd && (0x10..=0x16).contains(&fam) {
            let Some(m) = Modulo::cargar(AMD10) else { return nada("el controlador no aceptó el módulo de AMD") };
            (m, Tipo::Amd10 { smu: fam == 0x15 && matches!(modelo >> 4, 6 | 7) })
        } else {
            return nada("este procesador no está soportado");
        };
        // turno que respetan los programas de sensores para no pisarse al leer el bus PCI
        let turno = unsafe { CreateMutexW(null(), 0, ancho("Global\\Access_PCI").as_ptr()) };
        Ok(Lectura { m, chipset: if intel { Modulo::cargar(CHIPSET) } else { None }, tipo, turno })
    }

    fn con_turno<T>(&self, f: impl FnOnce() -> Option<T>) -> Option<T> {
        unsafe {
            if self.turno.is_null() || !matches!(WaitForSingleObject(self.turno, 200), WAIT_OBJECT_0 | WAIT_ABANDONED) {
                return None;
            }
            let r = f();
            ReleaseMutex(self.turno);
            r
        }
    }

    pub fn leer(&self) -> Cpu {
        let mut c = Cpu::default();
        match &self.tipo {
            Tipo::Intel { tope, hilos, paquete } => {
                c.tope = Some(*tope);
                let mut nucleos = Vec::new();
                for (i, &h) in hilos.iter().enumerate() {
                    let Some([v]) = en_hilo(h, || self.m.llamar::<1>("ioctl_read_msr", &[0x19C])) else { continue };
                    c.frenando |= v & 1 == 1;
                    if let Some(t) = intel_grados(v, *tope) {
                        nucleos.push((format!("Núcleo {}", i + 1), t));
                    }
                }
                let total = if *paquete {
                    self.m.llamar::<1>("ioctl_read_msr", &[0x1B1]).map(|[v]| {
                        c.frenando |= v & 1 == 1;
                        *tope - (v >> 16 & 0x7F) as f32
                    })
                } else {
                    nucleos.iter().map(|n| n.1).reduce(f32::max)
                };
                c.temperaturas.extend(total.map(|t| ("Procesador".to_string(), t)));
                c.temperaturas.extend(nucleos);
            }
            Tipo::Ryzen { resta, ccd } => {
                let leer = |a: u64| self.con_turno(|| self.m.llamar::<1>("ioctl_read_smn", &[a])).map(|v| v[0]);
                if let Some(v) = leer(0x59800).filter(|v| v >> 21 & 0x7FF != 0) {
                    c.temperaturas.push(("Procesador".into(), ryzen_grados(v, *resta)));
                }
                for k in 0..if ccd.is_some() { 8 } else { 0 } {
                    if let Some(v) = leer(ccd.unwrap() + k * 4).filter(|v| v & 0x800 != 0) {
                        let t = (v & 0x7FF) as f32 * 0.125 - 49.0;
                        c.temperaturas.push((format!("Bloque de núcleos {}", k + 1), t));
                    }
                }
            }
            Tipo::Amd10 { smu } => {
                let v = self.con_turno(|| if *smu { self.m.llamar::<1>("ioctl_read_smu", &[0xD820_0CA4]) }
                                          else { self.m.llamar::<1>("ioctl_read_miscctl", &[0, 0xA4]) });
                if let Some([v]) = v.filter(|v| v[0] >> 21 & 0x7FF != 0) {
                    let resta = if *smu && v & 0x30000 == 0x30000 { 49.0 } else { 0.0 };
                    c.temperaturas.push(("Procesador".into(), (v >> 21 & 0x7FF) as f32 * 0.125 - resta));
                }
            }
        }
        c.temperaturas.retain(|t| (-20.0..130.0).contains(&t.1));
        // solo el registro clásico del chipset tiene una conversión publicada; el nuevo no se interpreta
        c.chipset = self.chipset.as_ref().and_then(|m| self.con_turno(|| m.llamar::<2>("ioctl_read_raw", &[])))
            .filter(|v| v[1] == 1).map(|v| (v[0] & 0x1FF) as f32 / 2.0 - 50.0).filter(|t| (5.0..125.0).contains(t));
        c
    }
}

#[cfg(test)]
mod pruebas {
    use super::*;

    #[test]
    fn conversiones() {
        assert_eq!(intel_grados(0x8832_0000, 100.0), Some(50.0));
        assert_eq!(intel_grados(0x0832_0000, 100.0), None);
        assert_eq!(ryzen_grados(400 << 21, 0.0), 50.0);
        assert_eq!(ryzen_grados(800 << 21 | 0x80000, 0.0), 51.0);
        assert_eq!(ryzen_grados(640 << 21, 20.0), 60.0);
    }

    #[test]
    fn hay_un_hilo_por_nucleo() {
        let n = std::thread::available_parallelism().unwrap().get();
        let h = hilos_por_nucleo();
        assert!(!h.is_empty() && h.len() <= n);
    }
}
