//! Informe de hardware del equipo (reemplaza al de AIDA64). Solo hardware: ni usuarios, ni programas, ni claves, ni datos
//! de red del cliente.
//!   informe.exe --salida archivo.html
//! El HTML lleva las mismas marcas que entiende pdf_simple.aida_pdf (<A NAME>, grupos en negrita, campo / valor).
#![windows_subsystem = "windows"]

use propias::util::{ancho, argumento, de_ancho, funcion, miles, Clave};
use propias::{controlador, disco, sensores};
use std::ffi::c_void;
use std::ptr::{null, null_mut};
use windows_sys::core::GUID;
use windows_sys::Win32::Devices::DeviceAndDriverInstallation::*;
use windows_sys::Win32::Foundation::*;
use windows_sys::Win32::Storage::FileSystem::*;
use windows_sys::Win32::System::SystemInformation::*;
use windows_sys::Win32::System::IO::DeviceIoControl;

// ------------------------------------------------------------------------------------------- HTML
#[derive(Default)]
struct Hoja {
    resumen: String,
    cuerpo: String,
}

fn html(t: &str) -> String {
    t.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
}

fn fila(k: &str, v: &str) -> String {
    format!("<TR><TD>&nbsp;<TD>&nbsp;<TD>{}<TD>{}\n", html(k), html(v))
}

impl Hoja {
    fn seccion(&mut self, ancla: &str, titulo: &str) {
        self.cuerpo += &format!("</TABLE><H2><A NAME=\"{ancla}\">{}</A></H2><TABLE>\n", html(titulo));
    }
    fn grupo(&mut self, t: &str) {
        self.cuerpo += &format!("<TR><TD>&nbsp;<TD COLSPAN=3><B>{}:</B>\n", html(t));
    }
    fn dato(&mut self, k: &str, v: impl AsRef<str>) {
        if !v.as_ref().trim().is_empty() {
            self.cuerpo += &fila(k, v.as_ref().trim());
        }
    }
    fn tabla(&mut self, celdas: &[String]) {
        let c: Vec<String> = celdas.iter().map(|c| format!("<TD>{}", html(if c.is_empty() { "-" } else { c }))).collect();
        self.cuerpo += &format!("<TR>{}\n", c.concat());
    }
    fn resumen(&mut self, k: &str, v: impl AsRef<str>) {
        if !v.as_ref().trim().is_empty() {
            self.resumen += &fila(k, v.as_ref().trim());
        }
    }
}

// ------------------------------------------------------------------------------------------- SMBIOS
struct Tabla {
    tipo: u8,
    b: Vec<u8>,
    textos: Vec<String>,
}

impl Tabla {
    fn n(&self, i: usize, largo: usize) -> u64 {
        if i + largo > self.b.len() { 0 } else { (0..largo).fold(0, |a, k| a | (self.b[i + k] as u64) << (8 * k)) }
    }
    /// Texto del campo; los rellenos típicos de fábrica no se muestran.
    fn t(&self, i: usize) -> String {
        let k = self.n(i, 1) as usize;
        let t = if k == 0 { "" } else { self.textos.get(k - 1).map_or("", |t| t.trim()) };
        let m = t.to_lowercase();
        if ["to be filled", "default string", "not specified", "system serial", "o.e.m", "unknown", "system product name",
            "system manufacturer", "none", "0123456789", "undefined", "not available", "empty"].iter().any(|x| m.starts_with(x)) {
            return String::new();
        }
        t.to_string()
    }
}

fn smbios() -> (String, Vec<Tabla>) {
    let (mut v, mut version) = (Vec::new(), String::new());
    unsafe {
        let firma = u32::from_be_bytes(*b"RSMB");
        let n = GetSystemFirmwareTable(firma, 0, null_mut(), 0);
        let mut b = vec![0u8; n as usize];
        if n < 8 || GetSystemFirmwareTable(firma, 0, b.as_mut_ptr(), n) != n {
            return (version, v);
        }
        version = format!("{}.{}", b[1], b[2]);
        let mut i = 8;
        while i + 4 <= b.len() {
            let largo = b[i + 1] as usize;
            if largo < 4 || i + largo > b.len() || b[i] == 127 {
                break;
            }
            let (mut j, mut textos) = (i + largo, Vec::new());
            while j < b.len() && b[j] != 0 {
                let f = b[j..].iter().position(|&c| c == 0).map_or(b.len(), |k| j + k);
                textos.push(String::from_utf8_lossy(&b[j..f]).into_owned());
                j = f + 1;
            }
            v.push(Tabla { tipo: b[i], b: b[i..i + largo].to_vec(), textos: textos.clone() });
            i = j + if textos.is_empty() { 2 } else { 1 };
        }
    }
    (version, v)
}

fn gb(mb: u64) -> String {
    if mb >= 1024 { format!("{} GB", (mb as f64 / 1024.0 * 10.0).round() / 10.0) } else { format!("{mb} MB") }
}

// ------------------------------------------------------------------------------------------- dispositivos presentes
struct Aparato {
    clase: String,
    nombre: String,
    fabricante: String,
    id: String,
    /// subclave del controlador: {clase}\0001
    driver: String,
    problema: u32,
}

fn aparatos() -> Vec<Aparato> {
    let mut v = Vec::new();
    unsafe {
        let s = SetupDiGetClassDevsW(null(), null(), null_mut(), DIGCF_PRESENT | DIGCF_ALLCLASSES);
        for i in 0.. {
            let mut d: SP_DEVINFO_DATA = std::mem::zeroed();
            d.cbSize = std::mem::size_of::<SP_DEVINFO_DATA>() as u32;
            if SetupDiEnumDeviceInfo(s, i, &mut d) == 0 {
                break;
            }
            let texto = |p: SETUP_DI_REGISTRY_PROPERTY| {
                let mut b = [0u16; 512];
                if SetupDiGetDeviceRegistryPropertyW(s, &d, p, null_mut(), b.as_mut_ptr() as *mut u8, 1022, null_mut()) == 0 {
                    return String::new();
                }
                de_ancho(&b)
            };
            let mut id = [0u16; 400];
            SetupDiGetDeviceInstanceIdW(s, &d, id.as_mut_ptr(), 400, null_mut());
            let (mut estado, mut problema) = (0, 0);
            CM_Get_DevNode_Status(&mut estado, &mut problema, d.DevInst, 0);
            let nombre = Some(texto(SPDRP_FRIENDLYNAME)).filter(|t| !t.is_empty()).unwrap_or_else(|| texto(SPDRP_DEVICEDESC));
            v.push(Aparato { clase: texto(SPDRP_CLASS), nombre, fabricante: texto(SPDRP_MFG), id: de_ancho(&id),
                             driver: texto(SPDRP_DRIVER), problema });
        }
        SetupDiDestroyDeviceInfoList(s);
    }
    v
}

impl Aparato {
    fn clave(&self) -> Option<Clave> {
        Clave::abrir(&format!("SYSTEM\\CurrentControlSet\\Control\\Class\\{}", self.driver)).filter(|_| !self.driver.is_empty())
    }
}

/// EDID del monitor: (modelo, año, pulgadas, resolución)
fn edid(id: &str) -> Option<(String, u32, f32, String)> {
    let (_, e) = Clave::abrir(&format!("SYSTEM\\CurrentControlSet\\Enum\\{id}\\Device Parameters"))?.bytes("EDID")?;
    if e.len() < 128 {
        return None;
    }
    let m = u16::from_be_bytes([e[8], e[9]]);
    let marca: String = [m >> 10 & 31, m >> 5 & 31, m & 31].iter().map(|c| (b'@' + *c as u8) as char).collect();
    let mut nombre = String::new();
    for k in [54, 72, 90, 108] {
        if e[k..k + 3] == [0, 0, 0] && matches!(e[k + 3], 0xFC | 0xFE) && (nombre.is_empty() || e[k + 3] == 0xFC) {
            nombre = String::from_utf8_lossy(&e[k + 5..k + 18]).trim().to_string();
        }
    }
    let diag = ((e[21] as f32).powi(2) + (e[22] as f32).powi(2)).sqrt() / 2.54;
    let (rx, ry) = (e[56] as u32 | (e[58] as u32 & 0xF0) << 4, e[59] as u32 | (e[61] as u32 & 0xF0) << 4);
    Some((format!("{marca} {nombre}"), 1990 + e[17] as u32, diag, format!("{rx} x {ry}")))
}

// ------------------------------------------------------------------------------------------- batería
struct Bateria {
    diseno: u32,
    llena: u32,
    ciclos: u32,
    quimica: String,
    nombre: String,
    fabricante: String,
}

fn baterias() -> Vec<Bateria> {
    const CLASE: GUID = GUID { data1: 0x72631e54, data2: 0x78a4, data3: 0x11d0, data4: [0xbc, 0xf7, 0, 0xaa, 0, 0xb7, 0xb3, 0x2a] };
    let mut v = Vec::new();
    unsafe {
        let s = SetupDiGetClassDevsW(&CLASE, null(), null_mut(), DIGCF_PRESENT | DIGCF_DEVICEINTERFACE);
        for i in 0..8 {
            let mut d: SP_DEVICE_INTERFACE_DATA = std::mem::zeroed();
            d.cbSize = std::mem::size_of::<SP_DEVICE_INTERFACE_DATA>() as u32;
            if SetupDiEnumDeviceInterfaces(s, null(), &CLASE, i, &mut d) == 0 {
                break;
            }
            let mut b = [0u32; 300]; // SP_DEVICE_INTERFACE_DETAIL_DATA_W: cbSize = 8 en 64 bits, 6 en 32, y la ruta en +4
            b[0] = if cfg!(target_pointer_width = "32") { 6 } else { 8 };
            if SetupDiGetDeviceInterfaceDetailW(s, &d, b.as_mut_ptr() as *mut _, 1200, null_mut(), null_mut()) == 0 {
                continue;
            }
            let h = CreateFileW((b.as_ptr() as *const u16).add(2), GENERIC_READ | GENERIC_WRITE,
                                FILE_SHARE_READ | FILE_SHARE_WRITE, null(), OPEN_EXISTING, 0, null_mut());
            if h == INVALID_HANDLE_VALUE {
                continue;
            }
            let pedir = |codigo: u32, e: &[u32], s: &mut [u8]| {
                let mut n = 0u32;
                let r = DeviceIoControl(h, codigo, e.as_ptr() as *const c_void, (e.len() * 4) as u32,
                                        s.as_mut_ptr() as *mut c_void, s.len() as u32, &mut n, null_mut());
                (r != 0).then_some(n as usize)
            };
            let mut t = [0u8; 4];
            if pedir(0x294040, &[0], &mut t).is_some() && t != [0; 4] {
                let tag = u32::from_le_bytes(t);
                let mut info = [0u8; 36];
                if pedir(0x294044, &[tag, 0, 0], &mut info).is_some() {
                    let n = |i: usize| u32::from_le_bytes(info[i..i + 4].try_into().unwrap());
                    let texto = |nivel: u32| {
                        let mut s = [0u8; 256];
                        let k = pedir(0x294044, &[tag, nivel, 0], &mut s).unwrap_or(0);
                        let w: Vec<u16> = s[..k].chunks_exact(2).map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
                        de_ancho(&w).trim().to_string()
                    };
                    // si informa en unidades relativas (bit 30) los mWh no significan nada
                    if n(0) >> 30 & 1 == 0 {
                        v.push(Bateria { diseno: n(12), llena: n(16), ciclos: n(32),
                                         quimica: String::from_utf8_lossy(&info[8..12]).trim_matches('\0').to_string(),
                                         nombre: texto(4), fabricante: texto(6) });
                    }
                }
            }
            CloseHandle(h);
        }
        SetupDiDestroyDeviceInfoList(s);
    }
    v
}

fn windows() -> String {
    let Some(k) = Clave::abrir("SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion") else { return String::new() };
    let comp = k.texto("CurrentBuildNumber").unwrap_or_default();
    let mut nombre = k.texto("ProductName").unwrap_or_default();
    if comp.parse::<u32>().unwrap_or(0) >= 22000 {
        nombre = nombre.replace("Windows 10", "Windows 11"); // Windows 11 sigue diciendo 10 en ese campo
    }
    format!("{nombre} {} (compilación {comp}.{})", k.texto("DisplayVersion").unwrap_or_default(), k.numero("UBR").unwrap_or(0))
}

fn main() {
    let Some(salida) = argumento("--salida") else { return };
    let mut h = Hoja::default();
    let (version, tablas) = smbios();
    let de = |t: u8| tablas.iter().filter(move |x| x.tipo == t);
    let equipos = aparatos();
    let clase = |c: &'static str| equipos.iter().filter(move |a| a.clase.eq_ignore_ascii_case(c));

    // equipo
    h.seccion("dmi", "Equipo");
    if let Some(s) = de(1).next() {
        h.grupo("Sistema");
        for (k, i) in [("Fabricante", 4), ("Modelo", 5), ("Versión", 6), ("Serie", 7), ("SKU", 0x19), ("Familia", 0x1A)] {
            h.dato(k, s.t(i));
        }
        h.resumen("Fabricante", s.t(4));
        // Lenovo guarda el nombre comercial en 'versión'
        h.resumen("Modelo", if s.t(4).to_uppercase().contains("LENOVO") { format!("{} {}", s.t(6), s.t(5)) } else { s.t(5) });
        h.resumen("Serie", s.t(7));
    }
    if let Some(s) = de(3).next() {
        h.grupo("Chasis");
        let tipo = match s.n(5, 1) & 0x7F { 3 | 4 | 5 | 6 | 7 => "Escritorio", 8 | 9 | 10 | 14 => "Portátil", 13 => "Todo en uno",
                                            30 => "Tableta", 31 => "Convertible", 32 => "Desmontable", 35 | 36 => "Mini PC", _ => "" };
        h.dato("Tipo", tipo);
        h.dato("Serie del chasis", s.t(7));
    }
    h.resumen("Sistema operativo", windows());

    // procesador
    h.seccion("cpu", "Procesador");
    let nombre = controlador::nombre_cpu();
    h.dato("Modelo", &nombre);
    h.resumen("Procesador", &nombre);
    for s in de(4) {
        let amplio = |corto: usize, largo: usize| if s.n(corto, 1) == 0xFF { s.n(largo, 2) } else { s.n(corto, 1) };
        h.dato("Zócalo", s.t(4));
        h.dato("Núcleos", amplio(0x23, 0x2A).to_string());
        h.dato("Hilos", amplio(0x25, 0x2E).to_string());
        h.dato("Velocidad máxima según la BIOS", format!("{} MHz", s.n(0x14, 2)));
    }
    for s in de(7) {
        // bit 15: el tamaño va en bloques de 64 KB; 0xFFFF: está en el campo de 32 bits
        let kb = match s.n(7, 2) {
            0xFFFF => (s.n(0x13, 4) & 0x7FFF_FFFF) * if s.n(0x13, 4) >> 31 == 1 { 64 } else { 1 },
            t if t >> 15 == 1 => (t & 0x7FFF) * 64,
            t => t,
        };
        if kb > 0 {
            h.dato(&format!("Caché nivel {}", (s.n(5, 2) & 7) + 1), format!("{} KB", miles(kb)));
        }
    }

    // placa y BIOS
    h.seccion("motherboard", "Placa base");
    if let Some(s) = de(2).next() {
        for (k, i) in [("Fabricante", 4), ("Modelo", 5), ("Versión", 6), ("Serie", 7)] {
            h.dato(k, s.t(i));
        }
        h.resumen("Placa base", format!("{} {}", s.t(4), s.t(5)));
    }
    for a in clase("System").filter(|a| ["LPC", "Chipset", "eSPI"].iter().any(|x| a.nombre.contains(x))).take(4) {
        h.dato("Chipset", &a.nombre);
    }
    h.seccion("bios", "BIOS");
    if let Some(s) = de(0).next() {
        for (k, i) in [("Fabricante", 4), ("Versión", 5), ("Fecha", 8)] {
            h.dato(k, s.t(i));
        }
        if s.n(0x16, 1) != 0xFF && s.n(0x16, 1) + s.n(0x17, 1) > 0 {
            h.dato("Firmware del controlador (EC)", format!("{}.{}", s.n(0x16, 1), s.n(0x17, 1)));
        }
        h.resumen("BIOS", format!("{} {} ({})", s.t(4), s.t(5), s.t(8)));
    }
    let modo = unsafe {
        let mut t = 0i32;
        if let Some(f) = funcion("kernel32.dll", c"GetFirmwareType") { // desde Windows 8
            let f: unsafe extern "system" fn(*mut i32) -> i32 = std::mem::transmute(f);
            f(&mut t);
        }
        t
    };
    h.dato("Modo de arranque", match modo { 1 => "Legacy (BIOS)", 2 => "UEFI", _ => "" });
    if let Some(k) = Clave::abrir("SYSTEM\\CurrentControlSet\\Control\\SecureBoot\\State") {
        h.dato("Arranque seguro", if k.numero("UEFISecureBootEnabled") == Some(1) { "Activado" } else { "Desactivado" });
    }
    h.dato("Versión de SMBIOS", version);

    // memoria
    h.seccion("memory", "Memoria RAM");
    let mut instalada = 0u64;
    unsafe { GetPhysicallyInstalledSystemMemory(&mut instalada) };
    let modulos: Vec<&Tabla> = de(17).filter(|s| s.n(0x0C, 2) != 0 && s.n(0x0C, 2) != 0xFFFF).collect();
    let total = de(17).count();
    h.dato("Memoria instalada", gb(instalada / 1024));
    h.dato("Ranuras", format!("{} ocupadas de {total}", modulos.len()));
    h.resumen("Memoria total", format!("{} ({} de {total} ranuras)", gb(instalada / 1024), modulos.len()));
    if let Some(s) = de(16).find(|s| s.n(5, 1) == 3) {
        let kb = if s.n(7, 4) == 0x8000_0000 { s.n(0x0F, 8) >> 10 } else { s.n(7, 4) };
        h.dato("Máximo según la BIOS", gb(kb >> 10));
    }
    for s in &modulos {
        let mb = match s.n(0x0C, 2) { 0x7FFF => s.n(0x1C, 4) & 0x7FFF_FFFF, t if t >> 15 == 1 => (t & 0x7FFF) / 1024, t => t };
        let tipo = match s.n(0x12, 1) { 0x18 => "DDR3", 0x1A => "DDR4", 0x1B => "LPDDR", 0x1C => "LPDDR2", 0x1D => "LPDDR3",
                                        0x1E => "LPDDR4", 0x22 => "DDR5", 0x23 => "LPDDR5", 0x13 => "DDR2", _ => "RAM" };
        let forma = match s.n(0x0E, 1) { 9 => "DIMM", 0x0D => "SODIMM", 0x0B => "soldada", _ => "" };
        let ranura = Some(s.t(0x10)).filter(|t| !t.is_empty()).unwrap_or("Módulo".into());
        h.grupo(&ranura);
        h.dato("Tamaño", gb(mb));
        h.dato("Tipo", format!("{tipo} {forma}"));
        h.dato("Velocidad", if s.n(0x15, 2) > 0 { format!("{} MT/s", s.n(0x15, 2)) } else { String::new() });
        h.dato("Trabajando a", if s.n(0x20, 2) > 0 { format!("{} MT/s", s.n(0x20, 2)) } else { String::new() });
        h.dato("Fabricante", s.t(0x17));
        h.dato("Número de parte", s.t(0x1A));
        h.dato("Serie", s.t(0x18));
        h.resumen("Módulo de memoria", format!("{ranura}: {} {tipo} {} MT/s {} {}", gb(mb), s.n(0x15, 2), s.t(0x17), s.t(0x1A)));
    }

    // batería
    h.seccion("power management", "Batería");
    let lista = baterias();
    if lista.is_empty() {
        h.dato("Batería", "No tiene o no responde");
    }
    for (i, b) in lista.iter().enumerate() {
        h.grupo(&format!("Batería {}", i + 1));
        h.dato("Modelo", format!("{} {}", b.fabricante, b.nombre));
        h.dato("Química", &b.quimica);
        h.dato("Capacidad de diseño", format!("{} mWh", miles(b.diseno as u64)));
        h.dato("Capacidad a carga completa", format!("{} mWh", miles(b.llena as u64)));
        if b.diseno > 0 {
            let salud = (b.llena as f64 / b.diseno as f64 * 100.0).min(100.0);
            h.dato("Salud", format!("{salud:.0} %"));
            h.resumen("Batería", format!("{} mWh de {} mWh: {salud:.0} % de salud", miles(b.llena as u64), miles(b.diseno as u64)));
        }
        h.dato("Ciclos", if b.ciclos > 0 { b.ciclos.to_string() } else { String::new() });
    }

    // video y pantalla
    h.seccion("windows video", "Tarjeta de video");
    let temps = sensores::gpus();
    for a in clase("Display") {
        h.grupo(&a.nombre);
        h.dato("Fabricante", &a.fabricante);
        if let Some(k) = a.clave() {
            let mem = k.numero("HardwareInformation.qwMemorySize").or(k.numero("HardwareInformation.MemorySize"));
            h.dato("Memoria de video", mem.filter(|m| *m > 0).map_or(String::new(), |m| gb(m >> 20)));
            h.dato("Controlador", format!("{} ({})", k.texto("DriverVersion").unwrap_or_default(), k.texto("DriverDate").unwrap_or_default()));
        }
        if let Some(t) = temps.iter().find(|g| g.nombre == a.nombre).and_then(|g| g.temperatura) {
            h.dato("Temperatura", format!("{t:.0} °C"));
        }
        h.dato("Identificador", a.id.split('\\').nth(1).unwrap_or(""));
        h.resumen("Video", &a.nombre);
    }
    h.seccion("monitor", "Pantalla");
    for a in clase("Monitor") {
        if let Some((modelo, ano, pulg, res)) = edid(&a.id) {
            h.grupo(&modelo);
            h.dato("Tamaño", if pulg > 1.0 { format!("{pulg:.1} pulgadas") } else { String::new() });
            h.dato("Resolución nativa", &res);
            h.dato("Año de fabricación", ano.to_string());
            h.resumen("Monitor", format!("{modelo}, {pulg:.1}\", {res}"));
        }
    }

    // discos
    let discos = disco::listar();
    h.seccion("physical drives", "Discos");
    for d in &discos {
        h.grupo(&d.modelo);
        h.dato("Tipo", format!("{} {}", d.tipo(), d.bus));
        h.dato("Tamaño", format!("{} GB", miles(d.gb())));
        h.dato("Serie", &d.serie);
        h.dato("Firmware", &d.firmware);
        h.dato("Unidades", &d.unidades);
        h.dato("Estado", format!("{}{}", d.salud.texto(), d.vida.map_or(String::new(), |v| format!(", {v} % de vida"))));
        h.dato("Motivos", d.motivos.join("; "));
        h.dato("Horas de uso", d.horas.map_or(String::new(), miles));
        h.dato("Encendidos", d.encendidos.map_or(String::new(), miles));
        h.dato("Temperatura", d.temperatura.map_or(String::new(), |t| format!("{t} °C")));
        h.dato("Total escrito", d.escrito_gb.map_or(String::new(), |t| format!("{} GB", miles(t))));
        if d.bus != "USB" {
            h.resumen("Disco", format!("{} {} ({} GB)", d.tipo(), d.modelo, miles(d.gb())));
            h.resumen("Salud SMART", format!("{}: {}", d.modelo, d.salud.texto()));
        }
    }
    h.seccion("logical drives", "Particiones");
    for i in 0..26u8 {
        let r = format!("{}:\\", (b'A' + i) as char);
        unsafe {
            // solo las de los discos: Google Drive y otras nubes también aparecen como si fueran discos
            if !discos.iter().any(|d| d.unidades.contains(&r[..2])) {
                continue;
            }
            let (mut libre, mut total) = (0u64, 0u64);
            let mut fs = [0u16; 32];
            GetDiskFreeSpaceExW(ancho(&r).as_ptr(), null_mut(), &mut total, &mut libre);
            GetVolumeInformationW(ancho(&r).as_ptr(), null_mut(), 0, null_mut(), null_mut(), null_mut(), fs.as_mut_ptr(), 32);
            if total > 0 {
                h.dato(&r[..2], format!("{} GB en total, {} GB libres, {}", miles(total / 1_000_000_000),
                                        miles(libre / 1_000_000_000), de_ancho(&fs)));
            }
        }
    }
    h.seccion("smart", "Detalle SMART de los discos");
    for d in discos.iter().filter(|d| !d.atributos.is_empty()) {
        h.grupo(&d.modelo);
        h.tabla(&["ID", "Atributo", "Valor", "Peor", "Umbral", "Dato"].map(String::from));
        for a in &d.atributos {
            let n = |v: Option<u8>| v.map_or(String::new(), |x| x.to_string());
            h.tabla(&[format!("{:02X}", a.id), a.nombre.clone(), n(a.valor), n(a.peor), n(a.umbral), a.dato.clone()]);
        }
    }

    // temperaturas (la del procesador solo si el programa de temperaturas ya tiene puesto el controlador)
    h.seccion("sensor", "Temperaturas al hacer el informe");
    if let Ok(l) = controlador::Lectura::abrir() {
        for (n, t) in l.leer().temperaturas {
            h.dato(&n, format!("{t:.0} °C"));
        }
    }
    for g in temps.iter().filter(|g| g.temperatura.is_some()) {
        h.dato(&g.nombre, format!("{:.0} °C", g.temperatura.unwrap()));
    }
    for d in discos.iter().filter(|d| d.temperatura.is_some()) {
        h.dato(&d.modelo, format!("{} °C", d.temperatura.unwrap()));
    }

    // red, audio, USB, entrada
    h.seccion("pci / pnp network", "Red");
    for a in clase("Net").filter(|a| ["PCI\\", "USB\\", "PCMCIA\\"].iter().any(|p| a.id.starts_with(p))) {
        h.dato("Adaptador", &a.nombre);
        h.resumen("Red", &a.nombre);
    }
    for a in clase("Bluetooth").filter(|a| a.id.starts_with("USB\\") || a.id.starts_with("PCI\\")) {
        h.dato("Bluetooth", &a.nombre);
    }
    h.seccion("windows audio", "Audio");
    for a in clase("MEDIA").filter(|a| !["ROOT\\", "SW"].iter().any(|p| a.id.starts_with(p))) {
        h.dato("Dispositivo", &a.nombre);
        h.resumen("Audio", &a.nombre);
    }
    h.seccion("input", "Teclado, mouse, cámara y otros");
    for (c, t) in [("Keyboard", "Teclado"), ("Mouse", "Mouse o touchpad"), ("Camera", "Cámara"), ("Image", "Cámara"),
                   ("Biometric", "Lector de huella"), ("CDROM", "Unidad óptica"), ("SmartCardReader", "Lector de tarjetas")] {
        for a in clase(c) {
            h.dato(t, &a.nombre);
            if c == "CDROM" {
                h.resumen("Unidad óptica", &a.nombre);
            }
        }
    }
    h.seccion("usb devices", "Dispositivos USB");
    for a in equipos.iter().filter(|a| a.id.starts_with("USB\\VID_") && !a.id.contains("&MI_")) {
        h.dato(a.id.split('\\').nth(1).unwrap_or("USB"), &a.nombre);
    }
    // 45: desconectado; 22: desactivado a propósito
    let malos: Vec<&Aparato> = equipos.iter().filter(|a| a.problema != 0 && a.problema != 45).collect();
    h.seccion("problemas", "Dispositivos con problemas de controlador");
    if malos.is_empty() {
        h.dato("Resultado", "Ninguno");
    }
    for a in malos {
        let n = if a.nombre.is_empty() { a.id.split('\\').nth(1).unwrap_or("Desconocido") } else { &a.nombre };
        h.dato(n, if a.problema == 22 { "Desactivado".to_string() } else { format!("Código {}", a.problema) });
    }

    let t = format!("<!DOCTYPE html>\n<HTML lang=\"es\"><HEAD><META charset=\"utf-8\"><TITLE>Informe del equipo</TITLE><STYLE>\
body{{font:14px 'Segoe UI',sans-serif;max-width:980px;margin:24px auto;padding:0 16px;color:#1c1f23}}\
h1{{color:#0b5ed7}}h2{{background:#0b5ed7;color:#fff;padding:6px 12px;border-radius:6px;font-size:16px;margin:22px 0 6px}}\
table{{border-collapse:collapse;width:100%}}td{{padding:3px 8px;border-bottom:1px solid #e8eaed;vertical-align:top}}\
td:empty{{display:none}}b{{color:#0b5ed7}}</STYLE></HEAD><BODY><H1>Informe del equipo</H1>\n\
<H2><A NAME=\"summary\">Resumen</A></H2><TABLE>\n{}{}</TABLE></BODY></HTML>", h.resumen, h.cuerpo);
    let tmp = format!("{salida}.parte");
    if std::fs::write(&tmp, t).is_ok() {
        let _ = std::fs::rename(tmp, salida);
    }
}
