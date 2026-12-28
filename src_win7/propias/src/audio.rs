//! Sonido con waveOut / waveIn. Las grabaciones quedan solo en memoria: no se deja ningún archivo en el equipo.

use crate::util::de_ancho;
use std::ptr::null_mut;
use windows_sys::Win32::Media::Audio::*;

pub const HZ: u32 = 44_100;
const CAB: u32 = std::mem::size_of::<WAVEHDR>() as u32;

fn formato(canales: u16) -> WAVEFORMATEX {
    WAVEFORMATEX { wFormatTag: WAVE_FORMAT_PCM as u16, nChannels: canales, nSamplesPerSec: HZ,
                   nAvgBytesPerSec: HZ * 2 * canales as u32, nBlockAlign: 2 * canales, wBitsPerSample: 16, cbSize: 0 }
}

pub fn salida() -> Option<String> {
    unsafe {
        if waveOutGetNumDevs() == 0 {
            return None;
        }
        let mut c: WAVEOUTCAPSW = std::mem::zeroed();
        (waveOutGetDevCapsW(0, &mut c, std::mem::size_of::<WAVEOUTCAPSW>() as u32) == 0).then(|| {
            let n = c.szPname; // la estructura es empaquetada: se copia antes de usarla
            de_ancho(&n)
        })
    }
}

pub fn entrada() -> Option<String> {
    unsafe {
        if waveInGetNumDevs() == 0 {
            return None;
        }
        let mut c: WAVEINCAPSW = std::mem::zeroed();
        (waveInGetDevCapsW(0, &mut c, std::mem::size_of::<WAVEINCAPSW>() as u32) == 0).then(|| {
            let n = c.szPname;
            de_ancho(&n)
        })
    }
}

pub struct Reproductor {
    h: HWAVEOUT,
    cab: Box<WAVEHDR>,
    datos: Vec<i16>,
    canales: usize,
}

impl Reproductor {
    pub fn tocar(datos: Vec<i16>, canales: u16) -> Result<Reproductor, u32> {
        unsafe {
            let mut h: HWAVEOUT = null_mut();
            let r = waveOutOpen(&mut h, WAVE_MAPPER, &formato(canales), 0, 0, CALLBACK_NULL);
            if r != 0 {
                return Err(r);
            }
            let mut p = Reproductor { h, cab: Box::new(std::mem::zeroed()), datos, canales: canales as usize };
            p.cab.lpData = p.datos.as_mut_ptr() as *mut u8;
            p.cab.dwBufferLength = (p.datos.len() * 2) as u32;
            waveOutPrepareHeader(h, &mut *p.cab, CAB);
            match waveOutWrite(h, &mut *p.cab, CAB) {
                0 => Ok(p),
                e => Err(e),
            }
        }
    }

    pub fn termino(&self) -> bool {
        unsafe { std::ptr::read_volatile(std::ptr::addr_of!(*self.cab)).dwFlags & WHDR_DONE != 0 }
    }

    /// Segundos que ya sonaron.
    pub fn segundos(&self) -> f32 {
        unsafe {
            let mut t: windows_sys::Win32::Media::MMTIME = std::mem::zeroed();
            t.wType = 4; // TIME_BYTES
            waveOutGetPosition(self.h, &mut t, std::mem::size_of_val(&t) as u32);
            let bytes = if t.wType == 4 { t.u.cb } else { 0 };
            bytes as f32 / (HZ as usize * 2 * self.canales) as f32
        }
    }
}

impl Drop for Reproductor {
    fn drop(&mut self) {
        unsafe {
            waveOutReset(self.h);
            waveOutUnprepareHeader(self.h, &mut *self.cab, CAB);
            waveOutClose(self.h);
        }
    }
}

pub struct Grabadora {
    h: HWAVEIN,
    cab: Box<WAVEHDR>,
    datos: Vec<i16>,
}

impl Grabadora {
    pub fn empezar(segundos: u32) -> Result<Grabadora, u32> {
        unsafe {
            let mut h: HWAVEIN = null_mut();
            let r = waveInOpen(&mut h, WAVE_MAPPER, &formato(1), 0, 0, CALLBACK_NULL);
            if r != 0 {
                return Err(r);
            }
            let mut g = Grabadora { h, cab: Box::new(std::mem::zeroed()), datos: vec![0; (HZ * segundos) as usize] };
            g.cab.lpData = g.datos.as_mut_ptr() as *mut u8;
            g.cab.dwBufferLength = (g.datos.len() * 2) as u32;
            waveInPrepareHeader(h, &mut *g.cab, CAB);
            let mut r = waveInAddBuffer(h, &mut *g.cab, CAB);
            if r == 0 {
                r = waveInStart(h);
            }
            if r == 0 { Ok(g) } else { Err(r) }
        }
    }

    pub fn termino(&self) -> bool {
        unsafe { std::ptr::read_volatile(std::ptr::addr_of!(*self.cab)).dwFlags & WHDR_DONE != 0 }
    }

    pub fn muestras(&self) -> usize {
        unsafe {
            let mut t: windows_sys::Win32::Media::MMTIME = std::mem::zeroed();
            t.wType = 4;
            waveInGetPosition(self.h, &mut t, std::mem::size_of_val(&t) as u32);
            if t.wType == 4 { (t.u.cb as usize / 2).min(self.datos.len()) } else { 0 }
        }
    }

    /// Copia de lo grabado hasta ahora (Windows sigue escribiendo en el búfer: se lee como volátil).
    pub fn tomar(&self, desde: usize, hasta: usize) -> Vec<i16> {
        let p = self.datos.as_ptr();
        (desde..hasta.min(self.datos.len())).map(|i| unsafe { std::ptr::read_volatile(p.add(i)) }).collect()
    }
}

impl Drop for Grabadora {
    fn drop(&mut self) {
        unsafe {
            waveInReset(self.h);
            waveInUnprepareHeader(self.h, &mut *self.cab, CAB);
            waveInClose(self.h);
        }
    }
}

/// Tono con entrada y salida suaves (sin chasquidos). 'hz' recibe el avance 0..1 y da la frecuencia.
pub fn tono(segundos: f32, izq: bool, der: bool, hz: impl Fn(f32) -> f32) -> Vec<i16> {
    let n = (segundos * HZ as f32) as usize;
    let mut v = Vec::with_capacity(n * 2);
    let mut fase = 0f64;
    for i in 0..n {
        let t = i as f32 / n as f32;
        fase += hz(t) as f64 / HZ as f64;
        let borde = ((i.min(n - i)) as f32 / 900.0).min(1.0);
        let m = ((fase * std::f64::consts::TAU).sin() as f32 * 0.45 * borde * 32767.0) as i16;
        v.push(if izq { m } else { 0 });
        v.push(if der { m } else { 0 });
    }
    v
}
