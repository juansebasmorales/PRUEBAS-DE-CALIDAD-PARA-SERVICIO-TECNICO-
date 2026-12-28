//! Lo que Windows deja leer sin controlador propio: temperatura de la GPU, zonas térmicas de la placa, uso y
//! rendimiento del procesador. La temperatura de los núcleos de la CPU necesita un controlador firmado: no se inventa.

use crate::util::{ancho, de_ancho};
use std::ffi::c_void;
use std::ptr::null_mut;
use windows_sys::Win32::System::LibraryLoader::{GetProcAddress, LoadLibraryW};
use windows_sys::Win32::System::Performance::*;

#[repr(C)]
struct Enumerar {
    cantidad: u32,
    lista: *mut Adaptador,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
struct Adaptador {
    h: u32,
    luid: [u32; 2],
    fuentes: u32,
    preciso: i32,
}

#[repr(C)]
struct Consulta {
    h: u32,
    tipo: u32,
    datos: *mut c_void,
    largo: u32,
}

#[derive(Clone, Debug)]
pub struct Gpu {
    pub nombre: String,
    /// °C (None: el controlador de video no la da, como pasa en muchos gráficos integrados)
    pub temperatura: Option<f32>,
    pub ventilador: Option<u32>,
}

impl Gpu {
    /// Va dentro del procesador: su temperatura es la del procesador.
    pub fn integrada(&self) -> bool {
        let n = self.nombre.to_uppercase();
        n.contains("INTEL") && !n.contains("ARC") || n.contains("RADEON") && (n.contains("GRAPHICS") || n.contains("VEGA"))
            && !n.contains(" RX ") && !n.contains(" PRO ")
    }
}

type FEnum = unsafe extern "system" fn(*mut Enumerar) -> i32;
type FConsulta = unsafe extern "system" fn(*mut Consulta) -> i32;
type FCerrar = unsafe extern "system" fn(*const u32) -> i32;

pub fn gpus() -> Vec<Gpu> {
    let mut v = Vec::new();
    unsafe {
        let gdi = LoadLibraryW(ancho("gdi32.dll").as_ptr());
        let (Some(a), Some(b), Some(c)) = (GetProcAddress(gdi, c"D3DKMTEnumAdapters2".as_ptr() as _),
                                          GetProcAddress(gdi, c"D3DKMTQueryAdapterInfo".as_ptr() as _),
                                          GetProcAddress(gdi, c"D3DKMTCloseAdapter".as_ptr() as _)) else { return v };
        let (enumerar, consultar, cerrar): (FEnum, FConsulta, FCerrar) =
            (std::mem::transmute(a), std::mem::transmute(b), std::mem::transmute(c));
        let mut lista = [Adaptador::default(); 16];
        let mut e = Enumerar { cantidad: 16, lista: lista.as_mut_ptr() };
        if enumerar(&mut e) != 0 {
            return v;
        }
        for ad in &lista[..e.cantidad.min(16) as usize] {
            let mut nombre = [0u16; 260 * 4]; // D3DKMT_ADAPTERREGISTRYINFO: el primero es el nombre
            let mut q = Consulta { h: ad.h, tipo: 8, datos: nombre.as_mut_ptr() as _, largo: 260 * 4 * 2 };
            let n = if consultar(&mut q) == 0 { de_ancho(&nombre[..260]) } else { String::new() };
            let mut perf = [0u64; 8]; // D3DKMT_ADAPTER_PERFDATA (64 bytes)
            let mut q = Consulta { h: ad.h, tipo: 62, datos: perf.as_mut_ptr() as _, largo: 64 };
            let hay = consultar(&mut q) == 0;
            let (vent, temp) = (perf[6] as u32, perf[7] as u32); // FanRPM en +48, Temperature (décimas) en +56
            cerrar(&ad.h);
            if n.is_empty() || n.contains("Basic Render") || v.iter().any(|g: &Gpu| g.nombre == n) {
                continue;
            }
            v.push(Gpu { nombre: n, temperatura: (hay && (1..1500).contains(&temp)).then_some(temp as f32 / 10.0),
                         ventilador: (hay && vent > 0 && vent < 20_000).then_some(vent) });
        }
    }
    v
}

/// Contadores de rendimiento de Windows (los nombres en inglés sirven en cualquier idioma).
pub struct Contadores {
    q: isize,
    zonas: isize,
    uso: isize,
    rendimiento: isize,
}

impl Default for Contadores {
    fn default() -> Self {
        Self::nuevo()
    }
}

impl Contadores {
    pub fn nuevo() -> Contadores {
        unsafe {
            let mut q: isize = 0;
            PdhOpenQueryW(std::ptr::null(), 0, &mut q as *mut isize as _);
            let agregar = |ruta: &str| {
                let mut c: isize = 0;
                let r = PdhAddEnglishCounterW(q as _, ancho(ruta).as_ptr(), 0, &mut c as *mut isize as _);
                if r == 0 { c } else { 0 }
            };
            let c = Contadores { q, zonas: agregar("\\Thermal Zone Information(*)\\High Precision Temperature"),
                                 uso: agregar("\\Processor Information(_Total)\\% Processor Time"),
                                 rendimiento: agregar("\\Processor Information(_Total)\\% Processor Performance") };
            PdhCollectQueryData(q as _);
            c
        }
    }

    pub fn medir(&mut self) {
        unsafe { PdhCollectQueryData(self.q as _) };
    }

    fn uno(&self, c: isize) -> Option<f64> {
        if c == 0 {
            return None;
        }
        unsafe {
            let mut v: PDH_FMT_COUNTERVALUE = std::mem::zeroed();
            // 0x8000: sin tope de 100 (con turbo el rendimiento pasa de 100 %)
            (PdhGetFormattedCounterValue(c as _, PDH_FMT_DOUBLE | 0x8000, null_mut(), &mut v) == 0 && v.CStatus <= 1)
                .then_some(v.Anonymous.doubleValue)
        }
    }

    /// % de uso del procesador.
    pub fn uso(&self) -> Option<f64> {
        self.uno(self.uso).map(|v| v.clamp(0.0, 100.0))
    }

    /// Velocidad real frente a la nominal (100 % = la nominal; más, turbo; menos, se está frenando).
    pub fn rendimiento(&self) -> Option<f64> {
        self.uno(self.rendimiento)
    }

    /// Zonas térmicas que publica la placa (ACPI), en °C. No dicen de qué pieza son.
    pub fn zonas(&self) -> Vec<(String, f32)> {
        let mut v = Vec::new();
        if self.zonas == 0 {
            return v;
        }
        unsafe {
            let (mut largo, mut n) = (0u32, 0u32);
            PdhGetFormattedCounterArrayW(self.zonas as _, PDH_FMT_DOUBLE, &mut largo, &mut n, null_mut());
            if largo == 0 {
                return v;
            }
            let mut b = vec![0u64; largo as usize / 8 + 1];
            let p = b.as_mut_ptr() as *mut PDH_FMT_COUNTERVALUE_ITEM_W;
            if PdhGetFormattedCounterArrayW(self.zonas as _, PDH_FMT_DOUBLE, &mut largo, &mut n, p) != 0 {
                return v;
            }
            for i in 0..n as usize {
                let it = &*p.add(i);
                let mut k = 0;
                while *it.szName.add(k) != 0 {
                    k += 1;
                }
                let nombre = String::from_utf16_lossy(std::slice::from_raw_parts(it.szName, k));
                let c = (it.FmtValue.Anonymous.doubleValue / 10.0 - 273.15) as f32;
                if (1.0..130.0).contains(&c) {
                    v.push((nombre.rsplit(['\\', '.']).next().unwrap_or("").to_string(), c));
                }
            }
        }
        v
    }
}
