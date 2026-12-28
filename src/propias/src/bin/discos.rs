//! Discos: estado (SMART / NVMe), velocidad de lectura y escritura, y superficie, todo en una ventana.
//!   --json archivo     sin ventana: deja el estado de los discos para PRUEBAS
//!   --fotos carpeta    con --json: deja además una foto del estado de cada disco interno (disco-1.bmp...)
//!   --medir carpeta      sin ventana: lectura y escritura de cada SSD interno, con su foto (velocidad-1.bmp...)
//!   --prueba archivo   mide solo todos los SSD internos y al final deja el resultado (la ventana queda abierta)
//!   --disco N          muestra el disco interno N (1, 2...)
#![windows_subsystem = "windows"]

use propias::disco::{listar, Disco, Salud};
use propias::util::{argumento, es_admin, miles, pedir_admin};
use propias::velocidad::*;
use propias::ventana::*;
use std::sync::atomic::Ordering::Relaxed;
use std::sync::mpsc::{channel, Receiver};
use std::sync::Arc;

fn color(s: Salud) -> u32 {
    match s {
        Salud::Bueno => VERDE,
        Salud::Riesgo => NARANJA,
        Salud::Malo => ROJO,
        Salud::SinDato => GRIS,
    }
}

/// La prueba de lectura y escritura es solo para SSD; los HDD se revisan con el SMART y la superficie.
fn medible(d: &Disco) -> bool {
    d.bus != "USB" && d.tipo() != "HDD"
}

#[derive(Clone, Copy, PartialEq)]
enum Pestana {
    Estado,
    Velocidad,
    Superficie,
}

struct App {
    discos: Vec<Disco>,
    pruebas: Vec<Arc<Control>>,
    sel: usize,
    desde: usize,
    pestana: Pestana,
    rx: Option<Receiver<Vec<Disco>>>,
    /// discos que faltan por medir solos y dónde dejar el resultado
    cola: Vec<usize>,
    resultado: Option<String>,
}

impl App {
    fn leer(&mut self) {
        let (tx, rx) = channel();
        std::thread::spawn(move || tx.send(listar()));
        self.rx = Some(rx);
    }

    fn ocupado(&self) -> bool {
        self.pruebas.iter().any(|c| c.p.lock().unwrap().corriendo)
    }

    fn lanzar(&mut self, f: impl FnOnce(&Disco, &Arc<Control>) + Send + 'static) {
        let (d, c) = (self.discos[self.sel].clone(), self.pruebas[self.sel].clone());
        c.p.lock().unwrap().corriendo = true;
        std::thread::spawn(move || f(&d, &c));
    }

    fn guardar(&mut self) {
        if let Some(r) = self.resultado.take() {
            let v: Vec<String> = self.discos.iter().zip(&self.pruebas).filter(|(d, _)| medible(d))
                .map(|(d, c)| c.p.lock().unwrap().json(d)).collect();
            // con otro nombre y al final se renombra: PRUEBAS nunca lee un archivo a medias
            let tmp = format!("{r}.parte");
            if std::fs::write(&tmp, format!("{{\"discos\":[{}]}}", v.join(","))).is_ok() {
                let _ = std::fs::rename(tmp, r);
            }
        }
    }
}

const COMPLETA: u32 = 6;

impl Programa for App {
    fn tic(&mut self) -> Accion {
        if let Some(d) = self.rx.as_ref().and_then(|r| r.try_recv().ok()) {
            if d.len() != self.discos.len() || d.iter().zip(&self.discos).any(|(a, b)| a.modelo != b.modelo) {
                self.pruebas = d.iter().map(|_| Arc::new(Control::default())).collect();
            }
            self.discos = d;
            self.rx = None;
            self.sel = self.sel.min(self.discos.len().saturating_sub(1));
            // primero el que tiene problemas: así sale en la foto
            if let Some(i) = self.discos.iter().position(|d| matches!(d.salud, Salud::Malo | Salud::Riesgo)) {
                self.sel = i;
            }
            if let Some(n) = argumento("--disco").and_then(|n| n.parse::<usize>().ok()) {
                let internos = (0..self.discos.len()).filter(|&i| self.discos[i].bus != "USB");
                self.sel = internos.skip(n.saturating_sub(1)).next().unwrap_or(self.sel);
            }
            if self.resultado.is_some() {
                self.cola = (0..self.discos.len()).filter(|&i| medible(&self.discos[i])).rev().collect();
                if self.cola.is_empty() {
                    self.guardar();
                }
            }
            return Accion::Pintar;
        }
        if self.ocupado() {
            return Accion::Pintar;
        }
        if let Some(i) = self.cola.pop() {
            self.sel = i;
            self.lanzar(|d, c| velocidad(d, c, true));
            return Accion::Pintar;
        }
        if self.resultado.is_some() && !self.discos.is_empty() {
            self.guardar();
            return Accion::Pintar;
        }
        Accion::Nada
    }

    fn boton(&mut self, id: u32) -> Accion {
        match id {
            1 if !self.ocupado() => self.leer(),
            2 => self.pestana = Pestana::Estado,
            3 => self.pestana = Pestana::Velocidad,
            4 => self.pestana = Pestana::Superficie,
            5 | COMPLETA | 7 | 8 if self.ocupado() => {
                self.cola.clear();
                for c in &self.pruebas {
                    c.parar.store(true, Relaxed);
                }
            }
            5 => self.lanzar(|d, c| velocidad(d, c, true)),
            8 => self.lanzar(|d, c| velocidad(d, c, false)),
            COMPLETA => self.lanzar(|d, c| superficie(d, c, true)),
            7 => self.lanzar(|d, c| superficie(d, c, false)),
            i if i >= 100 && ((i - 100) as usize) < self.discos.len() => {
                self.sel = (i - 100) as usize;
                self.desde = 0;
            }
            _ => {}
        }
        Accion::Pintar
    }

    fn rueda(&mut self, p: i32) -> Accion {
        self.desde = (self.desde as i32 - p * 3).max(0) as usize;
        Accion::Pintar
    }

    fn cerrando(&mut self) {
        // se espera a que el hilo cierre (y con eso borre) el archivo temporal
        for c in &self.pruebas {
            c.parar.store(true, Relaxed);
        }
        for _ in 0..50 {
            if !self.ocupado() {
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(100));
        }
    }

    fn pintar(&mut self, l: &mut Lienzo) {
        let (w, h) = (l.w, l.h);
        l.encabezado("Discos", if es_admin() { "" } else { "Sin administrador: no se puede leer todo" });
        if self.discos.is_empty() {
            let t = if self.rx.is_some() { "Leyendo los discos..." } else { "No se encontraron discos" };
            l.texto(0, 60, w, h - 60, t, 20, true, GRIS, Lado::Centro);
            return;
        }
        // un botón por disco, con la franja del color de su estado
        let n = self.discos.len() as i32;
        let aw = ((w - 36) / n).min(290);
        for (i, d) in self.discos.iter().enumerate() {
            let x = 18 + i as i32 * aw;
            l.boton(100 + i as u32, x, 66, aw - 8, 30, &format!("{} · {} GB", d.modelo, miles(d.gb())),
                    if i == self.sel { AZUL } else { CLARO });
            l.rect(x + 4, 97, aw - 16, 4, color(d.salud));
        }
        for (i, (p, t)) in [(Pestana::Estado, "Estado"), (Pestana::Velocidad, "Lectura y escritura"),
                            (Pestana::Superficie, "Superficie")].into_iter().enumerate() {
            l.boton(2 + i as u32, 18 + i as i32 * 168, 110, 160, 28, t, if p == self.pestana { NEGRO } else { CLARO });
        }
        match self.pestana {
            Pestana::Estado => self.estado(l),
            Pestana::Velocidad => self.velocidad(l),
            Pestana::Superficie => self.superficie(l),
        }
    }
}

impl App {
    fn estado(&mut self, l: &mut Lienzo) {
        let (w, h) = (l.w, l.h);
        l.boton(1, w - 138, 110, 120, 28, "Leer otra vez", CLARO);
        let d = &self.discos[self.sel];
        let c = color(d.salud);
        l.tarjeta(18, 148, 200, 128, c, c);
        l.texto(18, 156, 200, 40, d.salud.texto(), 27, true, BLANCO, Lado::Centro);
        match d.vida {
            Some(v) => {
                l.texto(18, 196, 200, 44, &format!("{v} %"), 34, true, BLANCO, Lado::Centro);
                l.texto(18, 240, 200, 24, "de vida restante", 13, false, BLANCO, Lado::Centro);
            }
            None => l.texto(18, 204, 200, 40, d.tipo(), 20, false, BLANCO, Lado::Centro),
        }
        l.tarjeta(230, 148, w - 248, 128, BLANCO, 0xdddddd);
        let dato = |v: Option<u64>, u: &str| v.map_or("—".to_string(), |x| format!("{}{u}", miles(x)));
        let col = (w - 268) / 3;
        for (i, (k, v)) in [("Modelo", d.modelo.clone()),
                            ("Tipo", format!("{} {}", d.tipo(), d.bus)),
                            ("Tamaño", format!("{} GB  {}", miles(d.gb()), d.unidades)),
                            ("Temperatura", d.temperatura.map_or("—".into(), |t| format!("{t} °C"))),
                            ("Horas de uso", dato(d.horas, " h")),
                            ("Encendidos", dato(d.encendidos, "")),
                            ("Firmware", d.firmware.clone()),
                            ("Total escrito", dato(d.escrito_gb, " GB")),
                            ("Disco", format!("n.º {}", d.numero))].into_iter().enumerate() {
            let (x, y) = (244 + (i as i32 % 3) * col, 154 + (i as i32 / 3) * 40);
            l.texto(x, y, col - 8, 16, k, 12, false, GRIS, Lado::Izq);
            l.texto(x, y + 15, col - 8, 22, &v, 15, true, NEGRO, Lado::Izq);
        }
        let aviso = if d.salud == Salud::SinDato {
            "No se pudo leer el SMART de este disco (sin administrador, o su adaptador USB no lo deja pasar).".to_string()
        } else if d.motivos.is_empty() {
            "Sin sectores dañados ni avisos del disco.".to_string()
        } else {
            d.motivos.join("  ·  ")
        };
        l.texto(18, 280, w - 36, 26, &aviso, 14, true, c, Lado::Izq);
        let y0 = 310;
        l.rect(18, y0, w - 36, 24, NEGRO);
        let cols = [(26, 44, "ID"), (72, 300, "Atributo"), (380, 70, "Valor"), (450, 70, "Peor"), (520, 80, "Umbral"),
                    (600, 230, "Dato")];
        for (x, a, t) in cols {
            l.texto(x, y0, a, 24, t, 13, true, BLANCO, Lado::Izq);
        }
        let caben = ((h - y0 - 34) / 22).max(1) as usize;
        self.desde = self.desde.min(d.atributos.len().saturating_sub(caben));
        for (k, a) in d.atributos.iter().skip(self.desde).take(caben).enumerate() {
            let y = y0 + 24 + k as i32 * 22;
            let fondo = match a.salud {
                Salud::Malo => 0xf8d7da,
                Salud::Riesgo => 0xfff3cd,
                _ if k % 2 == 0 => BLANCO,
                _ => 0xeef1f5,
            };
            l.rect(18, y, w - 36, 22, fondo);
            let n8 = |v: Option<u8>| v.map_or("—".into(), |x| x.to_string());
            let textos = [format!("{:02X}", a.id), a.nombre.clone(), n8(a.valor), n8(a.peor), n8(a.umbral),
                          a.dato.clone()];
            for ((x, an, _), t) in cols.iter().zip(textos) {
                l.texto(*x, y, *an, 22, &t, 13, a.salud != Salud::Bueno, NEGRO, Lado::Izq);
            }
        }
    }

    fn avance(&self, l: &mut Lienzo, p: &Prueba) {
        let w = l.w;
        l.rect(18, 146, w - 36, 6, CLARO);
        l.rect(18, 146, ((w - 36) as f32 * p.avance.clamp(0.0, 1.0)) as i32, 6, if p.corriendo { AZUL } else { VERDE });
        l.texto(18, 154, w - 36, 22, &p.fase, 13, true, GRIS, Lado::Izq);
    }

    fn velocidad(&mut self, l: &mut Lienzo) {
        let (w, h) = (l.w, l.h);
        if self.discos[self.sel].tipo() == "HDD" {
            l.texto(18, 230, w - 36, 40, "Este disco es HDD", 24, true, GRIS, Lado::Centro);
            l.texto(18, 274, w - 36, 30, "La prueba de lectura y escritura es solo para SSD. Para un HDD usa Estado y Superficie.",
                    15, false, GRIS, Lado::Centro);
            return;
        }
        let p = self.pruebas[self.sel].p.lock().unwrap().clone();
        if self.ocupado() {
            l.boton(5, w - 138, 110, 120, 28, "Detener", ROJO);
        } else {
            l.boton(5, w - 218, 110, 200, 28, "Medir lectura y escritura", AZUL);
            l.boton(8, w - 338, 110, 112, 28, "Solo lectura", CLARO);
        }
        self.avance(l, &p);
        // gráfica: azul = lectura a lo largo del disco; naranja = escritura seguida; puntos = tiempo de acceso
        let (gx, gy, gw, gh) = (66, 200, w - 66 - 48 - 176, (h - 200 - 218).max(80));
        l.rect(18, 180, w - 36, gh + 44, 0x10151c);
        // escala redonda, para que se lea en la foto
        let redondo = |v: f64| {
            let b = 10f64.powf(v.max(0.01).log10().floor());
            [1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0].iter().map(|k| k * b).find(|x| *x >= v).unwrap()
        };
        let (lec, esc) = (Prueba::resumen(&p.curva), Prueba::resumen(&p.curva_escritura));
        let techo = redondo(lec.1.into_iter().chain(esc.1).reduce(f64::max).unwrap_or(100.0) * 1.08);
        // el tope de ms deja fuera el 2 % más lento: un pico solo no aplasta la gráfica (se pinta arriba)
        let mut ms: Vec<f32> = p.accesos.iter().map(|a| a.1).collect();
        ms.sort_by(f32::total_cmp);
        let techo_ms = redondo(ms.get(ms.len() * 98 / 100).map_or(50.0, |v| *v as f64 * 1.6));
        let eje = |v: f64, techo: f64| if techo >= 20.0 { format!("{v:.0}") } else if techo >= 2.0 { format!("{v:.1}") }
                                       else { format!("{v:.2}") };
        l.texto(20, 182, 60, 16, "MB/s", 11, true, 0x4da3ff, Lado::Izq);
        l.texto(gx + gw + 4, 182, 42, 16, "ms", 11, true, 0xffd54a, Lado::Izq);
        for k in 0..=10 {
            let (x, y) = (gx + gw * k / 10, gy + gh - gh * k / 10);
            l.rect(gx, y, gw, 1, 0x2a3440);
            l.rect(x, gy, 1, gh, 0x2a3440);
            if k % 2 == 0 {
                l.texto(18, y - 8, gx - 24, 16, &eje(techo * k as f64 / 10.0, techo), 11, false, 0x9fb3c8, Lado::Der);
                l.texto(gx + gw + 4, y - 8, 44, 16, &eje(techo_ms * k as f64 / 10.0, techo_ms), 11, false, 0x9fb3c8, Lado::Izq);
                let gb = self.discos[self.sel].gb() * k as u64 / 10;
                let t = if p.en_archivo { format!("{} %", k * 10) } else if k == 10 { format!("{} GB", miles(gb)) } else { miles(gb) };
                l.texto(x - 40, gy + gh + 4, 80, 16, &t, 11, false, 0x9fb3c8, Lado::Centro);
            }
        }
        for (x, m) in &p.accesos {
            let y = 1.0 - (*m as f64 / techo_ms).min(1.0);
            l.rect(gx + (gw as f32 * x) as i32 - 1, gy + (gh as f64 * y) as i32 - 1, 3, 3, 0xffd54a);
        }
        for (curva, color) in [(&p.curva, 0x4da3ff), (&p.curva_escritura, 0xff9f43)] {
            let pts: Vec<(f32, f32)> = curva.iter().enumerate()
                .map(|(i, v)| (gx as f32 + gw as f32 * i as f32 / (PUNTOS - 1) as f32,
                               gy as f32 + gh as f32 * (1.0 - *v / techo as f32))).collect();
            l.lineas(&pts, color, 2);
        }
        l.texto(gx, 182, gw / 2, 16, "— Lectura", 11, true, 0x4da3ff, Lado::Centro);
        l.texto(gx + gw / 2, 182, gw / 2, 16, "— Escritura seguida", 11, true, 0xff9f43, Lado::Centro);
        if p.curva.is_empty() && p.curva_escritura.is_empty() {
            l.texto(gx, gy, gw, gh, if p.corriendo { "" } else if p.hecha { "Sin gráfica" }
                    else { "Pulsa «Medir lectura y escritura»" }, 15, false, 0x9fb3c8,
                    Lado::Centro);
        }
        let vel = |x: Option<f64>| x.map_or("—".to_string(), |x| format!("{x:.1} MB/s"));
        let acc = p.acceso_ms.map_or("—".to_string(), |m| if m < 1.0 { format!("{m:.3} ms") } else { format!("{m:.1} ms") });
        let px = w - 18 - 168;
        let sep = (gh + 34) / 8;
        for (i, (t, v, c)) in [("Lectura mínima", vel(lec.0), 0x4da3ff), ("Lectura máxima", vel(lec.1), 0x4da3ff),
                               ("Lectura promedio", vel(lec.2), 0x4da3ff), ("Escritura mínima", vel(esc.0), 0xff9f43),
                               ("Escritura máxima", vel(esc.1), 0xff9f43), ("Escritura promedio", vel(esc.2), 0xff9f43), ("Tiempo de acceso", acc, 0xffd54a),
                               ("Errores", p.errores.to_string(), if p.errores > 0 { ROJO } else { 0x7ddc8a })].into_iter().enumerate() {
            let y = 186 + i as i32 * sep;
            l.texto(px, y, 160, 16, t, 11, false, 0x9fb3c8, Lado::Izq);
            l.texto(px, y + 14, 160, 24, &v, 17, true, c, Lado::Izq);
        }
        // tabla de lectura / escritura
        let y = h - 170;
        let an = (w - 36 - 200) / 2;
        l.rect(18, y, w - 36, 26, NEGRO);
        l.texto(218, y, an, 26, "Lectura (MB/s)", 13, true, BLANCO, Lado::Centro);
        l.texto(218 + an, y, an, 26, "Escritura (MB/s)", 13, true, BLANCO, Lado::Centro);
        let v = |x: Option<f64>| x.map_or("—".to_string(), |x| if x >= 100.0 { format!("{x:.0}") } else { format!("{x:.1}") });
        for (i, (t, a, b)) in [("Archivos grandes", p.lectura, p.escritura), ("Archivos pequeños (4K)", p.lectura_4k, p.escritura_4k),
                               ("4K, 32 a la vez", p.lectura_4k32, p.escritura_4k32)].into_iter().enumerate() {
            let yy = y + 26 + i as i32 * 32;
            l.rect(18, yy, w - 36, 32, if i % 2 == 0 { BLANCO } else { 0xeef1f5 });
            l.texto(28, yy, 186, 32, t, 13, true, NEGRO, Lado::Izq);
            l.texto(218, yy, an, 32, &v(a), 19, true, AZUL, Lado::Centro);
            l.texto(218 + an, yy, an, 32, &v(b), 19, true, NARANJA, Lado::Centro);
        }
        let (t, c) = if p.avisos.is_empty() {
            ("La escritura usa un archivo temporal que se borra solo: no toca los datos del disco.".to_string(), GRIS)
        } else {
            (p.avisos.join("  ·  "), NARANJA)
        };
        l.texto(18, h - 44, w - 36, 24, &t, 12, false, c, Lado::Izq);
    }

    fn superficie(&mut self, l: &mut Lienzo) {
        let (w, h) = (l.w, l.h);
        let p = self.pruebas[self.sel].p.lock().unwrap().clone();
        if self.ocupado() {
            l.boton(7, w - 138, 110, 120, 28, "Detener", ROJO);
        } else {
            l.boton(COMPLETA, w - 168, 110, 150, 28, "Revisar todo", AZUL);
            l.boton(7, w - 336, 110, 160, 28, "Revisión rápida", CLARO);
        }
        self.avance(l, &p);
        let filas = 24;
        let cols = CELDAS as i32 / filas;
        let (cw, ch) = ((w - 36) / cols, ((h - 184 - 74) / filas).max(6));
        for i in 0..CELDAS as i32 {
            let c = match p.celdas.get(i as usize).copied().unwrap_or(SIN_LEER) {
                BIEN => VERDE,
                LENTO => NARANJA,
                DANADO => ROJO,
                _ => 0xd5d9de,
            };
            l.rect(18 + (i % cols) * cw, 184 + (i / cols) * ch, cw - 1, ch - 1, c);
        }
        let y = 184 + filas * ch + 6;
        let t = if p.superficie.is_empty() { format!("{} bloques dañados · {} lentos", p.errores, p.lentos) }
                else { p.superficie.clone() };
        let c = if p.errores > 0 { ROJO } else if p.lentos > 0 { NARANJA } else { NEGRO };
        l.texto(18, y, w - 36, 24, &t, 15, true, c, Lado::Izq);
        l.texto(18, y + 24, w - 36, 20, "Verde: bien  ·  Naranja: tardó más de 0,6 s  ·  Rojo: no se pudo leer  ·  \
                Solo lee, no cambia nada del disco", 12, false, GRIS, Lado::Izq);
    }
}

fn main() {
    if pedir_admin() {
        return;
    }
    if let Some(ruta) = argumento("--json") {
        let discos = listar();
        let v: Vec<String> = discos.iter().map(|d| d.json()).collect();
        let _ = std::fs::write(ruta, format!("{{\"admin\":{},\"discos\":[{}]}}", es_admin(), v.join(",")));
        if let Some(c) = argumento("--fotos") {
            let discos: Vec<Disco> = discos.into_iter().filter(|d| d.bus != "USB" && d.bus != "Otro").collect();
            let mut a = App { pruebas: vec![], sel: 0, desde: 0, rx: None, cola: vec![], pestana: Pestana::Estado,
                              resultado: None, discos };
            for i in 0..a.discos.len() {
                a.sel = i;
                let alto = 350 + 22 * a.discos[i].atributos.len().clamp(1, 40) as i32;
                foto(&mut a, 900, alto, &format!("{c}\\disco-{}.bmp", i + 1));
            }
        }
        return;
    }
    if let Some(c) = argumento("--medir") {
        let discos: Vec<Disco> = listar().into_iter().filter(|d| medible(d) && d.bus != "Otro" && d.salud != Salud::Malo).collect();
        let pruebas = discos.iter().map(|_| Arc::new(Control::default())).collect();
        let mut a = App { discos, pruebas, sel: 0, desde: 0, rx: None, cola: vec![], pestana: Pestana::Velocidad, resultado: None };
        for i in 0..a.discos.len() {
            a.sel = i;
            velocidad(&a.discos[i], &a.pruebas[i], true);
            foto(&mut a, 900, 740, &format!("{c}\\velocidad-{}.bmp", i + 1));
        }
        return;
    }
    let resultado = argumento("--prueba");
    let titulo = if resultado.is_some() { "Velocidad de discos - PRUEBAS" } else { "Discos - PRUEBAS" };
    let mut a = App { discos: vec![], pruebas: vec![], sel: 0, desde: 0, rx: None, cola: vec![],
                      pestana: if resultado.is_some() { Pestana::Velocidad } else { Pestana::Estado }, resultado };
    a.leer();
    correr(Opciones { titulo: titulo.into(), ancho: 900, alto: 740, tic_ms: 200, completa: false }, Box::new(a));
}
