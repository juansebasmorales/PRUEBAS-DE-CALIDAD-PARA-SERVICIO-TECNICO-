"""
Compila PRUEBAS.exe y LEVANTAMIENTO.exe (un solo archivo cada uno) con Nuitka.

    py construir_exe.py             los de Windows 10 y 11 (64 bits)
    py construir_exe.py --win7      los de Windows 7 (32 bits), con el nombre «... Windows 7.exe» y ProgramData\\PROPIAS32

Necesita (una vez):  py -m pip install nuitka pillow zstandard   y Rust (https://rustup.rs, versión gnu)
El de Windows 7 sale de src_win7, separado de src (el de 64 bits).
Primero compila los programas propios de src\\propias y los deja en ProgramData\\PROPIAS (solo eso: --propias).
Solo uno de los dos: --pruebas o --levantamiento.
Los de Windows 7 necesitan las últimas versiones que lo admiten: Python 3.8 de 32 bits en PY_WIN7 (con nuitka, pillow 10.4.0 y
zstandard) y  rustup toolchain install 1.77.2-i686-pc-windows-gnu --profile minimal --force-non-host
Resultado: los .exe en esta carpeta, junto a ProgramData\\ (las herramientas) e Informes\\.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time

APP_DIR = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(APP_DIR, "build")
WIN7 = "--win7" in sys.argv
# el de Windows 7 es un programa aparte, con su propio código: lo que se cambie ahí no toca al de 64 bits, que ya funciona
SRC = os.path.join(APP_DIR, "src_win7" if WIN7 else "src")
PY_WIN7 = r"D:\Herramientas\Python38-32\python.exe"
RUST_WIN7 = "+1.77.2-i686-pc-windows-gnu"
ICONO = os.path.join(SRC, "pruebas.ico")


# nombre del .exe -> (código, descripción, pide administrador siempre). LEVANTAMIENTO lo pide él mismo: en el equipo de una
# empresa puede no haber clave de administrador, y entonces sigue con lo que se pueda leer
PROGRAMAS = {
    "PRUEBAS": ("pruebas.py", "Recorrido de diagnostico con evidencia", True),
    "LEVANTAMIENTO": ("levantamiento.py", "Levantamiento de equipos de una empresa", False),
}


def version(codigo: str) -> str:
    with open(os.path.join(SRC, codigo), encoding="utf-8") as fh:
        return re.search(r'^VERSION = "([^"]+)"', fh.read(), re.M).group(1)


def crear_icono() -> None:
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, 248, 248), radius=48, fill=(11, 94, 215))
    d.line((62, 132, 108, 180, 196, 82), fill="white", width=30, joint="curve")
    img.save(ICONO, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def propias() -> bool:
    """Compila los programas propios (Rust) y los copia a ProgramData\\PROPIAS."""
    cargo = shutil.which("cargo") or os.path.expanduser(r"~\.cargo\bin\cargo.exe")
    if not os.path.isfile(cargo):
        print("FALLA: falta Rust (https://rustup.rs) para compilar los programas propios.")
        return False
    salida = os.path.join(BUILD, "propias32" if WIN7 else "propias")
    if subprocess.run([cargo, *([RUST_WIN7] if WIN7 else []), "build", "--release", "--locked"], cwd=os.path.join(SRC, "propias"),
                      env={**os.environ, "CARGO_TARGET_DIR": salida}).returncode != 0:
        print("FALLA: no se pudieron compilar los programas propios.")
        return False
    destino = os.path.join(APP_DIR, "ProgramData", "PROPIAS32" if WIN7 else "PROPIAS")
    os.makedirs(destino, exist_ok=True)
    for n in sorted(os.listdir(os.path.join(SRC, "propias", "src", "bin"))):
        exe = n[:-3] + ".exe"
        shutil.copy2(os.path.join(salida, "release", exe), os.path.join(destino, exe))
    return True


def main() -> int:
    if not propias():
        return 1
    if "--propias" in sys.argv:
        return 0
    if not os.path.isfile(ICONO):
        crear_icono()
    pedidos = [n for n in PROGRAMAS if "--" + n.lower() in sys.argv] or list(PROGRAMAS)
    return 0 if all(compilar(n) for n in pedidos) else 1


def compilar(nombre: str) -> bool:
    codigo, descripcion, admin = PROGRAMAS[nombre]
    ver = version(codigo)
    v4 = ".".join((ver.split(".") + ["0", "0", "0"])[:4])
    if WIN7:
        nombre += " Windows 7"
    cmd = [PY_WIN7 if WIN7 else sys.executable, "-m", "nuitka", "--onefile", "--assume-yes-for-downloads",
           "--enable-plugin=tk-inter", "--windows-console-mode=disable", *(["--windows-uac-admin"] if admin else []),
           "--windows-icon-from-ico=" + ICONO,
           # se descomprime una sola vez por equipo (las siguientes aperturas son inmediatas). La fecha y hora de
           # compilación van en la carpeta: si no, un equipo que ya abrió otra compilación de la misma versión
           # seguiría usando los archivos viejos
           # (LEVANTAMIENTO usa la carpeta temporal, que se borra al cerrar: no deja nada en los equipos de la empresa)
           *([] if nombre.startswith("LEVANTAMIENTO") else ["--onefile-tempdir-spec={CACHE_DIR}/" + nombre.replace(" ", "_") + "/" + ver + "-"
                                                   + time.strftime("%Y%m%d%H%M%S")]),
           "--include-module=PIL.ImageGrab", "--include-module=PIL.JpegImagePlugin", "--include-module=PIL.PngImagePlugin", "--include-module=PIL.BmpImagePlugin",
           "--nofollow-import-to=numpy", "--nofollow-import-to=PIL.ImageQt", "--nofollow-import-to=PIL.ImageTk",
           *(["--include-data-files=" + os.path.join(SRC, "certificados.pem") + "=certificados.pem"] if WIN7 else []),
           "--company-name=Servicio tecnico", "--product-name=" + nombre, "--file-version=" + v4,
           "--product-version=" + v4, "--file-description=" + descripcion,
           "--output-dir=" + BUILD, "--output-filename=" + nombre + ".exe", "--remove-output",
           os.path.join(SRC, codigo)]
    print(f"Compilando {nombre} {ver} con Nuitka (tarda varios minutos)...")
    if subprocess.run(cmd, cwd=SRC).returncode != 0:
        print("FALLA: Nuitka no pudo compilar (ver los mensajes de arriba).")
        return False
    destino = os.path.join(APP_DIR, nombre + ".exe")
    try:
        shutil.copy2(os.path.join(BUILD, nombre + ".exe"), destino)
    except PermissionError:
        # está abierto: Windows deja renombrar un .exe en uso, así que se aparta y se pone el nuevo
        viejo = os.path.join(APP_DIR, nombre + "_viejo.exe")
        try:
            os.remove(viejo)
        except OSError:
            viejo = os.path.join(APP_DIR, f"{nombre}_viejo_{os.getpid()}.exe")
        os.rename(destino, viejo)
        shutil.copy2(os.path.join(BUILD, nombre + ".exe"), destino)
        print(f"{nombre}.exe estaba abierto: la versión anterior quedó como {os.path.basename(viejo)}")
    print("LISTO:", destino)
    return True


if __name__ == "__main__":
    sys.exit(main())
