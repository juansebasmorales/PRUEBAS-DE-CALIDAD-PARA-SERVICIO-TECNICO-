//! Todas las temperaturas del equipo en una ventana: procesador y sus núcleos, chipset, tarjetas de video, discos y
//! sensores de la placa. Guarda mínimo y máximo desde que se abre.
//!   --resultado archivo   deja ahí las lecturas (se actualiza cada 2 segundos)
//!   --json archivo        sin ventana: mide unos segundos, quita el controlador, deja las lecturas y termina
//!   --foto archivo.bmp    con --json: deja además la foto de las lecturas
//!   --limpiar             quita el controlador si quedó puesto por PRUEBAS y termina
#![windows_subsystem = "windows"]

use propias::util::{argumento, duracion, json_num, json_txt, pedir_admin};
use propias::ventana::*;
use propias::{controlador, disco, sensores};
use std::sync::atomic::{AtomicBool, Ordering::Relaxed};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

#[derive(Clone)]
struct Fila {
    grupo: String,
    /// cpu, gpu, disco o placa
    clase: &'static str,
    nombre: String,
    ahora: f32,
    min: f32,
    max: f32,
    /// hasta dónde es normal y desde dónde es demasiado
    limites: (f32, f32),
}

#[derive(Default)]
struct Datos {
    filas: Vec<Fila>,
    notas: Vec<String>,
    uso: Option<f64>,
    /// (suma, cuántas) para el uso medio
    usos: (f64, u32),
    rendimiento: Option<f64>,
    frenando: bool,
    freno_visto: bool,
    /// (CPU, GPU) cada segundo
    historia: Vec<(f32, f32)>,
    listo: bool,
    integrada: bool,
}

impl Datos {
    fn poner(&mut self, grupo: &str, clase: &'static str, nombre: &str, t: f32, limites: (f32, f32)) {
        if let Some(f) = self.filas.iter_mut().find(|f| f.grupo == grupo && f.nombre == nombre) {
            f.ahora = t;
            f.min = f.min.min(t);
            f.max = f.max.max(t);
        } else {
            self.filas.push(Fila { grupo: grupo.into(), clase, nombre: nombre.into(), ahora: t, min: t, max: t, limites });
            let orden = |c: &str| ["cpu", "gpu", "disco", "placa"].iter().position(|x| *x == c);
            self.filas.sort_by_key(|f| orden(f.clase));
        }
    }

    fn mayor(&self, clase: &str, f: impl Fn(&Fila) -> f32) -> Option<f32> {
        self.filas.iter().filter(|x| x.clase == clase).map(f).reduce(f32::max)
    }

    fn json(&self, segundos: u64) -> String {
        let filas: Vec<String> = self.filas.iter().map(|f| {
            format!("{{\"grupo\":{},\"clase\":\"{}\",\"nombre\":{},\"ahora\":{:.1},\"min\":{:.1},\"max\":{:.1}}}",
                    json_txt(&f.grupo), f.clase, json_txt(&f.nombre), f.ahora, f.min, f.max)
        }).collect();
        let notas: Vec<String> = self.notas.iter().map(|n| json_txt(n)).collect();
        format!("{{\"segundos\":{segundos},\"gpu_integrada\":{},\"cpu_max\":{},\"gpu_max\":{},\"disco_max\":{},\"uso\":{},\"frenado\":{},\
                 \"notas\":[{}],\"sensores\":[{}]}}",
                self.integrada, json_num(self.mayor("cpu", |f| f.max)), json_num(self.mayor("gpu", |f| f.max)),
                json_num(self.mayor("disco", |f| f.max)),
                json_num((self.usos.1 > 0).then(|| (self.usos.0 / self.usos.1 as f64).round())), self.freno_visto, notas.join(","), filas.join(","))
    }
}

fn medir(datos: Arc<Mutex<Datos>>, parar: Arc<AtomicBool>, resultado: Option<String>, inicio: Instant) {
    let mut cont = sensores::Contadores::nuevo();
    let cpu = controlador::preparar().and_then(|_| controlador::Lectura::abrir());
    if let Err(e) = &cpu {
        datos.lock().unwrap().notas.push(format!("Núcleos del procesador: {e}"));
    }
    let nombre = Some(controlador::nombre_cpu()).filter(|n| !n.is_empty()).unwrap_or("Procesador".into());
    let mut vuelta = 0u64;
    while !parar.load(Relaxed) {
        let t0 = Instant::now();
        cont.medir();
        let c = cpu.as_ref().map(|l| l.leer()).unwrap_or_default();
        let gpus = sensores::gpus();
        let zonas = cont.zonas();
        // los discos cambian despacio y cada lectura los despierta: cada 15 segundos
        let discos = if vuelta % 15 == 0 { disco::listar() } else { Vec::new() };
        {
            let mut d = datos.lock().unwrap();
            let tope = c.tope.unwrap_or(95.0);
            for (n, t) in &c.temperaturas {
                d.poner(&nombre, "cpu", n, *t, (tope - 20.0, tope - 5.0));
            }
            if let Some(t) = c.chipset {
                d.poner("Placa base", "placa", "Chipset", t, (75.0, 95.0));
            }
            d.integrada = !gpus.is_empty() && gpus.iter().all(|g| g.integrada());
            for g in gpus {
                if let Some(t) = g.temperatura {
                    d.poner(&g.nombre, "gpu", "Tarjeta de video", t, (80.0, 90.0));
                }
            }
            for x in discos {
                if let Some(t) = x.temperatura {
                    let l = if x.tipo() == "HDD" { (50.0, 60.0) } else { (65.0, 75.0) };
                    d.poner("Discos", "disco", &format!("{} {}", x.tipo(), x.modelo), t as f32, l);
                }
            }
            for (n, t) in zonas {
                d.poner("Placa base", "placa", &format!("Zona térmica {n}"), t, (85.0, 100.0));
            }
            d.uso = cont.uso();
            if let Some(u) = d.uso {
                d.usos = (d.usos.0 + u, d.usos.1 + 1);
            }
            d.rendimiento = cont.rendimiento();
            d.frenando = c.frenando;
            d.freno_visto |= c.frenando;
            let ahora = (d.mayor("cpu", |f| f.ahora).unwrap_or(0.0), d.mayor("gpu", |f| f.ahora).unwrap_or(0.0));
            d.historia.push(ahora);
            if d.historia.len() > 7200 {
                d.historia.remove(0);
            }
            d.listo = true;
            if let Some(r) = resultado.as_ref().filter(|_| vuelta % 2 == 0) {
                let tmp = format!("{r}.parte");
                if std::fs::write(&tmp, d.json(inicio.elapsed().as_secs())).is_ok() {
                    let _ = std::fs::rename(tmp, r);
                }
            }
        }
        vuelta += 1;
        while t0.elapsed() < Duration::from_secs(1) && !parar.load(Relaxed) {
            std::thread::sleep(Duration::from_millis(50));
        }
    }
    drop(cpu); // se suelta el controlador antes de quitarlo
    controlador::quitar();
}

struct App {
    datos: Arc<Mutex<Datos>>,
    parar: Arc<AtomicBool>,
    hilo: Option<std::thread::JoinHandle<()>>,
    inicio: Instant,
    desde: i32,
    cuenta: u32,
}

fn color(f: &Fila, t: f32) -> u32 {
    if t >= f.limites.1 { ROJO } else if t >= f.limites.0 { NARANJA } else { VERDE }
}

impl Programa for App {
    fn tic(&mut self) -> Accion {
        self.cuenta += 1;
        if self.cuenta % 2 == 0 { Accion::Pintar } else { Accion::Nada }
    }

    fn rueda(&mut self, p: i32) -> Accion {
        self.desde = (self.desde - p * 2).max(0);
        Accion::Pintar
    }

    fn boton(&mut self, _id: u32) -> Accion {
        let mut d = self.datos.lock().unwrap();
        for f in &mut d.filas {
            f.min = f.ahora;
            f.max = f.ahora;
        }
        d.freno_visto = false;
        Accion::Pintar
    }

    fn cerrando(&mut self) {
        self.parar.store(true, Relaxed);
        if let Some(h) = self.hilo.take() {
            let _ = h.join();
        }
    }

    fn pintar(&mut self, l: &mut Lienzo) {
        let (w, h) = (l.w, l.h);
        let d = self.datos.lock().unwrap();
        l.encabezado("Temperaturas", &format!("Midiendo hace {}", duracion(self.inicio.elapsed().as_secs())));
        if !d.listo {
            l.texto(0, 60, w, h - 60, "Buscando sensores...", 20, true, GRIS, Lado::Centro);
            return;
        }
        // tres tarjetas grandes: procesador, video y discos
        let an = (w - 36 - 20) / 3;
        for (i, (clase, t)) in [("cpu", "Procesador"), ("gpu", "Tarjeta de video"), ("disco", "Discos")].iter().enumerate() {
            let x = 18 + i as i32 * (an + 10);
            l.tarjeta(x, 68, an, 96, BLANCO, 0xdddddd);
            l.texto(x + 12, 72, an - 24, 22, t, 13, true, GRIS, Lado::Izq);
            let peor = d.filas.iter().filter(|f| f.clase == *clase).max_by(|a, b| a.ahora.total_cmp(&b.ahora));
            match peor {
                Some(f) => {
                    l.texto(x + 12, 92, an - 24, 44, &format!("{:.0} °C", f.ahora), 34, true, color(f, f.ahora), Lado::Izq);
                    let m = d.mayor(clase, |f| f.max).unwrap();
                    l.texto(x + 12, 138, an - 24, 20, &format!("máxima {m:.0} °C"), 13, true, color(f, m), Lado::Izq);
                }
                None => {
                    l.texto(x + 12, 92, an - 24, 44, "—", 34, true, GRIS, Lado::Izq);
                    l.texto(x + 12, 138, an - 24, 20, if d.integrada && *clase == "gpu" { "integrada: es la del procesador" }
                            else { "sin sensor que se pueda leer" }, 12, false, GRIS, Lado::Izq);
                }
            }
        }
        let mut t = Vec::new();
        t.extend(d.uso.map(|u| format!("Uso del procesador {u:.0} %")));
        t.extend(d.rendimiento.map(|r| format!("velocidad {r:.0} % de la nominal")));
        t.push(if d.frenando { "SE ESTÁ FRENANDO POR CALOR".into() }
               else if d.freno_visto { "se frenó por calor en algún momento".into() } else { String::new() });
        t.retain(|x| !x.is_empty());
        l.texto(18, 168, w - 36, 24, &t.join("  ·  "), 13, true, if d.freno_visto { ROJO } else { GRIS }, Lado::Izq);

        // tabla
        let alto_graf = 120;
        let (y0, y1) = (196, h - alto_graf - 26 - 22 * d.notas.len() as i32);
        let (cx, cb) = (w - 18 - 3 * 78, 160);
        l.rect(18, y0, w - 36, 24, NEGRO);
        l.texto(26, y0, 200, 24, "Sensor", 13, true, BLANCO, Lado::Izq);
        for (i, t) in ["Ahora", "Mínima", "Máxima"].iter().enumerate() {
            l.texto(cx + i as i32 * 78, y0, 74, 24, t, 13, true, BLANCO, Lado::Centro);
        }
        let mut renglones: Vec<(Option<&Fila>, &str)> = Vec::new();
        let mut grupo = "";
        for f in &d.filas {
            if f.grupo != grupo {
                grupo = &f.grupo;
                renglones.push((None, grupo));
            }
            renglones.push((Some(f), &f.nombre));
        }
        let caben = ((y1 - y0 - 24) / 21).max(1);
        self.desde = self.desde.min((renglones.len() as i32 - caben).max(0));
        for (k, (f, t)) in renglones.iter().skip(self.desde as usize).take(caben as usize).enumerate() {
            let y = y0 + 24 + k as i32 * 21;
            let Some(f) = f else {
                l.rect(18, y, w - 36, 21, 0xdfe7f3);
                l.texto(26, y, w - 52, 21, t, 13, true, NEGRO, Lado::Izq);
                continue;
            };
            l.rect(18, y, w - 36, 21, BLANCO);
            l.texto(42, y, cx - cb - 60, 21, t, 13, false, NEGRO, Lado::Izq);
            l.rect(cx - cb - 10, y + 7, cb, 7, CLARO);
            l.rect(cx - cb - 10, y + 7, (cb as f32 * (f.ahora / 110.0).clamp(0.0, 1.0)) as i32, 7, color(f, f.ahora));
            for (i, v) in [f.ahora, f.min, f.max].into_iter().enumerate() {
                l.texto(cx + i as i32 * 78, y, 74, 21, &format!("{v:.0} °C"), 13, i != 1, color(f, v), Lado::Centro);
            }
        }
        for (i, n) in d.notas.iter().enumerate() {
            l.texto(18, y1 + i as i32 * 22, w - 36, 22, n, 12, false, NARANJA, Lado::Izq);
        }
        // gráfica del recorrido
        let (gy, gh) = (h - alto_graf - 12, alto_graf - 10);
        l.tarjeta(18, gy, w - 36, gh, BLANCO, 0xdddddd);
        for g in [25, 50, 75, 100] {
            let y = gy + gh - 6 - (gh - 12) * g / 105;
            l.rect(52, y, w - 78, 1, CLARO);
            l.texto(20, y - 8, 28, 16, &g.to_string(), 10, false, GRIS, Lado::Der);
        }
        let n = d.historia.len();
        let paso = n.div_ceil(600).max(1);
        let punto = |i: usize, v: f32| (54.0 + (w - 84) as f32 * i as f32 / (n.max(2) - 1) as f32,
                                        (gy + gh - 6) as f32 - (gh - 12) as f32 * v / 105.0);
        for (cual, c) in [(1, NARANJA), (0, AZUL)] {
            let v: Vec<(f32, f32)> = d.historia.iter().enumerate().step_by(paso)
                .map(|(i, x)| (i, if cual == 0 { x.0 } else { x.1 })).filter(|x| x.1 > 0.0).map(|(i, x)| punto(i, x)).collect();
            l.lineas(&v, c, 2);
        }
        l.texto(60, gy + 2, 90, 18, "Procesador", 11, true, AZUL, Lado::Izq);
        l.texto(140, gy + 2, 60, 18, "Video", 11, true, NARANJA, Lado::Izq);
        l.boton(1, w - 178, 170, 160, 22, "Reiniciar máximas", CLARO);
    }
}

fn main() {
    if pedir_admin() {
        return;
    }
    if std::env::args().any(|a| a == "--limpiar") {
        controlador::quitar();
        return;
    }
    let (datos, parar, inicio) = (Arc::new(Mutex::new(Datos::default())), Arc::new(AtomicBool::new(false)), Instant::now());
    if let Some(ruta) = argumento("--json") {
        let (d, p) = (datos.clone(), parar.clone());
        std::thread::spawn(move || {
            while !d.lock().unwrap().listo {
                std::thread::sleep(Duration::from_millis(50));
            }
            std::thread::sleep(Duration::from_secs(6));
            p.store(true, Relaxed);
        });
        medir(datos.clone(), parar.clone(), None, inicio);
        let _ = std::fs::write(ruta, datos.lock().unwrap().json(inicio.elapsed().as_secs()));
        if let Some(f) = argumento("--foto") {
            let alto = 440 + 21 * datos.lock().unwrap().filas.len() as i32;
            foto(&mut App { datos, parar, hilo: None, inicio, desde: 0, cuenta: 0 }, 860, alto, &f);
        }
        return;
    }
    let (d, p) = (datos.clone(), parar.clone());
    let hilo = std::thread::spawn(move || medir(d, p, argumento("--resultado"), inicio));
    let a = App { datos, parar, hilo: Some(hilo), inicio, desde: 0, cuenta: 0 };
    correr(Opciones { titulo: "Temperaturas - PRUEBAS".into(), ancho: 860, alto: 700, tic_ms: 500, completa: false },
           Box::new(a));
}
