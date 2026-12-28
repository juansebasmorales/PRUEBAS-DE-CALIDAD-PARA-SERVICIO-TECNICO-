//! Base común de las herramientas propias de PRUEBAS. Todo se hace con lo que ya trae Windows (GDI, waveOut, IOCTL):
//! no hace falta instalar nada en el equipo que se prueba.
#![allow(clippy::missing_safety_doc)]

pub mod audio;
pub mod carga;
pub mod controlador;
pub mod disco;
pub mod sensores;
pub mod util;
pub mod velocidad;
pub mod ventana;
