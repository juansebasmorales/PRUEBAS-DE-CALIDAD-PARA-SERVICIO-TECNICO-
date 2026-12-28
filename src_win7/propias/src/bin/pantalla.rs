//! Prueba de pantalla: colores planos a pantalla completa para ver píxeles muertos, manchas y fugas de luz.
//! Clic, espacio o flecha derecha: siguiente. Flecha izquierda o rueda: anterior. Esc: salir.
#![windows_subsystem = "windows"]

use propias::ventana::*;

const NOMBRES: [&str; 11] = ["Blanco: manchas y píxeles negros", "Negro: fugas de luz y píxeles encendidos", "Rojo", "Verde",
                             "Azul", "Gris: manchas y zonas desiguales", "Gris oscuro", "Degradado: debe verse parejo",
                             "Colores", "Rejilla: líneas rectas y nítidas", "Líneas finas: sin parpadeo"];

struct App {
    i: usize,
    ayuda: bool,
}

impl App {
    fn mover(&mut self, d: i32) -> Accion {
        if d > 0 && self.i + 1 == NOMBRES.len() {
            return Accion::Cerrar;
        }
        self.i = (self.i as i32 + d).max(0) as usize;
        self.ayuda = self.i == 0;
        Accion::Pintar
    }
}

impl Programa for App {
    fn clic(&mut self, _x: i32, _y: i32) -> Accion {
        self.mover(1)
    }

    fn rueda(&mut self, p: i32) -> Accion {
        // sin cerrar al pasarse con la rueda
        if p < 0 && self.i + 1 == NOMBRES.len() { Accion::Nada } else { self.mover(if p < 0 { 1 } else { -1 }) }
    }

    fn tecla(&mut self, vk: u32) -> Accion {
        match vk {
            0x1B => Accion::Cerrar,
            0x25 | 0x26 | 0x08 => self.mover(-1),
            0x20 | 0x0D | 0x27 | 0x28 => self.mover(1),
            0x70 => {
                self.ayuda = !self.ayuda;
                Accion::Pintar
            }
            _ => Accion::Nada,
        }
    }

    fn pintar(&mut self, l: &mut Lienzo) {
        let (w, h) = (l.w, l.h);
        let plano = [0xffffff, 0x000000, 0xff0000, 0x00ff00, 0x0000ff, 0x808080, 0x202020];
        match self.i {
            i if i < plano.len() => l.rect(0, 0, w, h, plano[i]),
            7 => {
                for f in 0..4 {
                    for k in 0..256 {
                        let g = k as u32;
                        let c = [g << 16 | g << 8 | g, g << 16, g << 8, g][f as usize];
                        let x = w * k / 256;
                        l.rect(x, h * f / 4, w * (k + 1) / 256 - x + 1, h / 4 + 1, c);
                    }
                }
            }
            8 => {
                let c = [0xffffff, 0xffff00, 0x00ffff, 0x00ff00, 0xff00ff, 0xff0000, 0x0000ff, 0x000000];
                for (k, c) in c.into_iter().enumerate() {
                    l.rect(w * k as i32 / 8, 0, w / 8 + 2, h, c);
                }
            }
            9 => {
                l.rect(0, 0, w, h, 0);
                (0..=w / 40).for_each(|k| l.rect(k * 40, 0, 1, h, 0xffffff));
                (0..=h / 40).for_each(|k| l.rect(0, k * 40, w, 1, 0xffffff));
            }
            _ => {
                l.rect(0, 0, w, h, 0xffffff);
                (0..h / 2 + 1).for_each(|k| l.rect(0, k * 2, w, 1, 0));
            }
        }
        if self.ayuda {
            l.tarjeta(w / 2 - 290, h / 2 - 70, 580, 140, 0x10151c, 0x4da3ff);
            l.texto(w / 2 - 280, h / 2 - 60, 560, 40, "Prueba de pantalla", 24, true, BLANCO, Lado::Centro);
            l.texto(w / 2 - 280, h / 2 - 16, 560, 26, "Clic o espacio: siguiente   ·   ←: anterior   ·   Esc: salir", 16,
                    false, BLANCO, Lado::Centro);
            l.texto(w / 2 - 280, h / 2 + 18, 560, 26, &format!("{} pantallas. F1 muestra qué buscar en cada una.",
                    NOMBRES.len()), 14, false, 0x9fb3c8, Lado::Centro);
        }
        if self.ayuda && self.i > 0 {
            l.texto(0, h - 60, w, 40, "", 14, false, BLANCO, Lado::Centro);
            l.tarjeta(w / 2 - 290, h / 2 + 80, 580, 40, 0x10151c, 0x4da3ff);
            l.texto(w / 2 - 280, h / 2 + 80, 560, 40, NOMBRES[self.i], 16, true, BLANCO, Lado::Centro);
        }
    }
}

fn main() {
    correr(Opciones { titulo: "Pantalla - PRUEBAS".into(), ancho: 0, alto: 0, tic_ms: 1000, completa: true },
           Box::new(App { i: 0, ayuda: true }));
}
