//! Ventana sencilla dibujada con GDI: funciona desde Windows 7, también sin el controlador de video.
//! Las medidas son "lógicas" (a 96 ppp) y se escalan solas a la pantalla.

use crate::util::{ancho, argumento, funcion};
use std::cell::RefCell;
use std::collections::HashMap;
use std::ffi::c_void;
use std::ptr::{null, null_mut};
use std::sync::OnceLock;
use windows_sys::Win32::Foundation::*;
use windows_sys::Win32::Graphics::Gdi::*;
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::UI::WindowsAndMessaging::*;

pub const AZUL: u32 = 0x0b5ed7;
pub const VERDE: u32 = 0x1e8e3e;
pub const ROJO: u32 = 0xd93025;
pub const NARANJA: u32 = 0xe8710a;
pub const GRIS: u32 = 0x5f6c7b;
pub const CLARO: u32 = 0xe3e6ea;
pub const FONDO: u32 = 0xf4f5f7;
pub const BLANCO: u32 = 0xffffff;
pub const NEGRO: u32 = 0x1c1f23;

#[derive(Clone, Copy, PartialEq)]
pub enum Accion {
    Nada,
    Pintar,
    Cerrar,
}

#[derive(Clone, Copy, PartialEq)]
pub enum Lado {
    Izq,
    Centro,
    Der,
}

/// Lo que hace cada herramienta. Todo corre en el hilo de la ventana; lo pesado va en otro hilo.
pub trait Programa {
    fn pintar(&mut self, l: &mut Lienzo);
    /// Cada 'tic_ms': devolver Pintar solo si cambió algo.
    fn tic(&mut self) -> Accion {
        Accion::Nada
    }
    fn boton(&mut self, _id: u32) -> Accion {
        Accion::Nada
    }
    fn clic(&mut self, _x: i32, _y: i32) -> Accion {
        Accion::Nada
    }
    fn rueda(&mut self, _pasos: i32) -> Accion {
        Accion::Nada
    }
    fn tecla(&mut self, _vk: u32) -> Accion {
        Accion::Nada
    }
    /// Ya existe la ventana (para el que necesite su HWND).
    fn creada(&mut self, _hwnd: isize) {}
    fn cerrando(&mut self) {}
}

pub struct Opciones {
    pub titulo: String,
    pub ancho: i32,
    pub alto: i32,
    pub tic_ms: u32,
    pub completa: bool,
}

struct Estado {
    prog: Box<dyn Programa>,
    fuentes: HashMap<(i32, bool), HFONT>,
    botones: Vec<(u32, RECT)>,
    completa: bool,
    tam: (i32, i32),
}

thread_local! {
    static ESTADO: RefCell<Option<Estado>> = const { RefCell::new(None) };
}

fn cr(c: u32) -> u32 {
    (c & 0xff) << 16 | (c & 0xff00) | (c >> 16 & 0xff)
}

pub struct Lienzo<'a> {
    dc: HDC,
    /// tamaño lógico del área de dibujo
    pub w: i32,
    pub h: i32,
    e: f32,
    fuentes: &'a mut HashMap<(i32, bool), HFONT>,
    botones: &'a mut Vec<(u32, RECT)>,
}

impl Lienzo<'_> {
    fn p(&self, v: i32) -> i32 {
        (v as f32 * self.e).round() as i32
    }

    fn caja(&self, x: i32, y: i32, w: i32, h: i32) -> RECT {
        RECT { left: self.p(x), top: self.p(y), right: self.p(x + w), bottom: self.p(y + h) }
    }

    pub fn rect(&mut self, x: i32, y: i32, w: i32, h: i32, color: u32) {
        let r = self.caja(x, y, w, h);
        unsafe {
            let b = CreateSolidBrush(cr(color));
            FillRect(self.dc, &r, b);
            DeleteObject(b);
        }
    }

    /// Rectángulo de esquinas redondas con borde de 1 punto.
    pub fn tarjeta(&mut self, x: i32, y: i32, w: i32, h: i32, fondo: u32, borde: u32) {
        let r = self.caja(x, y, w, h);
        let q = self.p(8);
        unsafe {
            let (b, p) = (CreateSolidBrush(cr(fondo)), CreatePen(PS_SOLID, 1, cr(borde)));
            let (vb, vp) = (SelectObject(self.dc, b), SelectObject(self.dc, p));
            RoundRect(self.dc, r.left, r.top, r.right, r.bottom, q, q);
            SelectObject(self.dc, vb);
            SelectObject(self.dc, vp);
            DeleteObject(b);
            DeleteObject(p);
        }
    }

    pub fn lineas(&mut self, puntos: &[(f32, f32)], color: u32, grosor: i32) {
        if puntos.len() < 2 {
            return;
        }
        let v: Vec<POINT> = puntos.iter()
            .map(|&(x, y)| POINT { x: (x * self.e) as i32, y: (y * self.e) as i32 }).collect();
        unsafe {
            let p = CreatePen(PS_SOLID, self.p(grosor).max(1), cr(color));
            let vp = SelectObject(self.dc, p);
            Polyline(self.dc, v.as_ptr(), v.len() as i32);
            SelectObject(self.dc, vp);
            DeleteObject(p);
        }
    }

    fn fuente(&mut self, tam: i32, negrita: bool) -> HFONT {
        let alto = -self.p(tam);
        *self.fuentes.entry((alto, negrita)).or_insert_with(|| unsafe {
            CreateFontW(alto, 0, 0, 0, if negrita { 700 } else { 400 }, 0, 0, 0, DEFAULT_CHARSET as u32, 0, 0,
                        CLEARTYPE_QUALITY as u32, 0, ancho("Segoe UI").as_ptr())
        })
    }

    /// Un renglón, centrado en alto; lo que no cabe termina en "...".
    #[allow(clippy::too_many_arguments)]
    pub fn texto(&mut self, x: i32, y: i32, w: i32, h: i32, t: &str, tam: i32, negrita: bool, color: u32, lado: Lado) {
        let f = self.fuente(tam, negrita);
        let mut r = self.caja(x, y, w, h);
        let mut b: Vec<u16> = t.encode_utf16().collect();
        if b.is_empty() {
            return;
        }
        let modo = match lado {
            Lado::Izq => DT_LEFT,
            Lado::Centro => DT_CENTER,
            Lado::Der => DT_RIGHT,
        };
        unsafe {
            let vf = SelectObject(self.dc, f);
            SetTextColor(self.dc, cr(color));
            SetBkMode(self.dc, TRANSPARENT as i32);
            DrawTextW(self.dc, b.as_mut_ptr(), b.len() as i32, &mut r,
                      modo | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS | DT_NOPREFIX);
            SelectObject(self.dc, vf);
        }
    }

    /// Varios renglones, partidos por palabras.
    #[allow(clippy::too_many_arguments)]
    pub fn parrafo(&mut self, x: i32, y: i32, w: i32, h: i32, t: &str, tam: i32, color: u32) {
        let f = self.fuente(tam, false);
        let mut r = self.caja(x, y, w, h);
        let mut b: Vec<u16> = t.encode_utf16().collect();
        if b.is_empty() {
            return; // DrawText falla con un texto de largo cero
        }
        unsafe {
            let vf = SelectObject(self.dc, f);
            SetTextColor(self.dc, cr(color));
            SetBkMode(self.dc, TRANSPARENT as i32);
            DrawTextW(self.dc, b.as_mut_ptr(), b.len() as i32, &mut r, DT_LEFT | DT_WORDBREAK | DT_NOPREFIX);
            SelectObject(self.dc, vf);
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub fn boton(&mut self, id: u32, x: i32, y: i32, w: i32, h: i32, t: &str, fondo: u32) {
        self.tarjeta(x, y, w, h, fondo, fondo);
        let color = if fondo == CLARO || fondo == BLANCO { NEGRO } else { BLANCO };
        self.texto(x + 4, y, w - 8, h, t, 14, true, color, Lado::Centro);
        let r = self.caja(x, y, w, h);
        self.botones.push((id, r));
    }

    /// Franja azul de arriba con el nombre de la herramienta.
    pub fn encabezado(&mut self, titulo: &str, detalle: &str) {
        let w = self.w;
        self.rect(0, 0, w, 56, AZUL);
        self.texto(18, 0, w / 2, 56, titulo, 21, true, BLANCO, Lado::Izq);
        self.texto(w / 2, 0, w / 2 - 18, 56, detalle, 13, false, BLANCO, Lado::Der);
    }
}

unsafe fn escala(h: HWND) -> f32 {
    static F: OnceLock<Option<unsafe extern "system" fn() -> isize>> = OnceLock::new();
    match F.get_or_init(|| funcion("user32.dll", c"GetDpiForWindow")) {
        Some(f) => {
            let f: unsafe extern "system" fn(HWND) -> u32 = std::mem::transmute(*f);
            f(h).max(96) as f32 / 96.0
        }
        None => escala_unica(),
    }
}

/// Antes de Windows 10 (1607) hay una sola escala para todas las pantallas.
unsafe fn escala_unica() -> f32 {
    let dc = GetDC(null_mut());
    let d = GetDeviceCaps(dc, LOGPIXELSX as _);
    ReleaseDC(null_mut(), dc);
    d.max(96) as f32 / 96.0
}

/// Que Windows no estire la ventana: en píxeles reales, con lo más nuevo que tenga este Windows.
unsafe fn avisar_escala() {
    if let Some(f) = funcion("user32.dll", c"SetProcessDpiAwarenessContext") {
        let f: unsafe extern "system" fn(isize) -> i32 = std::mem::transmute(f);
        f(-4); // PER_MONITOR_AWARE_V2
    } else if let Some(f) = funcion("user32.dll", c"SetProcessDPIAware") {
        f();
    }
}

unsafe fn escala_de_pantalla(mon: HMONITOR) -> f32 {
    let Some(f) = funcion("shcore.dll", c"GetDpiForMonitor") else { return escala_unica() };
    let f: unsafe extern "system" fn(HMONITOR, i32, *mut u32, *mut u32) -> i32 = std::mem::transmute(f);
    let (mut dx, mut dy) = (96u32, 96u32);
    f(mon, 0, &mut dx, &mut dy);
    dx.max(96) as f32 / 96.0
}

unsafe fn hacer(h: HWND, a: Accion) {
    match a {
        Accion::Nada => {}
        Accion::Pintar => {
            InvalidateRect(h, null(), 0);
        }
        Accion::Cerrar => {
            PostMessageW(h, WM_CLOSE, 0, 0);
        }
    }
}

/// Usa el programa si no está ocupado (Windows puede volver a entrar mientras dibuja o abre un diálogo).
fn con<T>(f: impl FnOnce(&mut Estado) -> T) -> Option<T> {
    ESTADO.with(|e| e.try_borrow_mut().ok().and_then(|mut g| g.as_mut().map(f)))
}

unsafe extern "system" fn proc(h: HWND, m: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    match m {
        WM_PAINT => {
            let mut ps: PAINTSTRUCT = std::mem::zeroed();
            let dc = BeginPaint(h, &mut ps);
            let mut r: RECT = std::mem::zeroed();
            GetClientRect(h, &mut r);
            let (cw, ch) = (r.right.max(1), r.bottom.max(1));
            let mem = CreateCompatibleDC(dc);
            let bmp = CreateCompatibleBitmap(dc, cw, ch);
            let viejo = SelectObject(mem, bmp);
            let e = escala(h);
            // minimizada queda de 1 punto: no hay nada que dibujar y las cuentas de tamaño saldrían negativas
            let ok = if IsIconic(h) != 0 || (cw as f32) < 200.0 * e || (ch as f32) < 100.0 * e { None } else { con(|s| {
                s.botones.clear();
                let mut li = Lienzo { dc: mem, w: (cw as f32 / e) as i32 + 1, h: (ch as f32 / e) as i32 + 1, e,
                                      fuentes: &mut s.fuentes, botones: &mut s.botones };
                if !s.completa {
                    let (a, b) = (li.w, li.h);
                    li.rect(0, 0, a, b, FONDO);
                }
                s.prog.pintar(&mut li);
            }) };
            if ok.is_some() {
                BitBlt(dc, 0, 0, cw, ch, mem, 0, 0, SRCCOPY);
            }
            SelectObject(mem, viejo);
            DeleteObject(bmp);
            DeleteDC(mem);
            EndPaint(h, &ps);
            0
        }
        WM_ERASEBKGND => 1,
        WM_TIMER => {
            if let Some(a) = con(|s| s.prog.tic()) {
                hacer(h, a);
            }
            0
        }
        WM_LBUTTONDOWN => {
            let (x, y) = ((l & 0xffff) as i16 as i32, (l >> 16 & 0xffff) as i16 as i32);
            let e = escala(h);
            let a = con(|s| {
                let id = s.botones.iter().rev()
                    .find(|(_, r)| x >= r.left && x < r.right && y >= r.top && y < r.bottom).map(|b| b.0);
                match id {
                    Some(id) => s.prog.boton(id),
                    None => s.prog.clic((x as f32 / e) as i32, (y as f32 / e) as i32),
                }
            });
            if let Some(a) = a {
                hacer(h, a);
            }
            0
        }
        WM_MOUSEWHEEL => {
            let pasos = (w >> 16 & 0xffff) as i16 as i32 / 120;
            if let Some(a) = con(|s| s.prog.rueda(pasos)) {
                hacer(h, a);
            }
            0
        }
        WM_KEYDOWN | WM_SYSKEYDOWN => {
            if let Some(a) = con(|s| s.prog.tecla(w as u32)) {
                hacer(h, a);
            }
            if m == WM_SYSKEYDOWN { DefWindowProcW(h, m, w, l) } else { 0 }
        }
        WM_SIZE => {
            InvalidateRect(h, null(), 0);
            0
        }
        WM_GETMINMAXINFO => {
            let e = escala(h);
            let i = &mut *(l as *mut MINMAXINFO);
            i.ptMinTrackSize = POINT { x: (700.0 * e) as i32, y: (420.0 * e) as i32 };
            0
        }
        WM_DPICHANGED => {
            let r = &*(l as *const RECT);
            SetWindowPos(h, null_mut(), r.left, r.top, r.right - r.left, r.bottom - r.top, SWP_NOZORDER);
            0
        }
        WM_DESTROY => {
            // --foto archivo.bmp: como quedó la prueba al cerrarla (en pantalla completa no hay nada que mostrar)
            if let Some(ruta) = argumento("--foto") {
                con(|s| if !s.completa { foto(s.prog.as_mut(), s.tam.0, s.tam.1, &ruta) });
            }
            con(|s| s.prog.cerrando());
            // se suelta aqui (sonido, hilos) y no al terminar el proceso, cuando Windows ya no lo permite
            let fin = ESTADO.with(|e| e.try_borrow_mut().ok().and_then(|mut g| g.take()));
            drop(fin);
            PostQuitMessage(0);
            0
        }
        _ => DefWindowProcW(h, m, w, l),
    }
}

/// Dibuja el programa en un archivo BMP, sin ventana y sin tocar la pantalla: en la foto no sale nada más del equipo.
pub fn foto(prog: &mut dyn Programa, w: i32, h: i32, ruta: &str) {
    const E: f32 = 1.5; // más grande que en pantalla, para que se lea al ampliarla
    let (an, al) = ((w as f32 * E) as i32, (h as f32 * E) as i32);
    let (mut fuentes, mut botones) = (HashMap::new(), Vec::new());
    unsafe {
        let mut bi: BITMAPINFO = std::mem::zeroed();
        bi.bmiHeader = BITMAPINFOHEADER {
            biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32, biWidth: an, biHeight: al, biPlanes: 1, biBitCount: 24,
            biCompression: BI_RGB, biSizeImage: 0, biXPelsPerMeter: 0, biYPelsPerMeter: 0, biClrUsed: 0, biClrImportant: 0,
        };
        let mut puntos: *mut c_void = null_mut();
        let dc = CreateCompatibleDC(null_mut());
        let bmp = CreateDIBSection(dc, &bi, DIB_RGB_COLORS, &mut puntos, null_mut(), 0);
        if !bmp.is_null() && !puntos.is_null() {
            let viejo = SelectObject(dc, bmp);
            let mut li = Lienzo { dc, w, h, e: E, fuentes: &mut fuentes, botones: &mut botones };
            li.rect(0, 0, w + 1, h + 1, FONDO);
            prog.pintar(&mut li);
            GdiFlush();
            let n = ((an * 3 + 3) / 4 * 4 * al) as usize;
            let mut b = Vec::with_capacity(n + 54);
            b.extend(b"BM");
            for v in [n as u32 + 54, 0, 54, 40, an as u32, al as u32, 1 | 24 << 16, 0, n as u32, 0, 0, 0, 0] {
                b.extend(v.to_le_bytes());
            }
            b.extend(std::slice::from_raw_parts(puntos as *const u8, n));
            let _ = std::fs::write(ruta, b);
            SelectObject(dc, viejo);
            DeleteObject(bmp);
        }
        DeleteDC(dc);
        for f in fuentes.values() {
            DeleteObject(*f);
        }
    }
}

/// Ícono propio: cuadro azul con el visto blanco, igual que PRUEBAS.
unsafe fn icono() -> HICON {
    const N: i32 = 32;
    let mut px = vec![0u8; (N * N * 4) as usize];
    let lejos = |x: f32, y: f32, a: (f32, f32), b: (f32, f32)| {
        let (dx, dy) = (b.0 - a.0, b.1 - a.1);
        let t = (((x - a.0) * dx + (y - a.1) * dy) / (dx * dx + dy * dy)).clamp(0.0, 1.0);
        ((x - a.0 - t * dx).powi(2) + (y - a.1 - t * dy).powi(2)).sqrt()
    };
    for y in 0..N {
        for x in 0..N {
            let (fx, fy) = (x as f32, y as f32);
            let d = lejos(fx, fy, (8.0, 17.0), (13.5, 22.5)).min(lejos(fx, fy, (13.5, 22.5), (24.5, 10.0)));
            let c = if d < 2.2 { [255, 255, 255, 255] } else { [0xd7, 0x5e, 0x0b, 255] };
            px[((y * N + x) * 4) as usize..][..4].copy_from_slice(&c);
        }
    }
    let mascara = vec![0u8; (N * N / 8) as usize];
    CreateIcon(null_mut(), N, N, 1, 32, mascara.as_ptr(), px.as_ptr())
}

pub fn correr(op: Opciones, prog: Box<dyn Programa>) {
    unsafe {
        avisar_escala();
        let inst = GetModuleHandleW(null());
        let clase = ancho("PruebasPropia");
        let wc = WNDCLASSW {
            style: CS_HREDRAW | CS_VREDRAW, lpfnWndProc: Some(proc), cbClsExtra: 0, cbWndExtra: 0, hInstance: inst,
            hIcon: icono(), hCursor: LoadCursorW(null_mut(), IDC_ARROW), hbrBackground: null_mut(),
            lpszMenuName: null(), lpszClassName: clase.as_ptr(),
        };
        RegisterClassW(&wc);
        // siempre en la pantalla principal: es la que PRUEBAS fotografía
        let mon = MonitorFromPoint(POINT { x: 0, y: 0 }, MONITOR_DEFAULTTOPRIMARY);
        let mut mi: MONITORINFO = std::mem::zeroed();
        mi.cbSize = std::mem::size_of::<MONITORINFO>() as u32;
        GetMonitorInfoW(mon, &mut mi);
        let e = escala_de_pantalla(mon);
        let (estilo, x, y, w, h) = if op.completa {
            let r = mi.rcMonitor;
            (WS_POPUP, r.left, r.top, r.right - r.left, r.bottom - r.top)
        } else {
            let t = mi.rcWork;
            let w = ((op.ancho as f32 * e) as i32).min(t.right - t.left);
            let h = ((op.alto as f32 * e) as i32).min(t.bottom - t.top);
            // arriba y centrada: abajo queda libre para la barra de PRUEBAS
            (WS_OVERLAPPEDWINDOW, t.left + (t.right - t.left - w) / 2, t.top + (t.bottom - t.top - h) / 4, w, h)
        };
        ESTADO.with(|s| {
            *s.borrow_mut() = Some(Estado { prog, fuentes: HashMap::new(), botones: Vec::new(), completa: op.completa,
                                            tam: (op.ancho, op.alto) })
        });
        let hwnd = CreateWindowExW(0, clase.as_ptr(), ancho(&op.titulo).as_ptr(), estilo | WS_CLIPCHILDREN, x, y, w, h,
                                   null_mut(), null_mut(), inst, null::<c_void>());
        con(|s| s.prog.creada(hwnd as isize));
        ShowWindow(hwnd, SW_SHOWNORMAL);
        SetForegroundWindow(hwnd);
        SetTimer(hwnd, 1, op.tic_ms.max(10), None);
        let mut msg: MSG = std::mem::zeroed();
        while GetMessageW(&mut msg, null_mut(), 0, 0) > 0 {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
}
