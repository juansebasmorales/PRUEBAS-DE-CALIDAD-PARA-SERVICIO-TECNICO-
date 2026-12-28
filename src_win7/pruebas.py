"""
PRUEBAS - recorrido de diagnóstico del taller.

Detecta solo lo que se puede detectar, guía al técnico en lo demás con una barra flotante
(OK / FALLA / N/A) y toma una foto de la pantalla como evidencia de cada prueba.
Resultado: Informes\\<orden>\\  (checklist HTML con fotos, informe de batería, AIDA64, resultado.json).
"""

from __future__ import annotations

import arranque  # noqa: F401  primero: avisa si algo de lo que sigue falla
import ctypes
import datetime
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
from dataclasses import dataclass, field
from tkinter import messagebox, simpledialog, ttk

import detectar
import pagina
import pagina_ui
import reporte
import ventanas as win

VERSION = "24.6"

if "__compiled__" in globals():
    BASE = os.path.dirname(os.path.abspath(sys.argv[0]))
else:
    BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERR = os.path.join(BASE, "ProgramData")
INFORMES = os.path.join(BASE, "Informes")
CONFIG = os.path.join(BASE, "config.json")
WIFI_XML = os.path.join(HERR, "WIFI.xml")

CONFIG_DEF = {
    "tecnico": "",
    "carpeta_copia": "",          # p. ej. C:\\Users\\PC\\OneDrive\\FOTOS EVIDENCIA (se copia la orden al terminar)
    "umbral_bateria": 60,         # % de salud mínimo para marcar la batería OK
    "estres": False,
    "herramientas": {
        # programas propios (código en src\\propias, en Rust)
        "teclado": ["PROPIAS\\teclado.exe"],
        "pantalla": ["PROPIAS\\pantalla.exe"],
        "microfono": ["PROPIAS\\sonido.exe", "--mic"],
        "sonido": ["PROPIAS\\sonido.exe"],
        "temperatura": ["PROPIAS\\temperaturas.exe"],
        "discos": ["PROPIAS\\discos.exe"],
        "hdtune": ["PROPIAS\\discos.exe"],
        "aida": ["PROPIAS\\informe.exe"],
        "estres_cpu": ["PROPIAS\\estres.exe", "--cpu"],
        "estres_ram": ["PROPIAS\\estres.exe", "--ram"],
        "estres_gpu": ["PROPIAS\\estres.exe", "--gpu"],
        "estres_vram": ["PROPIAS\\estres.exe", "--vram"],
        # solo de reserva, si en la memoria no está la carpeta PROPIAS
        "cdi": ["CrystalDiskInfo_All\\DiskInfo64.exe"],
        "hdsentinel": ["HardDiskSentinel_All_Eng\\HDSentinel.exe"],
    },
}

# las de otros programas, como venían hasta la 23.0: un config.json que las tenga así pasa a las propias, y se usan si
# falta la carpeta PROPIAS
ANTERIORES = {
    "teclado": ["keyboardtestutility_All\\keyboardtestutility.exe", "-T:1"],
    "pantalla": ["IsMyLcdOK_All\\IsMyLcdOK.exe", "-8"],
    "microfono": ["GRABACION\\AudioRecorder.exe"],
    "sonido": ["PRUEBA DE SONIDO.mp4"],
    "temperatura": ["HWMonitorPortable\\HWMonitorPortable.exe"],
    "hdtune": ["HDTune_All_Eng\\HD Tune Pro 6.00\\HD Tune Pro.exe"],
    "aida": ["aida64_All\\AIDA64EngineerPortable.exe"],
    "estres_cpu": ["p95\\prime95.exe"],
    "estres_gpu": ["FurMark\\FurMark_GUI.exe"],
    "estres_vram": ["OCCT\\OCCTPortable.exe"],
}
# programa propio -> (cómo empieza el título de su ventana, argumento y archivo donde deja el resultado)
PROPIAS = {
    "teclado": ("Teclado", "--resultado", "teclado.json"),
    "pantalla": ("Pantalla", "", ""),
    "microfono": ("Micrófono", "", ""),
    "sonido": ("Sonido", "", ""),
    "temperatura": ("Temperaturas", "--resultado", "temperaturas.json"),
    "discos": ("Discos", "", ""),
    "hdtune": ("Velocidad de discos", "--prueba", "velocidad.json"),
    "estres_cpu": ("Esfuerzo", "--resultado", "estres_cpu.json"),
    "estres_ram": ("Esfuerzo", "--resultado", "estres_ram.json"),
    "estres_gpu": ("Esfuerzo", "--resultado", "estres_gpu.json"),
    "estres_vram": ("Esfuerzo", "--resultado", "estres_vram.json"),
}
# antes de Windows 10 no hay «Configuración»: la ventana del Panel de control que muestra lo mismo (la cámara no tiene)
PANEL = {
    "ms-settings:batterysaver": ["/name", "Microsoft.PowerOptions"],
    "ms-settings:network-ethernet": ["ncpa.cpl"],
    "ms-settings:network-wifi": ["ncpa.cpl"],
    "ms-settings:bluetooth": ["bthprops.cpl"],
    "ms-settings:activation": ["/name", "Microsoft.System"],
}
HWMONITOR_EXES = {"hwmonitor_x64.exe", "hwmonitor_x32.exe", "hwmonitorportable.exe", "hwmonitor.exe"}
# herramientas que muestran un aviso al abrir (evaluación, actualización) que se cierra solo antes de la foto
AVISOS_AL_ABRIR = {"hdsentinel"}
ESTADOS = ("OK", "FALLA", "N/A")
COLOR = {"OK": "#1e8e3e", "FALLA": "#d93025", "N/A": "#5f6c7b", "": "#b06000"}


def cargar_config() -> dict:
    cfg = json.loads(json.dumps(CONFIG_DEF))
    try:
        with open(CONFIG, encoding="utf-8") as fh:
            usuario = json.load(fh)
        herr = usuario.pop("herramientas", {})
        cfg.update(usuario)
        cfg["herramientas"].update({k: v for k, v in herr.items() if v != ANTERIORES.get(k)})
    except (OSError, ValueError):
        pass
    guardar_config(cfg)
    return cfg


def guardar_config(cfg: dict) -> None:
    try:
        with open(CONFIG, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
    except OSError:
        pass


def es_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


# =====================================================================================================
# Definición de las pruebas
# =====================================================================================================
@dataclass
class Paso:
    id: str
    nombre: str
    texto: str = ""                 # instrucción para el técnico
    herramienta: str = ""           # clave de cfg["herramientas"] o URI (ms-settings:..., devmgmt.msc)
    tipo: str = "normal"            # normal | fondo | preparar | revisar
    ref: str = ""                   # para 'revisar': id del paso 'fondo'/'preparar' que dejó la ventana abierta
    auto: object = None             # función -> (estado|None, detalle)
    poll: object = None             # función -> (detectado: bool, texto)
    evidencia: list = field(default_factory=list)   # [(destino, segundos)] para la foto de un resultado automático
    todas: bool = False             # foto de todas las pantallas (HDMI)
    maximizar: bool = False
    paginas: bool = False           # foto por página bajando con la rueda (HWMonitor: CPU arriba, GPU abajo)
    en_reporte: bool = True


class Touchpad:
    """Prueba de touchpad propia: se aprueba sola al mover, hacer clic izquierdo, derecho y desplazar."""

    def __init__(self, root: tk.Tk):
        self.f = {"mover": False, "izq": False, "der": False, "scroll": False}
        self.dist = 0.0
        self.ultimo = None
        t = self.top = tk.Toplevel(root)
        t.title("Prueba de touchpad")
        t.configure(bg="white")
        t.state("zoomed")
        self.c = tk.Canvas(t, bg="white", highlightthickness=0, cursor="crosshair")
        self.c.pack(fill="both", expand=True)
        self.c.create_text(30, 30, anchor="nw", font=("Segoe UI", 20, "bold"), fill="#222",
                           text="PRUEBA DE TOUCHPAD: dibuja, clic izquierdo, clic derecho y desplaza con dos dedos")
        self.estado_txt = self.c.create_text(30, 80, anchor="nw", font=("Segoe UI", 16), fill="#555", text="")
        self.c.bind("<Motion>", self._mover)
        self.c.bind("<Button-1>", lambda e: self._clic(e, "izq", "#0b5ed7"))
        self.c.bind("<Button-3>", lambda e: self._clic(e, "der", "#d93025"))
        for w in (t, self.c):
            w.bind("<MouseWheel>", self._scroll)
            w.bind("<Shift-MouseWheel>", self._scroll)
        self._pintar()
        t.focus_force()

    def _mover(self, e):
        if self.ultimo:
            x, y = self.ultimo
            self.c.create_line(x, y, e.x, e.y, fill="#1e8e3e", width=3)
            self.dist += abs(e.x - x) + abs(e.y - y)
            if self.dist > 1500 and not self.f["mover"]:
                self.f["mover"] = True
                self._pintar()
        self.ultimo = (e.x, e.y)

    def _clic(self, e, k, color):
        self.c.create_oval(e.x - 14, e.y - 14, e.x + 14, e.y + 14, outline=color, width=4)
        self.f[k] = True
        self._pintar()

    def _scroll(self, _e):
        self.f["scroll"] = True
        self._pintar()

    def _pintar(self):
        nombres = {"mover": "Mover", "izq": "Clic izquierdo", "der": "Clic derecho", "scroll": "Desplazamiento"}
        self.c.itemconfigure(self.estado_txt, text="     ".join(
            f"{'✔' if self.f[k] else '✖'} {n}" for k, n in nombres.items()))

    def texto(self) -> str:
        faltan = [n for k, n in (("mover", "mover"), ("izq", "clic izq."), ("der", "clic der."),
                                 ("scroll", "desplazar")) if not self.f[k]]
        return "Todo detectado" if not faltan else "Falta: " + ", ".join(faltan)

    def completo(self) -> bool:
        return all(self.f.values())

    def cerrar(self):
        try:
            self.top.destroy()
        except tk.TclError:
            pass


class WifiDialogo:
    """Elegir una red cercana (o escribirla), su contraseña, y dejarla como red por defecto del taller."""

    def __init__(self, app: "App"):
        self.app = app
        t = self.top = tk.Toplevel(app.root)
        t.title("Configurar nueva red Wi-Fi")
        t.configure(bg="white", padx=18, pady=14)
        t.transient(app.root)
        t.resizable(False, False)
        f = ("Segoe UI", 11)
        tk.Label(t, text="Red (SSID)", font=("Segoe UI", 10, "bold"), bg="white").grid(row=0, column=0, sticky="w")
        self.var_ssid = tk.StringVar(value=detectar.red_guardada(WIFI_XML))
        self.cmb = ttk.Combobox(t, textvariable=self.var_ssid, font=f, width=34)
        self.cmb.grid(row=1, column=0, sticky="we")
        self.cmb.bind("<<ComboboxSelected>>", self._elegida)
        tk.Button(t, text="Buscar redes", font=("Segoe UI", 9), relief="flat", bg="#e3e6ea",
                  command=self._buscar).grid(row=1, column=1, padx=(8, 0))
        tk.Label(t, text="Seguridad", font=("Segoe UI", 10, "bold"), bg="white").grid(row=2, column=0, sticky="w",
                                                                                      pady=(10, 0))
        self.var_seg = tk.StringVar(value="WPA2-Personal")
        ttk.Combobox(t, textvariable=self.var_seg, values=list(detectar.SEGURIDAD), state="readonly", font=f,
                     width=20).grid(row=3, column=0, sticky="w")
        tk.Label(t, text="Contraseña", font=("Segoe UI", 10, "bold"), bg="white").grid(row=4, column=0, sticky="w",
                                                                                       pady=(10, 0))
        self.ent_clave = tk.Entry(t, font=f, width=36, show="•")
        self.ent_clave.grid(row=5, column=0, sticky="we")
        self.var_ver = tk.BooleanVar(value=False)
        tk.Checkbutton(t, text="Mostrar", variable=self.var_ver, bg="white",
                       command=lambda: self.ent_clave.configure(show="" if self.var_ver.get() else "•")).grid(
            row=5, column=1, padx=(8, 0))
        self.lbl = tk.Label(t, text="", font=("Segoe UI", 9), bg="white", fg="#555")
        self.lbl.grid(row=6, column=0, columnspan=2, sticky="w", pady=(8, 0))
        botones = tk.Frame(t, bg="white")
        botones.grid(row=7, column=0, columnspan=2, sticky="e", pady=(12, 0))
        tk.Button(botones, text="Cancelar", font=("Segoe UI", 10), relief="flat", bg="#e3e6ea", padx=10,
                  command=t.destroy).pack(side="right")
        tk.Button(botones, text="Guardar y conectar", font=("Segoe UI", 10, "bold"), relief="flat", bg="#0b5ed7",
                  fg="white", padx=12, command=self._guardar).pack(side="right", padx=8)
        self.ent_clave.bind("<Return>", lambda e: self._guardar())
        self.redes: dict[str, dict] = {}
        self._buscar()
        self.cmb.focus_set()

    def _buscar(self):
        self.lbl.configure(text="Buscando redes cercanas...")

        def hilo():
            redes = detectar.redes_cercanas()
            self.app.ui_async(self._mostrar_redes, redes)
        threading.Thread(target=hilo, daemon=True).start()

    def _mostrar_redes(self, redes):
        if not self.top.winfo_exists():
            return
        self.redes = {r["ssid"]: r for r in redes}
        self.cmb.configure(values=[r["ssid"] for r in redes])
        self.lbl.configure(text=f"{len(redes)} red(es) encontrada(s). Elige una o escribe el nombre."
                           if redes else "No se encontraron redes (¿Wi-Fi apagado?). Puedes escribir el nombre.")
        if self.var_ssid.get() in self.redes:
            self._elegida()

    def _elegida(self, _e=None):
        r = self.redes.get(self.var_ssid.get())
        if r:
            self.var_seg.set(detectar.seguridad_de(r["seguridad"]))
            self.lbl.configure(text=f"{r['seguridad'] or 'Seguridad desconocida'} · señal {r['senal']} %")
        self.ent_clave.focus_set()

    def _guardar(self):
        ssid, clave, seg = self.var_ssid.get().strip(), self.ent_clave.get(), self.var_seg.get()
        if not ssid:
            self.lbl.configure(text="Escribe o elige el nombre de la red.", fg="#d93025")
            return
        if seg != "Abierta" and len(clave) < 8:
            self.lbl.configure(text="La contraseña Wi-Fi tiene al menos 8 caracteres.", fg="#d93025")
            return
        detectar.crear_perfil_wifi(WIFI_XML, ssid, clave, seg)
        self.top.destroy()
        self.app._reconectar_wifi()


# =====================================================================================================
# Barra flotante
# =====================================================================================================
class Barra:
    FONDO = "#1f2430"

    def __init__(self, app: "App"):
        self.app = app
        t = self.top = tk.Toplevel(app.root)
        t.withdraw()
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.configure(bg=self.FONDO, highlightthickness=3, highlightbackground="#0b5ed7")
        esc = app.escala
        self.ancho = int(820 * esc)
        self.lbl_paso = tk.Label(t, font=("Segoe UI", 13, "bold"), fg="white", bg=self.FONDO, anchor="w")
        self.lbl_info = tk.Label(t, font=("Segoe UI", 10), fg="#c9d1e0", bg=self.FONDO, anchor="w",
                                 justify="left", wraplength=self.ancho - int(30 * esc))
        self.lbl_paso.pack(fill="x", padx=12, pady=(8, 0))
        self.lbl_info.pack(fill="x", padx=12, pady=(2, 6))
        self.marco_btn = tk.Frame(t, bg=self.FONDO)
        self.marco_com = tk.Frame(t, bg=self.FONDO)
        tk.Label(self.marco_com, text="¿Qué falla?", fg="white", bg=self.FONDO,
                 font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 6))
        self.ent = tk.Entry(self.marco_com, font=("Segoe UI", 11), width=48)
        self.ent.pack(side="left", fill="x", expand=True)
        self.ent.bind("<Return>", lambda e: self._guardar_com())
        tk.Button(self.marco_com, text="GUARDAR", bg="#0b5ed7", fg="white", relief="flat",
                  font=("Segoe UI", 10, "bold"), padx=12, command=self._guardar_com).pack(side="left", padx=6)
        self.pos = None
        for w in (self.lbl_paso, self.lbl_info, t):
            w.bind("<ButtonPress-1>", self._ini_arrastre)
            w.bind("<B1-Motion>", self._arrastrar)
        self._hwnd = 0

    # --- arrastrar la barra (si tapa algo) ---
    def _ini_arrastre(self, e):
        self._dx, self._dy = e.x_root - self.top.winfo_x(), e.y_root - self.top.winfo_y()

    def _arrastrar(self, e):
        self.pos = (e.x_root - self._dx, e.y_root - self._dy)
        self.top.geometry(f"+{self.pos[0]}+{self.pos[1]}")

    def _boton(self, texto, color, valor):
        tk.Button(self.marco_btn, text=texto, bg=color, fg="white", activebackground=color,
                  activeforeground="white", relief="flat", font=("Segoe UI", 11, "bold"), padx=16, pady=3,
                  cursor="hand2", command=lambda: self.app.decidir(valor)).pack(side="left", padx=(0, 8))

    def mostrar(self, titulo: str, info: str, modo: str):
        for w in self.marco_btn.winfo_children():
            w.destroy()
        self.marco_com.pack_forget()
        self.marco_btn.pack_forget()
        self.top.configure(highlightbackground="#0b5ed7")
        self.lbl_paso.configure(text=titulo, fg="white")
        self.lbl_info.configure(text=info)
        if modo == "decision":
            self._boton("✔  OK", "#1e8e3e", "OK")
            self._boton("✖  FALLA", "#d93025", "FALLA")
            self._boton("N/A", "#5f6c7b", "N/A")
            self._boton("FOTO EXTRA", "#3c4454", "FOTO")
            self._boton("TERMINAR", "#3c4454", "TERMINAR")
        elif modo == "continuar":
            self._boton("CONTINUAR  ▶", "#0b5ed7", "CONTINUAR")
            self._boton("TERMINAR", "#3c4454", "TERMINAR")
        if modo != "auto":
            self.marco_btn.pack(fill="x", padx=12, pady=(0, 10))
        self._colocar()
        self.top.deiconify()
        self.top.lift()
        self.top.update_idletasks()
        if not self._hwnd:
            try:
                self._hwnd = int(self.top.wm_frame(), 16)
            except (tk.TclError, ValueError):
                self._hwnd = 0
        win.no_activar(self._hwnd, True)

    def _colocar(self):
        self.top.update_idletasks()
        alto = self.top.winfo_reqheight()
        if self.pos:
            x, y = self.pos
        else:
            x = (self.top.winfo_screenwidth() - self.ancho) // 2
            y = self.top.winfo_screenheight() - alto - int(60 * self.app.escala)
        self.top.geometry(f"{self.ancho}x{alto}+{x}+{y}")

    def info(self, txt: str):
        self.lbl_info.configure(text=txt)
        self._colocar()

    def a_la_derecha(self, si: bool):
        """Mueve la barra a la esquina inferior derecha (para no tapar las columnas de HWMonitor) y la regresa."""
        if si:
            self._pos_guardada = self.pos
            self.top.update_idletasks()
            ancho = min(self.ancho, int(self.top.winfo_screenwidth() * 0.38))
            self.lbl_info.configure(wraplength=ancho - int(30 * self.app.escala))
            self.marco_btn.pack_forget()
            self.top.update_idletasks()
            alto = self.top.winfo_reqheight()
            x = self.top.winfo_screenwidth() - ancho - 8
            y = self.top.winfo_screenheight() - alto - int(60 * self.app.escala)
            self.top.geometry(f"{ancho}x{alto}+{x}+{y}")
        else:
            self.pos = getattr(self, "_pos_guardada", None)
            self.lbl_info.configure(wraplength=self.ancho - int(30 * self.app.escala))
            self._colocar()
        self.top.update()

    def marcar(self, estado: str, txt: str = ""):
        color = COLOR.get(estado, "#0b5ed7")
        self.top.configure(highlightbackground=color)
        actual = self.lbl_paso.cget("text").split("   →")[0]
        self.lbl_paso.configure(text=f"{actual}   →  {estado}", fg="white")
        if txt:
            self.lbl_info.configure(text=txt)
        self._colocar()
        self.top.update()

    def pedir_comentario(self):
        self.marco_btn.pack_forget()
        self.ent.delete(0, "end")
        self.marco_com.pack(fill="x", padx=12, pady=(0, 10))
        self._colocar()
        win.no_activar(self._hwnd, False)
        self.top.focus_force()
        self.ent.focus_set()

    def _guardar_com(self):
        self.app.comentario = self.ent.get().strip()
        self.app.ev_comentario.set()

    def ocultar(self):
        self.top.withdraw()


# =====================================================================================================
# Aplicación
# =====================================================================================================
class App:
    def __init__(self):
        win.activar_dpi()
        self.cfg = cargar_config()
        self.root = tk.Tk()
        self.root.title(f"PRUEBAS v{VERSION}")
        self.escala = self.root.winfo_fpixels("1i") / 96.0
        self.root.geometry(f"{int(980 * self.escala)}x{int(680 * self.escala)}")
        self.root.configure(bg="#f4f5f7")
        self.root.protocol("WM_DELETE_WINDOW", self._salir)
        estilo = ttk.Style(self.root)
        estilo.theme_use("clam")
        estilo.configure("Treeview", rowheight=int(26 * self.escala), font=("Segoe UI", 10))
        estilo.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))

        self.q: queue.Queue = queue.Queue()
        self.hw: dict = {}
        self.lic: dict = {}
        self.cdi: list = []
        self.bat: dict = {}
        self.office: dict = {}
        self.ev_hw, self.ev_lic, self.ev_cdi, self.ev_bat, self.ev_office = (threading.Event() for _ in range(5))
        self.estado_wifi = "Wi-Fi: conectando..." if os.path.isfile(WIFI_XML) else "Wi-Fi: sin WIFI.xml"

        self.orden = ""
        self.carpeta = ""
        self.resultados: dict[str, dict] = {}
        self.pasos: list[Paso] = []
        self.largas: dict[str, list[int]] = {}
        self.decision = None
        self.ev_decision = threading.Event()
        self.comentario = ""
        self.ev_comentario = threading.Event()
        self.cancelar = False
        self.trabajando = False
        self.touch: Touchpad | None = None
        self.usb_base: set[str] = set()
        self.usb_vistas: list[str] = []
        self.monitores_base = 1
        self.clave_pagina: str | None = None   # descifrada con el PIN; solo en memoria
        self.enlace: dict | None = None        # orden de la página {id, orden, lista, ...} y 'tipo'
        self.envio_estado = ""

        self.barra = Barra(self)
        self.cuerpo = tk.Frame(self.root, bg="#f4f5f7")
        self.cuerpo.pack(fill="both", expand=True, padx=18, pady=14)
        self._pantalla_inicio()
        threading.Thread(target=self._detectar_inicio, daemon=True).start()
        self.root.after(40, self._bombear)

    # ------------------------------------------------------------------ hilos <-> interfaz
    def _bombear(self):
        try:
            while True:
                self.q.get_nowait()()
        except queue.Empty:
            pass
        self.root.after(40, self._bombear)

    def ui(self, fn, *a):
        """Ejecuta fn en el hilo de la interfaz y espera el resultado (solo desde hilos de trabajo)."""
        ev, caja = threading.Event(), {}

        def correr():
            try:
                caja["r"] = fn(*a)
            except Exception as exc:  # noqa: BLE001
                caja["e"] = exc
            finally:
                ev.set()
        self.q.put(correr)
        ev.wait()
        if "e" in caja:
            raise caja["e"]
        return caja.get("r")

    def ui_async(self, fn, *a):
        self.q.put(lambda: fn(*a))

    def decidir(self, valor: str):
        self.decision = valor
        self.ev_decision.set()

    # ------------------------------------------------------------------ detección al abrir
    def _detectar_inicio(self):
        def wifi():
            if os.path.isfile(WIFI_XML):
                self.estado_wifi = "Wi-Fi: " + detectar.conectar_wifi(WIFI_XML)
                self.ui_async(self._refrescar_resumen)

        def hw():
            self.hw = detectar.hardware()
            self.ev_hw.set()
            self.ui_async(self._refrescar_resumen)

        def lic():
            self.lic = detectar.licencia()
            self.ev_lic.set()
            self.ui_async(self._refrescar_resumen)

        def cdi():
            if os.path.isfile(os.path.join(os.environ.get("ProgramData", ""), "PRUEBAS_controlador.txt")) and \
                    self._propia("temperatura") and not self._ventanas_de("temperatura"):
                # el equipo se apagó con las temperaturas abiertas: se quita el controlador que quedó
                subprocess.run([self._ruta("temperatura"), "--limpiar"], creationflags=0x08000000)
            self.cdi = detectar.discos_propios(self._ruta("discos")) if self._propia("discos") else []
            if not self.cdi:
                self.cdi = detectar.crystaldiskinfo(self._ruta("cdi"))
            self.ev_cdi.set()

        def office():
            self.office = detectar.office()
            self.ev_office.set()
            self.ui_async(self._refrescar_resumen)

        for f in (wifi, hw, lic, cdi, office):
            threading.Thread(target=f, daemon=True).start()

    def _ruta(self, clave: str) -> str:
        clave = clave.split(":")[0]
        val = self.cfg["herramientas"].get(clave) or [""]
        r = val[0]
        r = r if os.path.isabs(r) or not r else os.path.join(HERR, r)
        if detectar.DE_32:
            if clave == "temperatura" and self._es_propia(r):
                r = os.path.join(HERR, ANTERIORES[clave][0])   # el controlador propio es solo de 64 bits
            elif self._es_propia(r):
                r = os.path.join(HERR, detectar.CARPETA_PROPIAS, os.path.basename(r))
            elif clave == "cdi":
                r = r.replace("DiskInfo64.exe", "DiskInfo32.exe")
        if clave in ANTERIORES and self._es_propia(r) and not os.path.isfile(r):
            r = os.path.join(HERR, ANTERIORES[clave][0])
        if clave == "hdtune" and r:
            # el lanzador portable necesita App\AppInfo\Launcher\HD Tune Pro.ini; si se perdió al copiar la USB,
            # se abre el programa directamente
            carpeta = os.path.dirname(r)
            ini = os.path.join(carpeta, "App", "AppInfo", "Launcher", "HD Tune Pro.ini")
            directo = os.path.join(carpeta, "App", "HD Tune Pro", "HDTunePro.exe")
            if not os.path.isfile(ini) and os.path.isfile(directo):
                return directo
        return r

    @staticmethod
    def _es_propia(ruta: str) -> bool:
        return os.path.normcase(os.path.dirname(ruta)) in [os.path.normcase(os.path.join(HERR, c)) for c in ("PROPIAS", "PROPIAS32")]

    def _propia(self, clave: str) -> bool:
        """La prueba usa un programa propio y está en la memoria."""
        r = self._ruta(clave)
        return self._es_propia(r) and os.path.isfile(r)

    def _suyas(self, destino: str, hwnds) -> list[int]:
        """Un mismo programa propio sirve para varias pruebas (discos / velocidad): se separan por el título."""
        if self._es_de_windows(destino) or not self._propia(destino):
            return list(hwnds)
        titulo = PROPIAS.get(destino.split(":")[0], ("",))[0] + " - PRUEBAS"
        abiertas = win.ventanas()
        return [h for h in hwnds if abiertas.get(h, "").startswith(titulo)]

    def _resultado(self, clave: str) -> dict:
        """Lo que dejó el programa propio en la carpeta de la orden ({} si todavía no hay nada)."""
        try:
            with open(os.path.join(self.carpeta, PROPIAS[clave][2]), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def _exes_de(self, clave: str) -> set[str]:
        """Nombres de todos los .exe de la carpeta de una herramienta (el lanzador y el programa real)."""
        ruta = self._ruta(clave)
        if self._es_propia(ruta):
            return {os.path.basename(ruta).lower()}
        carpeta = os.path.dirname(ruta)
        while os.path.dirname(carpeta) != HERR and os.path.dirname(carpeta) != carpeta:
            carpeta = os.path.dirname(carpeta)  # sube hasta ProgramData\<herramienta>
        res = set()
        for raiz, _dirs, archivos in os.walk(carpeta):
            res.update(a.lower() for a in archivos if a.lower().endswith(".exe"))
        return res

    def _args(self, clave: str) -> list[str]:
        clave, _, disco = clave.partition(":")
        if not self._propia(clave):
            de = ANTERIORES if clave in ANTERIORES and self._es_propia(
                os.path.join(HERR, (self.cfg["herramientas"].get(clave) or [""])[0])) else self.cfg["herramientas"]
            return list((de.get(clave) or [""])[1:])
        args = list(self.cfg["herramientas"][clave][1:])
        _titulo, opcion, archivo = PROPIAS.get(clave, ("", "", ""))
        if opcion and self.carpeta:
            ruta = os.path.join(self.carpeta, archivo)
            try:
                os.remove(ruta)   # el de una pasada anterior no cuenta
            except OSError:
                pass
            args += [opcion, ruta]
        return args + (["--disco", disco] if disco else [])

    # ------------------------------------------------------------------ pantalla de inicio
    def _limpiar(self):
        for w in self.cuerpo.winfo_children():
            w.destroy()

    def _pantalla_inicio(self):
        self._limpiar()
        c = self.cuerpo
        tk.Label(c, text="PRUEBAS", font=("Segoe UI", 26, "bold"), bg="#f4f5f7", fg="#0b5ed7").pack(anchor="w")
        tk.Label(c, text=f"Recorrido de diagnóstico con evidencia automática · v{VERSION}",
                 font=("Segoe UI", 11), bg="#f4f5f7", fg="#555").pack(anchor="w")
        if not es_admin():
            tk.Label(c, text="Sin permisos de administrador: algunas lecturas (discos, batería) pueden fallar.",
                     font=("Segoe UI", 10, "bold"), bg="#f4f5f7", fg="#d93025").pack(anchor="w", pady=(6, 0))

        form = tk.Frame(c, bg="white", highlightthickness=1, highlightbackground="#ddd")
        form.pack(fill="x", pady=14)
        tk.Label(form, text="Número de orden", font=("Segoe UI", 11, "bold"), bg="white").grid(
            row=0, column=0, sticky="w", padx=14, pady=(14, 4))
        self.ent_orden = tk.Entry(form, font=("Segoe UI", 16), width=18)
        self.ent_orden.grid(row=1, column=0, sticky="w", padx=14)
        tk.Label(form, text="Técnico", font=("Segoe UI", 11, "bold"), bg="white").grid(
            row=0, column=1, sticky="w", padx=14, pady=(14, 4))
        self.ent_tec = tk.Entry(form, font=("Segoe UI", 16), width=16)
        self.ent_tec.insert(0, self.cfg.get("tecnico", ""))
        self.ent_tec.grid(row=1, column=1, sticky="w", padx=14)
        self.var_estres = tk.BooleanVar(value=bool(self.cfg.get("estres")))
        tk.Checkbutton(form, text="Incluir pruebas de estrés (CPU, GPU, VRAM)", variable=self.var_estres,
                       bg="white", font=("Segoe UI", 10)).grid(row=2, column=0, columnspan=2, sticky="w",
                                                              padx=10, pady=8)
        tk.Button(form, text="INICIAR  ▶", font=("Segoe UI", 15, "bold"), bg="#0b5ed7", fg="white",
                  relief="flat", padx=26, pady=6, cursor="hand2", command=self._iniciar).grid(
            row=1, column=2, rowspan=2, padx=18, pady=(0, 14), sticky="e")
        extras = tk.Frame(form, bg="white")
        extras.grid(row=3, column=0, columnspan=3, sticky="w", padx=14, pady=(0, 12))
        tk.Button(extras, text="PRUEBA SUELTA (elegir una, sin orden)", font=("Segoe UI", 10, "bold"),
                  bg="#e3e6ea", relief="flat", padx=12, cursor="hand2", command=self._prueba_suelta).pack(side="left")
        tk.Button(extras, text="COMPROBAR ÓRDENES (enviar lo pendiente)", font=("Segoe UI", 10, "bold"),
                  bg="#e8710a", fg="white", relief="flat", padx=12, cursor="hand2",
                  command=self._comprobar_ordenes).pack(side="left", padx=10)
        form.grid_columnconfigure(2, weight=1)
        self.ent_orden.bind("<Return>", lambda e: self._iniciar())
        self.ent_orden.focus_set()

        red = tk.Frame(c, bg="white", highlightthickness=1, highlightbackground="#ddd")
        red.pack(fill="x", pady=(0, 12))
        tk.Label(red, text="Red Wi-Fi", font=("Segoe UI", 11, "bold"), bg="white").pack(side="left", padx=(14, 10),
                                                                                       pady=10)
        self.lbl_wifi = tk.Label(red, text="", font=("Segoe UI", 10), bg="white", fg="#333", anchor="w")
        self.lbl_wifi.pack(side="left", fill="x", expand=True)
        tk.Button(red, text="Conectar", font=("Segoe UI", 10), relief="flat", bg="#e3e6ea", padx=10,
                  command=self._reconectar_wifi).pack(side="right", padx=(0, 14))
        tk.Button(red, text="Configurar nueva red", font=("Segoe UI", 10, "bold"), relief="flat", bg="#0b5ed7",
                  fg="white", padx=12, command=self._config_wifi).pack(side="right", padx=8)

        web = tk.Frame(c, bg="white", highlightthickness=1, highlightbackground="#ddd")
        web.pack(fill="x", pady=(0, 12))
        tk.Label(web, text="Página de órdenes", font=("Segoe UI", 11, "bold"), bg="white").pack(
            side="left", padx=(14, 10), pady=10)
        self.lbl_web = tk.Label(web, text="", font=("Segoe UI", 10), bg="white", fg="#333", anchor="w")
        self.lbl_web.pack(side="left", fill="x", expand=True)
        tk.Button(web, text="Configurar", font=("Segoe UI", 10, "bold"), relief="flat", bg="#0b5ed7", fg="white",
                  padx=12, command=lambda: pagina_ui.ConfigPagina(self, self._web_guardada)).pack(side="right",
                                                                                                   padx=(8, 14))
        self._refrescar_web()

        tk.Label(c, text="Equipo detectado", font=("Segoe UI", 12, "bold"), bg="#f4f5f7").pack(anchor="w")
        self.lbl_resumen = tk.Label(c, text="", font=("Consolas", 10), bg="white", fg="#222", justify="left",
                                    anchor="nw", padx=14, pady=10, highlightthickness=1,
                                    highlightbackground="#ddd")
        self.lbl_resumen.pack(fill="both", expand=True, pady=(4, 10))
        barra = tk.Frame(c, bg="#f4f5f7")
        barra.pack(fill="x")
        for texto, fn in (("Abrir carpeta Informes", self._abrir_informes),
                          ("Editar configuración", lambda: os.startfile(CONFIG))):
            tk.Button(barra, text=texto, font=("Segoe UI", 10), relief="flat", bg="#e3e6ea", padx=10,
                      command=fn).pack(side="left", padx=(0, 8))
        self._refrescar_resumen()

    def _refrescar_resumen(self):
        if not hasattr(self, "lbl_resumen") or not self.lbl_resumen.winfo_exists():
            return
        h = self.hw
        if not self.ev_hw.is_set():
            txt = "Detectando hardware..."
        else:
            discos = "\n".join(f"{'':14}{d.get('modelo')} · {d.get('gb')} GB · {d.get('tipo')} · {d.get('bus')}"
                               f" · {d.get('salud')}" for d in h.get("discos", []))
            txt = "\n".join([
                f"{'Equipo':14}{h.get('fabricante', '')} {h.get('modelo', '')}",
                f"{'Serial':14}{h.get('serial', '')}",
                f"{'CPU':14}{h.get('cpu', '')}",
                f"{'RAM':14}{h.get('ram', '')}",
                f"{'GPU':14}{' | '.join(h.get('gpu', []))}",
                f"{'Sistema':14}{h.get('sistema', '')}",
                f"{'Discos':14}" + discos.lstrip(),
                f"{'Errores disp.':14}{len(h.get('dispositivos_error', []))}",
            ])
        lic = self.lic.get("texto", "consultando...") if self.ev_lic.is_set() else "consultando..."
        off = self.office.get("texto", "") if self.ev_office.is_set() else "consultando..."
        txt += f"\n{'Windows':14}{lic}\n{'Office':14}{off}"
        self.lbl_resumen.configure(text=txt)
        if hasattr(self, "lbl_wifi") and self.lbl_wifi.winfo_exists():
            guardada = detectar.red_guardada(WIFI_XML)
            self.lbl_wifi.configure(text=(f"Por defecto: {guardada}   ·   " if guardada else
                                          "Sin red por defecto   ·   ") + self.estado_wifi.replace("Wi-Fi: ", ""))

    def _config_wifi(self):
        WifiDialogo(self)

    def _reconectar_wifi(self):
        if not os.path.isfile(WIFI_XML):
            self._config_wifi()
            return
        self.estado_wifi = "Wi-Fi: conectando..."
        self._refrescar_resumen()

        def hilo():
            self.estado_wifi = "Wi-Fi: " + detectar.conectar_wifi(WIFI_XML)
            time.sleep(4)  # netsh responde antes de terminar de conectar
            ok, txt = detectar.wifi_estado()
            if ok:
                self.estado_wifi = "Wi-Fi: conectado · " + txt
            self.ui_async(self._refrescar_resumen)
        threading.Thread(target=hilo, daemon=True).start()

    def _abrir_informes(self):
        os.makedirs(INFORMES, exist_ok=True)
        os.startfile(INFORMES)

    # ------------------------------------------------------------------ iniciar orden
    # ------------------------------------------------------------------ página de órdenes
    def _web_configurada(self) -> bool:
        return bool((self.cfg.get("pagina") or {}).get("clave"))

    def _refrescar_web(self):
        if not hasattr(self, "lbl_web") or not self.lbl_web.winfo_exists():
            return
        p = self.cfg.get("pagina") or {}
        if not p.get("clave"):
            txt = "Sin configurar: las pruebas no se envían a la página"
        else:
            txt = (f"{p.get('empresa') or 'Clave guardada'} · {p.get('pc', '')} · "
                   + ("desbloqueada" if self.clave_pagina else "se pedirá el PIN al iniciar"))
            try:
                sin_enviar = sum(1 for c in pagina.carpetas_guardadas(INFORMES) if c["situacion"] != "enviada")
            except OSError:
                sin_enviar = 0
            if sin_enviar:
                txt += f" · ⚠ {sin_enviar} orden{'es' if sin_enviar > 1 else ''} sin enviar (COMPROBAR ÓRDENES)"
        self.lbl_web.configure(text=txt)

    def _comprobar_ordenes(self):
        if self.trabajando:
            return
        if not self._web_configurada():
            messagebox.showinfo("PRUEBAS", "La página no está configurada en este equipo: primero Página de "
                                "órdenes → Configurar.", parent=self.root)
            return
        if not self.clave_pagina:
            self.clave_pagina = pagina_ui.pedir_pin(self)
            self._refrescar_web()
            if not self.clave_pagina:
                return
        pagina_ui.ComprobarOrdenes(self, INFORMES)

    def _web_guardada(self):
        guardar_config(self.cfg)
        self._refrescar_web()
        if self.clave_pagina:
            self._reintentar_pendientes()

    def _iniciar(self):
        if self.trabajando:
            return
        escrito = self.ent_orden.get().strip()
        self.cfg["tecnico"] = self.ent_tec.get().strip()
        self.cfg["estres"] = bool(self.var_estres.get())
        guardar_config(self.cfg)
        if self._web_configurada():
            if not self.clave_pagina:
                self.clave_pagina = pagina_ui.pedir_pin(self)
                self._refrescar_web()
                if self.clave_pagina:
                    self._reintentar_pendientes()
            if self.clave_pagina:
                self._buscar_orden(escrito)
                return
            if not self._seguir_sin_pagina("No se escribió el PIN del taller."):
                return
        orden = re.sub(r"[^A-Za-z0-9_-]", "", escrito.upper())
        if not orden:
            messagebox.showwarning("PRUEBAS", "Escribe el número de orden (ej: E123).", parent=self.root)
            return
        self._arrancar(orden, None)

    def _seguir_sin_pagina(self, motivo: str) -> bool:
        return messagebox.askyesno(
            "PRUEBAS", f"{motivo}\n\nSi sigues, esta orden NO queda enlazada con la página y los resultados y las "
            "fotos no se envían solos. (Después se puede enlazar con el botón ENLAZAR CON LA PÁGINA de la "
            "revisión.)\n\n¿Seguir sin la página?", icon="warning", parent=self.root)

    def _enlazar_despues(self):
        """Orden hecha sin la página (sin PIN, ventana cerrada...): se elige su orden ahora y se envía."""
        if self.trabajando or getattr(self, "enviando", False):
            return
        if not self.clave_pagina:
            self.clave_pagina = pagina_ui.pedir_pin(self)
            if not self.clave_pagina:
                return
            self._reintentar_pendientes()
        escrito = re.sub(r"_SALIDA$", "", self.orden)
        self.lbl_envio.configure(text=f"Página: buscando la orden {escrito}...")

        def hilo():
            try:
                res, msg = pagina.buscar(self.clave_pagina, texto=escrito), ""
                msg = f"Elige la orden de la página para {self.orden} y si son pruebas de entrada o de salida:"
            except pagina.ErrorPagina as e:
                res, msg = [], e.para_tecnico()
                if e.codigo == 401:
                    self.clave_pagina = None
            self.ui_async(lambda: pagina_ui.ElegirOrden(self, res, self._enlazada_despues, msg))
        threading.Thread(target=hilo, daemon=True).start()

    def _enlazada_despues(self, eleccion):
        if not eleccion:
            self._mostrar_envio()
            return
        o, tipo = eleccion
        self.enlace = {"id": o["id"], "orden": o.get("orden", ""), "lista": o.get("lista", []), "tipo": tipo,
                       "equipo": o.get("equipo", {})}
        self.envio_estado = f"enlazada con {self.enlace['orden']} ({tipo})"
        self._guardar_estado()
        self._botones_revision(False)
        self._enviar_pagina(manual=True)

    def _buscar_orden(self, escrito: str):
        """Busca la orden en la página: por lo escrito (número o QR) o, si no se escribió nada, por la serie."""
        self.lbl_web.configure(text="Buscando la orden en la página...")

        def hilo():
            serie = ""
            if not escrito:
                self.ev_hw.wait(60)
                serie = pagina.serie_del_equipo(self.hw)
            try:
                if escrito or serie:
                    res = pagina.buscar(self.clave_pagina, texto=escrito, serie=serie)
                else:
                    res = []
                if res:
                    msg = (f"Orden encontrada {'por la serie ' + serie if serie else ''}. Confírmala:"
                           if len(res) == 1 else f"{len(res)} órdenes coinciden: elige una.")
                elif serie:
                    msg = f"No hay orden abierta con la serie {serie}. Elígela de la lista o búscala."
                elif escrito:
                    msg = f"No se encontró la orden «{escrito}». Elígela de la lista o búscala."
                else:
                    msg = "La serie de este equipo no sirve para buscar. Elige la orden de la lista o búscala."
            except pagina.ErrorPagina as e:
                res, msg = [], e.para_tecnico()
                if e.codigo == 401:
                    self.clave_pagina = None
            self.ui_async(self._refrescar_web)
            self.ui_async(lambda: pagina_ui.ElegirOrden(self, res, lambda el: self._orden_elegida(el, escrito), msg))
        threading.Thread(target=hilo, daemon=True).start()

    def _orden_elegida(self, eleccion, escrito: str):
        if not eleccion:  # 'Seguir sin la página' o se cerró la ventana
            if not self._seguir_sin_pagina("No se eligió ninguna orden de la página."):
                return
            orden = re.sub(r"[^A-Za-z0-9_-]", "", escrito.upper())
            if not orden:
                messagebox.showinfo("PRUEBAS", "Sin la página hace falta escribir el número de orden.",
                                    parent=self.root)
                return
            self._arrancar(orden, None)
            return
        o, tipo = eleccion
        enlace = {"id": o["id"], "orden": o.get("orden", ""), "lista": o.get("lista", []), "tipo": tipo,
                  "equipo": o.get("equipo", {})}
        nombre = re.sub(r"[^A-Za-z0-9_-]", "", (o.get("orden") or "").upper()) or "ORDEN"
        # entrada y salida son recorridos distintos: cada uno en su carpeta
        carpeta = f"{nombre}_SALIDA" if tipo == "salida" else nombre
        self._arrancar(self._carpeta_previa(carpeta, enlace) or carpeta, enlace)

    def _carpeta_previa(self, carpeta: str, enlace: dict) -> str | None:
        """
        Pruebas hechas antes sin la página con otro nombre ('2567' para 'OS-2567'): se ofrece usar esa carpeta
        para no repetir el recorrido.
        """
        if pagina.carpeta_orden(INFORMES, carpeta):
            return None   # la carpeta de la página ya tiene pruebas: se sigue con esa
        numero = pagina.numero_orden(carpeta)
        if not numero:
            return None
        candidatas = [c for c in pagina.carpetas_guardadas(INFORMES)
                      if c["nombre"] != carpeta and pagina.numero_orden(c["nombre"]) == numero
                      and (not c["enlace"] or c["enlace"].get("id") == enlace["id"])
                      and (pagina.es_salida(c["nombre"]) == pagina.es_salida(carpeta) or not c["enlace"])]
        for c in candidatas:
            total = f" de {c['total']}" if c["total"] else ""
            fecha = datetime.datetime.fromtimestamp(c["fecha"]).strftime("%d/%m/%Y %H:%M") if c["fecha"] else ""
            if messagebox.askyesno(
                    "PRUEBAS", f"Ya hay pruebas de esta orden hechas sin la página en la carpeta «{c['nombre']}» "
                    f"({c['hechas']}{total} pruebas, {fecha}).\n\n¿Usar esa carpeta y enlazarla con "
                    f"{enlace.get('orden')} ({enlace.get('tipo')})? (No = carpeta nueva «{carpeta}»)",
                    parent=self.root):
                return c["nombre"]
        return None

    def _reintentar_pendientes(self):
        """Envíos que quedaron sin confirmar (sin internet, programa cerrado): se reintentan con su mismo envio_id."""
        clave = self.clave_pagina

        def hilo():
            for carpeta, envio in pagina.pendientes(INFORMES):
                try:
                    pagina.ejecutar_envio(clave, carpeta, envio)
                except pagina.ErrorPagina:
                    continue
        if clave:
            threading.Thread(target=hilo, daemon=True).start()

    def _enviar_pagina(self, manual: bool = False, guardado: bool = False):
        """Arma el envío (resultados + reporte PDF + fotos) y lo manda en segundo plano, con reintentos."""
        if manual and self.enlace and not self.clave_pagina and self._web_configurada():
            self.clave_pagina = pagina_ui.pedir_pin(self)
        if not self.enlace or not self.clave_pagina:
            if manual:
                messagebox.showinfo("PRUEBAS", "Esta orden no está enlazada con la página (o falta el PIN).",
                                    parent=self.root)
            return
        if getattr(self, "enviando", False):
            if manual:
                messagebox.showinfo("PRUEBAS", "Ya se está enviando a la página: espera a que termine.",
                                    parent=self.root)
            return
        self.enviando = True
        datos = self._datos_reporte()
        # el reporte que quedó al hacer las pruebas (hardware del equipo probado), si se envía después o desde otro PC
        previo = pagina._leer_json(os.path.join(self.carpeta, "resultado.json"))
        otro_pc = (previo.get("hardware") or {}).get("serial") != (self.hw or {}).get("serial")
        if guardado or otro_pc:
            if previo.get("pasos"):
                datos = {**previo, "pasos": datos["pasos"]}   # los resultados, como están ahora
        carpeta, orden, enlace = self.carpeta, self.orden, dict(self.enlace)

        def estado(txt):
            self.envio_estado = txt
            self.ui_async(self._mostrar_envio)

        def hilo():
            try:
                self._enviar_datos(carpeta, orden, enlace, datos, estado)
            finally:
                self.enviando = False
        threading.Thread(target=hilo, daemon=True).start()

    def _enviar_datos(self, carpeta: str, orden: str, enlace: dict, datos: dict, estado,
                      reintentos: tuple = pagina.REINTENTOS) -> bool:
        """
        Arma y manda el envío de una carpeta (corre en un hilo). 'datos' es lo del reporte: el de la orden abierta
        o el resultado.json guardado (con el hardware del equipo que se probó). Devuelve True si quedó confirmado.
        """
        clave = self.clave_pagina
        limite = pagina.limite_archivos(self.cfg.get("pagina") or {})
        pc = (self.cfg.get("pagina") or {}).get("pc") or "USB taller"
        estado("Preparando el envío a la página (reporte PDF y fotos)...")
        aida = bool(reporte.informe(carpeta, orden, "AIDA"))
        resultados, origen = pagina.armar_resultados(datos["pasos"], enlace["lista"], aida)
        if not resultados:
            estado("Ninguna prueba coincide con la lista de la orden: no se envió nada.")
            return False
        notas: list[str] = []
        extra: dict = {}
        archivos = pagina.armar_archivos(carpeta, orden, origen, datos, limite,
                                         pagina.ya_subidos(carpeta, enlace["tipo"]), notas, extra)
        envio = pagina.nuevo_envio(carpeta, enlace, enlace["tipo"], pc, VERSION, resultados, archivos)
        envio.update(extra, notas=notas)
        pagina.guardar_envio(carpeta, envio)
        for espera in (0,) + tuple(reintentos):
            if espera:
                estado(f"Sin respuesta de la página: se reintenta en {espera // 60 or espera}"
                       f"{' min' if espera >= 60 else ' s'}...")
                time.sleep(espera)
            try:
                pagina.ejecutar_envio(clave, carpeta, envio, aviso=estado)
            except pagina.ErrorPagina as e:
                if e.codigo == 401:
                    self.clave_pagina = None
                if not e.reintentar:
                    estado(e.para_tecnico())
                    return False
                continue
            self._registro_envio(carpeta, envio)
            txt = pagina.resumen(envio)
            # lo que dice 'confirmar' (con las fotos ya subidas); el 'enviar' lo calcula ANTES de subirlas
            conf = envio.get("confirmacion") or {}
            faltan = conf["faltan_evidencia"] if conf.get("faltan_evidencia") is not None else \
                (envio.get("respuesta") or {}).get("faltan_evidencia")
            if faltan:
                txt += " · ⚠ Falta foto en: " + ", ".join(faltan)
            estado(txt)
            return True
        estado("No se pudo enviar (sin internet). Queda guardado: usa COMPROBAR ÓRDENES cuando haya conexión.")
        return False

    def _registro_envio(self, carpeta: str, envio: dict):
        """Lo que la página no tomó y por qué (se deja en la carpeta de la orden, sin la clave)."""
        r = envio.get("respuesta") or {}
        lineas = [f"[{datetime.datetime.now():%Y-%m-%d %H:%M}] {envio.get('tipo')} {envio.get('orden')} "
                  f"envio {envio.get('envio_id')}: {r.get('aplicadas')} aplicadas, cuenta {r.get('cuenta')}, "
                  f"archivos guardados {(envio.get('confirmacion') or {}).get('guardados')}"]
        for nombre, motivo in (r.get("ignorados") or {}).items():
            lineas.append(f"   ignorado: {nombre}: {motivo}")
        for pos, motivo in ((envio.get("confirmacion") or {}).get("rechazados") or {}).items():
            lineas.append(f"   archivo rechazado #{pos}: {motivo}")
        for nota in envio.get("notas") or []:
            lineas.append(f"   no enviado: {nota}")
        try:
            with open(os.path.join(carpeta, "pagina_registro.txt"), "a", encoding="utf-8") as fh:
                fh.write("\n".join(lineas) + "\n")
        except OSError:
            pass

    def _mostrar_envio(self):
        if hasattr(self, "lbl_envio") and self.lbl_envio.winfo_exists():
            self.lbl_envio.configure(text=("Página: " + self.envio_estado) if self.envio_estado else "")

    def _arrancar(self, orden: str, enlace: dict | None):
        self.suelta = False
        self.enlace = enlace
        self.envio_estado = ""
        self.orden = orden
        self.carpeta = os.path.join(INFORMES, orden)
        os.makedirs(os.path.join(self.carpeta, "fotos"), exist_ok=True)
        self.resultados = {}
        self.pasos = self._armar_pasos()
        estado_previo = os.path.join(self.carpeta, "estado.json")
        previo = {}
        if os.path.isfile(estado_previo):
            try:
                with open(estado_previo, encoding="utf-8") as fh:
                    previo = json.load(fh)
            except (OSError, ValueError):
                previo = {}
        guardados = previo.get("resultados") or {}
        if any((r or {}).get("estado") for r in guardados.values()):
            # se cuentan de verdad las que faltan, con la lista de pruebas de ahora
            faltan = [p.nombre for p in self.pasos if p.en_reporte and not (guardados.get(p.id) or {}).get("estado")]
            if faltan:
                lista = "\n".join(f"   • {n}" for n in faltan[:12]) + ("\n   ..." if len(faltan) > 12 else "")
                pregunta = (f"La orden {orden} ya tiene pruebas guardadas. Le falta{'n' if len(faltan) > 1 else ''} "
                            f"{len(faltan)}:\n\n{lista}\n\n¿Continuar solo con esa{'s' if len(faltan) > 1 else ''}? "
                            "(No = empezar de cero)")
            else:
                pregunta = (f"La orden {orden} ya tiene TODAS las pruebas hechas.\n\n¿Abrir la revisión con lo que "
                            "ya está? (No = empezar de cero)")
            if messagebox.askyesno("PRUEBAS", pregunta, parent=self.root):
                self.resultados = guardados
                if self.enlace is None and previo.get("enlace"):
                    self.enlace = previo["enlace"]  # la orden ya estaba enlazada con la página
                if not faltan:   # nada por hacer: directo a la revisión, sin abrir herramientas
                    self._lanzar_informes()   # el de batería (segundos) para el reporte; AIDA64 solo si no está
                    self._pantalla_revision()
                    self.lbl_estado.configure(text="Todas las pruebas están hechas")
                    self._guardar_estado()   # queda guardado el enlace (p. ej. carpeta '2567' -> OS-2567)
                    info = pagina.carpeta_orden(INFORMES, orden) or {}
                    if self.enlace and info.get("situacion") != "enviada":
                        # se hizo sin internet o sin enlazar: se envía ahora, con el reporte guardado de ese equipo
                        if not info.get("tiene_datos"):
                            self._generar_reporte(False)
                        self._enviar_pagina(guardado=True)
                    return
        self._lanzar_informes()
        self._pantalla_revision(en_curso=True)
        self.root.iconify()
        self._trabajar(self._recorrido)

    def _prueba_suelta(self):
        """Pruebas sueltas: sin orden ni página, se elige cualquier prueba de la lista y se corre sola."""
        if self.trabajando:
            return
        self.cfg["tecnico"] = self.ent_tec.get().strip()
        self.cfg["estres"] = bool(self.var_estres.get())
        guardar_config(self.cfg)
        self.suelta = True
        self.enlace, self.envio_estado = None, ""
        self.orden = "SUELTA_" + datetime.datetime.now().strftime("%Y%m%d_%H%M")
        self.carpeta = os.path.join(INFORMES, self.orden)
        os.makedirs(os.path.join(self.carpeta, "fotos"), exist_ok=True)
        self.resultados = {}
        self.pasos = self._armar_pasos()
        self._lanzar_informes(aida=False)   # el de batería es rápido y lo usa 'Salud de batería'
        self._pantalla_revision()
        self.lbl_estado.configure(text="Pruebas sueltas: elige una y pulsa PROBAR ESTA (o doble clic)")

    def _lanzar_informes(self, aida: bool = True):
        """Informe de batería y de hardware en segundo plano (no necesitan al técnico)."""
        def bateria():
            self.bat = detectar.reporte_bateria(os.path.join(self.carpeta, f"{self.orden}_BATERIA.html"),
                                                os.path.join(self.carpeta, "bateria.xml"))
            self.ev_bat.set()
        self.ev_bat.clear()
        threading.Thread(target=bateria, daemon=True).start()
        if not aida:
            return
        aida = self._ruta("aida")
        destino = os.path.join(self.carpeta, f"{self.orden}_AIDA.html")
        if self._propia("aida"):
            if not reporte.informe(self.carpeta, self.orden, "AIDA"):
                carpeta = self.carpeta

                def informe():
                    # se espera un momento a que Temperaturas esté midiendo: así el informe trae también la CPU
                    fin = time.time() + 45
                    while time.time() < fin and not os.path.isfile(os.path.join(carpeta, "temperaturas.json")):
                        time.sleep(1)
                    try:
                        subprocess.run([aida, "--salida", destino], timeout=180)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                threading.Thread(target=informe, daemon=True).start()
            return
        if os.path.isfile(aida) and not reporte.informe(self.carpeta, self.orden, "AIDA"):
            try:
                subprocess.Popen([aida, "/R", destino, "/HTML", "/QUICK", "/SILENT", "/EXIT"],
                                 cwd=os.path.dirname(aida))
            except OSError:
                pass

    def _trabajar(self, fn, *a):
        def hilo():
            self.trabajando = True
            self.cancelar = False
            try:
                fn(*a)
            except Exception:  # noqa: BLE001
                err = traceback.format_exc()
                try:
                    with open(os.path.join(INFORMES, "pruebas_error.log"), "a", encoding="utf-8") as fh:
                        fh.write(f"\n[{datetime.datetime.now()}] v{VERSION}\n{err}")
                except OSError:
                    pass
                self.ui_async(messagebox.showerror, "PRUEBAS", "Ocurrió un error (se guardó en "
                              "Informes\\pruebas_error.log):\n\n" + err.splitlines()[-1])
            finally:
                self.trabajando = False
                self.ui_async(self.barra.ocultar)
                self.ui_async(self._fin_trabajo)
        threading.Thread(target=hilo, daemon=True).start()

    # ------------------------------------------------------------------ las pruebas
    def _armar_pasos(self) -> list[Paso]:
        P = Paso
        temp, vel = self._propia("temperatura"), self._propia("hdtune")
        pasos = [
            P("fondo_temp", "Temperaturas (registra máximos todo el recorrido)", herramienta="temperatura",
              tipo="fondo", en_reporte=False),
            P("prep_hdtune", "Lectura y escritura del SSD", herramienta="hdtune", en_reporte=False,
              tipo="fondo" if vel else "preparar",   # la propia arranca sola y mide mientras se hace lo demás
              texto="Pulsa START en la pestaña Benchmark y luego CONTINUAR. Sigue corriendo mientras haces "
                    "las demás pruebas."),
            P("teclado", "Teclado", "Presiona todas las teclas. Cuando estén todas marcadas pulsa OK.", "teclado"),
            P("touchpad", "Touchpad", "Dibuja, clic izquierdo, clic derecho y desplaza con dos dedos. "
              "Se aprueba sola.", poll=self._poll_touchpad),
            P("pantalla", "Pantalla", "Revisa píxeles muertos, manchas y fugas de luz en cada color.", "pantalla"),
            P("camara", "Cámara web", "Comprueba que se vea la imagen. La foto queda con la vista de la cámara.",
              "" if detectar.ANTIGUO else "microsoft.windows.camera:", auto=self._auto_camara),
            P("microfono", "Micrófono", "Graba unos segundos y reproduce.", "microfono"),
            P("sonido", "Parlantes", "Escucha el parlante izquierdo y el derecho.", "sonido"),
            P("jack", "Jack de audio (audífonos)", "Conecta audífonos y comprueba que se escuche por ellos.",
              "sonido"),
            P("carga", "Carga de batería", "Conecta el cargador. Se aprueba sola al detectar que carga.",
              auto=self._auto_carga, poll=self._poll_carga, evidencia=[("ms-settings:batterysaver", 2.0)]),
            P("red", "Puerto de red (cable)", "Conecta el cable de red. Se aprueba sola al detectar enlace.",
              auto=self._auto_red, poll=self._poll_red, evidencia=[("ms-settings:network-ethernet", 1.5)]),
            P("wifi", "Wi-Fi", "Conéctate a una red Wi-Fi. Se aprueba sola al tener internet.",
              auto=self._auto_wifi, poll=self._poll_wifi, evidencia=[("ms-settings:network-wifi", 1.5)]),
            P("bluetooth", "Bluetooth", "Si el equipo no trae Bluetooth, marca N/A.", "ms-settings:bluetooth",
              auto=self._auto_bluetooth, evidencia=[("ms-settings:bluetooth", 1.5)]),
            P("hdmi", "Video HDMI/VGA", "Conecta un monitor por HDMI/VGA. Se aprueba sola al detectarlo.",
              auto=self._auto_hdmi, poll=self._poll_hdmi, todas=True),
            P("usb", "Puertos USB", "Conecta una memoria en cada puerto, uno por uno, y pulsa OK.",
              "shell:MyComputerFolder", auto=self._auto_usb, poll=self._poll_usb),   # 'Este equipo' para la foto
            P("dvd", "Unidad DVD/CD", "Inserta un disco y comprueba que se lea.", auto=self._auto_dvd),
            P("controladores", "Controladores", auto=self._auto_controladores,
              evidencia=[("devmgmt.msc", 1.5)]),
            P("licencia", "Licencia de Windows", auto=self._auto_licencia,
              evidencia=[("ms-settings:activation", 2.0)]),
            P("office", "Licencia de Office", auto=self._auto_office),
            P("discos", "Salud de discos (SMART)", auto=self._auto_discos,
              evidencia=[("discos", 2.0)] if self._propia("discos") else [("cdi", 2.0), ("hdsentinel", 5.0)]),
            P("hdtune", "Lectura y escritura del SSD", "Se aprueba sola si no hay errores." if vel else
              "Revisa la gráfica: sin caídas a cero ni bloques dañados.", "hdtune", tipo="revisar", ref="prep_hdtune",
              auto=self._auto_velocidad if vel else None, poll=self._poll_velocidad if vel else None),
            P("bateria", "Salud de batería", auto=self._auto_bateria),
        ]
        if self.cfg.get("estres"):
            pasos += [
                P("estres_cpu", "Esfuerzo del procesador", "Corre 5 minutos y se detiene sola.", "estres_cpu"),
                P("estres_ram", "Memoria RAM", "Corre 5 minutos y se detiene sola.", "estres_ram"),
                P("estres_gpu", "Esfuerzo de la tarjeta de video", "Corre 5 minutos y se detiene sola.", "estres_gpu"),
                P("estres_vram", "Memoria de video", "Corre 5 minutos y se detiene sola.", "estres_vram"),
            ]
            for p in pasos:
                if p.id.startswith("estres_") and self._propia(p.id):
                    p.poll = lambda clave=p.id: self._poll_estres(clave)
        if temp:
            pasos.append(P("temperatura", "Temperaturas", "Revisa las máximas de todo el recorrido y pulsa OK o FALLA.",
                           "temperatura", tipo="revisar", ref="fondo_temp", poll=self._poll_temperaturas))
            return pasos
        pasos.append(P("temperatura", "Temperatura CPU/GPU", "Revisa la columna Max de HWMonitor "
                       "(registró todo el recorrido). Al pulsar OK se dejan solo las temperaturas de CPU y GPU "
                       "y se toma la foto.",
                       "temperatura", tipo="revisar", ref="fondo_temp", maximizar=True, paginas=True))
        return pasos

    def _recorrido(self, solo: Paso | None = None):
        pasos = [solo] if solo else self.pasos
        for paso in pasos:
            if self.cancelar:
                break
            if not solo and paso.en_reporte and self.resultados.get(paso.id, {}).get("estado"):
                continue  # ya hecho (continuar orden)
            if not solo and not paso.en_reporte and self._ya_hecho_lo_que_prepara(paso):
                continue  # HWMonitor / HD Tune de fondo: solo si su prueba sigue pendiente
            self.ui_async(self._marcar_actual, paso.id)
            self._ejecutar(paso)
        for hwnds in self.largas.values():
            win.cerrar_del_todo(hwnds, HERR)
        self.largas = {}
        self._guardar_estado()
        self.ui(self._generar_reporte, False)
        if not solo and self.enlace:
            self.ui(self._enviar_pagina)  # sola al terminar el recorrido

    def _pendientes(self) -> list[Paso]:
        return [p for p in self.pasos if p.en_reporte and not (self.resultados.get(p.id) or {}).get("estado")]

    def _ya_hecho_lo_que_prepara(self, paso: Paso) -> bool:
        """Un paso de fondo o de preparación sobra si todas las pruebas que lo usan ya tienen resultado."""
        usan = [p for p in self.pasos if p.ref == paso.id]
        return bool(usan) and all((self.resultados.get(p.id) or {}).get("estado") for p in usan)

    def _titulo(self, paso: Paso) -> str:
        visibles = [p for p in self.pasos if p.en_reporte]
        n = visibles.index(paso) + 1 if paso in visibles else 0
        return f"{n}/{len(visibles)} · {paso.nombre.upper()}" if n else paso.nombre.upper()

    def _ejecutar(self, paso: Paso):
        if paso.id == "prep_hdtune" and self._propia("hdtune") and self._auto_velocidad()[0]:
            return   # sin SSD no hay nada que medir
        if paso.tipo == "fondo":
            hw = self._abrir(paso.herramienta)
            self.largas[paso.id] = hw or []

            def esconder():
                # HWMonitor solo registra los máximos: se deja minimizado (a veces se vuelve a abrir al terminar
                # de cargar, por eso se insiste unos segundos)
                exes = self._exes_de(paso.herramienta) | (HWMONITOR_EXES if paso.herramienta == "temperatura" else set())
                fin = time.time() + 12
                while time.time() < fin:
                    if self.largas.get(paso.id) is None:
                        return   # ya se está revisando o se cerró
                    propias = self._suyas(paso.herramienta, [h for h in win.ventanas() if win.exe_de(h) in exes
                                                             and not win.es_aviso(h)])
                    if propias:
                        self.largas[paso.id] = propias   # su ventana real (no la de carga)
                    for h in propias:
                        if not win.user32.IsIconic(h):
                            win.minimizar(h)
                    time.sleep(0.5)
            threading.Thread(target=esconder, daemon=True).start()
            return
        if paso.tipo == "preparar":
            hw = self._abrir(paso.herramienta)
            if hw is None:
                return  # herramienta no instalada
            self.largas[paso.id] = hw
            self._barra(paso, paso.texto, "continuar", foco=hw)
            return

        detalle, info = "", paso.texto
        inicio = time.time()
        if paso.auto:
            estado, detalle = paso.auto()
            if estado:
                self.ui(self.barra.mostrar, self._titulo(paso), detalle, "auto")
                self.ui(self.barra.marcar, estado, "Automático: " + detalle)
                fotos = self._evidencia(paso) if estado != "N/A" else []
                self._guardar(paso, estado, detalle, "", fotos)
                return
            if detalle:
                info = detalle + ("\n" + paso.texto if paso.texto else "")

        if paso.tipo == "revisar":
            # la herramienta quedó abierta desde el inicio (HWMonitor, HD Tune): se trae al frente
            hw = [h for h in self.largas.pop(paso.ref, []) if win.existe(h)] or self._abrir(paso.herramienta) or []
        elif paso.id == "touchpad":
            self.touch = self.ui(Touchpad, self.root)
            hw = []
        elif paso.herramienta:
            hw = self._abrir(paso.herramienta)
            if hw is None:
                info = f"No se encontró la herramienta ({paso.herramienta}).\n" + info
                hw = []
        else:
            hw = []
        if hw:
            win.al_frente(max(hw, key=win.area), maximizar=paso.maximizar)

        estado, comentario, fotos, ultimo = self._barra(paso, info, "decision", foco=hw, poll=paso.poll)
        if paso.id == "touchpad" and self.touch:
            self.ui(self.touch.cerrar)
            self.touch = None
        win.cerrar_del_todo(hw, HERR)
        if paso.id == "microfono":
            self._borrar_grabaciones(inicio)
        if estado == "TERMINAR":
            self.cancelar = True
            return
        if paso.poll and paso.id in PROPIAS and self._propia(paso.id):
            ultimo = paso.poll()[1]   # al cerrarse deja el resultado final
        if paso.poll and ultimo:
            detalle = ultimo
        self._guardar(paso, estado, detalle, comentario, fotos)

    def _barra(self, paso: Paso, info: str, modo: str, foco=None, poll=None):
        """Muestra la barra y espera al técnico (o a que 'poll' detecte la prueba). Toma las fotos."""
        self.ev_decision.clear()
        self.decision = None
        self.ui(self.barra.mostrar, self._titulo(paso), info, modo)
        if foco:
            time.sleep(0.2)
            win.al_frente(max(foco, key=win.area))
        fotos: list[str] = []
        ultimo, t_poll, d = "", 0.0, None
        while True:
            if self.ev_decision.wait(0.3):
                d = self.decision
                self.ev_decision.clear()
                if d == "FOTO":
                    f = self._foto(paso)
                    if f:
                        fotos.append(f)
                    continue
                break
            if poll and time.time() - t_poll > 1.2:
                t_poll = time.time()
                ok, txt = poll()
                if txt != ultimo:
                    ultimo = txt
                    self.ui_async(self.barra.info, txt + ("\n" + paso.texto if paso.texto else ""))
                if ok:
                    d = "OK"
                    break
        if modo == "continuar" or d == "TERMINAR":
            return d, "", fotos, ultimo
        comentario = ""
        if d in ("OK", "FALLA"):
            self.ui(self.barra.marcar, d, ultimo if d == "OK" and ultimo else "")
            time.sleep(0.35)
            vivas = [h for h in (foco or []) if win.existe(h)]
            if vivas and not paso.paginas:
                win.al_frente(max(vivas, key=win.area))   # la ventana de la prueba adelante para la foto
                time.sleep(0.3)
            if paso.paginas and vivas:
                h = max(vivas, key=win.area)
                # HWMonitor: se dejan abiertas solo las temperaturas de CPU y GPU -> 1 foto (máx. 2)
                compacto = paso.id == "temperatura" and win.solo_temperaturas(h)
                fotos += self._fotos_paginas(paso, h, 1 if compacto else 2)
            else:
                f = self._foto(paso)
                if f:
                    fotos.append(f)
        if d == "FALLA":
            self.ev_comentario.clear()
            self.ui(self.barra.pedir_comentario)
            self.ev_comentario.wait()
            comentario = self.comentario
        return d, comentario, fotos, ultimo

    def _evidencia(self, paso: Paso) -> list[str]:
        """Abre la ventana que demuestra un resultado automático, le toma la foto y la cierra."""
        fotos = []
        for destino, espera in paso.evidencia:
            ya_abiertas = self._ventanas_de(destino)
            antes = set(win.ventanas())
            if ya_abiertas:
                nuevas = ya_abiertas   # ya estaba abierta: no se abre otra vez, se usa esa
            elif not self._lanzar(destino):
                continue
            else:
                nuevas = win.esperar_nuevas(antes, timeout=12)
            if ya_abiertas:
                visibles = ya_abiertas
            elif not self._es_de_windows(destino):
                # herramienta portable (CrystalDiskInfo, Hard Disk Sentinel): se espera SU ventana, aunque tarde en
                # salir o ya estuviera abierta, y se cierran sus avisos (cuenta regresiva de evaluación, 'Close')
                principales = win.esperar_sin_avisos(self._exes_de(destino),
                                                     timeout=30 if destino in AVISOS_AL_ABRIR else 25)
                principales = self._suyas(destino, principales)   # la de velocidad puede estar midiendo: no se toca
                nuevas = list(dict.fromkeys(self._suyas(destino, nuevas) + principales))
                visibles = [h for h in principales if win.existe(h) and not win.es_aviso(h)]
            else:
                visibles = nuevas
            if not visibles:
                win.cerrar_del_todo(nuevas, HERR)
                continue  # sin la ventana la foto sería del escritorio: no sirve
            win.al_frente(max(visibles, key=win.area))
            time.sleep(espera)
            win.al_frente(max(visibles, key=win.area))
            time.sleep(0.3)
            f = self._foto(paso)
            if f:
                fotos.append(f)
            win.cerrar_del_todo(nuevas, HERR)
            time.sleep(0.3)
        # sin ventana que lo muestre (batería, Office...) no se toma foto: la del escritorio no demuestra nada; la
        # batería va con su informe y lo demás con el detalle en el reporte
        return fotos

    def _ruta_foto(self, paso: Paso) -> str:
        visibles = [p for p in self.pasos if p.en_reporte]
        n = visibles.index(paso) + 1 if paso in visibles else 0
        k = len([f for f in os.listdir(os.path.join(self.carpeta, "fotos")) if f.startswith(f"{n:02d}_{paso.id}_")])
        return f"fotos/{n:02d}_{paso.id}_{k + 1}.jpg"

    def _fotos_paginas(self, paso: Paso, hwnd: int, maximo: int = 8) -> list[str]:
        """Sube al inicio de la ventana y toma una foto por página bajando con la rueda, hasta que ya no baje."""
        self.ui(self.barra.a_la_derecha, True)
        try:
            return self._fotos_paginas_(paso, hwnd, maximo)
        finally:
            self.ui(self.barra.a_la_derecha, False)

    def _fotos_paginas_(self, paso: Paso, hwnd: int, maximo: int) -> list[str]:
        from PIL import ImageChops
        win.al_frente(hwnd)
        win.rueda(hwnd, 60)  # al principio de la lista
        fotos: list[str] = []
        previa = None
        for _ in range(maximo):
            img = win.captura_imagen(paso.todas)
            if img is None:
                self.ui_async(self.barra.info, "⚠ No se pudo tomar la foto (¿pantalla bloqueada?). Usa FOTO EXTRA.")
                break
            x0, y0, x1, y1 = win.rect(hwnd)
            caja = (max(0, x0), max(0, y0), min(img.width, x1), min(img.height, y1))
            zona = img.crop(caja) if caja[2] > caja[0] and caja[3] > caja[1] else img
            if previa is not None and ImageChops.difference(zona, previa).getbbox() is None:
                break  # ya no baja más: la última foto ya muestra el final
            rel = self._ruta_foto(paso)
            img.save(os.path.join(self.carpeta, rel), "JPEG", quality=82, optimize=True)
            fotos.append(rel)
            previa = zona
            win.rueda(hwnd, -8)  # menos de una página, para que las fotos se traslapen
        return fotos

    def _foto(self, paso: Paso) -> str | None:
        rel = self._ruta_foto(paso)
        if win.capturar(os.path.join(self.carpeta, rel), paso.todas):
            return rel
        self.ui_async(self.barra.info, "⚠ No se pudo tomar la foto (¿pantalla bloqueada?). Usa FOTO EXTRA.")
        return None

    def _borrar_grabaciones(self, desde: float):
        """
        La prueba de micrófono (Moo0 VoiceRecorder) deja la grabación en el escritorio ('Comp Voice ....mp3').
        Se borran solo los audios creados durante la prueba, en el escritorio, Documentos, Música y la carpeta del
        grabador.
        """
        carpetas = {os.path.dirname(self._ruta("microfono"))}
        for csidl in (0x10, 0x19, 0x05, 0x0D):   # escritorio, escritorio público, Documentos, Música
            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0 and buf.value:
                carpetas.add(buf.value)
        time.sleep(1.0)   # que el grabador termine de escribir el archivo al cerrarse
        for carpeta in carpetas:
            try:
                nombres = os.listdir(carpeta)
            except OSError:
                continue
            for nombre in nombres:
                ruta = os.path.join(carpeta, nombre)
                if not nombre.lower().endswith((".mp3", ".wav", ".ogg", ".wma", ".m4a")):
                    continue
                try:
                    if os.path.isfile(ruta) and os.path.getctime(ruta) >= desde - 2:
                        os.remove(ruta)
                except OSError:
                    pass

    def _limpiar_lanzador(self, destino: str, ruta: str):
        """
        Los portables (FC Portables / PortableApps) dejan 'PortableApps.comLauncherRuntimeData-*.ini' mientras corren.
        Si la vez anterior no se cerraron bien, al abrir dicen 'did not close properly... start again manually' y NO
        abren el programa. Si no hay ninguno corriendo, ese archivo sobra: se borra antes de abrir.
        """
        if not ruta.lower().endswith(".exe"):
            return
        data = os.path.join(os.path.dirname(ruta), "Data")
        try:
            sobrantes = [n for n in os.listdir(data) if n.lower().startswith("portableapps.comlauncherruntimedata")]
        except OSError:
            return
        if not sobrantes:
            return
        try:
            lista = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=15,
                                   creationflags=0x08000000).stdout.lower()
        except (OSError, subprocess.TimeoutExpired):
            return
        corriendo = {ln.split('","')[0].strip('"') for ln in lista.splitlines() if ln}
        if corriendo & self._exes_de(destino):
            return
        for n in sobrantes:
            try:
                os.remove(os.path.join(data, n))
            except OSError:
                pass

    @staticmethod
    def _es_de_windows(destino: str) -> bool:
        return destino.startswith(("ms-settings:", "microsoft.windows.camera:", "shell:")) or destino.endswith(".msc")

    def _lanzar(self, destino: str) -> bool:
        if destino.startswith("shell:"):
            try:
                subprocess.Popen(["explorer.exe", destino])
                return True
            except OSError:
                return False
        if self._es_de_windows(destino):
            try:
                if detectar.ANTIGUO and destino in PANEL:
                    subprocess.Popen(["control.exe", *PANEL[destino]])
                    return True
                os.startfile(destino)
                return True
            except OSError:
                return False
        ruta, args = self._ruta(destino), self._args(destino)
        if not ruta or not os.path.exists(ruta):
            return False
        self._limpiar_lanzador(destino, ruta)
        try:
            if ruta.lower().endswith(".exe"):
                try:
                    subprocess.Popen([ruta, *args], cwd=os.path.dirname(ruta))
                except OSError as exc:
                    if getattr(exc, "winerror", None) != 740:  # 740 = pide administrador: que Windows pregunte
                        raise
                    return ctypes.windll.shell32.ShellExecuteW(None, "open", ruta, subprocess.list2cmdline(args),
                                                               os.path.dirname(ruta), 1) > 32
            else:
                os.startfile(ruta)
            return True
        except OSError:
            return False

    def _ventanas_de(self, destino: str) -> list[int]:
        """Ventanas que ya tiene abiertas esa herramienta portable (para no abrirla dos veces)."""
        if self._es_de_windows(destino):
            return []
        ruta = self._ruta(destino)
        if not ruta or not ruta.lower().endswith(".exe") or not os.path.isfile(ruta):
            return []
        exes = self._exes_de(destino)
        return self._suyas(destino, [h for h in win.ventanas() if win.exe_de(h) in exes and not win.es_aviso(h)])

    def _abrir(self, destino: str) -> list[int] | None:
        """Abre la herramienta y devuelve sus ventanas nuevas (None si no está instalada)."""
        ya = self._ventanas_de(destino)
        if ya:
            return ya   # ya estaba abierta (HD Tune, HWMonitor...): se usa esa, no se abre otra
        if destino == "temperatura" and not self._propia(destino):
            self._preparar_hwmonitor()
        antes = set(win.ventanas())
        if not self._lanzar(destino):
            return None
        if destino == "temperatura" and not self._propia(destino):
            # si aun así sale el aviso de actualización, se le da 'Continuar' solo
            threading.Thread(target=win.auto_continuar, args=(HWMONITOR_EXES, 40), daemon=True).start()
        return win.esperar_nuevas(antes, timeout=20)

    def _preparar_hwmonitor(self):
        """
        HWMonitor pregunta por actualizaciones cuando no encuentra su configuración (el .BAT viejo borraba Data).
        Se deja UPDATES=0 en la configuración actual y en la de fábrica del portable.
        """
        carpeta = os.path.dirname(self._ruta("temperatura"))
        for rel in (("Data", "hwmonitorw.ini"), ("App", "DefaultData", "hwmonitorw.ini"),
                    ("App", "HWMonitor", "hwmonitorw.ini")):
            ruta = os.path.join(carpeta, *rel)
            if rel[-2] == "HWMonitor" and not os.path.isfile(ruta):
                continue  # solo existe mientras HWMonitor está abierto
            if not os.path.isfile(ruta):
                try:  # nuevo en UTF-16 con BOM, como los crea HWMonitor
                    os.makedirs(os.path.dirname(ruta), exist_ok=True)
                    with open(ruta, "w", encoding="utf-16") as fh:
                        fh.write("[HWMonitor]\r\n")
                except OSError:
                    continue
            # la API de Windows respeta la codificación del .ini (UTF-16 o ANSI)
            ctypes.windll.kernel32.WritePrivateProfileStringW("HWMonitor", "UPDATES", "0", ruta)

    def _guardar(self, paso: Paso, estado: str, detalle: str, comentario: str, fotos: list[str]):
        self.resultados[paso.id] = {"estado": estado, "detalle": detalle, "comentario": comentario,
                                    "fotos": fotos}
        self._guardar_estado()
        self.ui_async(self._refrescar_tabla)

    def _guardar_estado(self):
        try:
            with open(os.path.join(self.carpeta, "estado.json"), "w", encoding="utf-8") as fh:
                json.dump({"orden": self.orden, "resultados": self.resultados, "enlace": self.enlace}, fh,
                          ensure_ascii=False, indent=1)
        except OSError:
            pass

    # ------------------------------------------------------------------ detecciones de cada prueba
    def _auto_camara(self):
        self.ev_hw.wait(60)
        if not self.hw.get("camara"):
            return None, "⚠ Windows no detecta ninguna cámara."
        if detectar.ANTIGUO:
            return None, "Este Windows no trae programa de cámara: ábrela con el del fabricante."
        return None, ""

    def _auto_carga(self):
        e = win.energia()
        if not e["bateria"]:
            self.ev_hw.wait(60)
            if not self.hw.get("bateria"):
                return "N/A", "Equipo sin batería"
        ok, txt = self._poll_carga()
        return ("OK", txt) if ok else (None, txt)

    def _poll_carga(self):
        e = win.energia()
        p = e["porcentaje"]
        if e["cargador"] and e["cargando"]:
            return True, f"Cargador conectado, cargando ({p} %)"
        if e["cargador"] and p is not None and p >= 95:
            return True, f"Cargador conectado, batería llena ({p} %)"
        if e["cargador"]:
            return False, f"⚠ Cargador conectado pero NO carga ({p} %)"
        return False, f"Sin cargador ({p} %)"

    def _auto_red(self):
        self.ev_hw.wait(60)
        if not self.hw.get("ethernet"):
            return "N/A", "El equipo no tiene puerto de red"
        ok, txt = detectar.ethernet_conectado()
        return ("OK", txt) if ok else (None, txt)

    def _poll_red(self):
        return detectar.ethernet_conectado()

    def _auto_wifi(self):
        self.ev_hw.wait(60)
        ok, txt = self._poll_wifi()
        if ok:
            return "OK", txt
        if not self.hw.get("wifi"):
            return None, "⚠ Windows no detecta adaptador Wi-Fi"
        return None, txt

    def _poll_wifi(self):
        ok, txt = detectar.wifi_estado()
        if ok and detectar.internet():
            return True, txt + ", con internet"
        return False, (txt + ", sin internet") if ok else "Wi-Fi no conectado"

    def _auto_bluetooth(self):
        self.ev_hw.wait(60)
        bt = self.hw.get("bluetooth", [])
        bien = [b for b in bt if str(b.get("estado")).upper() == "OK"]
        if bien:
            return "OK", bien[0].get("nombre", "Bluetooth")
        if bt:
            return "FALLA", f"{bt[0].get('nombre')}: controlador con error ({bt[0].get('estado')})"
        return None, "⚠ No se detectó adaptador Bluetooth"

    def _auto_hdmi(self):
        self.monitores_base = win.monitores()
        return None, f"Pantallas detectadas: {self.monitores_base}"

    def _poll_hdmi(self):
        n = win.monitores()
        if n > self.monitores_base:
            return True, f"Pantalla externa detectada ({n} pantallas)"
        return False, f"Pantallas detectadas: {n}"

    def _auto_usb(self):
        self.usb_base = win.unidades()
        self.usb_vistas = []
        return None, "Conexiones detectadas: 0"

    def _poll_usb(self):
        ahora = win.unidades()
        for letra in sorted(ahora - self.usb_base):
            if win.tipo_unidad(letra) in (2, 3):
                self.usb_vistas.append(f"{letra}:")
        self.usb_base = ahora  # al retirar la memoria, la próxima conexión cuenta de nuevo
        if self.usb_vistas:
            return False, f"Conexiones detectadas: {len(self.usb_vistas)} ({', '.join(self.usb_vistas)})"
        return False, "Conexiones detectadas: 0"

    def _auto_dvd(self):
        self.ev_hw.wait(60)
        dvd = self.hw.get("dvd", [])
        if not dvd:
            return "N/A", "Sin unidad óptica"
        return None, f"Unidad: {dvd[0].get('nombre')} ({dvd[0].get('letra')})"

    def _auto_controladores(self):
        self.ev_hw.wait(60)
        err = self.hw.get("dispositivos_error", [])
        if not err:
            return "OK", "Sin dispositivos con error"
        nombres = "; ".join(f"{e.get('nombre')} (código {e.get('codigo')})" for e in err[:6])
        return "FALLA", f"{len(err)} con error: {nombres}"

    def _auto_licencia(self):
        self.ev_lic.wait(90)
        texto = self.lic.get("texto", "Desconocido")
        if self.lic.get("estado") == 1:
            canal = self.lic.get("canal") or ""
            return "OK", f"Activado{' (' + canal + ')' if canal else ''}"
        return "FALLA", texto

    def _auto_office(self):
        self.ev_office.wait(90)
        return self.office.get("resultado") or "FALLA", self.office.get("texto", "No se pudo consultar")

    def _auto_velocidad(self):
        """La lectura y escritura es solo para SSD: si el equipo no tiene, no aplica."""
        self.ev_cdi.wait(60)
        internos = [d for d in self.cdi if d.get("propio") and d["bus"] != "USB"]
        if internos and all(d["tipo"] == "HDD" for d in internos):
            return "N/A", "Solo tiene HDD: la prueba de lectura y escritura es para SSD"
        return None, ""

    def _poll_velocidad(self):
        """Lee lo que midió el programa propio de discos. Se aprueba sola si terminó y no hubo errores."""
        discos = self._resultado("hdtune").get("discos")
        if discos is None:
            return False, "Midiendo lectura y escritura del SSD (2 a 3 minutos por disco)..."
        if not discos:
            return False, "⚠ No se encontró ningún SSD interno"
        partes, bien = [], True
        for d in discos:
            lee, escribe = d.get("lectura"), d.get("escritura")
            t = f"{d['tipo']} {d['modelo']}: "
            t += f"lee {lee:.0f} y escribe {escribe:.0f} MB/s" if lee and escribe else \
                (f"lee {d['promedio']:.0f} MB/s" if d.get("promedio") else "sin medir")
            if d.get("errores"):
                t += f", ⚠ {d['errores']} ERRORES"
            t += "".join(f" ({a})" for a in d.get("avisos") or [])
            # muy por debajo de lo normal para su tipo: lo decide el técnico
            lento = (d.get("promedio") or lee or 0) < 150
            if lento and d.get("hecha"):
                t += ", ⚠ MUY LENTO"
            bien = bien and bool(d.get("hecha")) and not d.get("errores") and not lento and not d.get("avisos")
            partes.append(t)
        return bien, " · ".join(partes)

    def _poll_temperaturas(self):
        """Máximas de todo el recorrido. No se aprueba sola: lo normal depende del equipo y de lo que se le hizo."""
        r = self._resultado("temperatura")
        if not r:
            return False, "Leyendo sensores..."
        partes = []
        for clave, nombre in (("cpu_max", "Procesador"), ("gpu_max", "Video"), ("disco_max", "Discos")):
            if r.get(clave) is not None:
                partes.append(f"{nombre} {r[clave]:.0f} °C")
        t = "Máximas: " + " · ".join(partes) if partes else "⚠ Sin sensores que se puedan leer"
        if r.get("frenado"):
            t += " · ⚠ SE FRENÓ POR CALOR"
        return False, t + "".join(f" · {n}" for n in r.get("notas") or [])

    def _poll_estres(self, clave: str):
        r = self._resultado(clave)
        if not r:
            return False, "Corriendo: se detiene sola a los 5 minutos."
        t = f"{r['errores']} errores en {r['segundos'] // 60}:{r['segundos'] % 60:02d}"
        if r.get("cpu_max"):
            t += f" · procesador máx. {r['cpu_max']:.0f} °C"
        if r.get("gpu_max"):
            t += f" · video máx. {r['gpu_max']:.0f} °C"
        if r.get("frenado"):
            t += " · se frenó por calor"
        bien = r["errores"] == 0 and r["fin"] == "Terminó el tiempo"
        return bien, t if bien else f"⚠ {t} · {r['fin']}"

    def _discos_propios(self):
        """Resultado del programa propio, disco por disco, y una foto del estado de cada uno (hasta 3)."""
        lineas, peor = [], "OK"
        internos = [d for d in self.cdi if d["bus"] != "USB"]
        for d in internos:
            t = f"{d['tipo']} {d['modelo']} {d['gb']} GB: {d['salud']}"
            t += f" {d['porcentaje']} %" if d["porcentaje"] is not None else ""
            t += f", {d['horas']} h" if d.get("horas") is not None else ""
            t += f" ({'; '.join(d['motivos'])})" if d["motivos"] else ""
            lineas.append(t)
            if d["malo"]:
                peor = "FALLA"
        paso = next((p for p in self.pasos if p.id == "discos"), None)
        if paso:
            paso.evidencia = [(f"discos:{n}", 2.0) for n in range(1, min(len(internos), 3) + 1)]
        if any(d["salud"] == "Sin dato" for d in internos) and peor == "OK":
            return None, "⚠ " + " · ".join(lineas)   # no se pudo leer alguno: lo decide el técnico
        return peor, " · ".join(lineas)

    def _auto_discos(self):
        self.ev_hw.wait(60)
        self.ev_cdi.wait(60)
        if any(d.get("propio") and d["bus"] != "USB" for d in self.cdi):
            return self._discos_propios()
        lineas, peor = [], "OK"
        internos = [d for d in self.hw.get("discos", []) if str(d.get("bus")).upper() != "USB"]
        for d in internos:
            modelo = d.get("modelo", "")
            cdi = next((c for c in self.cdi if c["modelo"] and (c["modelo"] in modelo or modelo in c["modelo"])),
                       None)
            tipo = d.get("tipo") if d.get("tipo") in ("SSD", "HDD") else (
                "SSD" if str(d.get("bus")).upper() == "NVME" or "SSD" in modelo.upper() else "Disco")
            if cdi:
                salud = cdi["salud"] + (f" {cdi['porcentaje']} %" if cdi["porcentaje"] is not None else "")
                malo = cdi["salud"].lower() in ("bad", "caution")
            else:
                salud = d.get("salud", "?")
                malo = str(salud).lower() in ("warning", "unhealthy")
            if malo:
                peor = "FALLA"
            extra = f", {d['horas']} h" if d.get("horas") else ""
            lineas.append(f"{tipo} {modelo} {d.get('gb')} GB: {salud}{extra}")
        if not internos:
            return None, "⚠ No se detectaron discos internos"
        return peor, " · ".join(lineas)

    def _auto_bateria(self):
        self.ev_bat.wait(90)
        bats = self.bat.get("baterias", [])
        if not bats:
            if not win.energia()["bateria"]:
                return "N/A", "Equipo sin batería"
            return None, "⚠ No se pudo leer la salud de la batería. Revisa el informe."
        b = bats[0]
        txt = (f"Salud {b['salud']} % ({b['actual_mwh']} de {b['diseno_mwh']} mWh"
               + (f", {b['ciclos']} ciclos" if b.get("ciclos") else "") + ")")
        return ("OK" if b["salud"] >= int(self.cfg.get("umbral_bateria", 60)) else "FALLA"), txt

    def _poll_touchpad(self):
        t = self.touch
        if not t:
            return False, ""
        return t.completo(), t.texto()

    # ------------------------------------------------------------------ revisión y reporte
    def _pantalla_revision(self, en_curso: bool = False):
        self._limpiar()
        c = self.cuerpo
        cab = tk.Frame(c, bg="#f4f5f7")
        cab.pack(fill="x")
        tk.Label(cab, text=f"Orden {self.orden}", font=("Segoe UI", 20, "bold"), bg="#f4f5f7").pack(side="left")
        self.lbl_estado = tk.Label(cab, text="Recorrido en curso..." if en_curso else "", font=("Segoe UI", 11),
                                   bg="#f4f5f7", fg="#555")
        self.lbl_estado.pack(side="left", padx=16)
        self.tabla = ttk.Treeview(c, columns=("n", "prueba", "estado", "detalle"), show="headings",
                                  selectmode="browse")
        for col, txt, ancho in (("n", "#", 40), ("prueba", "Prueba", 230), ("estado", "Estado", 90),
                                ("detalle", "Detalle / comentario", 560)):
            self.tabla.heading(col, text=txt)
            self.tabla.column(col, width=int(ancho * self.escala), stretch=(col == "detalle"),
                              anchor="center" if col in ("n", "estado") else "w")
        for est, color in (("OK", "#d4edda"), ("FALLA", "#f8d7da"), ("N/A", "#d1ecf1"), ("", "#fff3cd")):
            self.tabla.tag_configure(est or "PEND", background=color)
        self.tabla.tag_configure("ACTUAL", background="#cfe2ff")
        self.tabla.pack(fill="both", expand=True, pady=10)
        self.tabla.bind("<Double-1>", lambda e: self._repetir() if getattr(self, "suelta", False)
                        else self._editar_comentario())
        self.botonera = tk.Frame(c, bg="#f4f5f7")
        self.botonera.pack(fill="x")
        self.fila_reportes = tk.Frame(c, bg="#f4f5f7")
        self.fila_reportes.pack(fill="x", pady=(8, 0))
        self.lbl_envio = tk.Label(c, text="", font=("Segoe UI", 10, "bold"), bg="#f4f5f7", fg="#0b5ed7",
                                  anchor="w", justify="left", wraplength=int(900 * self.escala))
        self.lbl_envio.pack(fill="x", pady=(6, 0))
        if self.enlace:
            self.envio_estado = self.envio_estado or (f"enlazada con {self.enlace.get('orden')} "
                                                      f"({self.enlace.get('tipo')}); se envía al terminar")
        self._mostrar_envio()
        self._refrescar_tabla()
        self._botones_revision(en_curso)

    def _botones_revision(self, en_curso: bool):
        for w in self.botonera.winfo_children() + self.fila_reportes.winfo_children():
            w.destroy()
        if not en_curso:
            tk.Label(self.fila_reportes, text="Reportes:", font=("Segoe UI", 10, "bold"),
                     bg="#f4f5f7").pack(side="left", padx=(0, 8))
            for texto, sufijo in (("Checklist", "CHECKLIST"), ("Batería", "BATERIA"), ("Hardware", "AIDA")):
                tk.Button(self.fila_reportes, text=texto, font=("Segoe UI", 10), relief="flat", bg="#e3e6ea",
                          padx=10, command=lambda s=sufijo: self._abrir_reporte(s)).pack(side="left", padx=(0, 6))
            tk.Button(self.fila_reportes, text="Abrir carpeta", font=("Segoe UI", 10), relief="flat", bg="#e3e6ea",
                      padx=10, command=lambda: os.startfile(self.carpeta)).pack(side="left", padx=(0, 6))
            tk.Button(self.fila_reportes, text="UNIR REPORTES (un solo archivo)", font=("Segoe UI", 10, "bold"),
                      relief="flat", bg="#6f42c1", fg="white", padx=12,
                      command=self._unir_reportes).pack(side="left", padx=(6, 0))
            if self.enlace:
                tk.Button(self.fila_reportes, text="ENVIAR A LA PÁGINA", font=("Segoe UI", 10, "bold"),
                          relief="flat", bg="#1e8e3e", fg="white", padx=12,
                          command=lambda: self._enviar_pagina(manual=True)).pack(side="right")
            elif not getattr(self, "suelta", False) and self._web_configurada():
                tk.Button(self.fila_reportes, text="ENLAZAR CON LA PÁGINA Y ENVIAR", font=("Segoe UI", 10, "bold"),
                          relief="flat", bg="#e8710a", fg="white", padx=12,
                          command=self._enlazar_despues).pack(side="right")
                if not self.envio_estado:
                    self.envio_estado = ("esta orden NO está enlazada (no se escribió el PIN o no se eligió la "
                                         "orden): no se envió nada. Usa ENLAZAR CON LA PÁGINA Y ENVIAR.")
                    self._mostrar_envio()
            elif not getattr(self, "suelta", False) and not self._web_configurada():
                if not self.envio_estado:
                    self.envio_estado = ("no está configurada en este equipo (Página de órdenes → Configurar en la "
                                         "pantalla principal): no se envió nada.")
                    self._mostrar_envio()
        if en_curso:
            tk.Button(self.botonera, text="Detener recorrido", font=("Segoe UI", 10), relief="flat", bg="#e3e6ea",
                      padx=10, command=lambda: self.decidir("TERMINAR")).pack(side="left")
            return
        for texto, fn, color in (("OK", lambda: self._marcar("OK"), "#1e8e3e"),
                                 ("FALLA", lambda: self._marcar("FALLA"), "#d93025"),
                                 ("N/A", lambda: self._marcar("N/A"), "#5f6c7b")):
            tk.Button(self.botonera, text=texto, font=("Segoe UI", 10, "bold"), fg="white", bg=color,
                      relief="flat", padx=14, command=fn).pack(side="left", padx=(0, 6))
        if getattr(self, "suelta", False):
            tk.Button(self.botonera, text="PROBAR ESTA  ▶", font=("Segoe UI", 10, "bold"), fg="white",
                      bg="#0b5ed7", relief="flat", padx=14, command=self._repetir).pack(side="left", padx=(0, 6))
            otros = (("Comentario...", self._editar_comentario),)
        else:
            otros = (("Comentario...", self._editar_comentario), ("Repetir prueba", self._repetir),
                     ("Continuar pendientes", self._continuar))
        for texto, fn in otros:
            tk.Button(self.botonera, text=texto, font=("Segoe UI", 10), relief="flat", bg="#e3e6ea", padx=10,
                      command=fn).pack(side="left", padx=(0, 6))
        tk.Button(self.botonera, text="Nueva orden", font=("Segoe UI", 10), relief="flat", bg="#e3e6ea",
                  padx=10, command=self._nueva_orden).pack(side="right")
        tk.Button(self.botonera, text="GENERAR REPORTE", font=("Segoe UI", 11, "bold"), fg="white",
                  bg="#0b5ed7", relief="flat", padx=16,
                  command=lambda: self._generar_reporte(True)).pack(side="right", padx=8)

    def _refrescar_tabla(self, actual: str = ""):
        if not hasattr(self, "tabla") or not self.tabla.winfo_exists():
            return
        sel = self.tabla.selection()
        self.tabla.delete(*self.tabla.get_children())
        n = 0
        for p in self.pasos:
            if not p.en_reporte:
                continue
            n += 1
            r = self.resultados.get(p.id, {})
            est = r.get("estado") or ""
            det = " · ".join(x for x in (r.get("detalle", ""), r.get("comentario", "")) if x)
            fotos = len(r.get("fotos", []))
            tag = "ACTUAL" if p.id == actual else (est or "PEND")
            self.tabla.insert("", "end", iid=p.id, values=(n, p.nombre, est or "pendiente",
                                                             det + (f"   [{fotos} foto(s)]" if fotos else "")),
                              tags=(tag,))
        if sel and self.tabla.exists(sel[0]):
            self.tabla.selection_set(sel[0])

    def _marcar_actual(self, pid: str):
        self._refrescar_tabla(actual=pid)

    def _seleccion(self) -> Paso | None:
        sel = self.tabla.selection() if hasattr(self, "tabla") else ()
        if not sel:
            messagebox.showinfo("PRUEBAS", "Selecciona una prueba de la lista.", parent=self.root)
            return None
        return next((p for p in self.pasos if p.id == sel[0]), None)

    def _marcar(self, estado: str):
        p = self._seleccion()
        if not p:
            return
        r = self.resultados.setdefault(p.id, {"detalle": "", "comentario": "", "fotos": []})
        r["estado"] = estado
        if estado == "FALLA" and not r.get("comentario"):
            r["comentario"] = simpledialog.askstring("FALLA", f"¿Qué falla en {p.nombre}?", parent=self.root) or ""
        self._guardar_estado()
        self._refrescar_tabla()

    def _editar_comentario(self):
        p = self._seleccion()
        if not p or self.trabajando:
            return
        r = self.resultados.setdefault(p.id, {"estado": "", "detalle": "", "comentario": "", "fotos": []})
        txt = simpledialog.askstring("Comentario", p.nombre, initialvalue=r.get("comentario", ""), parent=self.root)
        if txt is not None:
            r["comentario"] = txt.strip()
            self._guardar_estado()
            self._refrescar_tabla()

    def _repetir(self):
        p = self._seleccion()
        if not p or self.trabajando:
            return
        self.resultados.pop(p.id, None)
        if p.tipo == "revisar":
            ref = next((x for x in self.pasos if x.id == p.ref), None)
            if ref and ref.tipo == "preparar":
                p = Paso(**{**p.__dict__, "tipo": "normal"})  # sin esperar el benchmark de nuevo
        self._botones_revision(True)
        self.root.iconify()
        self._trabajar(self._recorrido, p)

    def _continuar(self):
        if self.trabajando:
            return
        if not self._pendientes():
            messagebox.showinfo("PRUEBAS", "No hay pruebas pendientes: todas tienen resultado.", parent=self.root)
            return
        self._botones_revision(True)
        self.root.iconify()
        self._trabajar(self._recorrido)

    def _fin_trabajo(self):
        self.root.deiconify()
        self.root.lift()
        if hasattr(self, "botonera") and self.botonera.winfo_exists():
            self._botones_revision(False)
            self._refrescar_tabla()

    def _datos_reporte(self) -> dict:
        b = (self.bat.get("baterias") or [None])[0]
        pasos = []
        for p in self.pasos:
            if p.en_reporte:
                r = self.resultados.get(p.id, {})
                pasos.append({"id": p.id, "nombre": p.nombre, "estado": r.get("estado") or "",
                              "detalle": r.get("detalle", ""), "comentario": r.get("comentario", ""),
                              "fotos": r.get("fotos", [])})
        return {"orden": self.orden, "tecnico": self.cfg.get("tecnico", ""), "version": VERSION,
                "fecha": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "hardware": self.hw,
                "licencia_texto": self.lic.get("texto", ""),
                "office_texto": self.office.get("texto", ""),
                "bateria_texto": f"{b['salud']} % de salud ({b['actual_mwh']}/{b['diseno_mwh']} mWh)" if b else "",
                "pasos": pasos,
                "adjuntos": [(n, os.path.basename(r)) for n, r in (
                    ("Informe de batería", reporte.informe(self.carpeta, self.orden, "BATERIA")),
                    ("Informe de hardware", reporte.informe(self.carpeta, self.orden, "AIDA"))) if r]}

    def _abrir_reporte(self, sufijo: str):
        ruta = reporte.informe(self.carpeta, self.orden, sufijo) or \
            os.path.join(self.carpeta, f"{self.orden}_{sufijo}.html")
        if sufijo == "CHECKLIST":
            ruta = self._generar_reporte(False)
        if os.path.isfile(ruta):
            os.startfile(ruta)
        elif sufijo == "AIDA":
            messagebox.showinfo("PRUEBAS", "El informe de hardware todavía no está (tarda cerca de un minuto en "\
                                "segundo plano) o falta ProgramData\\PROPIAS.", parent=self.root)
        else:
            messagebox.showinfo("PRUEBAS", f"No se encontró {os.path.basename(ruta)}.", parent=self.root)

    def _unir_reportes(self):
        self._generar_reporte(False)
        ruta = reporte.unir(self.carpeta, self.orden)
        if not ruta:
            messagebox.showinfo("PRUEBAS", "Todavía no hay checklist para unir.", parent=self.root)
            return
        faltan = [n for n, s in (("batería", "BATERIA"), ("hardware", "AIDA"))
                  if not reporte.informe(self.carpeta, self.orden, s)]
        self.lbl_estado.configure(text=f"Reporte unido: {os.path.basename(ruta)}"
                                  + (f" (sin {', '.join(faltan)})" if faltan else ""))
        os.startfile(ruta)

    def _generar_reporte(self, abrir: bool):
        ruta = reporte.generar(self.carpeta, self._datos_reporte())
        try:
            reporte.unir(self.carpeta, self.orden)  # el archivo único también queda listo
        except OSError:
            pass
        copia = self.cfg.get("carpeta_copia", "").strip()
        aviso = ""
        if copia:
            try:
                shutil.copytree(self.carpeta, os.path.join(copia, self.orden), dirs_exist_ok=True)
                aviso = f" · copiado a {copia}"
            except OSError as exc:
                aviso = f" · NO se pudo copiar a {copia}: {exc}"
        if hasattr(self, "lbl_estado") and self.lbl_estado.winfo_exists():
            self.lbl_estado.configure(text=f"Reporte listo: {os.path.basename(ruta)}{aviso}")
        if abrir:
            os.startfile(ruta)
        return ruta

    def _nueva_orden(self):
        if self.trabajando:
            return
        self.orden, self.carpeta, self.resultados = "", "", {}
        self.enlace, self.envio_estado, self.suelta = None, "", False
        self._pantalla_inicio()

    def _salir(self):
        if self.trabajando and not messagebox.askyesno("PRUEBAS", "Hay un recorrido en curso. ¿Salir?",
                                                       parent=self.root):
            return
        self.cancelar = True
        self.decidir("TERMINAR")
        self.ev_comentario.set()
        for hwnds in self.largas.values():
            win.cerrar(hwnds)   # Temperaturas quita su controlador al cerrarse
        self.root.destroy()

    def correr(self):
        self.root.mainloop()


if __name__ == "__main__":
    App().correr()
