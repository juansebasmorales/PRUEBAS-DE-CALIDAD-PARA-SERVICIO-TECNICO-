"""Ventanas de la conexión con la página: configurar la clave, pedir el PIN y elegir la orden."""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox

import pagina
import secreto

FUENTE = ("Segoe UI", 11)


def _etiqueta(padre, texto, fila, **kw):
    tk.Label(padre, text=texto, font=("Segoe UI", 10, "bold"), bg="white").grid(row=fila, column=0, sticky="w",
                                                                              pady=(10, 0), **kw)


class ConfigPagina:
    """Pegar la clave tp_ (la crea el administrador en la página), ponerle un PIN y probar la conexión."""

    def __init__(self, app, al_guardar):
        self.app, self.al_guardar = app, al_guardar
        cfg = app.cfg.setdefault("pagina", {})
        t = self.top = tk.Toplevel(app.root)
        t.title("Página de órdenes de servicio")
        t.configure(bg="white", padx=18, pady=14)
        t.transient(app.root)
        t.resizable(False, False)
        tk.Label(t, text="La clave la crea el administrador en la página: Ajustes → Programa de pruebas de calidad → "
                         "Crear clave. Se muestra una sola vez.", font=("Segoe UI", 9), bg="white", fg="#555",
                 wraplength=460, justify="left").grid(row=0, column=0, columnspan=2, sticky="w")
        _etiqueta(t, "Clave (tp_...)" + ("  — déjala vacía para conservar la guardada" if cfg.get("clave") else ""), 1)
        self.ent_clave = tk.Entry(t, font=FUENTE, width=44, show="•")
        self.ent_clave.grid(row=2, column=0, columnspan=2, sticky="we")
        _etiqueta(t, "PIN del taller (mínimo 6 caracteres; se pide al abrir PRUEBAS)", 3)
        self.ent_pin = tk.Entry(t, font=FUENTE, width=20, show="•")
        self.ent_pin.grid(row=4, column=0, sticky="w")
        self.ent_pin2 = tk.Entry(t, font=FUENTE, width=20, show="•")
        self.ent_pin2.grid(row=4, column=1, sticky="w", padx=(8, 0))
        tk.Label(t, text="repetir PIN", font=("Segoe UI", 8), bg="white", fg="#777").grid(row=5, column=1, sticky="w",
                                                                                        padx=(8, 0))
        _etiqueta(t, "Nombre de esta USB / banco (sale en la página)", 6)
        self.ent_pc = tk.Entry(t, font=FUENTE, width=24)
        self.ent_pc.insert(0, cfg.get("pc") or "USB taller")
        self.ent_pc.grid(row=7, column=0, sticky="w")
        self.lbl = tk.Label(t, text=(f"Conectado a: {cfg['empresa']}" if cfg.get("empresa") else ""),
                            font=("Segoe UI", 10), bg="white", fg="#1e8e3e", wraplength=460, justify="left")
        self.lbl.grid(row=8, column=0, columnspan=2, sticky="w", pady=(12, 0))
        bot = tk.Frame(t, bg="white")
        bot.grid(row=9, column=0, columnspan=2, sticky="we", pady=(14, 0))
        tk.Button(bot, text="Probar conexión", font=("Segoe UI", 10), relief="flat", bg="#e3e6ea", padx=10,
                  command=self._probar).pack(side="left")
        if cfg.get("clave"):
            tk.Button(bot, text="Quitar conexión", font=("Segoe UI", 10), relief="flat", bg="#e3e6ea", padx=10,
                      command=self._quitar).pack(side="left", padx=8)
        tk.Button(bot, text="Cancelar", font=("Segoe UI", 10), relief="flat", bg="#e3e6ea", padx=10,
                  command=t.destroy).pack(side="right")
        tk.Button(bot, text="Guardar", font=("Segoe UI", 10, "bold"), relief="flat", bg="#0b5ed7", fg="white",
                  padx=14, command=self._guardar).pack(side="right", padx=8)
        self.ent_clave.focus_set()

    def _mensaje(self, txt, color="#555"):
        if self.top.winfo_exists():
            self.lbl.configure(text=txt, fg=color)

    def _clave_actual(self) -> str | None:
        """La clave escrita, o la guardada (si ya se desbloqueó con el PIN en esta sesión)."""
        escrita = self.ent_clave.get().strip()
        return escrita or self.app.clave_pagina

    def _probar(self):
        clave = self._clave_actual()
        if not clave:
            self._mensaje("Pega la clave (o desbloquea la guardada con el PIN al iniciar).", "#d93025")
            return
        self._mensaje("Probando conexión...")

        def hilo():
            try:
                r = pagina.llamar(clave, "probar")
                txt = f"Conectado a: {r.get('empresa') or r.get('nombre') or 'empresa sin nombre'}"
                if r.get("pc"):
                    txt += f"  ·  clave: {r['pc']}"
                self.app.ui_async(self._mensaje, txt, "#1e8e3e")
                self._empresa = r.get("empresa") or r.get("nombre") or ""
                self._limites = r.get("limites")
            except pagina.ErrorPagina as e:
                self.app.ui_async(self._mensaje, e.para_tecnico(), "#d93025")
        threading.Thread(target=hilo, daemon=True).start()

    def _guardar(self):
        cfg = self.app.cfg.setdefault("pagina", {})
        clave = self.ent_clave.get().strip()
        pin, pin2 = self.ent_pin.get(), self.ent_pin2.get()
        if clave and not clave.startswith("tp_"):
            self._mensaje("La clave empieza por tp_ (cópiala completa desde la página).", "#d93025")
            return
        if clave or pin:
            if len(pin) < 6:
                self._mensaje("El PIN debe tener al menos 6 caracteres.", "#d93025")
                return
            if pin != pin2:
                self._mensaje("Los dos PIN no coinciden.", "#d93025")
                return
            clave = clave or self.app.clave_pagina
            if not clave:
                self._mensaje("Para cambiar el PIN, pega la clave otra vez.", "#d93025")
                return
            cfg["clave"] = secreto.cifrar(clave, pin)
            self.app.clave_pagina = clave
        elif not cfg.get("clave"):
            self._mensaje("Pega la clave y ponle un PIN.", "#d93025")
            return
        cfg["pc"] = self.ent_pc.get().strip() or "USB taller"
        if getattr(self, "_empresa", ""):
            cfg["empresa"] = self._empresa
        if getattr(self, "_limites", None):
            cfg["limites"] = self._limites
        self.al_guardar()
        self.top.destroy()

    def _quitar(self):
        if messagebox.askyesno("PRUEBAS", "¿Quitar la clave de la página de esta USB?", parent=self.top):
            self.app.cfg["pagina"] = {}
            self.app.clave_pagina = None
            self.al_guardar()
            self.top.destroy()


def pedir_pin(app) -> str | None:
    """Pide el PIN hasta 3 veces y devuelve la clave descifrada (None si se cancela)."""
    guardada = (app.cfg.get("pagina") or {}).get("clave")
    if not guardada:
        return None
    from tkinter import simpledialog
    for intento in range(3):
        pin = simpledialog.askstring("Página de órdenes", "PIN del taller:" if intento == 0 else
                                     "PIN incorrecto. Vuelve a escribirlo:", show="•", parent=app.root)
        if pin is None:
            return None
        try:
            return secreto.descifrar(guardada, pin)
        except secreto.PinIncorrecto:
            continue
    messagebox.showwarning("PRUEBAS", "PIN incorrecto. Se sigue sin enviar a la página.", parent=app.root)
    return None


COLUMNAS = (("orden", "Orden", 80), ("estado", "Estado", 150), ("cliente", "Cliente", 90),
            ("equipo", "Marca y modelo", 170), ("serie", "Serie", 120), ("ingreso", "Ingreso", 82))


def fila_orden(o: dict) -> tuple:
    eq = o.get("equipo") or {}
    return (o.get("orden", ""), o.get("estado_nombre") or o.get("estado", ""), o.get("cliente", ""),
            " ".join(x for x in (eq.get("marca"), eq.get("modelo")) if x), eq.get("serie", ""),
            pagina.fecha_corta(o.get("ingreso")))


class ElegirOrden:
    """
    Si la serie encontró la orden, la muestra para confirmar. Si no, o con 'Elegir otra orden', muestra la lista de
    órdenes abiertas de la empresa (acción 'listar') con un buscador. Al final: entrada o salida.
    """

    def __init__(self, app, ordenes: list[dict], al_elegir, mensaje: str = ""):
        from tkinter import ttk
        self.app, self.al_elegir, self.ordenes = app, al_elegir, []
        self._consulta = 0
        t = self.top = tk.Toplevel(app.root)
        t.title("Elegir orden de servicio")
        t.configure(bg="white", padx=18, pady=14)
        t.transient(app.root)
        t.grab_set()
        self.lbl = tk.Label(t, text=mensaje, font=("Segoe UI", 10, "bold"), bg="white", wraplength=700,
                            justify="left")
        self.lbl.pack(anchor="w")

        bus = tk.Frame(t, bg="white")
        bus.pack(fill="x", pady=(8, 0))
        tk.Label(bus, text="Buscar (número, nombre, marca, modelo, serie o QR):", font=("Segoe UI", 9), bg="white",
                 fg="#555").pack(anchor="w")
        self.ent = tk.Entry(bus, font=FUENTE, width=40)
        self.ent.pack(side="left")
        self.ent.bind("<Return>", lambda e: self._buscar())
        tk.Button(bus, text="Buscar", font=("Segoe UI", 10), relief="flat", bg="#e3e6ea", padx=10,
                  command=self._buscar).pack(side="left", padx=6)
        self.var_solo = tk.BooleanVar(value=False)
        tk.Checkbutton(bus, text="Solo las que están en pruebas", variable=self.var_solo, bg="white",
                       font=("Segoe UI", 9), command=self._buscar).pack(side="left", padx=6)

        marco = tk.Frame(t, bg="white")
        marco.pack(fill="both", expand=True, pady=8)
        estilo = ttk.Style(t)
        estilo.configure("Ordenes.Treeview", font=("Segoe UI", 10), rowheight=26)
        estilo.configure("Ordenes.Treeview.Heading", font=("Segoe UI", 9, "bold"))
        self.tabla = ttk.Treeview(marco, columns=[c[0] for c in COLUMNAS], show="headings", height=10,
                                  selectmode="browse", style="Ordenes.Treeview")
        for col, titulo, ancho in COLUMNAS:
            self.tabla.heading(col, text=titulo)
            self.tabla.column(col, width=ancho, anchor="w", stretch=col in ("equipo", "estado"))
        barra = ttk.Scrollbar(marco, orient="vertical", command=self.tabla.yview)
        self.tabla.configure(yscrollcommand=barra.set)
        self.tabla.pack(side="left", fill="both", expand=True)
        barra.pack(side="right", fill="y")
        self.tabla.bind("<<TreeviewSelect>>", lambda e: self._sugerir())
        self.tabla.bind("<Double-1>", lambda e: self._usar())
        self.tabla.bind("<Return>", lambda e: self._usar())

        fila = tk.Frame(t, bg="white")
        fila.pack(fill="x")
        tk.Label(fila, text="Pruebas de:", font=("Segoe UI", 10, "bold"), bg="white").pack(side="left")
        self.var_tipo = tk.StringVar(value="entrada")
        for v, txt in (("entrada", "Entrada (cómo llegó)"), ("salida", "Salida (después de la reparación)")):
            tk.Radiobutton(fila, text=txt, value=v, variable=self.var_tipo, bg="white",
                           font=("Segoe UI", 10)).pack(side="left", padx=6)

        bot = tk.Frame(t, bg="white")
        bot.pack(fill="x", pady=(14, 0))
        tk.Button(bot, text="Seguir sin la página", font=("Segoe UI", 10), relief="flat", bg="#e3e6ea", padx=10,
                  command=lambda: self._fin(None)).pack(side="left")
        self.btn_otra = tk.Button(bot, text="Elegir otra orden", font=("Segoe UI", 10), relief="flat",
                                  bg="#e3e6ea", padx=10, command=self._lista_completa)
        self.btn_otra.pack(side="left", padx=8)
        tk.Button(bot, text="USAR ESTA ORDEN", font=("Segoe UI", 11, "bold"), relief="flat", bg="#0b5ed7",
                  fg="white", padx=16, command=self._usar).pack(side="right")
        t.protocol("WM_DELETE_WINDOW", lambda: self._fin(None))
        if ordenes:
            self._mostrar(ordenes)
            self.tabla.focus_set()
        else:
            self.btn_otra.pack_forget()
            self._consultar("", mensaje)
            self.ent.focus_set()

    def _mostrar(self, ordenes: list[dict]):
        self.ordenes = ordenes
        self.tabla.delete(*self.tabla.get_children())
        for i, o in enumerate(ordenes):
            self.tabla.insert("", "end", iid=str(i), values=fila_orden(o))
        if ordenes:
            self.tabla.selection_set("0")
            self.tabla.focus("0")
            self._sugerir()

    def _elegida(self) -> dict | None:
        sel = self.tabla.selection()
        return self.ordenes[int(sel[0])] if sel else None

    def _sugerir(self):
        o = self._elegida()
        if o:
            self.var_tipo.set(o.get("tipo_sugerido") or "entrada")

    def _lista_completa(self):
        self.btn_otra.pack_forget()
        self.ent.delete(0, "end")
        self._consultar("", "")

    def _buscar(self):
        self._consultar(self.ent.get().strip(), "")

    def _consultar(self, texto: str, mensaje: str):
        """El QR se busca con 'buscar' (código del comprobante); todo lo demás con 'listar'."""
        self._consulta += 1
        n, solo, clave = self._consulta, bool(self.var_solo.get()), self.app.clave_pagina
        self.lbl.configure(text=(mensaje + "\n" if mensaje else "") + "Cargando órdenes...", fg="#555")

        def hilo():
            try:
                if pagina.es_qr(texto):
                    res = pagina.buscar(clave, texto=texto)
                else:
                    res = pagina.listar(clave, texto=texto, solo_pruebas=solo)
                if res:
                    msg = f"{len(res)} orden(es) abierta(s){' con «' + texto + '»' if texto else ''}. Toca una:"
                else:
                    msg = (f"No hay órdenes abiertas con «{texto}»." if texto else
                           "No hay órdenes abiertas en la página.")
                self.app.ui_async(self._resultado, n, res, (mensaje + "\n" if mensaje else "") + msg)
            except pagina.ErrorPagina as e:
                if e.codigo == 401:
                    self.app.clave_pagina = None
                self.app.ui_async(self._resultado, n, [], e.para_tecnico())
        threading.Thread(target=hilo, daemon=True).start()

    def _resultado(self, n, res, msg):
        if n != self._consulta or not self.top.winfo_exists():
            return  # llegó la respuesta de una búsqueda anterior
        self.lbl.configure(text=msg, fg="#222" if res else "#d93025")
        self._mostrar(res)

    def _usar(self):
        o = self._elegida()
        if not o:
            self.lbl.configure(text="Elige una orden de la lista (o búscala arriba).", fg="#d93025")
            return
        self._fin((o, self.var_tipo.get()))

    def _fin(self, eleccion):
        self.top.grab_release()
        self.top.destroy()
        self.al_elegir(eleccion)


# ------------------------------------------------------------------------------------------- comprobar órdenes
class ComprobarOrdenes:
    """
    Revisa las carpetas de 'Informes': cuáles ya se enviaron, cuáles quedaron sin terminar (sin internet) y cuáles
    se hicieron sin la página. Para estas busca su orden por el número ('2567' -> OS-2567) y lo manda todo.
    """

    COLUMNAS = (("carpeta", "Carpeta", 150), ("fecha", "Fecha", 115), ("pruebas", "Pruebas", 70),
                ("situacion", "En la página", 150), ("orden", "Orden de la página", 150), ("detalle", "Detalle", 380))

    def __init__(self, app, informes: str):
        from tkinter import ttk
        self.app, self.informes = app, informes
        self.filas: dict[str, dict] = {}
        self.ocupado = False
        t = self.top = tk.Toplevel(app.root)
        t.title("Comprobar órdenes")
        t.configure(bg="white", padx=18, pady=14)
        t.transient(app.root)
        tk.Label(t, text="Órdenes guardadas en esta memoria", font=("Segoe UI", 13, "bold"), bg="white").pack(
            anchor="w")
        tk.Label(t, text="Las que no se han enviado (sin internet o hechas sin la página) se mandan con ENVIAR TODO "
                         "LO PENDIENTE. Las hechas sin la página se buscan por su número.", font=("Segoe UI", 10),
                 bg="white", fg="#555", wraplength=1000, justify="left").pack(anchor="w", pady=(2, 8))
        caja = tk.Frame(t, bg="white")
        caja.pack(fill="both", expand=True)
        self.tabla = ttk.Treeview(caja, columns=[c for c, _t, _a in self.COLUMNAS], show="headings", height=16,
                                  selectmode="browse")
        for col, txt, ancho in self.COLUMNAS:
            self.tabla.heading(col, text=txt)
            self.tabla.column(col, width=ancho, stretch=(col == "detalle"), anchor="w")
        for tag, color in (("enviada", "#d4edda"), ("pendiente", "#fff3cd"), ("error", "#f8d7da")):
            self.tabla.tag_configure(tag, background=color)
        barra = ttk.Scrollbar(caja, orient="vertical", command=self.tabla.yview)
        self.tabla.configure(yscrollcommand=barra.set)
        self.tabla.pack(side="left", fill="both", expand=True)
        barra.pack(side="right", fill="y")
        self.lbl = tk.Label(t, text="", font=("Segoe UI", 10, "bold"), bg="white", fg="#0b5ed7", anchor="w")
        self.lbl.pack(fill="x", pady=(8, 0))
        bot = tk.Frame(t, bg="white")
        bot.pack(fill="x", pady=(10, 0))
        self.btn_enviar = tk.Button(bot, text="ENVIAR TODO LO PENDIENTE", font=("Segoe UI", 11, "bold"),
                                    relief="flat", bg="#1e8e3e", fg="white", padx=16, command=self._enviar_todo)
        self.btn_enviar.pack(side="left")
        tk.Button(bot, text="Enlazar la seleccionada a mano...", font=("Segoe UI", 10), relief="flat",
                  bg="#e3e6ea", padx=10, command=self._enlazar_a_mano).pack(side="left", padx=8)
        tk.Button(bot, text="Ocultar (no enviar nunca)", font=("Segoe UI", 10), relief="flat", bg="#e3e6ea",
                  padx=10, command=self._ocultar).pack(side="left")
        tk.Button(bot, text="Volver a revisar", font=("Segoe UI", 10), relief="flat", bg="#e3e6ea", padx=10,
                  command=self._cargar).pack(side="left", padx=8)
        tk.Button(bot, text="Cerrar", font=("Segoe UI", 10), relief="flat", bg="#e3e6ea", padx=14,
                  command=t.destroy).pack(side="right")
        self._cargar()

    # ------------------------------------------------------------------ lista
    def _vivo(self) -> bool:
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def _pintar(self, nombre: str):
        if not self._vivo():
            return
        f = self.filas[nombre]
        c = f["info"]
        import datetime
        fecha = datetime.datetime.fromtimestamp(c["fecha"]).strftime("%d/%m/%Y %H:%M") if c["fecha"] else ""
        pruebas = f"{c['hechas']}/{c['total']}" if c["total"] else str(c["hechas"])
        if c["enlace"]:
            orden = f"{c['enlace'].get('orden', '')} ({c['enlace'].get('tipo', '')})"
        elif f.get("propuesta"):
            o, tipo = f["propuesta"]
            orden = f"{o.get('orden', '')} ({tipo})"
        else:
            orden = f.get("buscando", "")
        tag = "enviada" if c["situacion"] == "enviada" else ("error" if f.get("error") else "pendiente")
        valores = (c["nombre"], fecha, pruebas, c["situacion"], orden, f.get("detalle", ""))
        if self.tabla.exists(nombre):
            self.tabla.item(nombre, values=valores, tags=(tag,))
        else:
            self.tabla.insert("", "end", iid=nombre, values=valores, tags=(tag,))

    def _cargar(self):
        if self.ocupado:
            return
        self.tabla.delete(*self.tabla.get_children())
        self.filas = {c["nombre"]: {"info": c} for c in pagina.carpetas_guardadas(self.informes)}
        sin_enlace = [n for n, f in self.filas.items() if not f["info"]["enlace"]]
        for n, f in self.filas.items():
            if f["info"]["situacion"] == "envío sin terminar":
                f["detalle"] = "quedó sin terminar (sin internet): se reintenta con el mismo envío"
            if not f["info"]["tiene_datos"] and f["info"]["situacion"] != "enviada":
                f["detalle"] = "falta el reporte: abre la orden y pulsa GENERAR REPORTE"
            if n in sin_enlace:
                f["buscando"] = "buscando..." if pagina.numero_orden(n) else "sin número"
            self._pintar(n)
        pend = sum(1 for f in self.filas.values() if f["info"]["situacion"] != "enviada")
        self.lbl.configure(text=f"{len(self.filas)} órdenes con pruebas · {pend} sin enviar" if self.filas else
                           "No hay órdenes con pruebas en esta memoria.", fg="#0b5ed7")
        if sin_enlace:
            threading.Thread(target=self._buscar_ordenes, args=(sin_enlace,), daemon=True).start()

    def _buscar_ordenes(self, nombres: list[str]):
        """Las carpetas hechas sin la página: se busca su orden por el número."""
        clave = self.app.clave_pagina
        for n in nombres:
            f = self.filas.get(n)
            numero = pagina.numero_orden(n)
            if not f or not numero:
                continue
            try:
                res = [o for o in pagina.buscar(clave, texto=numero)
                       if pagina.numero_orden(o.get("orden", "")) == numero]
            except pagina.ErrorPagina as e:
                f["buscando"], f["detalle"], f["error"] = "", e.para_tecnico(), True
                self.app.ui_async(self._pintar, n)
                if e.reintentar or e.codigo == 401:
                    break   # sin internet o clave mala: no tiene caso seguir preguntando
                continue
            f["coincidencias"] = res
            if len(res) == 1:
                f["propuesta"] = (res[0], "salida" if pagina.es_salida(n) else "entrada")
                f["detalle"] = "se enlaza por el número al enviar"
            elif res:
                f["buscando"], f["detalle"] = f"{len(res)} órdenes", "varias coinciden: enlázala a mano"
            else:
                f["buscando"], f["detalle"] = "no está", "no hay orden abierta con ese número: enlázala a mano"
            self.app.ui_async(self._pintar, n)

    # ------------------------------------------------------------------ enviar
    def _por_enviar(self) -> list[str]:
        return [n for n, f in self.filas.items() if f["info"]["situacion"] != "enviada" and f["info"]["tiene_datos"]
                and (f["info"]["enlace"] or f.get("propuesta"))]

    def _enviar_todo(self, solo: list[str] | None = None):
        if self.ocupado or getattr(self.app, "enviando", False) or self.app.trabajando:
            self.lbl.configure(text="Espera: ya hay un envío o un recorrido en curso.", fg="#d93025")
            return
        nombres = solo or self._por_enviar()
        if not nombres:
            self.lbl.configure(text="No hay nada que se pueda enviar ahora.", fg="#d93025")
            return
        nuevos = [f"   • {n}  →  {self.filas[n]['propuesta'][0].get('orden')} ({self.filas[n]['propuesta'][1]})"
                  for n in nombres if not self.filas[n]["info"]["enlace"]]
        texto = f"Se van a enviar {len(nombres)} orden(es) a la página."
        if nuevos:
            texto += "\n\nEstas carpetas se enlazan con la orden de la página por su número:\n" + "\n".join(nuevos)
        if not messagebox.askyesno("Comprobar órdenes", texto + "\n\n¿Enviar?", parent=self.top):
            return
        self.ocupado = True
        self.app.enviando = True
        self.btn_enviar.configure(state="disabled")
        threading.Thread(target=self._hilo_envio, args=(nombres,), daemon=True).start()

    def _hilo_envio(self, nombres: list[str]):
        bien = 0
        try:
            for k, n in enumerate(nombres, 1):
                self.app.ui_async(lambda k=k: self.lbl.configure(
                    text=f"Enviando {k} de {len(nombres)}: {n}...", fg="#0b5ed7") if self._vivo() else None)
                if self._enviar_una(n):
                    bien += 1
                if self.app.clave_pagina is None:
                    break   # la clave dejó de servir (401)
        finally:
            self.ocupado = False
            self.app.enviando = False

            def fin():
                if self._vivo():
                    self.btn_enviar.configure(state="normal")
                    self.lbl.configure(text=f"Listo: {bien} de {len(nombres)} enviadas.",
                                       fg="#1e8e3e" if bien == len(nombres) else "#d93025")
            self.app.ui_async(fin)

    def _enviar_una(self, n: str) -> bool:
        f = self.filas[n]
        c = f["info"]

        def estado(txt):
            f["detalle"] = txt
            self.app.ui_async(self._pintar, n)

        f["error"] = False
        try:
            if c["situacion"] == "envío sin terminar" and c["envio"].get("envio_id"):
                # mismo envío (mismo envio_id): la página no duplica nada
                envio = c["envio"]
                pagina.ejecutar_envio(self.app.clave_pagina, c["carpeta"], envio, aviso=estado)
                self.app._registro_envio(c["carpeta"], envio)
                estado(pagina.resumen(envio))
                ok = True
            else:
                enlace = c["enlace"]
                if not enlace:
                    o, tipo = f["propuesta"]
                    enlace = {"id": o["id"], "orden": o.get("orden", ""), "lista": o.get("lista", []), "tipo": tipo,
                              "equipo": o.get("equipo", {})}
                    guardar_enlace(c["carpeta"], enlace)
                datos = datos_guardados(c["carpeta"])
                ok = self.app._enviar_datos(c["carpeta"], n, enlace, datos, estado, reintentos=())
        except pagina.ErrorPagina as e:
            if e.codigo == 401:
                self.app.clave_pagina = None
            estado(e.para_tecnico())
            ok = False
        except Exception as e:  # noqa: BLE001 - una carpeta dañada no detiene las demás
            estado(f"No se pudo: {type(e).__name__}: {e}")
            ok = False
        nuevo = pagina.carpeta_orden(self.informes, n)
        if nuevo:
            f["info"] = nuevo
        f["error"] = not ok
        self.app.ui_async(self._pintar, n)
        return ok

    def _ocultar(self):
        """Pruebas de ensayo o de antes de la página: dejan de salir aquí (la carpeta no se toca)."""
        sel = self.tabla.selection()
        if not sel or self.ocupado:
            self.lbl.configure(text="Selecciona una orden de la lista.", fg="#d93025")
            return
        n = sel[0]
        if not messagebox.askyesno("Comprobar órdenes", f"¿Ocultar «{n}»? No se enviará a la página ni volverá a "
                                   "salir en esta lista. La carpeta y sus pruebas no se borran.", parent=self.top):
            return
        import json
        import os
        ruta = os.path.join(self.filas[n]["info"]["carpeta"], "estado.json")
        estado = pagina._leer_json(ruta)
        estado["no_enviar"] = True
        with open(ruta, "w", encoding="utf-8") as fh:
            json.dump(estado, fh, ensure_ascii=False, indent=1)
        self.filas.pop(n, None)
        self.tabla.delete(n)
        self.app._refrescar_web()

    def _enlazar_a_mano(self):
        sel = self.tabla.selection()
        if not sel or self.ocupado:
            self.lbl.configure(text="Selecciona una orden de la lista.", fg="#d93025")
            return
        n = sel[0]
        f = self.filas[n]
        if f["info"]["situacion"] == "enviada":
            self.lbl.configure(text=f"{n} ya está enviada.", fg="#d93025")
            return
        if f["info"]["enlace"]:
            self._enviar_todo([n])
            return

        def elegida(eleccion):
            if eleccion:
                f["propuesta"] = eleccion
                f["detalle"] = "enlazada a mano"
                self._pintar(n)
                self._enviar_todo([n])
        ElegirOrden(self.app, f.get("coincidencias") or [], elegida,
                    f"¿A qué orden de la página corresponde la carpeta «{n}»?")


def guardar_enlace(carpeta: str, enlace: dict) -> None:
    """Deja la carpeta enlazada con su orden (estado.json), sin tocar los resultados."""
    import json
    import os
    ruta = os.path.join(carpeta, "estado.json")
    estado = pagina._leer_json(ruta)
    estado["enlace"] = enlace
    with open(ruta, "w", encoding="utf-8") as fh:
        json.dump(estado, fh, ensure_ascii=False, indent=1)


def datos_guardados(carpeta: str) -> dict:
    """El reporte guardado (resultado.json, con el hardware del equipo probado) con los resultados de estado.json."""
    import os
    datos = pagina._leer_json(os.path.join(carpeta, "resultado.json"))
    resultados = (pagina._leer_json(os.path.join(carpeta, "estado.json")).get("resultados")) or {}
    for p in datos.get("pasos") or []:
        r = resultados.get(p.get("id")) or {}
        if r.get("estado"):
            p.update({k: r.get(k, p.get(k)) for k in ("estado", "detalle", "comentario", "fotos")})
    return datos
