//! Prueba de esfuerzo con temperaturas a la vista. Empieza sola con --cpu, --ram, --gpu o --vram.
//!   --minutos N           se detiene sola (5 si no se dice)
//!   --resultado archivo   deja errores, tiempo y temperaturas máximas
#![windows_subsystem = "windows"]

use propias::carga::{self, Marcha};
use propias::controlador::Lectura;
use propias::sensores;
use propias::util::{argumento, duracion, json_num, json_txt, miles};
use propias::ventana::*;
use std::sync::atomic::{AtomicBool, Ordering::Relaxed};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

const PRUEBAS: [(&str, &str); 4] = [("--cpu", "Procesador"), ("--ram", "Memoria RAM"), ("--gpu", "Tarjeta de video"),
                                    ("--vram", "Memoria de video")];

#[derive(Default, Clone)]
struct Temp {
    cpu: Option<f32>,
    gpu: Option<f32>,
    tope: Option<f32>,
    frenando: bool,
    uso: Option<f64>,
}

struct App {
    m: Arc<Marcha>,
    cual: usize,
    inicio: Option<Instant>,
    /// segundos que duró la última
    duro: u64,
    limite: u64,
    t: Arc<Mutex<Temp>>,
    max: (Option<f32>, Option<f32>),
    freno: bool,
    historia: Vec<(f32, f32)>,
    fin: String,
    parar_sensor: Arc<AtomicBool>,
    ultimo: Instant,
}

impl App {
    fn empezar(&mut self, i: usize) {
        self.detener("");
        self.m = Arc::new(Marcha::default());
        self.cual = i;
        self.max = (None, None);
        self.freno = false;
        self.historia.clear();
        self.fin.clear();
        match i {
            0 => carga::cpu(&self.m),
            1 => carga::ram(&self.m),
            2 => carga::gpu(&self.m, false),
            _ => carga::gpu(&self.m, true),
        }
        self.inicio = Some(Instant::now());
    }

    fn detener(&mut self, porque: &str) {
        self.m.parar.store(true, Relaxed);
        for _ in 0..100 {
            if self.m.hilos.load(Relaxed) == 0 {
                break;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        let Some(t) = self.inicio.take() else { return };
        self.duro = t.elapsed().as_secs();
        self.fin = porque.into();
        if let Some(r) = argumento("--resultado") {
            let notas: Vec<String> = self.m.notas.lock().unwrap().iter().map(|n| json_txt(n)).collect();
            let _ = std::fs::write(r, format!(
                "{{\"prueba\":{},\"segundos\":{},\"errores\":{},\"vueltas\":{},\"mb\":{},\"cpu_max\":{},\"gpu_max\":{},\
                 \"frenado\":{},\"fin\":{},\"notas\":[{}]}}",
                json_txt(PRUEBAS[self.cual].1), self.duro, self.m.errores.load(Relaxed), self.m.vueltas.load(Relaxed),
                self.m.mb.load(Relaxed), json_num(self.max.0), json_num(self.max.1), self.freno, json_txt(porque),
                notas.join(",")));
        }
    }
}

impl Programa for App {
    fn tic(&mut self) -> Accion {
        if self.ultimo.elapsed() < Duration::from_secs(1) {
            return Accion::Nada;
        }
        self.ultimo = Instant::now();
        let Some(ini) = self.inicio else { return Accion::Pintar };
        let t = self.t.lock().unwrap().clone();
        let mayor = |a: Option<f32>, b: Option<f32>| [a, b].into_iter().flatten().reduce(f32::max);
        self.max = (mayor(self.max.0, t.cpu), mayor(self.max.1, t.gpu));
        self.freno |= t.frenando;
        self.historia.push((t.cpu.unwrap_or(0.0), t.gpu.unwrap_or(0.0)));
        if t.gpu.is_some_and(|g| g >= 98.0) {
            self.detener("Se detuvo sola: la tarjeta de video llegó a 98 °C");
        } else if t.cpu.is_some_and(|c| c >= t.tope.unwrap_or(100.0) + 3.0) {
            self.detener("Se detuvo sola: el procesador pasó de su temperatura límite");
        } else if ini.elapsed().as_secs() >= self.limite {
            self.detener("Terminó el tiempo");
        } else if self.m.hilos.load(Relaxed) == 0 {
            self.detener("No se pudo seguir con la prueba");
        }
        Accion::Pintar
    }

    fn boton(&mut self, id: u32) -> Accion {
        if id == 9 { self.detener("Detenida a mano") } else { self.empezar(id as usize) }
        Accion::Pintar
    }

    fn cerrando(&mut self) {
        self.detener("Se cerró la ventana");
        self.parar_sensor.store(true, Relaxed);
        std::thread::sleep(Duration::from_millis(300)); // que suelte el controlador de temperaturas
    }

    fn pintar(&mut self, l: &mut Lienzo) {
        let (w, h) = (l.w, l.h);
        let corre = self.inicio.is_some();
        l.encabezado("Prueba de esfuerzo", if corre { "Los ventiladores deben acelerar: es normal" } else { "" });
        let an = (w - 36 - 40) / 5;
        for (i, (_, t)) in PRUEBAS.iter().enumerate() {
            l.boton(i as u32, 18 + i as i32 * (an + 10), 68, an, 38, t, if corre && i == self.cual { AZUL } else { CLARO });
        }
        l.boton(9, 18 + 4 * (an + 10), 68, an, 38, "Detener", if corre { ROJO } else { GRIS });
        let e = self.m.errores.load(Relaxed);
        let seg = self.inicio.map_or(self.duro, |i| i.elapsed().as_secs());
        let hubo = corre || self.duro > 0;
        let (t, c) = if !hubo { ("Elige qué probar".to_string(), GRIS) }
                     else if e > 0 { (format!("{} ERRORES", miles(e)), ROJO) }
                     else { ("SIN ERRORES".into(), VERDE) };
        l.tarjeta(18, 118, w - 36, 92, c, c);
        l.texto(18, 122, w - 36, 52, &t, 34, true, BLANCO, Lado::Centro);
        let mut d = Vec::new();
        if hubo {
            d.push(PRUEBAS[self.cual].1.to_string());
            d.push(format!("{} de {}", duracion(seg), duracion(self.limite)));
            d.push(format!("{} comprobaciones", miles(self.m.vueltas.load(Relaxed))));
            let mb = self.m.mb.load(Relaxed);
            if mb > 0 {
                d.push(format!("{} MB en prueba", miles(mb)));
            }
        }
        if !self.fin.is_empty() {
            d.push(self.fin.clone());
        }
        l.texto(24, 176, w - 48, 26, &d.join("  ·  "), 14, true, BLANCO, Lado::Centro);
        let t = self.t.lock().unwrap().clone();
        let an = (w - 36 - 20) / 3;
        let g = |v: Option<f32>| v.map_or("—".to_string(), |v| format!("{v:.0} °C"));
        for (i, (n, v, m)) in [("Procesador", g(t.cpu), format!("máxima {}", g(self.max.0))),
                               ("Tarjeta de video", g(t.gpu), format!("máxima {}", g(self.max.1))),
                               ("Uso del procesador", t.uso.map_or("—".into(), |u| format!("{u:.0} %")),
                                if self.freno { "SE FRENÓ POR CALOR".into() } else { String::new() })].into_iter().enumerate() {
            let x = 18 + i as i32 * (an + 10);
            l.tarjeta(x, 222, an, 92, BLANCO, 0xdddddd);
            l.texto(x + 12, 226, an - 24, 20, n, 13, true, GRIS, Lado::Izq);
            l.texto(x + 12, 244, an - 24, 42, &v, 30, true, NEGRO, Lado::Izq);
            l.texto(x + 12, 288, an - 24, 20, &m, 13, true, if i == 2 { ROJO } else { NARANJA }, Lado::Izq);
        }
        let (gy, gh) = (326, h - 326 - 70);
        l.rect(18, gy, w - 36, gh, 0x10151c);
        for k in [25, 50, 75, 100] {
            let y = gy + gh - 4 - (gh - 8) * k / 105;
            l.rect(52, y, w - 78, 1, 0x2a3440);
            l.texto(20, y - 8, 28, 16, &k.to_string(), 10, false, 0x9fb3c8, Lado::Der);
        }
        let n = self.historia.len();
        for (gpu, c) in [(true, 0xffd54a), (false, 0x4da3ff)] {
            let v: Vec<(f32, f32)> = self.historia.iter().enumerate().map(|(i, x)| (i, if gpu { x.1 } else { x.0 }))
                .filter(|x| x.1 > 0.0)
                .map(|(i, x)| (54.0 + (w - 84) as f32 * i as f32 / (n.max(2) - 1) as f32,
                               (gy + gh - 4) as f32 - (gh - 8) as f32 * x / 105.0)).collect();
            l.lineas(&v, c, 2);
        }
        l.texto(60, gy + 4, 90, 18, "Procesador", 11, true, 0x4da3ff, Lado::Izq);
        l.texto(140, gy + 4, 60, 18, "Video", 11, true, 0xffd54a, Lado::Izq);
        l.texto(18, h - 66, w - 36, 22, &self.m.notas.lock().unwrap().join("  ·  "), 12, false, GRIS, Lado::Izq);
        l.texto(18, h - 46, w - 36, 22, "Cada cálculo se repite y se compara: un solo error ya indica una pieza con falla o muy \
                caliente.", 12, false, GRIS, Lado::Izq);
    }
}

fn main() {
    let (t, p) = (Arc::new(Mutex::new(Temp::default())), Arc::new(AtomicBool::new(false)));
    let (t2, p2) = (t.clone(), p.clone());
    std::thread::spawn(move || {
        // el controlador lo pone y lo quita el programa de temperaturas; aquí solo se usa si está
        let mut lec = Lectura::abrir().ok();
        let mut c = sensores::Contadores::nuevo();
        while !p2.load(Relaxed) {
            c.medir();
            if lec.is_none() {
                lec = Lectura::abrir().ok();
            }
            let x = lec.as_ref().map(|l| l.leer()).unwrap_or_default();
            let n = Temp { cpu: x.temperaturas.iter().map(|t| t.1).reduce(f32::max),
                           gpu: sensores::gpus().iter().filter_map(|g| g.temperatura).reduce(f32::max),
                           tope: x.tope, frenando: x.frenando, uso: c.uso() };
            *t2.lock().unwrap() = n;
            for _ in 0..10 {
                if !p2.load(Relaxed) {
                    std::thread::sleep(Duration::from_millis(100));
                }
            }
        }
    });
    let minutos = argumento("--minutos").and_then(|m| m.parse::<f64>().ok()).unwrap_or(5.0).clamp(0.05, 600.0);
    let mut a = App { m: Arc::new(Marcha::default()), cual: 0, inicio: None, duro: 0, limite: (minutos * 60.0) as u64, t,
                      max: (None, None), freno: false, historia: vec![], fin: String::new(), parar_sensor: p,
                      ultimo: Instant::now() };
    let args: Vec<String> = std::env::args().collect();
    if let Some(i) = PRUEBAS.iter().position(|(f, _)| args.iter().any(|a| a == f)) {
        a.empezar(i);
    }
    correr(Opciones { titulo: "Esfuerzo - PRUEBAS".into(), ancho: 860, alto: 640, tic_ms: 200, completa: false }, Box::new(a));
}
