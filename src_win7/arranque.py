"""Se importa primero: si el programa no puede abrir, lo dice. Compilado no hay consola, y se cerraba sin avisar."""

from __future__ import annotations

import ctypes
import os
import platform
import sys
import time
import traceback


def _avisar(tipo, valor, tb) -> None:
    ruta = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "arranque_error.log")
    try:
        with open(ruta, "a", encoding="utf-8") as fh:
            fh.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] {os.path.basename(sys.argv[0])} en Windows {platform.version()}\n"
                     + "".join(traceback.format_exception(tipo, valor, tb)))
    except OSError:
        pass
    ctypes.windll.user32.MessageBoxW(None, "El programa no pudo abrir. Toma una foto de este mensaje:\n\n"
                                     f"{tipo.__name__}: {valor}\n\nEl detalle quedó en {ruta}",
                                     os.path.basename(sys.argv[0]), 0x10 | 0x40000)


if "__compiled__" in globals():
    sys.excepthook = _avisar
