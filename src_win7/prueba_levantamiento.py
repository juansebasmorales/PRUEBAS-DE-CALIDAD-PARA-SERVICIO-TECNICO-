"""Pruebas del levantamiento, con una página simulada:  py -m unittest prueba_levantamiento  (desde src)."""

import copy
import csv
import io
import json
import os
import ssl
import tempfile
import threading
import unittest
import warnings
from http.server import BaseHTTPRequestHandler, HTTPServer


def _od(i, numero, levantados=0):     # como la manda la página de verdad
    return {"id": i, "orden": numero, "lista": [], "equipo": {"tipo": "", "marca": "", "serie": "", "modelo": ""},
            "cliente": "Demo", "estado": "dom_atencion", "estado_nombre": "Domicilio en atención", "domicilio": True,
            "levantados": levantados, "tipo_orden": "OD"}


ORDENES = [_od("o12", "OD-0012", 3), _od("o13", "OD-0013"),
           {"id": "s14", "orden": "OS-0014", "lista": [{"id": "p01"}], "cliente": "Otro", "estado": "abierta", "tipo_orden": "OS"}]
EQUIPO_1 = {**_od("o12e1", "OD-0012 · equipo 1"), "lista": [{"id": "p01"}]}
CLIENTE = {"o12": "c1", "o13": "c1"}


class Pagina(BaseHTTPRequestHandler):
    """Cumple el contrato propuesto: listar y buscar (los de siempre), poliza_equipo, PUT del archivo y poliza_confirmar."""
    equipos, envios, archivos, cortar, rechazados = {}, {}, {}, False, []
    con_reporte, reportes = True, []
    conocido = {"fecha": "2026-12-28 09:00:00", "tecnico": "Compañero", "tiene": ["ficha"], "revision": {"pantalla": "Bien"},
                "ficha": {"codigo": "INV-7", "area": "Ventas", "estado_fisico": "Regular", "tipo": "Portátil"}}

    def log_message(self, *a):
        pass

    def _json(self, codigo, d):
        b = json.dumps(d).encode()
        self.send_response(codigo)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_PUT(self):
        Pagina.archivos[self.path[1:]] = self.rfile.read(int(self.headers["Content-Length"]))
        self._json(200, {})

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if d["clave"] != "tp_prueba":
            return self._json(401, {"ok": False, "motivo": "clave"})
        if d["accion"] in ("listar", "buscar"):
            if Pagina.cortar:
                return self._json(503, {"ok": False, "motivo": "caída"})
            q = d.get("texto") or d.get("orden") or ""
            return self._json(200, {"ok": True, "ordenes": [
                o for o in ORDENES + ([] if d.get("programa") == "LEVANTAMIENTO" else [EQUIPO_1])
                if q.lstrip("ODS-0") in o["orden"]]})
        if d["accion"] == "poliza_clientes":
            return self._json(200, {"ok": True, "clientes": [{"id": "c1", "nombre": "Empresa Demo S.A.S.", "poliza": None, "equipos": 5}]})
        if d["accion"] == "poliza_equipo":
            if Pagina.cortar:
                return self._json(503, {"ok": False, "motivo": "caída"})
            if d.get("orden_id") == "s14":
                return self._json(409, {"ok": False, "motivo": "Esta orden no es de levantamiento"})
            e = d["equipo"]
            k = (CLIENTE[d["orden_id"]] if "orden_id" in d else d["cliente_id"], e["serie"] or e["huella"] or d["ficha"]["codigo"])
            r = "actualizado" if k in Pagina.equipos else "creado"
            Pagina.equipos[k] = d
            Pagina.envios[d["envio_id"]] = [a["tam"] for a in d["archivos"]]
            url = f"http://127.0.0.1:{self.server.server_port}/{d['envio_id']}"
            faltan = {str(i): f"{url}-{i}" for i in range(len(d["archivos"])) if f"{d['envio_id']}-{i}" not in Pagina.archivos}
            return self._json(200, {"ok": True, "equipo_id": "e" + k[1], "resultado": r, "subir": faltan})
        if d["accion"] == "poliza_buscar":
            return self._json(200, {"ok": True, "equipo": Pagina.conocido if d["serie"] == "PFDEMO01" else None})
        if d["accion"] == "poliza_reporte" and Pagina.con_reporte:
            Pagina.reportes.append(d)
            Pagina.envios[d["envio_id"]] = [a["tam"] for a in d["archivos"]]
            url = f"http://127.0.0.1:{self.server.server_port}/{d['envio_id']}"
            return self._json(200, {"ok": True, "subir": {str(i): f"{url}-{i}" for i in range(len(d["archivos"]))}})
        if d["accion"] == "poliza_confirmar":
            falta = [i for i, tam in enumerate(Pagina.envios[d["envio_id"]])
                     if len(Pagina.archivos.get(f"{d['envio_id']}-{i}", b"")) != tam]
            return self._json(200, {"ok": True, "pendientes": falta, "rechazados": Pagina.rechazados})
        return self._json(400, {"ok": False, "motivo": "Acción desconocida"})


servidor = HTTPServer(("127.0.0.1", 0), Pagina)
threading.Thread(target=servidor.serve_forever, daemon=True).start()
os.environ["PRUEBAS_API_URL"] = f"http://127.0.0.1:{servidor.server_port}/api"

import antiguo  # noqa: E402
import detectar  # noqa: E402
import inventario as inv  # noqa: E402
import pagina  # noqa: E402
import programas  # noqa: E402

pagina.API = os.environ["PRUEBAS_API_URL"]

EQUIPO = {
    "marca": "LENOVO", "modelo": "ThinkPad L14", "serie": "PFDEMO01", "huella": "a" * 32, "tipo": "Portátil",
    "nombre_red": "PC-01", "en_dominio": False, "placa": "LENOVO 20X", "bios": "R1", "procesador": "Core i5",
    "ram": {"gb": 16, "modulos": 1, "ranuras": 2, "detalle": "16 GB DDR4"}, "video": ["Intel"],
    "discos": [{"modelo": "SSD X", "gb": 512, "tipo": "SSD", "bus": "NVMe", "unidades": "C:", "salud": "Bueno", "vida": 95,
                "horas": 10, "temperatura": 40, "motivos": []}],
    "disco_sistema": {"gb": 476, "libre_gb": 200}, "bateria": {"salud": 90},
    "windows": {"nombre": "Windows 11 Pro", "version": "25H2", "compilacion": 26200, "edicion": "Professional",
                "servidor": False, "activado": True, "licencia": "Activado", "instalado": "", "ultima_actualizacion": ""},
    "office": {"resultado": "OK", "texto": "Office activado"},
    "seguridad": {"antivirus": [{"nombre": "Defender", "activo": True}], "tpm": "2.0", "cifrado": "No"},
    "red": {"cable": [], "wifi": ["Wi-Fi"]}, "monitores": [], "impresoras": [], "controladores_error": [],
}


def equipo(**cambios):
    e = copy.deepcopy(EQUIPO)
    for k, v in cambios.items():
        e[k] = {**e.get(k, {}), **v} if isinstance(v, dict) else v
    return e


class Calificar(unittest.TestCase):
    def niveles(self, **k):
        return inv.evaluar(equipo(**k), {})

    def test_bueno(self):
        self.assertEqual(self.niveles(), ("Bueno", []))

    def test_disco_malo_es_critico(self):
        d = {**EQUIPO["discos"][0], "salud": "Malo"}
        self.assertEqual(self.niveles(discos=[d])[0], "Crítico")

    def test_sugerencias_no_bajan_la_calificacion(self):
        d = {**EQUIPO["discos"][0], "tipo": "HDD", "vida": None}
        estado, h = self.niveles(discos=[d], ram={"gb": 4})
        self.assertEqual((estado, len(h)), ("Bueno", 2))

    def test_windows_10_pero_no_ltsc(self):
        self.assertEqual(self.niveles(windows={"compilacion": 19045})[0], "Requiere atención")
        for ed in ("EnterpriseS", "IoTEnterpriseS"):
            self.assertEqual(self.niveles(windows={"compilacion": 19044, "edicion": ed})[0], "Bueno")

    def test_bateria_disco_lleno_y_revision(self):
        self.assertEqual(self.niveles(bateria={"salud": 40})[0], "Requiere atención")
        self.assertEqual(self.niveles(disco_sistema={"libre_gb": 20})[0], "Requiere atención")
        self.assertEqual(inv.evaluar(equipo(), {"teclado": "Falla"})[0], "Requiere atención")

    def test_temperaturas(self):
        self.assertEqual(self.niveles(temperaturas={"cpu": 60, "gpu": 50, "frenado": False})[0], "Bueno")
        for t in ({"cpu": 82, "uso": 10}, {"gpu": 80, "uso": 10}, {"cpu": 95, "uso": 100}, {"frenado": True}):
            self.assertEqual(self.niveles(temperaturas=t)[0], "Requiere atención", t)
        for t in ({"cpu": 82, "uso": 90}, {"cpu": 82, "uso": None}, {"cpu": None, "gpu": None, "uso": 0}):
            self.assertEqual(self.niveles(temperaturas=t)[0], "Bueno", t)
        self.assertEqual(self.niveles(discos=[{**EQUIPO["discos"][0], "temperatura": 72}])[0], "Requiere atención")
        d = {"frenado": False, "uso": 7, "notas": [], "sensores": [
            {"clase": "cpu", "min": 48.4, "max": 90}, {"clase": "cpu", "min": 45, "max": 50}, {"clase": "disco", "min": 40}]}
        self.assertEqual(inv.detectar.resumen_temperaturas(d), {"cpu": 48, "gpu": None, "uso": 7, "frenado": False, "nota": ""})
        self.assertEqual(inv.texto_temperaturas(equipo(temperaturas={"cpu": 48, "uso": 7})), "Procesador 48 °C (procesador al 7 % de uso)")
        self.assertEqual((inv.texto_temperaturas(equipo()), inv.texto_temperaturas(equipo(temperaturas={"cpu": None}))), ("", "Sin dato"))

    def test_antivirus(self):
        self.assertTrue(inv.antivirus_activo(397568))     # 0x61100: Defender encendido
        self.assertFalse(inv.antivirus_activo(393472))    # 0x60100: apagado


def instalado(*nombres, **mas):
    return programas.ordenar({"programas": [{"nombre": n, "version": "1", "editor": "X", "fecha": "20260102"} for n in nombres],
                              "cortafuegos": 1, **mas})


class Programas(unittest.TestCase):
    def test_ordena_sin_repetidos_ni_parches(self):
        s = instalado("VLC", "VLC", "Microsoft Visual C++ 2013 Redistributable", "Update for X (KB123456)")
        self.assertEqual([(p["nombre"], p["componente"]) for p in s["programas"]],
                         [("VLC", False), ("Microsoft Visual C++ 2013 Redistributable", True)])
        self.assertEqual(s["programas"][0]["fecha"], "2026-01-02")

    def test_cuales_necesitan_licencia(self):
        s = instalado("Adobe Acrobat Reader DC", "Adobe Acrobat Pro", "Microsoft Office Hogar y Empresas 2024 - es-es",
                      "Microsoft Teams Meeting Add-in for Microsoft Office", "Microsoft SQL Server 2019 Express", "AutoCAD 2025",
                      "Siigo Nube", "Google Chrome", "MATLAB R2026a")
        self.assertEqual({p["nombre"] for p in programas.de_pago(s)},
                         {"Adobe Acrobat Pro", "Microsoft Office Hogar y Empresas 2024 - es-es", "AutoCAD 2025", "Siigo Nube",
                          "MATLAB R2026a"})

    def test_tipos_de_licencia(self):
        for canal, detalle, tipo in (("OEM:DM", "OEM_DM channel", "OEM (de fábrica)"), ("Volume:GVLK", "VOLUME_KMSCLIENT channel",
                                     "Volumen (KMS)"), ("Volume:MAK", "VOLUME_MAK channel", "Volumen (MAK)"),
                                     ("Retail", "RETAIL channel", "Retail (comprada)"),
                                     ("Retail:TB:Sub", "Office 16, TIMEBASED_SUB channel", "Suscripción"),
                                     ("Retail", "RETAIL(Grace) channel", "Prueba o evaluación")):
            self.assertEqual(programas.tipo_licencia(canal, detalle), tipo)

    def test_hallazgos(self):
        def h(s, dominio=False):
            return {(n, t.split(":")[0]) for n, t, _a in programas.hallazgos(s, dominio)}
        self.assertEqual(h(instalado("Google Chrome", "Microsoft Office LTSC 2024", "Java(TM) SE Development Kit 27")), set())
        self.assertEqual(h(instalado("Microsoft Office Professional Plus 2016")), {("atencion", "Microsoft Office Professional Plus 2016")})
        self.assertEqual(h(instalado("KMSpico", "AnyDesk")), {("atencion", "Activador no oficial instalado"),
                                                              ("sugerencia", "Acceso remoto instalado")})
        kms = instalado(licencias={"producto": "Windows", "estado": 1, "canal": "Volume:GVLK", "detalle": "VOLUME_KMSCLIENT channel"})
        self.assertEqual((len(h(kms)), len(h(kms, True))), (1, 0))

    def test_reporte_y_excel_con_programas(self):
        with tempfile.TemporaryDirectory() as d:
            emp = inv.Empresa(d, "Demo")
            emp.guardar(equipo(software=instalado("AutoCAD 2025", *(f"Programa {n}" for n in range(200)))), {}, {}, "", "1")
            emp.reportes()
            with open(os.path.join(emp.carpeta, "Programas Demo.csv"), encoding="utf-8-sig", newline="") as fh:
                self.assertEqual(len(list(csv.reader(fh, delimiter=";"))), 202)


class DelPC(unittest.TestCase):
    def test_llena_lo_que_sirve(self):
        self.assertEqual(inv.ordenar_ficha({"etiqueta": "ACT-0045", "descripcion": "PC de caja", "usuario": "mperez",
                                            "nombre": "Persona  Demo", "sitio": "Cali-Norte", "area": "Contabilidad"}),
                         {"codigo": "ACT-0045", "sede": "Cali-Norte", "area": "Contabilidad", "responsable": "Persona Demo",
                          "observaciones": "PC de caja"})

    def test_ignora_rellenos_y_genericos(self):
        for t in ("No Asset Tag", "No Asset Information", "Default string", "To Be Filled By O.E.M.", "", "0000000", "Asset-1234567890",
                  "NoAsset", "N/A", "Not Specified", "xxxxxxx", "Chassis Asset Tag", "Default-First"):
            self.assertEqual(inv.ordenar_ficha({"etiqueta": t}), {}, t)
        for n in ("Usuario", "PC", "admin", "Administrador", "HP", "user 1", "demo@correo.com", "Cuenta integrada para la administración"):
            self.assertEqual(inv.ordenar_ficha({"nombre": n, "usuario": "x"}), {}, n)
        self.assertEqual(inv.ordenar_ficha({"nombre": "mperez", "usuario": "MPerez"}), {})
        self.assertEqual(inv.ordenar_ficha({"nombre": "Administracion Ventas Hidalgo", "usuario": "x"})["responsable"],
                         "Administracion Ventas Hidalgo")
        self.assertEqual(inv.ordenar_ficha({"sitio": "Default-First-Site-Name", "x": None}), {})


class WindowsAntiguo(unittest.TestCase):
    """La versión para Windows 7: las mismas lecturas con lo que trae su PowerShell."""

    def test_json_propio(self):
        guion = antiguo.adaptar("""$r=[ordered]@{t='ñ "\\ á'; n=5; d=1.5; si=$true; nada=$null; vacia=@(); una=@('x'); l=@([ordered]@{a=1},[ordered]@{a=2})}
$r | ConvertTo-Json -Depth 4 -Compress""")
        r = json.loads(detectar.powershell(guion))
        self.assertEqual(r, {"t": 'ñ "\\ á', "n": 5, "d": 1.5, "si": True, "nada": None, "vacia": [], "una": ["x"],
                             "l": [{"a": 1}, {"a": 2}]})

    def test_lee_el_equipo(self):
        antes = detectar.ANTIGUO
        detectar.ANTIGUO = True
        try:
            hw = detectar.hardware()
        finally:
            detectar.ANTIGUO = antes
        self.assertTrue(hw["cpu"] and hw["sistema"] and hw["discos"])

    def test_sin_ordenes_nuevas(self):
        for g in (detectar._PS_HARDWARE, detectar._PS_LICENCIA, detectar._PS_OFFICE, detectar._PS_ETHERNET, inv._PS_EXTRA, inv._PS_FICHA,
                  programas._PS):
            g = antiguo.adaptar(g)
            self.assertNotIn("[ordered]", g)
            self.assertNotRegex(g, r"Get-ChildItem[^|\n]*-(File|Directory)")
            self.assertLess(len(g), 30000)     # tope de Windows para una línea de órdenes

    def test_informe_de_bateria(self):
        with tempfile.TemporaryDirectory() as d:
            crudo = json.dumps({"baterias": [{"modelo": "X", "fabricante": "Y", "diseno": 50000, "llena": 40000, "ciclos": 7}]})
            bats = antiguo.baterias(lambda *a: crudo)
            antiguo.informe_bateria(bats, os.path.join(d, "b.html"))
            with open(os.path.join(d, "b.html"), encoding="utf-8") as fh:
                self.assertIn("80 %", fh.read())
        self.assertEqual(bats[0]["salud"], 80)
        self.assertEqual(antiguo.baterias(lambda *a: ""), [])


class Guardar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.emp = inv.Empresa(self.tmp.name, "Empresa: Demo / Cali")

    def guardar(self, eq, fotos=(), **ficha):
        return self.emp.guardar(eq, {"tipo": "Portátil", "estado_fisico": "Bueno", **ficha}, {}, "Técnico", "1.0", fotos=fotos)

    def test_mismo_equipo_se_actualiza(self):
        self.guardar(equipo(), area="Ventas")
        self.guardar(equipo(), area="Bodega")
        self.assertEqual([f["ficha"]["area"] for f in self.emp.fichas()], ["Bodega"])

    def test_misma_serie_otra_marca(self):
        self.guardar(equipo())
        self.guardar(equipo(marca="HP"))
        self.assertEqual(len(self.emp.fichas()), 2)

    def test_sin_serie(self):
        self.guardar(equipo(serie="", huella="b" * 32))
        self.guardar(equipo(serie="", huella="c" * 32))
        self.guardar(equipo(serie="", huella="c" * 32))
        self.assertEqual(len(self.emp.fichas()), 2)
        with self.assertRaises(ValueError):
            self.guardar(equipo(serie="", huella=""))
        self.guardar(equipo(serie="", huella=""), codigo="INV-9")

    def test_codigo_repetido(self):
        self.guardar(equipo(), codigo="INV-1")
        with self.assertRaises(ValueError):
            self.guardar(equipo(serie="OTRA"), codigo="inv-1")

    def test_fotos_livianas_y_sin_ubicacion(self):
        from PIL import Image
        ruta = os.path.join(self.tmp.name, "celular.jpg")
        exif = Image.Exif()
        exif[0x0112] = 6                       # tomada con el celular de lado
        exif.get_ifd(0x8825)[1] = "N"          # ubicación
        Image.new("RGB", (4000, 3000), "red").save(ruta, exif=exif, comment=b"privado")
        b = inv.foto_liviana(ruta)
        with Image.open(io.BytesIO(b)) as img:
            self.assertEqual((img.size, len(img.getexif())), ((1200, 1600), 0))
        self.assertNotIn(b"privado", b)
        self.assertNotIn(b"Exif", b)

    def test_quitar_foto_solo_de_esta_visita(self):
        self.emp.fijar_orden("OD-0012", "o12")
        f = self.guardar(equipo(), fotos=[b"uno", b"dos", b"uno"])
        self.assertEqual(self.emp.leer_fotos(f), [b"uno", b"dos"])
        f2 = self.guardar(equipo(), fotos=[b"dos"])
        self.assertFalse(os.path.exists(self.emp.ruta_foto(f, f["fotos"][0])))
        self.emp.fijar_orden("OD-0013", "o13")
        self.guardar(equipo())
        self.assertTrue(os.path.exists(self.emp.ruta_foto(f2, f2["fotos"][0])))

    def test_fotos_de_300_kb_como_mucho(self):
        from PIL import Image
        ruta = os.path.join(self.tmp.name, "ruido.png")
        Image.frombytes("RGB", (1600, 1200), os.urandom(1600 * 1200 * 3)).save(ruta)     # lo peor para comprimir
        b = inv.foto_liviana(ruta)
        self.assertLessEqual(len(b), 300_000)
        self.assertLessEqual(len(inv._para_ficha(b)), 120_000)

    def test_otro_equipo_a_mano(self):
        r = inv.equipo_manual("Router", "mikrotik", "hEX S", " abc1 ")
        f = self.guardar(r, tipo="Router", codigo="RED-1")
        self.assertEqual((f["clave"], f["calificacion"], f["hallazgos"]), ("ABC1", "Bueno", []))
        sin = inv.equipo_manual("Switch", "TP-LINK", "SG108", "")
        with self.assertRaises(ValueError):
            self.guardar(sin)
        self.guardar(sin, tipo="Switch", codigo="RED-2")
        self.guardar(sin, tipo="Switch", codigo="red-2", area="Bodega")     # el mismo: se actualiza
        with self.assertRaises(ValueError):
            self.guardar(inv.equipo_manual("UPS", "APC", "750", ""), codigo="RED-2")
        self.assertEqual(len(self.emp.fichas()), 2)
        self.emp.reportes()
        self.assertEqual(set(r), set(EQUIPO) | {"manual", "temperaturas", "software"})

    def test_fotos_dentro_de_la_ficha(self):
        from PIL import Image
        rutas = []
        for n, alto in enumerate((300, 500)):
            rutas.append(os.path.join(self.tmp.name, f"{n}.bmp"))
            Image.new("RGB", (900, alto), "red").save(rutas[-1])
        b = inv.captura(rutas + ["no-existe.bmp"])
        with Image.open(io.BytesIO(b)) as img:
            self.assertEqual(img.size, (900, 800))
        self.assertEqual(inv.captura([]), b"")
        f = self.emp.guardar(equipo(), {}, {}, "", "1", fotos=[b"no es una foto"], evidencias={"discos": b})
        with open(os.path.join(self.emp.carpeta, "fichas", f["clave"] + ".pdf"), "rb") as fh:
            self.assertEqual(fh.read().count(b"/Subtype /Image"), 1)

    def test_reportes(self):
        for n in range(30):
            self.guardar(equipo(serie=f"S{n:03}", windows={"compilacion": 19045}), observaciones="=1+1")
        pdf, tabla = self.emp.reportes()
        with open(pdf, "rb") as fh:
            self.assertTrue(fh.read().startswith(b"%PDF"))
        with open(tabla, encoding="utf-8-sig", newline="") as fh:
            filas = list(csv.reader(fh, delimiter=";"))
        self.assertEqual(len(filas), 31)
        self.assertEqual({len(f) for f in filas}, {27})
        self.assertEqual(filas[1][22], "'=1+1")

    def test_nombres_de_windows(self):
        self.assertEqual(inv.limpio("CON"), "CON_")
        self.assertEqual(inv.limpio(" ..\\..\\x "), "x")
        with self.assertRaises(ValueError):
            inv.Empresa(self.tmp.name, "  ")


class Enviar(Guardar):
    def setUp(self):
        super().setUp()
        Pagina.equipos, Pagina.envios, Pagina.archivos, Pagina.cortar, Pagina.rechazados = {}, {}, {}, False, []
        Pagina.con_reporte, Pagina.reportes = True, []
        self.emp.enlazar("OD-0012", "o12")

    def test_envia_actualiza_y_no_repite(self):
        for esperado in ("creado", "actualizado"):
            f = self.guardar(equipo())
            self.assertEqual(inv.enviar("tp_prueba", self.emp, f, "USB")["resultado"], esperado)
            self.assertEqual(self.emp.pendientes(), [])
        self.assertEqual(len(Pagina.equipos), 1)

    def test_corte_reintenta_con_el_mismo_envio(self):
        f = self.guardar(equipo())
        Pagina.cortar = True
        with self.assertRaises(pagina.ErrorPagina):
            inv.enviar("tp_prueba", self.emp, f, "USB")
        pendiente = self.emp.pendientes()[0]
        self.assertEqual(pendiente["envio"]["id"], f["envio"]["id"])
        Pagina.cortar = False
        inv.enviar("tp_prueba", self.emp, pendiente, "USB")
        self.assertEqual(self.emp.pendientes(), [])

    def test_orden_escrita_sin_internet(self):
        emp = self.emp = inv.Empresa(self.tmp.name, "Otra Demo")
        emp.fijar_orden("od 12")
        self.guardar(equipo())
        with self.assertRaises(ValueError):
            inv.enviar("tp_prueba", emp, emp.pendientes()[0], "USB")
        self.assertEqual(inv.resolver_ordenes("tp_prueba", emp), [])
        self.assertEqual((emp.pendientes()[0]["orden"]["id"], emp.orden["id"]), ("o12", "o12"))
        inv.enviar("tp_prueba", emp, emp.pendientes()[0], "USB")
        emp.fijar_orden("OD-9999")
        self.guardar(equipo())
        self.assertIn("OD-9999", inv.resolver_ordenes("tp_prueba", emp)[0])
        self.assertEqual(len(emp.pendientes()), 1)

    def test_rechazo_no_se_reenvia_solo(self):
        self.emp.enlazar("OS-0014", "s14")
        with self.assertRaises(pagina.ErrorPagina):
            inv.enviar("tp_prueba", self.emp, self.guardar(equipo()), "USB")
        f = self.emp.pendientes()[0]
        self.assertEqual(f["envio"]["error"], "Esta orden no es de levantamiento")
        self.assertEqual((len(inv.listos(self.emp, True)), len(inv.listos(self.emp))), (0, 1))
        self.emp.enlazar("OD-0012", "o12")     # se corrige la orden: vuelve a ser nuevo
        self.assertEqual(len(inv.listos(self.emp, True)), 1)
        inv.enviar("tp_prueba", self.emp, self.emp.pendientes()[0], "USB")

    def test_corte_si_se_reenvia_solo(self):
        Pagina.cortar = True
        with self.assertRaises(pagina.ErrorPagina):
            inv.enviar("tp_prueba", self.emp, self.guardar(equipo()), "USB")
        self.assertEqual(len(inv.listos(self.emp, True)), 1)

    def test_pdf_rechazado_avisa(self):
        Pagina.rechazados = [0]
        f = self.guardar(equipo())
        inv.enviar("tp_prueba", self.emp, f, "USB")
        self.assertIn("no aceptó", f["envio"]["aviso"])
        self.assertEqual(self.emp.pendientes(), [])

    def test_tope_de_programas(self):
        sw = {"programas": [{"nombre": str(n), "componente": n < 300, "licencia": "", "uso": "", "version": "", "editor": "",
                             "fecha": ""} for n in range(1200)]}
        f = self.guardar(equipo(software=sw))
        inv.enviar("tp_prueba", self.emp, f, "USB")
        ps = Pagina.equipos["c1", "PFDEMO01"]["equipo"]["software"]["programas"]
        self.assertEqual((len(ps), sum(not p["componente"] for p in ps), len(f["equipo"]["software"]["programas"])), (1000, 900, 1200))

    def test_cada_programa_ve_sus_filas(self):
        self.assertEqual([o["id"] for o in inv.ordenes("tp_prueba")], ["o12", "o13"])
        self.assertEqual([o["id"] for o in pagina.listar("tp_prueba")], ["s14", "o12e1"])
        self.assertEqual([o["id"] for o in pagina.buscar("tp_prueba", "OD-0012")], ["o12e1"])

    def test_segunda_visita_no_mueve_la_primera(self):
        inv.enviar("tp_prueba", self.emp, self.guardar(equipo()), "USB")
        self.emp.enlazar("OD-0013", "o13")
        self.assertEqual(self.emp.pendientes(), [])
        self.assertEqual(self.emp.fichas()[0]["orden"]["id"], "o12")
        r = inv.enviar("tp_prueba", self.emp, self.guardar(equipo()), "USB")
        self.assertEqual((r["resultado"], self.emp.fichas()[0]["orden"]["id"]), ("actualizado", "o13"))

    def test_directo_a_la_empresa_y_despues_con_orden(self):
        emp = self.emp = inv.Empresa(self.tmp.name, "Sin Orden")
        with self.assertRaises(ValueError):
            inv.enviar("tp_prueba", emp, self.guardar(equipo()), "USB")
        emp.enlazar_cliente(inv.clientes("tp_prueba")[0]["id"])
        self.assertEqual(set(emp.datos), {"nombre", "orden", "cliente"})
        inv.enviar("tp_prueba", emp, emp.pendientes()[0], "USB")
        d = Pagina.equipos["c1", "PFDEMO01"]
        self.assertEqual((d["cliente_id"], "orden_id" in d), ("c1", False))
        emp.enlazar("OD-0012", "o12")
        self.assertEqual(emp.pendientes(), [])
        self.assertEqual(inv.enviar("tp_prueba", emp, self.guardar(equipo()), "USB")["resultado"], "actualizado")
        d = Pagina.equipos["c1", "PFDEMO01"]
        self.assertEqual((d["orden_id"], "cliente_id" in d), ("o12", False))

    def test_orden_sin_encontrar_no_se_va_a_la_empresa(self):
        self.emp.enlazar_cliente("c1")
        self.emp.fijar_orden("OD-9999")
        with self.assertRaises(ValueError):
            inv.enviar("tp_prueba", self.emp, self.guardar(equipo()), "USB")
        self.assertEqual(Pagina.equipos, {})

    def test_sube_ficha_y_fotos(self):
        f = self.guardar(equipo(), fotos=[b"foto%d" % n for n in range(12)])
        self.assertEqual(len(f["fotos"]), 9)
        inv.enviar("tp_prueba", self.emp, f, "USB")
        a = Pagina.equipos["c1", "PFDEMO01"]["archivos"]
        self.assertEqual((len(a), a[0]["tipo"], a[1]["nombre"], a[9]["tipo"]), (10, "application/pdf", "foto-1-PFDEMO01.jpg", "image/jpeg"))
        self.assertEqual(Pagina.archivos[f["envio"]["id"] + "-9"], b"foto8")

    def test_sube_evidencia_e_informe(self):
        f = self.emp.guardar(equipo(), {}, {}, "T", "1", fotos=[b"f%d" % n for n in range(9)],
                             evidencias={"temperaturas": b"t", "discos": b"d", "teclado": b"k", "sonido": b""}, informe=b"%PDF")
        inv.enviar("tp_prueba", self.emp, f, "USB")
        n = [a["nombre"].split("-PF")[0] for a in Pagina.equipos["c1", "PFDEMO01"]["archivos"]]
        self.assertEqual(n, ["ficha", "informe", "discos", "temperaturas", "teclado"] + [f"foto-{i}" for i in range(1, 6)])
        self.assertEqual(Pagina.archivos[f["envio"]["id"] + "-1"], b"%PDF")
        self.assertEqual(len(self.emp.imagenes(f)), 12)     # en la ficha van todas
        f2 = self.emp.guardar(equipo(), {}, {}, "T", "1", evidencias={"discos": b"d"})
        self.assertFalse(os.path.exists(self.emp.ruta_foto(f, f["evidencias"]["teclado"])))
        self.assertTrue(os.path.exists(self.emp.ruta_foto(f2, f2["evidencias"]["discos"])))

    def test_reporte_general_de_la_orden(self):
        inv.enviar("tp_prueba", self.emp, self.guardar(equipo()), "USB")
        Pagina.con_reporte = False     # la página todavía no lo recibe: el equipo queda enviado y el reporte pendiente
        self.assertIn("Acción desconocida", inv.enviar_reportes("tp_prueba", self.emp, "USB", "T", "1")[0])
        self.assertEqual((self.emp.pendientes(), len(inv.reportes_pendientes(self.emp))), ([], 1))
        self.assertEqual(inv.enviar_reportes("tp_prueba", self.emp, "USB", "T", "1", True), [])     # rechazado: no insiste solo
        self.assertEqual(len(inv.reportes_pendientes(self.emp)), 1)
        self.emp.enlazar("OD-0013", "o13")
        inv.enviar("tp_prueba", self.emp, self.guardar(equipo(serie="B")), "USB")
        Pagina.con_reporte = True
        self.assertEqual(inv.enviar_reportes("tp_prueba", self.emp, "USB", "T", "1"), [])
        self.assertEqual([(r["orden_id"], r["equipos"], len(r["archivos"])) for r in Pagina.reportes], [("o13", 1, 3), ("o12", 1, 3)])
        self.assertEqual(Pagina.reportes[1]["fecha"], inv.del_destino(self.emp, {"orden_id": "o12"})[0]["fecha"])
        self.assertEqual(inv.reportes_pendientes(self.emp), [])
        self.assertRegex(Pagina.reportes[0]["memoria"], "^[0-9a-f]{12}$")
        self.assertTrue(Pagina.archivos[Pagina.reportes[0]["envio_id"] + "-0"].startswith(b"%PDF"))

    def test_equipo_que_levanto_un_companero(self):
        d = inv.buscar_en_pagina("tp_prueba", {"orden_id": "o12"}, equipo())
        self.assertEqual(d["ficha"]["codigo"], "INV-7")
        self.assertEqual(inv.buscar_en_pagina("tp_prueba", {"orden_id": "o12"}, equipo(serie="NUEVA")), {})
        ev = {"discos": b"d", "temperaturas": b""}
        self.assertEqual(inv.falta_subir(d["tiene"], ev, b"i"), ["foto de los discos", "informe de hardware"])
        self.assertEqual(inv.falta_subir(["discos", "informe"], ev, b"i"), [])

    def test_solo_se_mide_el_ssd(self):
        d = EQUIPO["discos"][0]
        self.assertTrue(inv.tiene_ssd(equipo()))
        self.assertFalse(inv.tiene_ssd(equipo(discos=[{**d, "tipo": "HDD"}, {**d, "salud": "Malo"}])))
        self.assertFalse(inv.tiene_ssd(inv.equipo_manual("Router", "X", "Y", "")))
        self.assertEqual(inv.medir_ssd("no-existe.exe"), b"")

    def test_cuenta_de_todas_las_memorias(self):
        self.guardar(equipo())
        self.assertEqual(inv.texto_cuenta(self.emp), "Esta memoria: 1 (1 sin enviar)")
        inv.consultar_cuenta("tp_prueba", self.emp)
        self.assertEqual(inv.cuenta_total(self.emp)["n"], 3)
        self.assertIn("Todas: 3 (", inv.texto_cuenta(self.emp))
        self.emp.enlazar_cliente("c1")     # otro destino: no se muestra la cuenta de la orden
        self.assertEqual(inv.cuenta_total(self.emp), {})
        inv.consultar_cuenta("tp_prueba", self.emp)
        self.assertEqual(inv.cuenta_total(self.emp)["n"], 5)

    def test_corte_a_mitad_de_las_fotos(self):
        f = self.guardar(equipo(), fotos=[b"a", b"b"])
        real, n = pagina.subir, []
        def cortada(url, ruta, tipo):
            n.append(url)
            if len(n) == 2:
                raise pagina.ErrorPagina(0, "corte")
            real(url, ruta, tipo)
        pagina.subir = cortada
        try:
            with self.assertRaises(pagina.ErrorPagina):
                inv.enviar("tp_prueba", self.emp, f, "USB")
            inv.enviar("tp_prueba", self.emp, self.emp.pendientes()[0], "USB")
        finally:
            pagina.subir = real
        self.assertEqual(len(n), 4)     # la ficha no se sube otra vez
        self.assertEqual(self.emp.pendientes(), [])

    def test_misma_orden(self):
        for a, b in (("od 12", "OD-0012"), ("OD-2567", "OD-2567"), ("12", "12"), ("", "")):
            self.assertEqual(inv.numero_escrito(a), b)
        for a, si in (("12", True), ("od12", True), ("OD-0012", True), ("OS-12", False), ("112", False), ("OD", False)):
            self.assertEqual(inv.misma_orden(a, "OD-0012"), si, a)

    def test_no_guarda_el_nombre_del_cliente(self):
        o = inv.ordenes("tp_prueba", "OD-0012")[0]
        self.emp.enlazar(o["orden"], o["id"])
        self.assertEqual(set(self.emp.datos), {"nombre", "orden"})
        self.assertEqual(set(self.emp.orden), {"orden", "id"})

    def test_la_clave_no_queda_en_disco(self):
        inv.enviar("tp_prueba", self.emp, self.guardar(equipo()), "USB")
        for raiz, _d, nombres in os.walk(self.tmp.name):
            for n in nombres:
                with open(os.path.join(raiz, n), "rb") as fh:
                    self.assertNotIn(b"tp_prueba", fh.read())


class CertificadoDanado(unittest.TestCase):
    """24.5: un certificado dañado en el Windows del equipo cerraba el programa al abrir, sin decir nada."""

    def test_no_impide_abrir_ni_conectar(self):
        leer = ssl.enum_certificates
        for malo in (b"", b"hola", b"\x30\x82\x01\x00"):
            with self.subTest(malo=malo), warnings.catch_warnings():
                warnings.simplefilter("ignore")
                pagina._contexto.cache_clear()
                ssl.enum_certificates = lambda a: [(malo, "x509_asn", True)] + list(leer(a))
                try:
                    c = pagina._contexto()
                finally:
                    ssl.enum_certificates = leer
                    pagina._contexto.cache_clear()
                self.assertEqual((c.verify_mode, c.check_hostname), (ssl.CERT_REQUIRED, True))
                self.assertTrue(c.get_ca_certs())


if __name__ == "__main__":
    unittest.main()
