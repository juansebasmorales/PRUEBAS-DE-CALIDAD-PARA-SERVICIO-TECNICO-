//! Carga máxima con comprobación: cada cálculo se repite y se compara. Un resultado distinto es una falla real de la
//! pieza (procesador, memoria o tarjeta de video), aunque el equipo no se apague.

use std::sync::atomic::{AtomicBool, AtomicU64, Ordering::Relaxed};
use std::sync::{Arc, Mutex};
use std::time::Instant;
use windows_sys::Win32::System::SystemInformation::{GlobalMemoryStatusEx, MEMORYSTATUSEX};

#[derive(Default)]
pub struct Marcha {
    pub parar: AtomicBool,
    pub errores: AtomicU64,
    /// vueltas comprobadas
    pub vueltas: AtomicU64,
    /// MB de memoria que se están probando
    pub mb: AtomicU64,
    pub notas: Mutex<Vec<String>>,
    pub hilos: AtomicU64,
}

impl Marcha {
    fn sigue(&self) -> bool {
        !self.parar.load(Relaxed)
    }
    fn nota(&self, t: String) {
        self.notas.lock().unwrap().push(t);
    }
}

/// Cuenta los hilos vivos, para saber cuándo terminó todo de verdad.
struct Vivo(Arc<Marcha>);
impl Drop for Vivo {
    fn drop(&mut self) {
        self.0.hilos.fetch_sub(1, Relaxed);
    }
}

fn lanzar(m: &Arc<Marcha>, f: impl FnOnce(&Marcha) + Send + 'static) {
    m.hilos.fetch_add(1, Relaxed);
    let v = Vivo(m.clone());
    std::thread::spawn(move || {
        unsafe {
            use windows_sys::Win32::System::Threading::*;
            // por debajo de lo normal: la ventana y PRUEBAS siguen respondiendo
            SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_BELOW_NORMAL);
        }
        f(&v.0);
    });
}

macro_rules! nucleo {
    ($nombre:ident $(, #[$at:meta])?) => {
        $(#[$at])?
        unsafe fn $nombre(semilla: u64, n: u32) -> u64 {
            let (mut a, mut b) = ([0f64; 32], [0f64; 32]);
            for i in 0..32 {
                a[i] = 1.0 + ((semilla >> (i % 48)) & 0xFFFF) as f64 * 1e-6;
                b[i] = 0.5 + i as f64 * 1e-3;
            }
            let mut h = semilla | 1;
            for k in 0..n {
                for i in 0..32 {
                    // el producto y la suma mantienen los valores cerca de 1: nunca llegan a infinito
                    a[i] = a[i].mul_add(0.999_999, b[i] * 1e-6);
                    b[i] = b[i].mul_add(0.999_998, a[i] * 1e-6);
                }
                h = (h ^ k as u64).wrapping_mul(0x9E37_79B9_7F4A_7C15).rotate_left(29);
            }
            for i in 0..32 {
                h = (h ^ a[i].to_bits() ^ b[i].to_bits().rotate_left(17)).wrapping_mul(0xFF51_AFD7_ED55_8CCD);
            }
            h
        }
    };
}
nucleo!(con_avx2, #[target_feature(enable = "avx2,fma")]);

/// Sin AVX2 (equipos viejos): multiplicaciones normales, sin la versión lenta de mul_add.
fn basico(semilla: u64, n: u32) -> u64 {
    let mut a = [0f64; 16];
    a.iter_mut().enumerate().for_each(|(i, x)| *x = 1.0 + ((semilla >> i) & 0xFFFF) as f64 * 1e-6);
    let mut h = semilla | 1;
    for k in 0..n {
        for x in &mut a {
            *x = *x * 0.999_999 + 1.1e-6;
        }
        h = (h ^ k as u64).wrapping_mul(0x9E37_79B9_7F4A_7C15).rotate_left(29);
    }
    a.iter().fold(h, |h, x| (h ^ x.to_bits()).wrapping_mul(0xFF51_AFD7_ED55_8CCD))
}

fn calcular(semilla: u64, n: u32) -> u64 {
    if is_x86_feature_detected!("avx2") && is_x86_feature_detected!("fma") {
        unsafe { con_avx2(semilla, n) }
    } else {
        basico(semilla, n)
    }
}

pub fn cpu(m: &Arc<Marcha>) {
    let n = std::thread::available_parallelism().map_or(1, |n| n.get());
    for h in 0..n as u64 {
        lanzar(m, move |m| {
            let semilla = 0xABCD_1234_5678 ^ h.wrapping_mul(7919);
            let bien = calcular(semilla, 2_000_000);
            while m.sigue() {
                if calcular(std::hint::black_box(semilla), 2_000_000) != bien {
                    m.errores.fetch_add(1, Relaxed);
                }
                m.vueltas.fetch_add(1, Relaxed);
            }
        });
    }
}

pub fn memoria_libre_mb() -> u64 {
    unsafe {
        let mut s: MEMORYSTATUSEX = std::mem::zeroed();
        s.dwLength = std::mem::size_of::<MEMORYSTATUSEX>() as u32;
        GlobalMemoryStatusEx(&mut s);
        s.ullAvailPhys >> 20
    }
}

/// Escribe y relee la memoria libre (deja 1,5 GB para Windows). No prueba la que usan Windows y los programas.
pub fn ram(m: &Arc<Marcha>) {
    let libre = memoria_libre_mb();
    let mut total = libre.saturating_sub(1536).max(libre / 3);
    if cfg!(target_pointer_width = "32") {
        total = total.min(900); // un programa de 32 bits no puede usar más de 2 GB
        m.nota("Versión de 32 bits: prueba cerca de 1 GB a la vez".into());
    }
    let hilos = std::thread::available_parallelism().map_or(1, |n| n.get()).min(8) as u64;
    let cada = (total / hilos).max(1);
    for h in 0..hilos {
        lanzar(m, move |m| {
            let mut bloques: Vec<Vec<u64>> = Vec::new();
            for _ in 0..cada.div_ceil(64) {
                let mut v: Vec<u64> = Vec::new();
                if !m.sigue() || v.try_reserve_exact(8 << 20).is_err() {
                    break;
                }
                v.resize(8 << 20, 0);
                bloques.push(v);
                m.mb.fetch_add(64, Relaxed);
            }
            let mut semilla = h + 1;
            while m.sigue() && !bloques.is_empty() {
                for patron in [0u64, !0, 0xAAAA_AAAA_AAAA_AAAA, semilla.wrapping_mul(0x9E37_79B9_7F4A_7C15)] {
                    // cada celda guarda algo que depende de su lugar: también se ve si dos direcciones se cruzan
                    let valor = |b: usize, i: usize| patron ^ (((b as u64) << 32 | i as u64).wrapping_mul(0xD6E8_FEB8_6659_FD93));
                    for (b, v) in bloques.iter_mut().enumerate() {
                        if !m.sigue() {
                            return;
                        }
                        v.iter_mut().enumerate().for_each(|(i, x)| *x = valor(b, i));
                        std::hint::black_box(&v);
                    }
                    for (b, v) in bloques.iter().enumerate() {
                        if !m.sigue() {
                            return;
                        }
                        let malas = std::hint::black_box(v).iter().enumerate().filter(|(i, x)| **x != valor(b, *i)).count();
                        m.errores.fetch_add(malas as u64, Relaxed);
                    }
                }
                semilla += 97;
                m.vueltas.fetch_add(1, Relaxed);
            }
        });
    }
}

// ------------------------------------------------------------------------------------------- tarjeta de video
mod video {
    use super::*;
    use std::ffi::c_void;
    use std::ptr::null;
    use windows::core::{s, Interface, Result, HRESULT, PCSTR};
    use windows::Win32::Foundation::{E_FAIL, HMODULE};
    use windows::Win32::Graphics::Direct3D::*;
    use windows::Win32::Graphics::Direct3D11::*;
    use windows::Win32::Graphics::Dxgi::Common::*;
    use windows::Win32::Graphics::Dxgi::*;

    const CODIGO: &str = r"
cbuffer C : register(b0) { uint vueltas; uint modo; uint semilla; uint nada; };
RWStructuredBuffer<uint> errores : register(u0);
RWStructuredBuffer<uint> buenos : register(u1);
RWByteAddressBuffer memoria : register(u2);

[numthreads(64, 1, 1)]
void nucleo(uint3 id : SV_DispatchThreadID) {
    uint x = id.x * 1664525u + 12345u;
    float4 a = float4(1, 1.1, 1.2, 1.3) + (id.x & 1023) * 0.0001;
    float4 b = a.wzyx * 0.5;
    [loop] for (uint i = 0; i < vueltas; i++) {
        a = mad(a, 0.99999, b * 0.00001);
        b = mad(b, 0.99998, a.yzwx * 0.00002);
        a = mad(a, 0.99999, b.zwxy * 0.00001);
        b = mad(b, 0.99998, a * 0.00002);
        x = (x ^ (x >> 13)) * 1274126177u + i;
    }
    uint4 u = asuint(a) ^ asuint(b);
    uint r = x ^ u.x ^ (u.y << 1) ^ (u.z << 2) ^ (u.w << 3);
    if (modo == 0) buenos[id.x] = r;
    else if (buenos[id.x] != r) InterlockedAdd(errores[0], 1);
}

[numthreads(256, 1, 1)]
void vram(uint3 id : SV_DispatchThreadID) {
    uint n = id.y * 65536u + id.x;
    uint4 v = (n * 4u + uint4(0, 1, 2, 3)) * 2654435761u ^ semilla;
    if (modo == 0) memoria.Store4(n * 16u, v);
    else if (any(memoria.Load4(n * 16u) != v)) InterlockedAdd(errores[0], 1);
}";

    #[derive(Clone)]
    pub struct Tarjeta {
        pub ad: IDXGIAdapter1,
        pub nombre: String,
        pub mb: u64,
    }
    unsafe impl Send for Tarjeta {}

    pub fn tarjetas() -> Vec<Tarjeta> {
        let mut v: Vec<Tarjeta> = Vec::new();
        unsafe {
            let Ok(f) = CreateDXGIFactory1::<IDXGIFactory1>() else { return v };
            for i in 0.. {
                let Ok(ad) = f.EnumAdapters1(i) else { break };
                let Ok(d) = ad.GetDesc1() else { continue };
                if d.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32 != 0 {
                    continue;
                }
                v.push(Tarjeta { ad, nombre: crate::util::de_ancho(&d.Description), mb: d.DedicatedVideoMemory as u64 >> 20 });
            }
        }
        v
    }

    struct Gpu {
        dev: ID3D11Device,
        ctx: ID3D11DeviceContext,
        cte: ID3D11Buffer,
        errores: (ID3D11Buffer, ID3D11UnorderedAccessView),
        lectura: ID3D11Buffer,
    }

    impl Gpu {
        fn nueva(t: &Tarjeta) -> Result<Gpu> {
            unsafe {
                let (mut dev, mut ctx) = (None, None);
                D3D11CreateDevice(&t.ad, D3D_DRIVER_TYPE_UNKNOWN, HMODULE::default(), D3D11_CREATE_DEVICE_FLAG(0),
                                  Some(&[D3D_FEATURE_LEVEL_11_0]), D3D11_SDK_VERSION, Some(&mut dev), None, Some(&mut ctx))?;
                let (dev, ctx) = (dev.ok_or(E_FAIL)?, ctx.ok_or(E_FAIL)?);
                let bufer = |d: D3D11_BUFFER_DESC| -> Result<ID3D11Buffer> {
                    let mut b = None;
                    dev.CreateBuffer(&d, None, Some(&mut b))?;
                    Ok(b.ok_or(E_FAIL)?)
                };
                let cte = bufer(D3D11_BUFFER_DESC { ByteWidth: 16, BindFlags: D3D11_BIND_CONSTANT_BUFFER.0 as u32,
                                                    ..Default::default() })?;
                let lectura = bufer(D3D11_BUFFER_DESC { ByteWidth: 4, Usage: D3D11_USAGE_STAGING,
                                                        CPUAccessFlags: D3D11_CPU_ACCESS_READ.0 as u32, ..Default::default() })?;
                let errores = Self::estructura(&dev, 1)?;
                ctx.ClearUnorderedAccessViewUint(&errores.1, &[0; 4]);
                Ok(Gpu { dev, ctx, cte, errores, lectura })
            }
        }

        fn estructura(dev: &ID3D11Device, n: u32) -> Result<(ID3D11Buffer, ID3D11UnorderedAccessView)> {
            unsafe {
                let (mut b, mut v) = (None, None);
                dev.CreateBuffer(&D3D11_BUFFER_DESC { ByteWidth: n * 4, BindFlags: D3D11_BIND_UNORDERED_ACCESS.0 as u32,
                                                      MiscFlags: D3D11_RESOURCE_MISC_BUFFER_STRUCTURED.0 as u32,
                                                      StructureByteStride: 4, ..Default::default() }, None, Some(&mut b))?;
                let b: ID3D11Buffer = b.ok_or(E_FAIL)?;
                dev.CreateUnorderedAccessView(&b, None, Some(&mut v))?;
                Ok((b, v.ok_or(E_FAIL)?))
            }
        }

        fn cruda(&self, bytes: u32) -> Result<ID3D11UnorderedAccessView> {
            unsafe {
                let (mut b, mut v) = (None, None);
                self.dev.CreateBuffer(&D3D11_BUFFER_DESC { ByteWidth: bytes, BindFlags: D3D11_BIND_UNORDERED_ACCESS.0 as u32,
                                                           MiscFlags: D3D11_RESOURCE_MISC_BUFFER_ALLOW_RAW_VIEWS.0 as u32,
                                                           ..Default::default() }, None, Some(&mut b))?;
                let b: ID3D11Buffer = b.ok_or(E_FAIL)?;
                let d = D3D11_UNORDERED_ACCESS_VIEW_DESC {
                    Format: DXGI_FORMAT_R32_TYPELESS, ViewDimension: D3D11_UAV_DIMENSION_BUFFER,
                    Anonymous: D3D11_UNORDERED_ACCESS_VIEW_DESC_0 {
                        Buffer: D3D11_BUFFER_UAV { FirstElement: 0, NumElements: bytes / 4,
                                                   Flags: D3D11_BUFFER_UAV_FLAG_RAW.0 as u32 } } };
                self.dev.CreateUnorderedAccessView(&b, Some(&d), Some(&mut v))?;
                Ok(v.ok_or(E_FAIL)?)
            }
        }

        fn programa(&self, entrada: PCSTR) -> Result<ID3D11ComputeShader> {
            unsafe {
                // el Windows 7 sin actualizar no trae el 47: enlazado fijo, el programa ni abriría
                let f = ["d3dcompiler_47.dll", "d3dcompiler_46.dll", "d3dcompiler_43.dll"].iter()
                    .find_map(|d| crate::util::funcion(d, c"D3DCompile")).ok_or(E_FAIL)?;
                type F = unsafe extern "system" fn(*const u8, usize, *const u8, *const c_void, *const c_void, PCSTR, PCSTR, u32, u32,
                                                   *mut Option<ID3DBlob>, *mut Option<ID3DBlob>) -> HRESULT;
                let f: F = std::mem::transmute(f);
                let (mut cod, mut err) = (None, None);
                f(CODIGO.as_ptr(), CODIGO.len(), null(), null(), null(), entrada, s!("cs_5_0"), 0, 0, &mut cod, &mut err).ok()?;
                let cod: ID3DBlob = cod.ok_or(E_FAIL)?;
                let mut p = None;
                let b = std::slice::from_raw_parts(cod.GetBufferPointer() as *const u8, cod.GetBufferSize());
                self.dev.CreateComputeShader(b, None, Some(&mut p))?;
                Ok(p.ok_or(E_FAIL)?)
            }
        }

        fn poner(&self, valores: [u32; 4]) {
            unsafe { self.ctx.UpdateSubresource(&self.cte, 0, None, valores.as_ptr() as _, 16, 0) };
        }

        /// Espera a que la tarjeta termine y devuelve los errores acumulados.
        fn esperar(&self) -> Result<u64> {
            unsafe {
                self.ctx.CopyResource(&self.lectura, &self.errores.0);
                let mut m = D3D11_MAPPED_SUBRESOURCE::default();
                self.ctx.Map(&self.lectura, 0, D3D11_MAP_READ, 0, Some(&mut m))?;
                let v = *(m.pData as *const u32);
                self.ctx.Unmap(&self.lectura, 0);
                Ok(v as u64)
            }
        }
    }

    pub fn nucleo(t: &Tarjeta, m: &Marcha) -> Result<()> {
        const GRUPOS: u32 = 8192;
        let g = Gpu::nueva(t)?;
        let buenos = Gpu::estructura(&g.dev, GRUPOS * 64)?;
        let p = g.programa(s!("nucleo"))?;
        unsafe {
            g.ctx.CSSetShader(&p, None);
            g.ctx.CSSetConstantBuffers(0, Some(&[Some(g.cte.clone())]));
            let vistas = [Some(g.errores.1.clone()), Some(buenos.1.clone())];
            g.ctx.CSSetUnorderedAccessViews(0, 2, Some(vistas.as_ptr()), None);
            // Windows reinicia el controlador si un trabajo pasa de 2 s: se busca uno de unos 60 ms
            let mut vueltas = 32;
            loop {
                g.poner([vueltas, 0, 0, 0]);
                let t0 = Instant::now();
                g.ctx.Dispatch(GRUPOS, 1, 1);
                g.esperar()?;
                if t0.elapsed().as_millis() >= 60 || vueltas >= 1 << 20 || !m.sigue() {
                    break;
                }
                vueltas *= 2;
            }
            let mut antes = 0;
            g.poner([vueltas, 1, 0, 0]);
            while m.sigue() {
                for _ in 0..3 {
                    g.ctx.Dispatch(GRUPOS, 1, 1);
                }
                let e = g.esperar()?;
                m.errores.fetch_add(e - antes, Relaxed);
                antes = e;
                m.vueltas.fetch_add(3, Relaxed);
            }
        }
        Ok(())
    }

    pub fn vram(t: &Tarjeta, m: &Marcha) -> Result<()> {
        const BLOQUE: u64 = 256;
        let g = Gpu::nueva(t)?;
        let p = g.programa(s!("vram"))?;
        // las integradas usan la RAM: se prueba 1 GB como mucho; las dedicadas, el 80 % de su memoria
        let meta = if t.mb >= 1024 { t.mb * 8 / 10 } else { 1024.min(memoria_libre_mb() / 3) };
        let mut bloques = Vec::new();
        while (bloques.len() as u64 + 1) * BLOQUE <= meta.max(BLOQUE) {
            match g.cruda((BLOQUE as u32) << 20) {
                Ok(v) => bloques.push(v),
                Err(_) => break,
            }
        }
        if bloques.is_empty() {
            return Err(E_FAIL.into());
        }
        m.mb.fetch_add(bloques.len() as u64 * BLOQUE, Relaxed);
        let mut antes = 0;
        let mut ronda = 0u32;
        unsafe {
            g.ctx.CSSetShader(&p, None);
            g.ctx.CSSetConstantBuffers(0, Some(&[Some(g.cte.clone())]));
            while m.sigue() {
                let semilla = match ronda % 4 { 0 => 0, 1 => !0, 2 => 0xAAAA_AAAA, _ => ronda.wrapping_mul(2_246_822_519) };
                for modo in [0, 1] {
                    g.poner([0, modo, semilla, 0]);
                    for b in &bloques {
                        let vistas = [Some(g.errores.1.clone()), None, Some(b.clone())];
                        g.ctx.CSSetUnorderedAccessViews(0, 3, Some(vistas.as_ptr()), None);
                        g.ctx.Dispatch(256, 256, 1);
                        let e = g.esperar()?;
                        m.errores.fetch_add(e - antes, Relaxed);
                        antes = e;
                        if !m.sigue() {
                            return Ok(());
                        }
                    }
                }
                ronda += 1;
                m.vueltas.fetch_add(1, Relaxed);
            }
            let _ = g.dev.cast::<IDXGIDevice>();
        }
        Ok(())
    }
}

/// Todas las tarjetas de video a la vez. 'memoria': prueba la VRAM en vez del núcleo.
pub fn gpu(m: &Arc<Marcha>, memoria: bool) {
    let v = video::tarjetas();
    if v.is_empty() {
        m.nota("No hay tarjeta de video con controlador instalado".into());
    }
    for t in v {
        lanzar(m, move |m| {
            m.nota(format!("{} ({} MB propios)", t.nombre, crate::util::miles(t.mb)));
            if let Err(e) = if memoria { video::vram(&t, m) } else { video::nucleo(&t, m) } {
                m.errores.fetch_add(1, Relaxed);
                m.nota(format!("{}: la tarjeta o su controlador fallaron ({})", t.nombre, e.code()));
            }
        });
    }
}

#[cfg(test)]
mod pruebas {
    use super::*;

    #[test]
    fn el_calculo_es_repetible() {
        assert_eq!(calcular(5, 10_000), calcular(5, 10_000));
        assert_ne!(calcular(5, 10_000), calcular(6, 10_000));
        assert_eq!(basico(5, 10_000), basico(5, 10_000));
    }

    #[test]
    fn la_tarjeta_calcula_sin_errores() {
        for memoria in [false, true] {
            let m = Arc::new(Marcha::default());
            gpu(&m, memoria);
            std::thread::sleep(std::time::Duration::from_secs(4));
            m.parar.store(true, Relaxed);
            while m.hilos.load(Relaxed) > 0 {
                std::thread::sleep(std::time::Duration::from_millis(50));
            }
            println!("{:?} vueltas {} MB {}", m.notas.lock().unwrap(), m.vueltas.load(Relaxed), m.mb.load(Relaxed));
            assert_eq!(m.errores.load(Relaxed), 0);
        }
    }
}
