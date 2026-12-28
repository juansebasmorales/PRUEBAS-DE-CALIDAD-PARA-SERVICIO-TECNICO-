//! Velocidad (solo SSD: así se trabaja en el taller) y superficie de un disco.
//! - La gráfica de lectura y la superficie leen el disco directo y NUNCA escriben.
//! - La escritura va solo a un archivo temporal nuevo en el espacio libre, que Windows borra al cerrarse (también si el
//!   programa se cierra de golpe): los datos del cliente no se tocan.

use crate::disco::{Buf, Disco, Lector, Salud};
use crate::util::{ancho, json_num, json_txt};
use std::ptr::{null, null_mut};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering::Relaxed};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use windows_sys::Win32::Foundation::*;
use windows_sys::Win32::Storage::FileSystem::*;

pub const MB: u64 = 1 << 20;
pub const PUNTOS: usize = 120;
pub const CELDAS: usize = 1200;

/// Estado de cada cuadro de la superficie.
pub const SIN_LEER: u8 = 0;
pub const BIEN: u8 = 1;
pub const LENTO: u8 = 2;
pub const DANADO: u8 = 3;

#[derive(Clone, Default, Debug)]
pub struct Prueba {
    pub corriendo: bool,
    pub fase: String,
    pub avance: f32,
    pub hecha: bool,
    pub curva: Vec<f32>,
    /// (posición 0..1, milisegundos) de cada lectura suelta
    pub accesos: Vec<(f32, f32)>,
    pub acceso_ms: Option<f64>,
    pub lectura: Option<f64>,
    pub escritura: Option<f64>,
    pub lectura_4k: Option<f64>,
    pub escritura_4k: Option<f64>,
    pub lectura_4k32: Option<f64>,
    pub escritura_4k32: Option<f64>,
    pub avisos: Vec<String>,
    pub celdas: Vec<u8>,
    pub superficie: String,
    pub errores: u64,
    pub lentos: u64,
}

impl Prueba {
    pub fn promedio(&self) -> Option<f64> {
        let v: Vec<f64> = self.curva.iter().filter(|x| **x > 0.0).map(|x| *x as f64).collect();
        (!v.is_empty()).then(|| v.iter().sum::<f64>() / v.len() as f64)
    }

    pub fn minimo(&self) -> Option<f64> {
        self.curva.iter().map(|x| *x as f64).reduce(f64::min)
    }

    pub fn maximo(&self) -> Option<f64> {
        self.curva.iter().map(|x| *x as f64).reduce(f64::max)
    }

    pub fn json(&self, d: &Disco) -> String {
        let n = |v: Option<f64>| json_num(v.map(|x| (x * 100.0).round() / 100.0));
        let avisos: Vec<String> = self.avisos.iter().map(|a| json_txt(a)).collect();
        format!("{{\"numero\":{},\"modelo\":{},\"tipo\":{},\"gb\":{},\"hecha\":{},\"promedio\":{},\"minimo\":{},\
                 \"maximo\":{},\"acceso_ms\":{},\"lectura\":{},\"escritura\":{},\"lectura_4k\":{},\
                 \"escritura_4k\":{},\"errores\":{},\"avisos\":[{}]}}",
                d.numero, json_txt(&d.modelo), json_txt(d.tipo()), d.gb(), self.hecha, n(self.promedio()),
                n(self.minimo()), n(self.maximo()), n(self.acceso_ms), n(self.lectura), n(self.escritura),
                n(self.lectura_4k), n(self.escritura_4k), self.errores, avisos.join(","))
    }
}

pub struct Control {
    pub p: Mutex<Prueba>,
    pub parar: AtomicBool,
}

impl Default for Control {
    fn default() -> Self {
        Control { p: Mutex::new(Prueba::default()), parar: AtomicBool::new(false) }
    }
}

impl Control {
    fn con(&self, f: impl FnOnce(&mut Prueba)) {
        f(&mut self.p.lock().unwrap());
    }
    fn fase(&self, t: &str, avance: f32) {
        self.con(|p| {
            p.fase = t.into();
            p.avance = avance;
        });
    }
    fn sigue(&self) -> bool {
        !self.parar.load(Relaxed)
    }
}

struct Azar(u64);

impl Azar {
    fn nuevo(semilla: u64) -> Azar {
        let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(1, |d| d.as_nanos() as u64);
        Azar(t ^ semilla.wrapping_mul(0x9E37_79B9_7F4A_7C15) | 1)
    }
    fn sig(&mut self) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0
    }
}

/// El disco dejó de responder (se desconectó o se quitó): no tiene sentido seguir.
fn desconectado(e: u32) -> bool {
    matches!(e, 2 | 6 | 21 | 31 | 55 | 433 | 1117 | 1167)
}

/// Prueba completa: gráfica de lectura, tiempo de acceso y lectura/escritura con archivo temporal.
pub fn velocidad(d: &Disco, c: &Arc<Control>, escribir: bool) {
    if d.tipo() == "HDD" {
        return c.con(|p| p.corriendo = false);
    }
    c.parar.store(false, Relaxed);
    c.con(|p| {
        let (celdas, sup, e, l) = (std::mem::take(&mut p.celdas), std::mem::take(&mut p.superficie), p.errores, p.lentos);
        *p = Prueba { corriendo: true, celdas, superficie: sup, errores: e, lentos: l, ..Default::default() };
    });
    lectura_directa(d, c);
    if c.sigue() {
        archivo(d, c, escribir);
    }
    let bien = c.sigue();
    c.con(|p| {
        p.corriendo = false;
        p.hecha = bien;
        p.fase = if bien { "Prueba terminada".into() } else { "Detenida".into() };
        p.avance = 1.0;
    });
}

fn lectura_directa(d: &Disco, c: &Control) {
    c.fase("Lectura de principio a fin del disco", 0.0);
    let Some(mut l) = Lector::abrir(d.numero, MB as usize) else {
        c.con(|p| p.avisos.push("La gráfica de lectura necesita abrir el programa como administrador".into()));
        return;
    };
    let trozos = 24;
    let antes = l.movidos();
    let paso = d.bytes / PUNTOS as u64;
    for i in 0..PUNTOS as u64 {
        if !c.sigue() {
            return;
        }
        let base = (i * paso).min(d.bytes.saturating_sub((trozos + 2) * MB)) / MB * MB;
        let _ = l.leer(base, MB as usize); // el primero no se cuenta
        let (t, mut leidos) = (Instant::now(), 0u64);
        for k in 1..=trozos {
            match l.leer(base + k * MB, MB as usize) {
                Ok(()) => leidos += MB,
                Err(e) => {
                    c.con(|p| p.errores += 1);
                    if desconectado(e) {
                        c.con(|p| p.avisos.push(format!("El disco dejó de responder (error {e})")));
                        c.parar.store(true, Relaxed);
                        return;
                    }
                }
            }
        }
        let v = leidos as f64 / 1e6 / t.elapsed().as_secs_f64().max(1e-6);
        c.con(|p| {
            p.curva.push(v as f32);
            p.avance = (i + 1) as f32 / PUNTOS as f32 * 0.4;
        });
    }
    // si otro programa usó el disco mientras se medía, el resultado sale bajo sin que el disco tenga la culpa
    let propios = PUNTOS as u64 * (trozos + 1) * MB;
    if let (Some(a), Some(b)) = (antes, l.movidos()) {
        let ajenos = b.wrapping_sub(a).saturating_sub(propios);
        if ajenos > propios / 7 {
            c.con(|p| p.avisos.push("Otro programa estaba usando el disco: repite la prueba".into()));
        }
    }
    c.fase("Tiempo de acceso", 0.4);
    let (mut az, mut total, mut n) = (Azar::nuevo(7), 0.0, 0);
    let fin = Instant::now() + Duration::from_secs(5);
    while n < 300 && Instant::now() < fin && c.sigue() {
        let pos = az.sig() % (d.bytes / 4096 - 1) * 4096;
        let t = Instant::now();
        if l.leer(pos, 4096).is_ok() {
            let ms = t.elapsed().as_secs_f64() * 1000.0;
            total += ms;
            n += 1;
            c.con(|p| p.accesos.push(((pos as f64 / d.bytes as f64) as f32, ms as f32)));
        }
    }
    if n > 0 {
        c.con(|p| p.acceso_ms = Some(total / n as f64));
    }
}

struct Archivo(HANDLE);

impl Drop for Archivo {
    fn drop(&mut self) {
        unsafe { CloseHandle(self.0) };
    }
}

impl Archivo {
    fn abrir(ruta: &str, crear: bool) -> Result<Archivo, u32> {
        let mut banderas = FILE_FLAG_NO_BUFFERING | FILE_ATTRIBUTE_TEMPORARY;
        if crear {
            banderas |= FILE_FLAG_DELETE_ON_CLOSE;
        }
        unsafe {
            // CREATE_NEW: si ya hubiera un archivo con ese nombre, falla en vez de pisarlo
            let h = CreateFileW(ancho(ruta).as_ptr(), GENERIC_READ | GENERIC_WRITE,
                                FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, null(),
                                if crear { CREATE_NEW } else { OPEN_EXISTING }, banderas, null_mut());
            if h == INVALID_HANDLE_VALUE { Err(GetLastError()) } else { Ok(Archivo(h)) }
        }
    }

    fn mover(&self, pos: u64, b: &Buf, n: usize, escribir: bool) -> Result<(), u32> {
        let mut k = 0u32;
        unsafe {
            if SetFilePointerEx(self.0, pos as i64, null_mut(), FILE_BEGIN) == 0 {
                return Err(GetLastError());
            }
            let r = if escribir { WriteFile(self.0, b.p, n as u32, &mut k, null_mut()) }
                    else { ReadFile(self.0, b.p, n as u32, &mut k, null_mut()) };
            if r == 0 { Err(GetLastError()) } else if k as usize == n { Ok(()) } else { Err(38) }
        }
    }
}

fn libre(raiz: &str) -> u64 {
    let mut n = 0u64;
    unsafe { GetDiskFreeSpaceExW(ancho(raiz).as_ptr(), &mut n, null_mut(), null_mut()) };
    n
}

fn llenar(b: &Buf, az: &mut Azar) {
    for i in 0..b.largo / 8 {
        unsafe { (b.p as *mut u64).add(i).write(az.sig()) };
    }
}

/// 'hilos' lecturas o escrituras a la vez, como lo mide CrystalDiskMark (cola de 8 o 32). Devuelve MB/s.
fn medir(ruta: &str, largo: u64, bloque: usize, hilos: u64, seguido: bool, escribir: bool, seg: f64, c: &Arc<Control>)
         -> Result<f64, u32> {
    let turno = Arc::new(AtomicU64::new(0));
    let bloques = largo / bloque as u64;
    let inicio = Instant::now();
    let hs: Vec<_> = (0..hilos).map(|h| {
        let (ruta, turno, c) = (ruta.to_string(), turno.clone(), c.clone());
        std::thread::spawn(move || -> Result<u64, u32> {
            let a = Archivo::abrir(&ruta, false)?;
            let b = Buf::nuevo(bloque).ok_or(8u32)?;
            let mut az = Azar::nuevo(h + 11);
            llenar(&b, &mut az);
            let mut n = 0u64;
            while inicio.elapsed().as_secs_f64() < seg && c.sigue() {
                let i = if seguido { turno.fetch_add(1, Relaxed) } else { az.sig() } % bloques;
                a.mover(i * bloque as u64, &b, bloque, escribir)?;
                n += bloque as u64;
            }
            Ok(n)
        })
    }).collect();
    let mut total = 0u64;
    let mut error = None;
    for h in hs {
        match h.join() {
            Ok(Ok(n)) => total += n,
            Ok(Err(e)) => error = Some(e),
            Err(_) => error = Some(1),
        }
    }
    match error {
        Some(e) => Err(e),
        None => Ok(total as f64 / 1e6 / inicio.elapsed().as_secs_f64()),
    }
}

fn archivo(d: &Disco, c: &Arc<Control>, escribir: bool) {
    let aviso = |t: String| c.con(|p| p.avisos.push(t));
    if !escribir {
        return aviso("Sin prueba de escritura".into());
    }
    if d.salud == Salud::Malo {
        return aviso("No se escribe en un disco en mal estado, para no empeorarlo".into());
    }
    let Some(raiz) = d.unidades.split_whitespace().map(|u| format!("{u}\\")).max_by_key(|r| libre(r)) else {
        return aviso("Sin escritura: el disco no tiene ninguna unidad con letra".into());
    };
    // nunca más de la cuarta parte de lo que queda libre
    let largo = (1024 * MB).min(libre(&raiz) / 4) / MB * MB;
    if largo < 64 * MB {
        return aviso(format!("Sin escritura: la unidad {raiz} está casi llena"));
    }
    let nombre = format!("PRUEBAS_velocidad_{}.tmp", std::process::id());
    let mut ruta = format!("{raiz}{nombre}");
    let mut dueno = Archivo::abrir(&ruta, true);
    if dueno.is_err() {
        // sin administrador no deja crear en C:\ : se usa la carpeta temporal si está en esa misma unidad
        let t = std::env::temp_dir().join(&nombre).to_string_lossy().into_owned();
        if t.to_uppercase().starts_with(&raiz.to_uppercase()) {
            dueno = Archivo::abrir(&t, true);
            ruta = t;
        }
    }
    let dueno = match dueno {
        Ok(a) => a,
        Err(e) => return aviso(format!("Sin escritura: no se pudo crear el archivo temporal en {raiz} (error {e})")),
    };
    c.fase("Preparando archivo temporal", 0.45);
    let Some(b) = Buf::nuevo(MB as usize) else { return };
    let mut az = Azar::nuevo(3);
    for i in 0..largo / MB {
        if i % 8 == 0 {
            llenar(&b, &mut az);
        }
        if !c.sigue() {
            return;
        }
        if let Err(e) = dueno.mover(i * MB, &b, MB as usize, true) {
            return aviso(format!("Falló la escritura en {raiz} (error {e})"));
        }
        c.con(|p| p.avance = 0.45 + 0.1 * (i * MB) as f32 / largo as f32);
    }
    type Destino = fn(&mut Prueba) -> &mut Option<f64>;
    let tareas: [(&str, usize, u64, bool, bool, Destino); 6] = [
        ("Lectura seguida", MB as usize, 8, true, false, |p| &mut p.lectura),
        ("Escritura seguida", MB as usize, 8, true, true, |p| &mut p.escritura),
        ("Lectura 4K", 4096, 1, false, false, |p| &mut p.lectura_4k),
        ("Escritura 4K", 4096, 1, false, true, |p| &mut p.escritura_4k),
        ("Lectura 4K, 32 a la vez", 4096, 32, false, false, |p| &mut p.lectura_4k32),
        ("Escritura 4K, 32 a la vez", 4096, 32, false, true, |p| &mut p.escritura_4k32),
    ];
    for (i, (nombre, bloque, hilos, seguido, esc, destino)) in tareas.into_iter().enumerate() {
        if !c.sigue() {
            return;
        }
        c.fase(nombre, 0.55 + 0.075 * i as f32);
        match medir(&ruta, largo, bloque, hilos, seguido, esc, if bloque > 4096 { 4.0 } else { 2.5 }, c) {
            Ok(v) => c.con(|p| *destino(p) = Some(v)),
            Err(e) => {
                c.con(|p| p.errores += 1);
                aviso(format!("{nombre}: el disco dio error {e}"));
            }
        }
    }
}

/// Revisa la superficie leyendo. 'completa' lee todo el disco; si no, una muestra de cada cuadro (unos minutos).
pub fn superficie(d: &Disco, c: &Control, completa: bool) {
    c.parar.store(false, Relaxed);
    c.con(|p| {
        p.corriendo = true;
        p.celdas = vec![SIN_LEER; CELDAS];
        p.errores = 0;
        p.lentos = 0;
        p.superficie.clear();
        p.fase = "Revisando la superficie".into();
        p.avance = 0.0;
    });
    let terminar = |t: String| c.con(|p| {
        p.corriendo = false;
        p.fase = t.clone();
        p.superficie = t;
    });
    let Some(mut l) = Lector::abrir(d.numero, MB as usize) else {
        return terminar("La superficie necesita abrir el programa como administrador".into());
    };
    let total = d.bytes / MB; // la cola de menos de 1 MB no se revisa
    let por = total.div_ceil(CELDAS as u64).max(1);
    let muestra = if completa { por } else { por.min(if d.tipo() == "HDD" { 12 } else { 40 }) };
    let (mut errores, mut lentos) = (0u64, 0u64);
    for celda in 0..CELDAS as u64 {
        let base = celda * por;
        if base >= total {
            break;
        }
        let mut est = BIEN;
        for k in 0..muestra.min(total - base) {
            if !c.sigue() {
                return terminar(format!("Detenida · {errores} bloques dañados, {lentos} lentos hasta ahí"));
            }
            let t = Instant::now();
            match l.leer((base + k) * MB, MB as usize) {
                Err(e) if desconectado(e) => {
                    c.con(|p| p.errores = errores + 1);
                    return terminar(format!("El disco dejó de responder (error {e})"));
                }
                Err(_) => {
                    errores += 1;
                    est = DANADO;
                }
                Ok(()) if t.elapsed() > Duration::from_millis(600) => {
                    lentos += 1;
                    est = est.max(LENTO);
                }
                Ok(()) => {}
            }
        }
        c.con(|p| {
            p.celdas[celda as usize] = est;
            p.errores = errores;
            p.lentos = lentos;
            p.avance = (celda + 1) as f32 / CELDAS as f32;
        });
    }
    let modo = if completa { "Superficie completa" } else { "Muestra de la superficie" };
    c.con(|p| p.avance = 1.0);
    terminar(if errores == 0 { format!("{modo}: sin bloques dañados, {lentos} lentos") }
             else { format!("{modo}: {errores} bloques dañados, {lentos} lentos") });
}

#[cfg(test)]
mod pruebas {
    use super::*;

    /// Escribe de verdad en la carpeta temporal y comprueba que no quede el archivo.
    #[test]
    fn archivo_temporal_se_borra_solo() {
        let ruta = std::env::temp_dir().join(format!("propias_prueba_{}.tmp", std::process::id()));
        let r = ruta.to_string_lossy().into_owned();
        {
            let a = Archivo::abrir(&r, true).unwrap();
            assert!(Archivo::abrir(&r, true).is_err(), "no debe pisar un archivo que ya existe");
            let (b, l) = (Buf::nuevo(4096).unwrap(), Buf::nuevo(4096).unwrap());
            llenar(&b, &mut Azar::nuevo(1));
            for i in 0..256 {
                a.mover(i * 4096, &b, 4096, true).unwrap();
            }
            a.mover(4096 * 9, &l, 4096, false).unwrap();
            let (x, y) = unsafe { (std::slice::from_raw_parts(b.p, 4096), std::slice::from_raw_parts(l.p, 4096)) };
            assert_eq!(x, y);
            let c = Arc::new(Control::default());
            assert!(medir(&r, MB, 4096, 4, false, true, 0.2, &c).unwrap() > 0.0);
            assert!(ruta.exists());
        }
        assert!(!ruta.exists());
    }
}
