"""
LEVANTAMIENTO - inventario de los equipos de una empresa con póliza.

Se abre en cada equipo desde la misma memoria de PRUEBAS: detecta todo solo, el técnico pone dónde está y cómo lo ve, y
GUARDAR deja la ficha y el reporte de la empresa en Levantamientos\\<Empresa>. Si está conectado a la página, lo manda.
"""

from __future__ import annotations

import arranque  # noqa: F401  primero: avisa si algo de lo que sigue falla
import ctypes
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import traceback
from tkinter import filedialog, messagebox, ttk

import detectar
import inventario as inv
import pagina
import pagina_ui

VERSION = "2.0"

if "__compiled__" in globals():
    BASE = os.path.dirname(os.path.abspath(sys.argv[0]))
else:
    BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROPIAS = os.path.join(BASE, "ProgramData", detectar.CARPETA_PROPIAS)
RAIZ = os.path.join(BASE, "Levantamientos")
CONFIG = os.path.join(BASE, "config.json")     # el mismo de PRUEBAS: la clave de la página se configura una sola vez

FONDO, AZUL, GRIS = "#f4f5f7", "#0b5ed7", "#5f6c7b"
COLOR = {"Bueno": "#1e8e3e", "Requiere atención": "#b06000", "Crítico": "#d93025"}
COLOR_NIVEL = {"critico": "#d93025", "atencion": "#b06000", "sugerencia": GRIS}
PRUEBAS_PROPIAS = {"pantalla": "pantalla.exe", "teclado": "teclado.exe", "sonido": "sonido.exe"}


def leer_config() -> dict | None:
    """{} si no existe todavía; None si está dañado (para no pisarlo)."""
    if not os.path.exists(CONFIG):
        return {}
    try:
        with open(CONFIG, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def es_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def boton(padre, texto, orden, principal=False, **kw):
    return tk.Button(padre, text=texto, command=orden, relief="flat", padx=12, pady=4,
                     font=("Segoe UI", 10, "bold" if principal else "normal"), bg=AZUL if principal else "#e3e6ea",
                     fg="white" if principal else "#1c1f23", **kw)


class Elegir:
    """A dónde van los equipos: una orden abierta o directo a una empresa. Lo que manda la página solo se muestra."""

    def __init__(self, app, al_elegir, texto=""):
        self.app, self.al_elegir, self.lista, self.consulta = app, al_elegir, [], 0
        t = self.top = tk.Toplevel(app.root)
        t.title("¿A dónde van estos equipos?")
        t.configure(bg="white", padx=18, pady=14)
        t.transient(app.root)
        t.grab_set()
        self.modo = tk.StringVar(value="orden")
        for valor, nombre in (("orden", "A una orden (y quedan en su empresa)"), ("empresa", "Directo a la empresa, sin orden")):
            tk.Radiobutton(t, text=nombre, variable=self.modo, value=valor, bg="white", font=("Segoe UI", 10), anchor="w",
                           command=self._cambiar_modo).pack(fill="x")
        fila = tk.Frame(t, bg="white")
        fila.pack(fill="x", pady=(8, 0))
        self.ent = tk.Entry(fila, font=("Segoe UI", 11), width=38)
        self.ent.insert(0, texto)
        self.ent.pack(side="left")
        self.ent.bind("<Return>", lambda e: self._buscar())
        boton(fila, "Buscar", self._buscar).pack(side="left", padx=6)
        self.lbl = tk.Label(t, bg="white", font=("Segoe UI", 10), wraplength=470, justify="left", anchor="w")
        self.lbl.pack(fill="x", pady=8)
        self.caja = tk.Listbox(t, font=("Segoe UI", 11), height=10, activestyle="none")
        self.caja.pack(fill="both", expand=True)
        self.caja.bind("<Double-1>", lambda e: self._usar())
        pie = tk.Frame(t, bg="white")
        pie.pack(fill="x", pady=(12, 0))
        boton(pie, "USAR", self._usar, True).pack(side="right")
        boton(pie, "Cancelar", t.destroy).pack(side="right", padx=8)
        self._buscar()

    def _cambiar_modo(self):
        self.ent.delete(0, "end")
        self._buscar()

    def _buscar(self):
        self.consulta += 1
        n, texto, clave = self.consulta, self.ent.get(), self.app.clave_pagina
        buscar = inv.ordenes if self.modo.get() == "orden" else inv.clientes
        self.lbl.configure(text="Buscando...", fg=GRIS)

        def hilo():
            try:
                res, msg = buscar(clave, texto), ""
            except pagina.ErrorPagina as e:
                res, msg = [], inv.error_texto(e)
            self.app.ui_async(self._mostrar, n, res, msg)
        threading.Thread(target=hilo, daemon=True).start()

    def _mostrar(self, n, res, msg):
        if n != self.consulta or not self.top.winfo_exists():
            return
        self.lista = res
        orden = self.modo.get() == "orden"
        self.caja.delete(0, "end")
        for c in res:
            self.caja.insert("end", "   ".join(x for x in (c.get("orden"), c.get("cliente"), c.get("nombre"),
                                                           c.get("estado_nombre") or c.get("estado"),
                                                           f"{c['levantados']} equipo(s)" if c.get("levantados") else "")
                                               if x))
        self.lbl.configure(text=msg or (f"{len(res)} orden(es). Elige la de esta visita." if res and orden else
                                        f"{len(res)} empresa(s). Elige la que corresponde." if res else
                                        "No hay órdenes de visita (OD) abiertas con ese dato. Se crean en la página." if orden else
                                        "No hay empresas con póliza con ese nombre. Se crean en la página."),
                           fg=GRIS if res else "#d93025")
        if res:
            self.caja.selection_set(0)

    def _usar(self):
        s = self.caja.curselection()
        if s:
            self.top.destroy()
            self.al_elegir(self.lista[s[0]], self.modo.get())


class OtroEquipo:
    """Router, impresora, cámara... lo que no puede abrir este programa: se escribe lo que diga su etiqueta."""

    def __init__(self, app, al_aceptar):
        self.al_aceptar = al_aceptar
        t = self.top = tk.Toplevel(app.root)
        t.title("Agregar otro equipo")
        t.configure(bg="white", padx=18, pady=14)
        t.transient(app.root)
        t.grab_set()
        tk.Label(t, text="Equipos de red, impresoras, UPS, cámaras y demás.\nEscribe lo que diga su etiqueta.", bg="white",
                 font=("Segoe UI", 10), justify="left").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        self.vars = {}
        for i, (k, nombre) in enumerate((("tipo", "Tipo"), ("marca", "Marca"), ("modelo", "Modelo"), ("serie", "Serie (S/N)")), 1):
            v = self.vars[k] = tk.StringVar()
            tk.Label(t, text=nombre, bg="white", font=("Segoe UI", 10)).grid(row=i, column=0, sticky="w", pady=3)
            w = (ttk.Combobox(t, textvariable=v, values=inv.TIPOS_OTROS + inv.TIPOS_PC + ("Otro",), state="readonly", height=18,
                              width=30, font=("Segoe UI", 11)) if k == "tipo"
                 else tk.Entry(t, textvariable=v, width=32, font=("Segoe UI", 11), relief="solid", bd=1))
            w.grid(row=i, column=1, sticky="we", padx=(10, 0), pady=3)
            if k == "tipo":
                w.focus_set()
        self.lbl = tk.Label(t, bg="white", fg="#d93025", font=("Segoe UI", 9), wraplength=360, justify="left")
        self.lbl.grid(row=5, column=0, columnspan=2, sticky="w", pady=6)
        pie = tk.Frame(t, bg="white")
        pie.grid(row=6, column=0, columnspan=2, sticky="e")
        boton(pie, "Cancelar", t.destroy).pack(side="left", padx=8)
        boton(pie, "CONTINUAR", self._aceptar, True).pack(side="left")
        t.bind("<Return>", lambda e: self._aceptar())

    def _aceptar(self):
        d = {k: v.get().strip() for k, v in self.vars.items()}
        if not d["tipo"] or not (d["marca"] or d["modelo"]):
            self.lbl.configure(text="Elige el tipo y escribe la marca o el modelo.")
            return
        self.top.destroy()
        self.al_aceptar(inv.equipo_manual(**d))


class App:
    def __init__(self):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
        self.root = tk.Tk()
        self.root.title(f"LEVANTAMIENTO DE EQUIPOS v{VERSION}")
        self.root.report_callback_exception = self._error
        self.escala = self.root.winfo_fpixels("1i") / 96.0
        ancho = min(int(1120 * self.escala), self.root.winfo_screenwidth() - 20)
        alto = min(int(720 * self.escala), self.root.winfo_screenheight() - int(90 * self.escala))
        self.root.geometry(f"{ancho}x{alto}+{(self.root.winfo_screenwidth() - ancho) // 2}+10")
        self.root.configure(bg=FONDO)
        self.root.protocol("WM_DELETE_WINDOW", self._salir)
        cfg = leer_config()
        self.config_danada = cfg is None
        self.cfg = cfg or {}
        self.mio = self.cfg.setdefault("levantamiento", {})
        self.clave_pagina: str | None = None    # descifrada con el PIN; solo en memoria
        self.eq: dict | None = None
        self.fotos: list[bytes] = []            # ya reducidas; se escriben al guardar
        self.del_pc: dict = {}                  # campos de la ficha que el PC trae escritos
        self.pc: dict = {}                      # lo de este PC mientras se agrega otro equipo: eq, del_pc, ev, informe
        self.ev: dict[str, bytes] = {}          # evidencia automática del equipo que se ve: discos, temperaturas, pruebas
        self.guardado = True
        self.enviando = self.saliendo = False
        self.pin_pedido = False
        self.midiendo = self.guardar_luego = False     # prueba de lectura y escritura del SSD en curso
        self.proceso = None
        self.q: queue.Queue = queue.Queue()
        self._armar()
        self.root.after(80, self._cola)
        self._detectar()

    # ---------------------------------------------------------------- utilidades
    def _error(self, tipo, valor, tb):
        try:
            with open(os.path.join(BASE, "levantamiento_error.log"), "a", encoding="utf-8") as fh:
                fh.write("".join(traceback.format_exception(tipo, valor, tb)) + "\n")
        except OSError:
            pass
        messagebox.showerror("LEVANTAMIENTO", f"{tipo.__name__}: {valor}", parent=self.root)

    def ui_async(self, fn, *a):
        self.q.put(lambda: fn(*a))

    def _cola(self):
        try:
            while True:
                self.q.get_nowait()()
        except queue.Empty:
            pass
        except Exception:
            self._error(*sys.exc_info())
        self.root.after(80, self._cola)

    def estado(self, txt, color=GRIS):
        self.lbl_estado.configure(text=txt, fg=color)

    def guardar_config(self):
        if self.config_danada:
            return
        # se relee: PRUEBAS pudo cambiarla mientras tanto
        actual = leer_config()
        if actual is None:
            return
        actual["levantamiento"] = self.mio
        if "pagina" in self.cfg:
            actual["pagina"] = self.cfg["pagina"]
        try:
            with open(CONFIG + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(actual, fh, ensure_ascii=False, indent=2)
            os.replace(CONFIG + ".tmp", CONFIG)
        except OSError:
            pass

    # ---------------------------------------------------------------- ventana
    def _armar(self):
        r = self.root
        estilo = ttk.Style(r)
        estilo.theme_use("clam")
        estilo.configure("Treeview", rowheight=int(23 * self.escala), font=("Segoe UI", 9))
        cab = tk.Frame(r, bg=AZUL, padx=14, pady=8)
        cab.pack(fill="x")
        tk.Label(cab, text="Empresa", bg=AZUL, fg="white", font=("Segoe UI", 11, "bold")).pack(side="left")
        self.var_empresa = tk.StringVar(value=self.mio.get("empresa", ""))
        self.cmb_empresa = ttk.Combobox(cab, textvariable=self.var_empresa, values=inv.empresas(RAIZ), width=26,
                                        font=("Segoe UI", 11))
        self.cmb_empresa.pack(side="left", padx=8)
        self.cmb_empresa.bind("<<ComboboxSelected>>", lambda e: self._cambio_empresa())
        self.cmb_empresa.bind("<FocusOut>", lambda e: self._cambio_empresa())
        tk.Label(cab, text="Orden", bg=AZUL, fg="white", font=("Segoe UI", 11, "bold")).pack(side="left")
        self.var_orden = tk.StringVar()
        tk.Entry(cab, textvariable=self.var_orden, width=10, font=("Segoe UI", 11)).pack(side="left", padx=8)
        boton(cab, "Elegir en la página", self._elegir).pack(side="left")
        self.lbl_empresa = tk.Label(cab, bg=AZUL, fg="white", font=("Segoe UI", 10))
        self.lbl_empresa.pack(side="left", padx=12)
        self.var_tecnico = tk.StringVar(value=self.mio.get("tecnico") or self.cfg.get("tecnico", ""))
        tk.Entry(cab, textvariable=self.var_tecnico, width=14, font=("Segoe UI", 10)).pack(side="right")
        tk.Label(cab, text="Técnico", bg=AZUL, fg="white", font=("Segoe UI", 10)).pack(side="right", padx=6)

        pie = tk.Frame(r, bg=FONDO, padx=14, pady=10)     # antes que el centro: así nunca se queda sin sitio
        pie.pack(side="bottom", fill="x")
        self.btn_guardar = boton(pie, "GUARDAR EQUIPO", self._guardar, True, state="disabled")
        self.btn_guardar.pack(side="right")
        self.btn_otro = boton(pie, "+ Otro equipo", self._otro, state="disabled")
        self.btn_otro.pack(side="right", padx=6)
        self.btn_pc = boton(pie, "Volver a este PC", self._volver)     # se muestra solo con otro equipo
        boton(pie, "Página", self._configurar).pack(side="left")
        self.btn_enviar = boton(pie, "Enviar pendientes", self._enviar)
        self.btn_enviar.pack(side="left", padx=6)
        boton(pie, "Reporte de la empresa", lambda: self._abrir("pdf")).pack(side="left")
        boton(pie, "Excel", lambda: self._abrir("csv")).pack(side="left", padx=6)
        boton(pie, "Carpeta", lambda: self._abrir("carpeta")).pack(side="left")
        self.lbl_estado = tk.Label(r, bg=FONDO, font=("Segoe UI", 10, "bold"), anchor="w", justify="left",
                                   wraplength=int(1060 * self.escala))
        self.lbl_estado.pack(side="bottom", fill="x", padx=16)

        centro = tk.Frame(r, bg=FONDO, padx=14, pady=10)
        centro.pack(fill="both", expand=True)
        centro.columnconfigure(0, weight=1, uniform="c")
        centro.columnconfigure(1, weight=1, uniform="c")
        centro.rowconfigure(0, weight=1)
        izq = tk.Frame(centro, bg=FONDO)
        izq.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        izq.rowconfigure(1, weight=3)
        izq.rowconfigure(3, weight=2)
        izq.columnconfigure(0, weight=1)
        self.lbl_equipo = tk.Label(izq, text="Detectando el equipo...", bg=FONDO, font=("Segoe UI", 13, "bold"), anchor="w")
        self.lbl_equipo.grid(row=0, column=0, sticky="we")
        self.btn_prog = tk.Button(izq, text="Programas y licencias", command=self._ver_programas, relief="flat", bg="#e3e6ea",
                                  font=("Segoe UI", 9), padx=8, state="disabled")
        self.btn_prog.grid(row=0, column=0, sticky="e")
        self.tabla = ttk.Treeview(izq, columns=("campo", "valor"), show="", height=8, selectmode="browse")
        self.tabla.column("campo", width=int(140 * self.escala), stretch=False)
        self.tabla.column("valor", width=int(440 * self.escala))
        self.tabla.grid(row=1, column=0, sticky="nsew", pady=(4, 8))
        self.lbl_calif = tk.Label(izq, bg=FONDO, font=("Segoe UI", 11, "bold"), anchor="w")
        self.lbl_calif.grid(row=2, column=0, sticky="we")
        self.txt = tk.Text(izq, font=("Segoe UI", 9), relief="flat", height=5, wrap="word", padx=8, pady=6, state="disabled")
        for k, c in COLOR_NIVEL.items():
            self.txt.tag_configure(k, foreground=c, font=("Segoe UI", 9, "bold"))
        self.txt.grid(row=3, column=0, sticky="nsew", pady=(4, 0))

        der = tk.Frame(centro, bg="white", padx=14, pady=10)
        der.grid(row=0, column=1, sticky="nsew")
        der.columnconfigure(1, weight=1)
        self.vars: dict[str, tk.StringVar] = {}
        for i, (k, nombre) in enumerate(inv.FICHA):
            v = self.vars[k] = tk.StringVar()
            v.trace_add("write", lambda *_: self._cambio())
            tk.Label(der, text=nombre, bg="white", font=("Segoe UI", 9), anchor="w").grid(row=i, column=0, sticky="w")
            valores = {"tipo": inv.TIPOS, "estado_fisico": inv.ESTADOS_FISICOS}.get(k)
            w = (ttk.Combobox(der, textvariable=v, values=valores, state="readonly", height=18,
                              font=("Segoe UI", 10)) if valores
                 else tk.Entry(der, textvariable=v, font=("Segoe UI", 10), relief="solid", bd=1))
            w.grid(row=i, column=1, sticky="we", pady=2, padx=(8, 0))
            if k == "codigo":
                self.ent_codigo = w
        tit = tk.Frame(der, bg="white")
        tit.grid(row=len(inv.FICHA), column=0, columnspan=2, sticky="we", pady=(8, 2))
        tk.Label(tit, text="Revisión rápida", bg="white", fg=AZUL, font=("Segoe UI", 10, "bold")).pack(side="left")
        tk.Button(tit, text="Todo lo que falta: Bien", command=self._todo_bien, relief="flat", bg="#e3e6ea",
                  font=("Segoe UI", 9), padx=8).pack(side="right")
        self.btn_fotos = tk.Button(tit, text="Fotos", command=self._ver_fotos, relief="flat", bg="#e3e6ea",
                                   font=("Segoe UI", 9), padx=8, state="disabled")
        self.btn_fotos.pack(side="right", padx=6)
        caja = tk.Frame(der, bg="white")
        caja.grid(row=len(inv.FICHA) + 1, column=0, columnspan=2, sticky="we")
        self.rev: dict[str, tk.StringVar] = {}
        for i, (k, nombre, prueba) in enumerate(inv.REVISION):     # dos columnas: cabe en portátiles de pantalla pequeña
            fila, col = i // 2, (i % 2) * 3
            v = self.rev[k] = tk.StringVar(value=inv.RESPUESTAS[0])
            v.trace_add("write", lambda *_: self._cambio())
            tk.Label(caja, text=nombre, bg="white", font=("Segoe UI", 9)).grid(row=fila, column=col, sticky="w",
                                                                               padx=(12 if col else 0, 4))
            ttk.Combobox(caja, textvariable=v, values=inv.RESPUESTAS, state="readonly", width=10,
                         font=("Segoe UI", 9)).grid(row=fila, column=col + 1, sticky="we", pady=2)
            if prueba:
                tk.Button(caja, text="Probar", command=lambda p=prueba: self._probar(p), relief="flat", bg="#e3e6ea",
                          font=("Segoe UI", 8), padx=4, pady=0).grid(row=fila, column=col + 2, padx=(4, 0))
            caja.columnconfigure(col + 1, weight=1)
        self.btn_ssd = tk.Button(der, text="Medir lectura y escritura del SSD", command=self._medir_ssd, relief="flat", bg="#e3e6ea",
                                 font=("Segoe UI", 9), padx=8, state="disabled")
        self.btn_ssd.grid(row=len(inv.FICHA) + 2, column=0, columnspan=2, sticky="w", pady=(10, 0))
        self._cambio_empresa()

    # ---------------------------------------------------------------- equipo
    def _detectar(self):
        def hilo():
            try:
                ev: dict[str, bytes] = {}
                eq = inv.detectar_equipo(os.path.join(PROPIAS, "discos.exe"), lambda t: self.ui_async(self.estado, t),
                                         os.path.join(PROPIAS, "temperaturas.exe"), ev)
                self.ui_async(self.estado, "Haciendo el informe completo...")
                informe = inv.informe_hardware(os.path.join(PROPIAS, "informe.exe"), "Informe de hardware - " + (
                    " ".join(x for x in (eq["marca"], eq["modelo"], eq["serie"]) if x) or "equipo sin marca"))
                del_pc = inv.ficha_del_pc()
                self.ui_async(self._detectado, {"eq": eq, "del_pc": del_pc, "ev": ev, "informe": informe})
            except Exception:
                self.ui_async(self._error, *sys.exc_info())
            self.detectando = False
        self.detectando = True
        threading.Thread(target=hilo, daemon=True).start()

    def _detectado(self, pc):
        self.pc = pc
        self.btn_otro.configure(state="normal")
        self._mostrar(pc["eq"], pc["del_pc"])
        if inv.tiene_ssd(pc["eq"]):
            self.btn_ssd.configure(state="normal")
            if "velocidad" not in self.ev:     # si ya la tiene no se repite: se puede volver a medir con el botón
                self._medir_ssd()
        if not es_admin():
            self.estado(self.lbl_estado["text"] + " Sin permiso de administrador: discos, temperatura, cifrado y TPM pueden salir sin "
                                                  "dato.", "#b06000")

    def _es_pc(self) -> bool:
        return bool(self.pc) and self.eq is self.pc["eq"]

    def _seguro(self) -> bool:
        return self.guardado or messagebox.askyesno("LEVANTAMIENTO", "Este equipo no se ha guardado. ¿Seguir sin guardarlo?",
                                                    parent=self.root)

    def _otro(self):
        if self._seguro():
            OtroEquipo(self, self._mostrar)

    def _volver(self):
        if self._seguro():
            self._mostrar(self.pc["eq"], self.pc["del_pc"])

    def _mostrar(self, eq, del_pc=()):
        self.eq, self.del_pc = eq, dict(del_pc)
        self.btn_pc.pack_forget() if self._es_pc() else self.btn_pc.pack(side="right")
        self.tabla.delete(*self.tabla.get_children())
        self.lbl_equipo.configure(text=" ".join(x for x in (eq["marca"], eq["modelo"]) if x) or "Equipo sin marca")
        for fila in inv.datos_equipo(eq)[1:]:
            self.tabla.insert("", "end", values=fila)
        self.btn_guardar.configure(state="normal")
        n = sum(1 for p in (eq.get("software") or {}).get("programas", []) if not p["componente"])
        self.btn_prog.configure(state="normal" if self._es_pc() else "disabled", text=f"Programas y licencias ({n})")
        self.guardar_luego = False
        self.guardado = True     # lo anterior ya se guardó o se descartó
        self._cargar_ficha()
        self.ent_codigo.focus_set()
        self.root.after(200, self._consultar)

    def _ver_programas(self):
        sw = self.eq.get("software") or {}
        t = tk.Toplevel(self.root)
        t.title("Programas y licencias")
        t.configure(bg="white", padx=14, pady=12)
        t.transient(self.root)
        t.geometry(f"{int(900 * self.escala)}x{int(560 * self.escala)}")
        lic = "\n".join(f"{x['producto']}: {x['estado']} ({x['tipo']})" for x in sw.get("licencias", []))
        tk.Label(t, text=lic or "Windows no informó licencias.", bg="white", font=("Segoe UI", 9), justify="left",
                 anchor="w", wraplength=int(860 * self.escala)).pack(fill="x")
        fila = tk.Frame(t, bg="white")
        fila.pack(fill="x", pady=8)
        tk.Label(fila, text="Buscar", bg="white", font=("Segoe UI", 10)).pack(side="left")
        var, solo = tk.StringVar(), tk.BooleanVar()
        ent = tk.Entry(fila, textvariable=var, font=("Segoe UI", 10), width=32, relief="solid", bd=1)
        ent.pack(side="left", padx=8)
        tk.Checkbutton(fila, text="Solo los que necesitan licencia", variable=solo, bg="white", font=("Segoe UI", 9),
                       command=lambda: llenar()).pack(side="left")
        marco = tk.Frame(t, bg="white")
        marco.pack(fill="both", expand=True)
        tabla = ttk.Treeview(marco, columns=("n", "v", "e", "l"), show="headings")
        for c, titulo, ancho in (("n", "Programa", 340), ("v", "Versión", 120), ("e", "Editor", 180), ("l", "Licencia", 220)):
            tabla.heading(c, text=titulo)
            tabla.column(c, width=int(ancho * self.escala))
        barra = ttk.Scrollbar(marco, command=tabla.yview)
        tabla.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        tabla.pack(side="left", fill="both", expand=True)

        def llenar(*_):
            tabla.delete(*tabla.get_children())
            q = var.get().lower()
            for p in sw.get("programas", []):
                if q in f"{p['nombre']} {p['editor']}".lower() and (p["licencia"] or not solo.get()):
                    tabla.insert("", "end", values=(p["nombre"], p["version"], p["editor"], p["licencia"]))
        var.trace_add("write", llenar)
        llenar()
        ent.focus_set()

    def _cargar_ficha(self):
        """Lo que ya se sabe: la ficha guardada de este equipo, o la sede y el área del anterior."""
        if not self.eq:
            return
        emp = self._empresa()
        f = emp.buscar(self.eq) if emp else None
        otra = "" if f else next((n for n in inv.empresas(RAIZ) if inv.Empresa(RAIZ, n).buscar(self.eq)), "")
        if otra and not emp:     # ya se levantó con esta memoria: se abre en su empresa
            self.var_empresa.set(otra)
            self._cambio_empresa()
            return
        base = f["ficha"] if f else {"sede": self.mio.get("sede", ""), "area": self.mio.get("area", ""),
                                     "tipo": self.eq["tipo"], "nombre_red": self.eq["nombre_red"], "estado_fisico": "Bueno",
                                     **self.del_pc}
        for k, v in self.vars.items():
            v.set(base.get(k, ""))
        pc = self._es_pc()
        for k, v in self.rev.items():
            v.set((f["revision"].get(k) if f else None) or
                  ("No tiene" if not pc and k not in ("red", "cargador") else
                   "Bien" if pc and k == "red" and pagina_en_linea() or pc and k == "cargador" and con_corriente() else inv.RESPUESTAS[0]))
        # en otra visita se empieza sin fotos: las de antes ya quedaron con la suya
        esta = f if f and (f.get("orden") or {}) == emp.orden else None
        self.ev = {**(emp.leer_evidencias(esta) if esta else {}), **{k: b for k, b in (self.pc["ev"] if pc else {}).items() if b}}
        self._poner_fotos(emp.leer_fotos(esta) if esta else [])
        self.cargado = ({k: v.get() for k, v in self.vars.items()}, self._revision())
        self.btn_guardar.configure(text="ACTUALIZAR EQUIPO" if f else "GUARDAR EQUIPO")
        falta = self._falta(set(f.get("evidencias") or {}) | ({"informe"} if f.get("informe") else set())) if f else ""
        self.guardado = bool(f) and not falta
        self.estado(f"Este equipo ya se levantó el {pagina.fecha_corta(f['fecha'])}. " + (falta or "Al guardar se actualiza.") if f else
                    f"Este equipo ya está en «{otra}» en esta memoria. Si es de ahí, elige esa empresa arriba." if otra else
                    "Listo: completa la ficha y pulsa GUARDAR EQUIPO." + (
                        f" Tomado del PC, revísalo: {', '.join(n.lower() for k, n in inv.FICHA if k in self.del_pc)}."
                        if self.del_pc else ""), AZUL if f else GRIS)

    def _falta(self, tiene) -> str:
        v = inv.falta_subir(tiene, self.ev, self.pc["informe"] if self._es_pc() else b"")
        return f"Le falta: {', '.join(v)}. Pulsa ACTUALIZAR EQUIPO para subirlo." if v else ""

    def _consultar(self):
        """Si esta memoria no conoce el equipo, se le pregunta a la página: lo pudo levantar un compañero."""
        emp = self._empresa()
        destino = inv.destino_actual(emp) if emp else {}
        if (not destino or emp.buscar(self.eq) or not (self.eq["serie"] or self.eq["huella"])
                or not (self.cfg.get("pagina") or {}).get("clave") or not pagina_en_linea()):
            return
        if not self.clave_pagina:
            if self.pin_pedido:
                return
            self.pin_pedido = True
            self.clave_pagina = pagina_ui.pedir_pin(self)
            if not self.clave_pagina:
                return
        clave, eq = self.clave_pagina, self.eq

        def hilo():
            try:
                d = inv.buscar_en_pagina(clave, destino, eq)
            except pagina.ErrorPagina:     # sin conexión, o la página todavía no tiene esta consulta: se sigue igual
                return
            if d:
                self.ui_async(self._en_pagina, eq, destino, d)
        threading.Thread(target=hilo, daemon=True).start()

    def _en_pagina(self, eq, destino, d):
        emp = self._empresa()
        if eq is not self.eq or not emp or inv.destino_actual(emp) != destino:
            return
        listas = {"tipo": inv.TIPOS, "estado_fisico": inv.ESTADOS_FISICOS}
        for variables, antes, nuevos in ((self.vars, self.cargado[0], d.get("ficha") or {}),
                                         (self.rev, self.cargado[1], d.get("revision") or {})):
            for k, v in variables.items():
                x = str(nuevos.get(k) or "").strip()
                permitido = listas.get(k) if variables is self.vars else inv.RESPUESTAS
                if x and v.get() == antes[k] and (not permitido or x in permitido):     # no pisa lo que ya se escribió
                    v.set(x)
        self.btn_guardar.configure(text="ACTUALIZAR EQUIPO")
        quien = f" por {d['tecnico']}" if d.get("tecnico") else ""
        cuando = f" el {pagina.fecha_corta(d['fecha'])}" if d.get("fecha") else ""
        como = f"lo levantaron{cuando}{quien}" if cuando or quien else "lo agregaron a mano y falta levantarlo"
        self.estado(f"Este equipo ya está en la página: {como}. "
                    + (self._falta(d.get("tiene") or []) or "Al guardar se actualiza."), AZUL)

    def _poner_fotos(self, fotos):
        self.fotos = fotos
        n = len(fotos) + len(self.ev)
        self.btn_fotos.configure(state="normal", text=f"Fotos ({n})" if n else "Agregar fotos")

    def _ver_fotos(self):
        """Las fotos del equipo: agregar, abrir y quitar."""
        t = tk.Toplevel(self.root)
        t.title("Fotos del equipo")
        t.configure(bg="white", padx=16, pady=12)
        t.transient(self.root)
        t.grab_set()
        tk.Label(t, text=f"Las de discos, temperaturas y pruebas salen solas. Agrega el estado físico,\nla etiqueta de la serie, "
                         f"la pantalla o daños: hasta {inv.MAX_FOTOS}, en JPG o PNG.\nQue no se vean "
                         "documentos ni la pantalla con información de la empresa.", bg="white", font=("Segoe UI", 9),
                 justify="left").pack(anchor="w")
        lista = tk.Listbox(t, font=("Segoe UI", 10), height=inv.MAX_FOTOS + 4, width=52, activestyle="none")
        lista.pack(fill="both", expand=True, pady=8)
        aviso = tk.Label(t, bg="white", fg="#d93025", font=("Segoe UI", 9), wraplength=int(400 * self.escala), justify="left")
        aviso.pack(anchor="w")

        def mostrar(msg=""):
            lista.delete(0, "end")
            for k, nombre in inv.EVIDENCIAS:
                if k in self.ev:
                    lista.insert("end", f"{nombre}   (automática)")
            for i, b in enumerate(self.fotos, 1):
                lista.insert("end", f"Foto {i}   ({max(1, len(b) // 1024)} KB)")
            aviso.configure(text=msg)

        def agregar():
            rutas = filedialog.askopenfilenames(parent=t, title="Elige las fotos",
                                                filetypes=[("Fotos", "*.jpg *.jpeg *.png *.bmp"), ("Todos", "*.*")])
            msg = self._agregar_fotos(rutas)
            mostrar(msg)

        def quitar():
            if lista.curselection():
                auto = [k for k, _n in inv.EVIDENCIAS if k in self.ev]
                i = lista.curselection()[0]
                if i < len(auto):
                    del self.ev[auto[i]]
                    if self._es_pc():
                        self.pc["ev"].pop(auto[i], None)
                    self._poner_fotos(self.fotos)
                else:
                    i -= len(auto)
                    self._poner_fotos(self.fotos[:i] + self.fotos[i + 1:])
                self.guardado = False
                mostrar()
        pie = tk.Frame(t, bg="white")
        pie.pack(fill="x", pady=(8, 0))
        boton(pie, "Agregar", agregar, True).pack(side="left")
        boton(pie, "Quitar", quitar).pack(side="left", padx=6)
        boton(pie, "Listo", t.destroy).pack(side="right")
        mostrar()
        if not self.fotos and not self.ev:
            t.after(200, agregar)

    def _agregar_fotos(self, rutas) -> str:
        """-> aviso de las que no se pudieron agregar"""
        fotos, malas = list(self.fotos), []
        for r in rutas:
            if len(fotos) >= inv.MAX_FOTOS:
                malas.append(f"Solo caben {inv.MAX_FOTOS} fotos.")
                break
            try:
                b = inv.foto_liviana(r)
            except Exception:  # noqa: BLE001  (dañada o de un formato que no se lee, como HEIC)
                malas.append(f"No se pudo abrir {os.path.basename(r)}: usa JPG o PNG.")
                continue
            if b not in fotos:
                fotos.append(b)
        if fotos != self.fotos:
            self.guardado = False
            self._poner_fotos(fotos)
        return " ".join(malas)

    def _revision(self) -> dict:
        return {k: v.get() for k, v in self.rev.items()}

    def _cambio(self):
        self.guardado = False
        if not self.eq:
            return
        calif, hall = inv.evaluar(self.eq, self._revision(), self.vars["estado_fisico"].get(),
                                  self.cfg.get("umbral_bateria", 60))
        self.lbl_calif.configure(text=calif, fg=COLOR[calif])
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        for h in hall:
            self.txt.insert("end", h["texto"] + ". ", h["nivel"])
            self.txt.insert("end", h["accion"] + ".\n")
        if not hall:
            self.txt.insert("end", "Sin novedades.")
        self.txt.configure(state="disabled")

    def _todo_bien(self):
        for v in self.rev.values():
            if v.get() == inv.RESPUESTAS[0]:
                v.set("Bien")

    def _probar(self, cual):
        exe = os.path.join(PROPIAS, PRUEBAS_PROPIAS[cual])
        if not os.path.isfile(exe):
            self.estado(f"Falta {PRUEBAS_PROPIAS[cual]} en ProgramData\\{detectar.CARPETA_PROPIAS}: actualiza la memoria.", "#d93025")
            return
        if not self._es_pc():
            self.estado("«Probar» es para este PC. En los demás equipos marca el resultado a mano.", "#b06000")
            return
        if cual == "pantalla":     # se ve con los ojos: una imagen del programa no mostraría una mancha
            subprocess.Popen([exe], cwd=PROPIAS)
            return

        def hilo():
            with tempfile.TemporaryDirectory(prefix="levantamiento_") as d:
                ruta = os.path.join(d, "p.bmp")
                try:
                    subprocess.run([exe, "--foto", ruta], cwd=PROPIAS)
                    b = inv.captura([ruta])
                except OSError as e:
                    self.ui_async(self.estado, f"No se pudo abrir la prueba: {e.strerror or e}", "#d93025")
                    return
            if b:
                self.ui_async(self._probado, cual, b)
        threading.Thread(target=hilo, daemon=True).start()

    def _medir_ssd(self):
        exe = os.path.join(PROPIAS, "discos.exe")
        if self.midiendo or not os.path.isfile(exe):
            return
        self.midiendo = True
        self.btn_ssd.configure(state="disabled", text="Midiendo lectura y escritura del SSD (2 a 3 minutos por disco)...")

        def hilo():
            b = b""
            try:
                b = inv.medir_ssd(exe, lambda p: setattr(self, "proceso", p))
            finally:
                self.ui_async(self._medido, b)
        threading.Thread(target=hilo, daemon=True).start()

    def _medido(self, b):
        self.midiendo = False
        self.btn_ssd.configure(state="normal", text="Medir otra vez el SSD" if b else "No se pudo medir el SSD: intentar otra vez")
        if b:
            self.pc["ev"]["velocidad"] = b
            if self._es_pc():
                antes = self.guardado
                self.ev["velocidad"] = b
                self.guardado = False
                self._poner_fotos(self.fotos)
                if antes:
                    self.estado("Quedó la prueba de lectura y escritura. Pulsa ACTUALIZAR EQUIPO para subirla.", AZUL)
        if self.guardar_luego:
            self.guardar_luego = False
            self._guardar()

    def _cerrar(self):
        if self.proceso and self.proceso.poll() is None:
            self.proceso.kill()     # su archivo temporal se borra solo
        self.root.destroy()

    def _probado(self, cual, b):
        self.pc["ev"][cual] = b
        if self._es_pc():
            self.ev[cual] = b
            self.guardado = False
            self._poner_fotos(self.fotos)
            self.estado(f"Quedó la foto de la prueba de {cual}. Marca el resultado: Bien o Falla.")

    # ---------------------------------------------------------------- empresa
    def _empresa(self) -> inv.Empresa | None:
        try:
            return inv.Empresa(RAIZ, self.var_empresa.get())
        except ValueError:
            return None

    def _cambio_empresa(self):
        emp = self._empresa()
        nombre = emp.nombre if emp else ""
        if not nombre:
            txt = "Elige la orden o escribe la empresa"
        else:
            txt = inv.texto_cuenta(emp)
            if emp.cliente and not self.var_orden.get().strip() and not emp.orden.get("orden"):
                txt += ", directo a la empresa"
        self.lbl_empresa.configure(text=txt)
        if nombre != getattr(self, "_ultima", None):
            if emp and emp.orden.get("orden") or getattr(self, "_ultima", ""):     # la de esa empresa, nunca la de otra
                self.var_orden.set(emp.orden.get("orden", "") if emp else "")
            self._ultima = nombre
            if self.eq and self.guardado:     # no se borra lo que ya se escribió
                self._cargar_ficha()

    def _con_clave(self) -> bool:
        if not (self.cfg.get("pagina") or {}).get("clave"):
            messagebox.showinfo("LEVANTAMIENTO", "Primero conecta la página: botón «Página», con la clave que crea el "
                                                 "administrador.", parent=self.root)
            return False
        if not self.clave_pagina:
            self.clave_pagina = pagina_ui.pedir_pin(self)
        return bool(self.clave_pagina)

    def _elegir(self):
        if self._con_clave():
            Elegir(self, self._enlazar, self.var_orden.get())

    def _enlazar(self, elegido: dict, modo: str = "orden", de_pendientes: bool = False):
        """La empresa sale de lo elegido en la página. 'de_pendientes': se eligió para equipos ya guardados, que se quedan
        en su empresa de la memoria."""
        nombre = inv.limpio(elegido.get("nombre" if modo == "empresa" else "cliente") or "")
        if nombre and not (de_pendientes and self._empresa()):
            self.var_empresa.set(nombre)
            self._cambio_empresa()
        emp = self._empresa()
        if not emp:
            self.estado("Escribe primero el nombre de la empresa y vuelve a elegir la orden.", "#d93025")
            self.cmb_empresa.focus_set()
            return
        if modo == "empresa":
            emp.enlazar_cliente(elegido["id"])
            txt = f"Los equipos de {emp.nombre} se agregan directo a la empresa «{elegido['nombre']}» de la página."
        else:
            emp.enlazar(elegido["orden"], elegido["id"])
            txt = f"Los equipos de {emp.nombre} quedan en la orden {elegido['orden']}."
        inv.anotar_cuenta(emp, elegido.get("equipos" if modo == "empresa" else "levantados"))
        self._ultima = emp.nombre
        self.var_orden.set(emp.orden.get("orden", ""))
        self.cmb_empresa.configure(values=inv.empresas(RAIZ))
        self._cambio_empresa()
        self.estado(txt, COLOR["Bueno"])
        if self.eq:
            self._consultar()

    def _configurar(self):
        def listo():
            self.guardar_config()
            self.estado("Conexión con la página guardada.")
        pagina_ui.ConfigPagina(self, listo)

    # ---------------------------------------------------------------- guardar y enviar
    def _guardar(self):
        emp = self._empresa()
        if not emp:
            self.estado("Escribe o elige la empresa (arriba).", "#d93025")
            self.cmb_empresa.focus_set()
            return
        if self.midiendo and self._es_pc():
            self.guardar_luego = True
            self.estado("Se guarda solo cuando termine la prueba del SSD (2 a 3 minutos por disco). No saques la memoria.", "#b06000")
            return
        emp.fijar_orden(self.var_orden.get())
        self.var_orden.set(emp.orden.get("orden", ""))     # como la muestra la página: OD-0012
        try:
            f = emp.guardar(self.eq, {k: v.get() for k, v in self.vars.items()}, self._revision(),
                            self.var_tecnico.get().strip(), VERSION, self.cfg.get("umbral_bateria", 60), self.fotos, self.ev,
                            self.pc["informe"] if self._es_pc() else b"")
        except ValueError as e:
            self.estado(str(e), "#d93025")
            return
        except OSError as e:
            self.estado(f"No se pudo guardar en la memoria: {e.strerror or e}", "#d93025")
            return
        self.guardado = True
        self.btn_guardar.configure(text="ACTUALIZAR EQUIPO")
        self.mio.update(empresa=emp.nombre, sede=f["ficha"]["sede"], area=f["ficha"]["area"],
                        tecnico=self.var_tecnico.get().strip())
        self.guardar_config()
        self.cmb_empresa.configure(values=inv.empresas(RAIZ))
        self._ultima = emp.nombre
        aviso = ""
        try:
            emp.reportes()
        except OSError:
            aviso = " El reporte de la empresa está abierto: ciérralo y vuelve a guardar para actualizarlo."
        self._cambio_empresa()
        falta = ("no hay conexión con la página configurada (botón «Página»)" if not (self.cfg.get("pagina") or {}).get("clave") else
                 "elige la orden o la empresa con «Elegir en la página»" if not inv.con_destino(f) else
                 "este equipo no tiene internet" if not pagina_en_linea() else "")
        self.estado(f"{f['clave']} quedó solo en esta memoria, SIN ENVIAR: "
                    + (falta or "pulsa «Enviar pendientes»") + "." + aviso, "#b06000")
        if not falta:     # pide el PIN si hace falta; si no lo ponen, queda el aviso de arriba
            self._enviar(solo_nuevos=True)

    def _enviar(self, solo_nuevos=False):
        emp = self._empresa()
        if self.enviando or not emp:
            return
        fichas = emp.pendientes()
        if not fichas and not inv.reportes_pendientes(emp):
            self.estado("No hay equipos pendientes por enviar de esta empresa.")
            return
        if not self._con_clave():
            return
        if not solo_nuevos and not all(map(inv.con_destino, fichas)):
            self.estado("Elige la orden o la empresa de estos equipos y vuelve a enviar.", "#b06000")
            Elegir(self, lambda e, modo: self._enlazar(e, modo, True), self.var_orden.get())
            return
        fichas = inv.listos(emp, solo_nuevos)
        self.enviando = True
        self.btn_enviar.configure(state="disabled")
        clave, pc = self.clave_pagina, (self.cfg.get("pagina") or {}).get("pc", "USB taller")
        tecnico = self.var_tecnico.get().strip()

        def hilo():
            bien, errores = 0, []
            try:
                errores += inv.resolver_ordenes(clave, emp)
                for n, f in enumerate(inv.listos(emp, solo_nuevos), 1):
                    if f["orden"].get("orden") and not f["orden"].get("id"):
                        continue     # ya va el aviso de que esa orden no se encontró
                    self.ui_async(self.estado, f"Enviando {n} de {len(fichas)}: {f['clave']}...")
                    try:
                        inv.enviar(clave, emp, f, pc)
                        bien += 1
                        if f["envio"].get("aviso"):
                            errores.append(f"{f['clave']}: {f['envio']['aviso']}")
                    except pagina.ErrorPagina as e:
                        errores.append(f"{f['clave']}: {inv.error_texto(e)}")
                        if e.reintentar or e.codigo == 401:    # sin conexión o clave mala: los demás fallarían igual
                            break
                else:     # con conexión: el reporte general de la orden, con los equipos que ya van
                    self.ui_async(self.estado, "Subiendo el reporte general...")
                    errores += inv.enviar_reportes(clave, emp, pc, tecnico, VERSION, solo_nuevos)
                    inv.consultar_cuenta(clave, inv.Empresa(RAIZ, emp.nombre))     # lo que llevan todas las memorias
            except pagina.ErrorPagina as e:
                errores.append(inv.error_texto(e))
            except ValueError as e:
                errores.append(f"{e}.")
            except Exception as e:  # noqa: BLE001
                errores.append(f"{type(e).__name__}: {e}")
            self.ui_async(self._enviado, bien, len(fichas), errores)
        threading.Thread(target=hilo, daemon=True).start()

    def _enviado(self, bien, total, errores):
        self.enviando = False
        self.btn_enviar.configure(state="normal")
        self._cambio_empresa()
        if errores:
            self.estado((f"Enviados {bien} de {total}. " if total else "") + f"{errores[0].rstrip('.')}."
                        + (" Lo que falta queda guardado." if bien < total else ""), "#d93025")
        else:
            self.estado(f"Listo: {bien} equipo(s) y el reporte general en la página." if bien else
                        "Listo: el reporte general quedó en la página.", COLOR["Bueno"])

    def _abrir(self, que):
        emp = self._empresa()
        if not emp or not emp.fichas():
            self.estado("Esta empresa todavía no tiene equipos guardados.", "#b06000")
            return
        try:
            pdf, tabla = emp.reportes()
        except OSError:
            self.estado("El reporte está abierto en otro programa: ciérralo para actualizarlo.", "#b06000")
            return
        os.startfile({"pdf": pdf, "csv": tabla, "carpeta": emp.carpeta}[que])

    def _salir_al_terminar(self):
        if self.detectando:
            self.estado("Se cierra solo en unos segundos, cuando termine de leer el equipo. No saques la memoria.", "#b06000")
            self.root.after(300, self._salir_al_terminar)
        else:
            self._cerrar()

    def _salir(self):
        if self.detectando:     # si sacan la memoria ahora, el controlador de temperatura se quedaría en el equipo
            if not self.saliendo:
                self.saliendo = True
                self._salir_al_terminar()
            return
        if self.enviando and not messagebox.askyesno("LEVANTAMIENTO", "Se están enviando equipos. ¿Cerrar de todos modos? "
                                                     "Lo que falte queda pendiente.", parent=self.root):
            return
        if self.eq and not self.guardado and not messagebox.askyesno(
                "LEVANTAMIENTO", "Este equipo no se ha guardado. ¿Cerrar sin guardar?", parent=self.root):
            return
        emp = self._empresa()
        n = len(emp.pendientes()) if emp else 0
        if n and not messagebox.askyesno(
                "LEVANTAMIENTO", f"Hay {n} equipo(s) de {emp.nombre} que todavía NO están en la página: solo están en esta memoria.\n\n"
                "Para subirlos pulsa «Enviar pendientes», en este o en cualquier PC con internet.\n\n¿Cerrar de todos modos?",
                parent=self.root):
            return
        self._cerrar()


def con_corriente() -> bool:
    """El cargador o el cable está dando corriente en este momento."""
    b = (ctypes.c_ubyte * 12)()
    try:
        return bool(ctypes.windll.kernel32.GetSystemPowerStatus(b)) and b[0] == 1
    except Exception:
        return False


def pagina_en_linea() -> bool:
    """El equipo tiene red (consulta de Windows, sin salir a internet)."""
    try:
        return bool(ctypes.windll.wininet.InternetGetConnectedState(ctypes.byref(ctypes.c_ulong()), 0))
    except Exception:
        return False


def main():
    # el estado de los discos necesita administrador; si no lo dan (equipo de la empresa), sigue con lo que se pueda
    if "__compiled__" in globals() and not es_admin() and "--sin-admin" not in sys.argv:
        r = ctypes.windll.shell32.ShellExecuteW(None, "runas", os.path.abspath(sys.argv[0]), "--sin-admin", BASE, 1)
        if r > 32:
            return
    App().root.mainloop()


if __name__ == "__main__":
    main()
