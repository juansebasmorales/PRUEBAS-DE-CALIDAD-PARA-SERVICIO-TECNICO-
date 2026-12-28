//! Texto UTF-16, JSON, registro de Windows y permisos de administrador.

use std::ptr::{null, null_mut};
use windows_sys::Win32::System::LibraryLoader::{GetProcAddress, LoadLibraryW};
use windows_sys::Win32::System::Registry::*;
use windows_sys::Win32::UI::Shell::{IsUserAnAdmin, ShellExecuteW};

pub fn ancho(t: &str) -> Vec<u16> {
    t.encode_utf16().chain(std::iter::once(0)).collect()
}

/// Función que no está en todos los Windows (el 7 no tiene varias): si se enlazara fija, el programa ni abriría.
/// Quien la llama la convierte a su tipo.
pub fn funcion(dll: &str, nombre: &std::ffi::CStr) -> Option<unsafe extern "system" fn() -> isize> {
    unsafe {
        let h = LoadLibraryW(ancho(dll).as_ptr());
        if h.is_null() { None } else { GetProcAddress(h, nombre.as_ptr() as _) }
    }
}

/// Texto UTF-16 hasta el primer cero.
pub fn de_ancho(b: &[u16]) -> String {
    let fin = b.iter().position(|&c| c == 0).unwrap_or(b.len());
    String::from_utf16_lossy(&b[..fin])
}

pub fn json_txt(t: &str) -> String {
    let mut s = String::from("\"");
    for c in t.chars() {
        match c {
            '"' => s.push_str("\\\""),
            '\\' => s.push_str("\\\\"),
            c if (c as u32) < 0x20 => s.push_str(&format!("\\u{:04x}", c as u32)),
            c => s.push(c),
        }
    }
    s.push('"');
    s
}

pub fn json_num<T: std::fmt::Display>(v: Option<T>) -> String {
    v.map(|x| x.to_string()).unwrap_or_else(|| "null".into())
}

/// 1234567 -> "1.234.567"
pub fn miles(n: u64) -> String {
    let t = n.to_string();
    let mut s = String::new();
    for (i, c) in t.chars().enumerate() {
        if i > 0 && (t.len() - i) % 3 == 0 {
            s.push('.');
        }
        s.push(c);
    }
    s
}

pub fn duracion(seg: u64) -> String {
    if seg >= 3600 {
        format!("{}:{:02}:{:02}", seg / 3600, seg / 60 % 60, seg % 60)
    } else {
        format!("{:02}:{:02}", seg / 60, seg % 60)
    }
}

pub fn es_admin() -> bool {
    unsafe { IsUserAnAdmin() != 0 }
}

/// Leer un disco directamente pide administrador. PRUEBAS ya corre así; si se abre suelto, se vuelve a abrir pidiéndolo.
/// Con '--sin-admin' sigue con lo que se pueda leer. Devuelve true si este proceso debe terminar.
pub fn pedir_admin() -> bool {
    if es_admin() || std::env::args().any(|a| a == "--sin-admin") {
        return false;
    }
    let Ok(exe) = std::env::current_exe() else { return false };
    let args: Vec<String> = std::env::args().skip(1).map(|a| format!("\"{a}\"")).collect();
    let r = unsafe {
        ShellExecuteW(null_mut(), ancho("runas").as_ptr(), ancho(&exe.to_string_lossy()).as_ptr(),
                      ancho(&args.join(" ")).as_ptr(), null(), 1)
    };
    r as usize > 32
}

/// Valor de '--clave valor' en la línea de comandos.
pub fn argumento(clave: &str) -> Option<String> {
    let a: Vec<String> = std::env::args().collect();
    a.iter().position(|x| x == clave).and_then(|i| a.get(i + 1).cloned())
}

// ------------------------------------------------------------------------------------------- registro (solo lectura)
pub struct Clave(HKEY);

impl Drop for Clave {
    fn drop(&mut self) {
        unsafe { RegCloseKey(self.0) };
    }
}

impl Clave {
    pub fn abrir(ruta: &str) -> Option<Clave> {
        let mut h: HKEY = null_mut();
        let r = unsafe { RegOpenKeyExW(HKEY_LOCAL_MACHINE, ancho(ruta).as_ptr(), 0, KEY_READ | KEY_WOW64_64KEY, &mut h) };
        (r == 0).then_some(Clave(h))
    }

    pub fn bytes(&self, nombre: &str) -> Option<(u32, Vec<u8>)> {
        let n = ancho(nombre);
        let (mut tipo, mut largo) = (0u32, 0u32);
        unsafe {
            if RegQueryValueExW(self.0, n.as_ptr(), null(), &mut tipo, null_mut(), &mut largo) != 0 {
                return None;
            }
            let mut b = vec![0u8; largo as usize];
            if RegQueryValueExW(self.0, n.as_ptr(), null(), &mut tipo, b.as_mut_ptr(), &mut largo) != 0 {
                return None;
            }
            b.truncate(largo as usize);
            Some((tipo, b))
        }
    }

    pub fn texto(&self, nombre: &str) -> Option<String> {
        let (tipo, b) = self.bytes(nombre)?;
        if !matches!(tipo, REG_SZ | REG_EXPAND_SZ | REG_MULTI_SZ) {
            return None;
        }
        let w: Vec<u16> = b.chunks_exact(2).map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
        Some(de_ancho(&w).trim().to_string()).filter(|t| !t.is_empty())
    }

    pub fn numero(&self, nombre: &str) -> Option<u64> {
        let (_, b) = self.bytes(nombre)?;
        match b.len() {
            4 => Some(u32::from_le_bytes(b[..4].try_into().ok()?) as u64),
            8 => Some(u64::from_le_bytes(b[..8].try_into().ok()?)),
            _ => None,
        }
    }

    pub fn hijas(&self) -> Vec<String> {
        let mut v = Vec::new();
        for i in 0.. {
            let mut b = [0u16; 260];
            let mut n = b.len() as u32;
            let r = unsafe {
                RegEnumKeyExW(self.0, i, b.as_mut_ptr(), &mut n, null(), null_mut(), null_mut(), null_mut())
            };
            if r != 0 {
                break;
            }
            v.push(de_ancho(&b));
        }
        v
    }
}
