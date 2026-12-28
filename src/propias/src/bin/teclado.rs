//! Prueba del teclado: cada tecla se pinta al presionarla. Mientras la ventana está adelante captura también Windows,
//! Alt+Tab, etc., para que se puedan probar sin que Windows haga nada.
//!   --resultado archivo   al cerrar deja cuántas teclas se probaron y cuáles faltaron
#![windows_subsystem = "windows"]

use propias::util::{argumento, json_txt};
use propias::ventana::*;
use std::collections::HashMap;
use std::ptr::null_mut;
use std::sync::atomic::{AtomicIsize, Ordering::Relaxed};
use std::sync::Mutex;
use windows_sys::Win32::Foundation::*;
use windows_sys::Win32::UI::WindowsAndMessaging::*;

/// (código, abajo) en el orden en que llegan
static COLA: Mutex<Vec<(u16, bool)>> = Mutex::new(Vec::new());
static VENTANA: AtomicIsize = AtomicIsize::new(0);

unsafe extern "system" fn gancho(n: i32, w: WPARAM, l: LPARAM) -> LRESULT {
    if n >= 0 && GetForegroundWindow() as isize == VENTANA.load(Relaxed) {
        let k = &*(l as *const KBDLLHOOKSTRUCT);
        // los códigos por encima de 0xFF son teclas falsas que agrega Windows (el Ctrl de AltGr)
        if k.scanCode <= 0xFF && k.flags & LLKHF_INJECTED == 0 {
            let c = k.scanCode as u16 | if k.flags & LLKHF_EXTENDED != 0 { 0x100 } else { 0 };
            if let Ok(mut q) = COLA.try_lock() {
                q.push((c, k.flags & LLKHF_UP == 0));
            }
        }
        return 1;
    }
    CallNextHookEx(null_mut(), n, w, l)
}

struct Tecla {
    texto: &'static str,
    codigo: u16,
    x: f32,
    y: f32,
    w: f32,
    numerico: bool,
}

/// Teclado español. Cada fila: (y, [(texto, código, ancho)]); código 0 = espacio vacío.
fn teclas() -> Vec<Tecla> {
    type Fila = (f32, &'static [(&'static str, u16, f32)]);
    const FILAS: [Fila; 6] = [
        (0.0, &[("Esc", 0x01, 1.0), ("", 0, 1.0), ("F1", 0x3B, 1.0), ("F2", 0x3C, 1.0), ("F3", 0x3D, 1.0), ("F4", 0x3E, 1.0),
                ("", 0, 0.5), ("F5", 0x3F, 1.0), ("F6", 0x40, 1.0), ("F7", 0x41, 1.0), ("F8", 0x42, 1.0), ("", 0, 0.5),
                ("F9", 0x43, 1.0), ("F10", 0x44, 1.0), ("F11", 0x57, 1.0), ("F12", 0x58, 1.0), ("", 0, 0.25),
                ("ImpPt", 0x137, 1.0), ("BloqD", 0x46, 1.0), ("Pausa", 0x45, 1.0)]),
        (1.3, &[("|", 0x29, 1.0), ("1", 2, 1.0), ("2", 3, 1.0), ("3", 4, 1.0), ("4", 5, 1.0), ("5", 6, 1.0), ("6", 7, 1.0),
                ("7", 8, 1.0), ("8", 9, 1.0), ("9", 10, 1.0), ("0", 11, 1.0), ("'", 12, 1.0), ("¿", 13, 1.0),
                ("Retroceso", 14, 2.0), ("", 0, 0.25), ("Insert", 0x152, 1.0), ("Inicio", 0x147, 1.0), ("RePág", 0x149, 1.0),
                ("", 0, 0.25), ("BloqNum", 0x145, 1.0), ("/", 0x135, 1.0), ("*", 0x37, 1.0), ("-", 0x4A, 1.0)]),
        (2.3, &[("Tab", 0x0F, 1.5), ("Q", 0x10, 1.0), ("W", 0x11, 1.0), ("E", 0x12, 1.0), ("R", 0x13, 1.0), ("T", 0x14, 1.0),
                ("Y", 0x15, 1.0), ("U", 0x16, 1.0), ("I", 0x17, 1.0), ("O", 0x18, 1.0), ("P", 0x19, 1.0), ("´", 0x1A, 1.0),
                ("+", 0x1B, 1.0), ("Enter", 0x1C, 1.5), ("", 0, 0.25), ("Supr", 0x153, 1.0), ("Fin", 0x14F, 1.0),
                ("AvPág", 0x151, 1.0), ("", 0, 0.25), ("7", 0x47, 1.0), ("8", 0x48, 1.0), ("9", 0x49, 1.0), ("+", 0x4E, 1.0)]),
        (3.3, &[("BloqMayús", 0x3A, 1.75), ("A", 0x1E, 1.0), ("S", 0x1F, 1.0), ("D", 0x20, 1.0), ("F", 0x21, 1.0),
                ("G", 0x22, 1.0), ("H", 0x23, 1.0), ("J", 0x24, 1.0), ("K", 0x25, 1.0), ("L", 0x26, 1.0), ("Ñ", 0x27, 1.0),
                ("{", 0x28, 1.0), ("}", 0x2B, 1.25), ("", 0, 4.5), ("4", 0x4B, 1.0), ("5", 0x4C, 1.0), ("6", 0x4D, 1.0)]),
        (4.3, &[("Mayús", 0x2A, 1.25), ("<", 0x56, 1.0), ("Z", 0x2C, 1.0), ("X", 0x2D, 1.0), ("C", 0x2E, 1.0), ("V", 0x2F, 1.0),
                ("B", 0x30, 1.0), ("N", 0x31, 1.0), ("M", 0x32, 1.0), (",", 0x33, 1.0), (".", 0x34, 1.0), ("-", 0x35, 1.0),
                ("Mayús", 0x36, 2.75), ("", 0, 1.25), ("↑", 0x148, 1.0), ("", 0, 1.25), ("1", 0x4F, 1.0), ("2", 0x50, 1.0),
                ("3", 0x51, 1.0), ("Enter", 0x11C, 1.0)]),
        (5.3, &[("Ctrl", 0x1D, 1.25), ("Win", 0x15B, 1.25), ("Alt", 0x38, 1.25), ("Espacio", 0x39, 6.25), ("AltGr", 0x138, 1.25),
                ("Win", 0x15C, 1.25), ("Menú", 0x15D, 1.25), ("Ctrl", 0x11D, 1.25), ("", 0, 0.25), ("←", 0x14B, 1.0),
                ("↓", 0x150, 1.0), ("→", 0x14D, 1.0), ("", 0, 0.25), ("0", 0x52, 2.0), (".", 0x53, 1.0)]),
    ];
    let mut v = Vec::new();
    for (y, fila) in FILAS {
        let mut x = 0.0;
        for &(texto, codigo, w) in fila {
            if codigo != 0 {
                v.push(Tecla { texto, codigo, x, y, w, numerico: x >= 18.4 });
            }
            x += w;
        }
    }
    v
}

/// Teclas que muchos portátiles no traen: no se cuentan como faltantes.
const OPCIONALES: [u16; 9] = [0x46, 0x45, 0x15C, 0x15D, 0x56, 0x11D, 0x137, 0x152, 0x14F];

struct App {
    teclas: Vec<Tecla>,
    /// código -> (veces, está abajo)
    vistas: HashMap<u16, (u32, bool)>,
    otras: Vec<u16>,
    ultima: String,
}

impl App {
    fn faltan(&self, numerico: bool) -> Vec<&Tecla> {
        self.teclas.iter().filter(|t| t.numerico == numerico && !self.vistas.contains_key(&t.codigo)
                                      && !OPCIONALES.contains(&t.codigo)).collect()
    }

    fn total(&self, numerico: bool) -> usize {
        self.teclas.iter().filter(|t| t.numerico == numerico && !OPCIONALES.contains(&t.codigo)).count()
    }
}

impl Programa for App {
    fn creada(&mut self, h: isize) {
        VENTANA.store(h, Relaxed);
        unsafe { SetWindowsHookExW(WH_KEYBOARD_LL, Some(gancho), null_mut(), 0) };
    }

    fn tic(&mut self) -> Accion {
        let nuevas = std::mem::take(&mut *COLA.lock().unwrap());
        if nuevas.is_empty() {
            return Accion::Nada;
        }
        for (c, abajo) in nuevas {
            let v = self.vistas.entry(c).or_insert((0, false));
            if abajo && !v.1 {
                v.0 += 1;
            }
            v.1 = abajo;
            match self.teclas.iter().find(|t| t.codigo == c) {
                Some(t) => self.ultima = t.texto.into(),
                None => {
                    self.ultima = format!("código {c:03X}");
                    if !self.otras.contains(&c) {
                        self.otras.push(c);
                    }
                }
            }
        }
        Accion::Pintar
    }

    fn boton(&mut self, _id: u32) -> Accion {
        self.vistas.clear();
        self.otras.clear();
        Accion::Pintar
    }

    fn cerrando(&mut self) {
        if let Some(r) = argumento("--resultado") {
            let f: Vec<String> = self.faltan(false).iter().map(|t| json_txt(t.texto)).collect();
            let _ = std::fs::write(r, format!("{{\"probadas\":{},\"total\":{},\"faltan\":[{}],\"numerico\":{}}}",
                                              self.total(false) - f.len(), self.total(false), f.join(","),
                                              self.total(true) - self.faltan(true).len()));
        }
    }

    fn pintar(&mut self, l: &mut Lienzo) {
        let (w, h) = (l.w, l.h);
        l.encabezado("Teclado", &format!("Última: {}", self.ultima));
        let u = ((w - 40) as f32 / 22.75).min((h - 170) as f32 / 6.4);
        for t in &self.teclas {
            let (x, y) = (20 + (t.x * u) as i32, 76 + (t.y * u) as i32);
            let (an, al) = ((t.w * u) as i32 - 3, u as i32 - 3);
            let (fondo, letra) = match self.vistas.get(&t.codigo) {
                Some((_, true)) => (NARANJA, BLANCO),
                Some(_) => (VERDE, BLANCO),
                None => (BLANCO, NEGRO),
            };
            l.tarjeta(x, y, an, al, fondo, 0xb9c0c8);
            let tam = if t.texto.chars().count() > 3 { (u * 0.24) as i32 } else { (u * 0.40) as i32 };
            l.texto(x + 1, y, an - 2, al, t.texto, tam.max(8), true, letra, Lado::Centro);
        }
        let y = 76 + (6.5 * u) as i32 + 6;
        let f = self.faltan(false);
        let (n, t) = (self.total(false) - f.len(), self.total(false));
        let (txt, c) = if f.is_empty() { (format!("Funcionan las {t} teclas principales"), VERDE) }
                       else { (format!("{n} de {t} teclas principales"), NEGRO) };
        l.texto(20, y, w / 2, 30, &txt, 19, true, c, Lado::Izq);
        l.texto(w / 2, y, w / 2 - 160, 30, &format!("Numérico: {} de {}", self.total(true) - self.faltan(true).len(),
                self.total(true)), 14, false, GRIS, Lado::Der);
        l.boton(1, w - 140, y, 120, 28, "Reiniciar", CLARO);
        let resto = if f.len() <= 25 && !f.is_empty() {
            format!("Faltan: {}", f.iter().map(|t| t.texto).collect::<Vec<_>>().join("  "))
        } else if !self.otras.is_empty() {
            format!("Teclas especiales que también responden: {}", self.otras.len())
        } else {
            "Presiona todas las teclas, una por una. Si una queda en naranja sin tocarla, está pegada.".into()
        };
        l.texto(20, y + 32, w - 40, 26, &resto, 14, false, if f.len() <= 25 && !f.is_empty() { ROJO } else { GRIS }, Lado::Izq);
    }
}

fn main() {
    let a = App { teclas: teclas(), vistas: HashMap::new(), otras: vec![], ultima: String::new() };
    correr(Opciones { titulo: "Teclado - PRUEBAS".into(), ancho: 1160, alto: 540, tic_ms: 15, completa: false }, Box::new(a));
}
