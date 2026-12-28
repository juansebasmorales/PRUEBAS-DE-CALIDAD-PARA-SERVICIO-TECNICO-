//! Prueba de parlantes y audífonos: al abrir suena izquierdo, derecho, los dos y un barrido de graves a agudos.
//!   --mic   prueba de micrófono: graba 5 segundos y los reproduce (nada se guarda en el equipo)
#![windows_subsystem = "windows"]

use propias::audio::*;
use propias::ventana::*;

struct Parlantes {
    r: Option<Reproductor>,
    parte: usize,
    /// las que ya sonaron completas
    hechas: [bool; 4],
    seguido: bool,
    error: String,
    salida: Option<String>,
}

const PARTES: [&str; 4] = ["Izquierdo", "Derecho", "Los dos", "De graves a agudos"];

impl Parlantes {
    fn tocar(&mut self, i: usize) {
        self.r = None;
        self.parte = i;
        self.salida = salida();
        let d = match i {
            0 => tono(1.6, true, false, |_| 440.0),
            1 => tono(1.6, false, true, |_| 440.0),
            2 => tono(1.6, true, true, |_| 600.0),
            _ => tono(7.0, true, true, |t| 80.0 * (12_000f32 / 80.0).powf(t)),
        };
        match Reproductor::tocar(d, 2) {
            Ok(r) => {
                self.r = Some(r);
                self.error.clear();
            }
            Err(e) => self.error = format!("No se pudo reproducir (código {e}): revisa que haya una salida de audio"),
        }
    }
}

impl Programa for Parlantes {
    fn creada(&mut self, _h: isize) {
        self.seguido = true;
        self.tocar(0);
    }

    fn tic(&mut self) -> Accion {
        if self.r.as_ref().is_some_and(|r| r.termino()) {
            self.r = None;
            self.hechas[self.parte] = true;
            if self.seguido && self.parte < 3 {
                self.tocar(self.parte + 1);
            }
            return Accion::Pintar;
        }
        if self.r.is_some() { Accion::Pintar } else { Accion::Nada }
    }

    fn boton(&mut self, id: u32) -> Accion {
        self.seguido = id == 10;
        match id {
            10 => self.tocar(0),
            11 => self.r = None,
            i => self.tocar(i as usize),
        }
        Accion::Pintar
    }

    fn pintar(&mut self, l: &mut Lienzo) {
        let w = l.w;
        l.encabezado("Parlantes y audífonos", self.salida.as_deref().unwrap_or("Sin salida de audio"));
        let suena = self.r.is_some();
        for (i, x) in [(0, 40), (1, w - 240)] {
            let activo = suena && (self.parte == i || self.parte > 1);
            l.tarjeta(x, 84, 200, 190, if activo { VERDE } else { BLANCO }, 0xb9c0c8);
            let c = if activo { BLANCO } else { GRIS };
            l.texto(x, 104, 200, 100, if i == 0 { "◄" } else { "►" }, 70, true, c, Lado::Centro);
            l.texto(x, 214, 200, 40, PARTES[i], 22, true, c, Lado::Centro);
        }
        let t = if suena { PARTES[self.parte] } else { "Listo" };
        l.texto(250, 110, w - 500, 40, t, 22, true, AZUL, Lado::Centro);
        if let Some(r) = &self.r {
            if self.parte == 3 {
                let hz = 80.0 * (150f32).powf((r.segundos() / 7.0).min(1.0));
                l.texto(250, 156, w - 500, 50, &format!("{hz:.0} Hz"), 32, true, NEGRO, Lado::Centro);
            }
        }
        l.parrafo(250, 216, w - 500, 60, &self.error, 14, ROJO);
        let an = (w - 80 - 30) / 4;
        for (i, t) in PARTES.iter().enumerate() {
            let (t, c) = if self.hechas[i] { (format!("✓ {t}"), VERDE) } else { (t.to_string(), CLARO) };
            l.boton(i as u32, 40 + i as i32 * (an + 10), 292, an, 40, &t, c);
        }
        l.boton(10, 40, 344, an * 2 + 10, 44, "Repetir todo", AZUL);
        l.boton(11, 60 + an * 2, 344, an * 2 + 10, 44, "Parar", GRIS);
        l.texto(40, 396, w - 80, 24, "Debe oírse primero a la izquierda y después a la derecha, sin ruido ni distorsión.", 13,
                false, GRIS, Lado::Centro);
    }
}

struct Micro {
    g: Option<Grabadora>,
    r: Option<Reproductor>,
    datos: Vec<i16>,
    pico: i32,
    hecho: bool,
    error: String,
}

const SEG: u32 = 5;

impl Micro {
    fn grabar(&mut self) {
        self.r = None;
        self.datos.clear();
        self.pico = 0;
        self.hecho = false;
        self.error.clear();
        match Grabadora::empezar(SEG) {
            Ok(g) => self.g = Some(g),
            Err(e) => self.error = format!("No se pudo grabar (código {e}). Revisa que haya micrófono y que Windows lo \
                                            permita en Configuración > Privacidad > Micrófono."),
        }
    }

    fn oir(&mut self) {
        // si quedó muy bajito se sube para poder juzgarlo; el nivel que se muestra es el real
        let k = (24_000.0 / self.pico.max(1) as f32).clamp(1.0, 8.0);
        let d = self.datos.iter().map(|v| (*v as f32 * k).clamp(-32767.0, 32767.0) as i16).collect();
        self.r = Reproductor::tocar(d, 1).ok();
    }
}

impl Programa for Micro {
    fn creada(&mut self, _h: isize) {
        self.grabar();
    }

    fn tic(&mut self) -> Accion {
        if let Some(g) = &self.g {
            let n = if g.termino() { usize::MAX } else { g.muestras() };
            let nuevas = g.tomar(self.datos.len(), n);
            self.pico = nuevas.iter().map(|v| (*v as i32).abs()).max().unwrap_or(0).max(self.pico);
            self.datos.extend(nuevas);
            if n == usize::MAX {
                self.g = None;
                self.hecho = true;
                self.oir();
            }
            return Accion::Pintar;
        }
        if self.r.as_ref().is_some_and(|r| r.termino()) {
            self.r = None;
            return Accion::Pintar;
        }
        if self.r.is_some() { Accion::Pintar } else { Accion::Nada }
    }

    fn boton(&mut self, id: u32) -> Accion {
        if self.g.is_none() {
            if id == 1 {
                self.grabar();
            } else if self.hecho {
                self.oir();
            }
        }
        Accion::Pintar
    }

    fn pintar(&mut self, l: &mut Lienzo) {
        let w = l.w;
        l.encabezado("Micrófono", entrada().as_deref().unwrap_or("Sin micrófono"));
        let (t, c) = if self.g.is_some() { ("Grabando: habla cerca del equipo", ROJO) }
                     else if self.r.is_some() { ("Reproduciendo lo que grabó", VERDE) }
                     else if self.hecho { ("Listo", NEGRO) } else { ("", NEGRO) };
        l.texto(20, 66, w - 40, 36, t, 21, true, c, Lado::Centro);
        let (x, y, an, al) = (30, 110, w - 60, 170);
        l.rect(x, y, an, al, 0x10151c);
        l.rect(x, y + al / 2, an, 1, 0x2a3440);
        let total = (HZ * SEG) as usize;
        let por = (total / an.max(1) as usize).max(1);
        for (i, t) in self.datos.chunks(por).enumerate().take(an as usize) {
            let p = t.iter().map(|v| (*v as i32).abs()).max().unwrap_or(0);
            let a = (p as f32 / 32768.0 * al as f32).max(1.0) as i32;
            l.rect(x + i as i32, y + (al - a) / 2, 1, a, 0x4da3ff);
        }
        if let Some(r) = &self.r {
            l.rect(x + (an as f32 * (r.segundos() / SEG as f32).min(1.0)) as i32, y, 2, al, 0xffd54a);
        }
        let p = self.pico as f32 / 327.67;
        let (t, c) = if !self.error.is_empty() { (String::new(), ROJO) }
                     else if self.hecho && self.pico < 100 { ("No llegó sonido: el micrófono está dañado, tapado o silenciado".into(), ROJO) }
                     else if self.hecho && p < 4.0 { (format!("Señal muy baja: {p:.0} %"), NARANJA) }
                     else { (format!("Nivel máximo: {p:.0} %"), if self.hecho { VERDE } else { GRIS }) };
        l.texto(20, 286, w - 40, 30, &t, 17, true, c, Lado::Centro);
        l.parrafo(30, 286, w - 60, 44, &self.error, 14, ROJO);
        l.boton(1, w / 2 - 210, 336, 200, 44, "Grabar otra vez", AZUL);
        l.boton(2, w / 2 + 10, 336, 200, 44, "Oír otra vez", CLARO);
        l.texto(20, 388, w - 40, 22, "La grabación queda solo en memoria y se borra al cerrar.", 12, false, GRIS, Lado::Centro);
    }
}

fn main() {
    if std::env::args().any(|a| a == "--mic") {
        let m = Micro { g: None, r: None, datos: vec![], pico: 0, hecho: false, error: String::new() };
        correr(Opciones { titulo: "Micrófono - PRUEBAS".into(), ancho: 760, alto: 460, tic_ms: 40, completa: false }, Box::new(m));
    } else {
        let p = Parlantes { r: None, parte: 0, hechas: [false; 4], seguido: false, error: String::new(), salida: salida() };
        correr(Opciones { titulo: "Sonido - PRUEBAS".into(), ancho: 760, alto: 470, tic_ms: 40, completa: false }, Box::new(p));
    }
}
