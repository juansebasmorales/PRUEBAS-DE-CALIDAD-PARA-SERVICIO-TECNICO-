# PRUEBAS v24.6 — recorrido de diagnóstico con evidencia automática

`PRUEBAS.exe` guía al técnico por todas las pruebas de un equipo, **detecta sola** todo lo que se puede detectar
y **toma una foto de la pantalla** como evidencia de cada prueba. Al terminar deja el checklist en HTML con las
fotos, el informe de batería y el de hardware, todo en `Informes\<orden>\`, y si está conectado a la página de órdenes
de servicio envía solos los resultados, el reporte PDF y las fotos a la orden.

## Descargar el programa listo para usar

La carpeta completa (`PRUEBAS.exe` + herramientas portables de `ProgramData`) está en Google Drive:
**https://drive.google.com/drive/folders/1fejlqjQvjjj25r3wRuCCRbNJX2Ad-c74**

- Para una memoria USB: baja `ACTUALIZAR_USB.bat`, conecta la memoria y dale doble clic. Copia o actualiza solo lo
  que falta o cambió.
- Dentro de la carpeta del programa: `ACTUALIZAR.bat` la deja al día.

Este repositorio tiene **solo el código** (`src\`) y los scripts. Los programas ya compilados y los de terceros que
quedan de reserva no se suben aquí: van en la carpeta de Drive.

> Las versiones anteriores eran un menú `.BAT` (PRUEBAS v10 a v21). `PRUEBAS v21.BAT` queda como referencia.

## Estructura

```
PRUEBAS\
├── PRUEBAS.exe        <- el programa (pide administrador solo)
├── config.json        <- se crea la primera vez (técnico, carpeta de copia, rutas de herramientas)
├── ProgramData\       <- PROPIAS\ (los programas propios) y los de terceros, de reserva (no van en el repositorio)
└── Informes\<orden>\  <- checklist, fotos\, informes de batería y hardware, resultado.json
```

## Programas propios

Las pruebas usan programas hechos en Rust (`src\propias`). Los de otras marcas solo se abren si falta `PROPIAS`.

| Programa | Qué hace | Antes |
|---|---|---|
| `discos.exe` | Estado SMART de todos los discos, lectura y escritura con gráfica (**solo SSD**, 2 a 3 minutos por disco; la gráfica escribe 16 GB como mucho) y revisión de superficie | CrystalDiskInfo, Hard Disk Sentinel, HD Tune |
| `temperaturas.exe` | Procesador, video, discos y placa: ahora, mínima y máxima | HWMonitor |
| `teclado.exe`, `pantalla.exe`, `sonido.exe` (`--mic`) | Teclas, colores, parlantes y micrófono | varios |
| `estres.exe` | Esfuerzo de procesador, RAM, video y memoria de video; comprueba los resultados | Prime95, FurMark, OCCT |
| `informe.exe` | Informe de hardware en HTML | AIDA64 |

- La escritura se mide en un archivo temporal que se borra solo; nunca toca los datos del disco.
- La temperatura del procesador solo se puede leer con un controlador. Se usa **PawnIO** (código abierto, firmado):
  `temperaturas.exe` lo instala en silencio y lo quita al cerrarse. Si el equipo se apaga a la mitad, se quita la
  próxima vez que se abra PRUEBAS. Si el equipo ya lo tenía, no se toca.
- `PawnIO_setup.exe` (2.2.0, https://github.com/namazso/PawnIO.Setup) va en `ProgramData\PROPIAS\controlador`.

## Windows 7 (32 o 64 bits)

`PRUEBAS Windows 7.exe` y `LEVANTAMIENTO Windows 7.exe` son los mismos programas para equipos viejos (Windows 7 SP1, 8 y 10, también de
32 bits). Usan la misma carpeta, `config.json`, `Informes` y `Levantamientos`; sus programas propios están en `ProgramData\PROPIAS32`.
**Esa carpeta no baja con el actualizador**: Google Drive la marca como virus y la bloquea (Windows Defender no encuentra nada). Se
copia a mano a la memoria desde el PC donde se compila.
En Windows 10 y 11 de 64 bits se usan los normales.

- **Temperatura del procesador**: PawnIO es solo de 64 bits. PRUEBAS abre HWMonitor; LEVANTAMIENTO la deja sin dato (sí mide discos y video
  cuando el equipo lo permite).
- **Memoria RAM**: un programa de 32 bits prueba cerca de 1 GB a la vez. La prueba de video necesita una tarjeta con DirectX 11.
- **Cámara**: Windows 7 no trae programa de cámara; se abre el del fabricante.
- La memoria se actualiza desde un PC con Windows 10 u 11: `ACTUALIZAR.bat` no corre en Windows 7.
- Si al abrir dice que falta `api-ms-win-crt-runtime-l1-1-0.dll`, al Windows le falta la actualización KB2999226 de Microsoft.
- Es un programa aparte: su código está en `src_win7`, y lo que se cambie ahí no toca al de 64 bits (`src`). `src_win7\antiguo.py` tiene con WMI las órdenes de PowerShell que el Windows 7 no trae.

## Cómo funciona

1. Al abrir, ya empieza a detectar el hardware y la licencia y a conectar el Wi-Fi (`ProgramData\WIFI.xml`).
2. Escribe el **número de orden** y pulsa **INICIAR** (o Enter). Se minimiza y aparece una **barra flotante**.
3. En segundo plano: informe de batería, informe de hardware, lectura y escritura del SSD y Temperaturas (registra
   las máximas de todo el recorrido).
4. Cada prueba:
   - **Automática** (se resuelve sola y abre la ventana que lo demuestra para la foto): controladores,
     licencia de Windows, salud de discos, lectura y escritura del SSD (N/A si solo hay HDD), Bluetooth, red, Wi-Fi, DVD (N/A si
     no hay), salud de batería.
   - **Se aprueba sola cuando la detecta**: touchpad (prueba propia), cargador, cable de red, Wi-Fi, monitor
     HDMI/VGA.
   - **Manual**: se abre la herramienta y el técnico pulsa **OK / FALLA / N/A** en la barra. Al pulsar se toma la
     foto con la herramienta en pantalla. Con FALLA pide qué falla. **FOTO EXTRA** agrega otra foto.
5. Al terminar queda la tabla de revisión: se puede cambiar cualquier estado, poner comentarios, **repetir una
   prueba** o seguir con las pendientes. El reporte se genera solo y con **GENERAR REPORTE** se vuelve a generar.

Si se cierra a la mitad, al escribir la misma orden dice **cuáles pruebas faltan** y pregunta si continuar solo
con esas (Temperaturas y la prueba del SSD solo se abren si su prueba sigue pendiente). Si ya están todas hechas, lo dice y abre
la revisión sin correr nada.

**PRUEBA SUELTA** (pantalla principal): sin orden ni página. Sale la lista de pruebas, se elige cualquiera y se
pulsa **PROBAR ESTA** (o doble clic); se pueden correr las que se quiera, en cualquier orden. Queda en
`Informes\SUELTA_<fecha>\`.

## Levantamiento de equipos (empresas con póliza)

`LEVANTAMIENTO.exe` va en la misma carpeta y hace el inventario de los equipos de una empresa. Se escribe la empresa y la
orden de la visita (OD), y se abre en cada equipo:
detecta solo el hardware, la salud de discos y batería, las temperaturas, Windows, antivirus, firewall, monitores, impresoras, los programas
instalados y las licencias (solo lee; para la temperatura del
procesador pone el controlador PawnIO unos segundos y lo quita, solo si hay permiso de administrador). El técnico pone código, sede, área, responsable y una revisión rápida, y **GUARDAR EQUIPO**.

- Lo que el PC traiga escrito se llena solo: etiqueta de inventario de la BIOS, descripción de Windows, nombre de quien lo usa y,
  en un dominio, sede y área. El técnico lo revisa. Internet y cargador se marcan solos si están funcionando.
- **Elegir en la página**: una orden o directo a la empresa. El nombre de la empresa se llena solo. Sin internet se escribe el número de la orden y se enlaza al enviar.
  Solo sirven las OD abiertas. Si la página rechaza un equipo se muestra su motivo y no se reenvía solo: se corrige y se pulsa
  **Enviar pendientes**. Todos los equipos de
  la visita quedan en esa orden y en su empresa. Otra visita usa otra orden y no cambia la anterior.
- La empresa, la orden, la sede y el área se recuerdan para el siguiente equipo. Volver a guardar el mismo equipo lo actualiza.
- En `Levantamientos\<Empresa>\` quedan la ficha PDF de cada equipo, el reporte general en PDF y el inventario para Excel.
- `Programas <Empresa>.csv`: un renglón por programa y equipo. Marca los que necesitan licencia, los que ya no tienen soporte
  y los de acceso remoto. **Nunca guarda claves de producto**, solo el tipo y el estado de cada licencia.
- **Evidencia automática**: la foto del estado de los discos, la de lectura y escritura de cada SSD (nunca HDD; corre sola mientras
  se llena la ficha, y si se guarda antes espera a que termine), la de temperaturas y las de teclado y sonido cuando se prueban con
  **Probar**. Las dibuja cada programa propio en un archivo (`--foto`, `--fotos`): nunca se captura la pantalla del equipo.
- **Fotos**: además, hasta 9 del técnico (JPG o PNG): estado físico, etiqueta, pantalla o daños. Se reducen y se les quita la
  ubicación. Todas van dentro de la ficha PDF; a la página suben también sueltas las que quepan.
- A la página sube cada equipo con su ficha, el informe completo de hardware y sus fotos (máximo 10 archivos), y después el
  reporte general de la orden con las tablas de Excel (`poliza_reporte`). Si la página no lo recibe, queda pendiente.
  Las fotos no pasan de unos 300 KB. **Hay que enviar todo antes de marcar la orden como realizada.**
- Al guardar se envía solo a la página (pide el PIN una vez por apertura). Si no se pudo, dice **SIN ENVIAR** y por qué, y avisa
  otra vez al cerrar.
- **Equipo ya levantado**: lo reconoce por la serie (o por la placa), abre su ficha y dice qué le falta: foto de discos, de
  temperaturas o informe. **ACTUALIZAR EQUIPO** lo sube; no crea otro. Si lo levantó un compañero con otra memoria, se le pregunta
  a la página (`poliza_buscar`) y se llena con lo que él escribió.
- **+ Otro equipo**: router, módem, switch, impresora, UPS, cámara y demás, que no abren el programa. Se escribe marca, modelo y
  serie (o un código de inventario) y se le pueden poner fotos. **Volver a este PC** regresa al detectado.
- Arriba se ve cuántos equipos hay en **esta memoria** y cuántos lleva la orden entre **todas** (lo que dijo la página y a qué
  hora): varios compañeros pueden llenar la misma orden con memorias distintas.
- Califica cada equipo: Bueno, Requiere atención o Crítico, con lo que se recomienda.
- Pide administrador; si la empresa no lo da, sigue, pero discos, temperatura del procesador, cifrado y TPM
  pueden salir sin dato.
- Usa la misma conexión con la página (clave y PIN de `config.json`). El contrato está en `PROMPT_PAGINA_LEVANTAMIENTO.md` (la página lo cumple desde el 28/12/2026);
  sin internet queda pendiente y se manda con **Enviar pendientes**.
- `Levantamientos` nunca se publica en Drive ni en GitHub.

Código: `src\levantamiento.py` (ventana), `src\inventario.py` y `src\programas.py`. Pruebas: `py -m unittest prueba_levantamiento` desde `src`.

## config.json

- `carpeta_copia`: si se llena (p. ej. `C:\\Users\\PC\\OneDrive\\FOTOS EVIDENCIA`), al generar el reporte se copia
  la carpeta de la orden allí.
- `umbral_bateria`: % de salud mínimo para marcar la batería OK (60 por defecto).
- `herramientas`: ruta (relativa a `ProgramData`) y argumentos de cada herramienta.

## Página de órdenes de servicio

En la pantalla principal, **Página de órdenes → Configurar**: pegar la clave `tp_…` (la crea el administrador en
la página: Ajustes → Programa de pruebas de calidad → Crear clave), ponerle un **PIN del taller** (mínimo 6) y el
nombre de la USB, y **Probar conexión**. La clave queda **cifrada con el PIN** en `config.json` (AES-256 + HMAC);
sin el PIN no sirve.

Con la página configurada, **INICIAR** pide el PIN (una vez por sesión) y busca la orden **por la serie del
equipo**. Si la encuentra, se confirma; si no (o con **Elegir otra orden**) sale la **lista de órdenes abiertas**
de la empresa (primero las que están en pruebas) con número, estado, cliente, marca y modelo, serie y fecha de
ingreso, y un buscador por número, nombre, marca, modelo, serie o QR del comprobante. Se elige si son pruebas de
**entrada** o de **salida**. Al terminar el recorrido se envían solos los resultados, el **reporte del checklist
en PDF (sin fotos)**, **todas las fotos** en su prueba (primero las de las fallas; la página acepta 60 archivos por
envío y el programa lee ese límite) y los informes de batería (p12) y hardware (p17) en PDF, con las claves de
producto tapadas. El de hardware lleva solo las secciones de hardware (nada de usuarios, programas, historial ni
red del cliente), una hoja de resumen del equipo, índice con enlaces, marcadores y los datos en columnas. Los PDF los arma el propio programa (no depende de Edge). Un reenvío no repite las fotos que la
página ya tiene (`pagina_subidos.json`), y lo que no se pudo mandar queda anotado en `pagina_registro.txt`. Si no hay internet queda en cola y se
reintenta con el mismo envío (no duplica). En la revisión está el botón **ENVIAR A LA PÁGINA** para mandarlo de
nuevo. Cada envío queda anotado en `Informes\<orden>\pagina_registro.txt`.

Si al iniciar no se escribe el PIN o no se elige la orden, el programa avisa antes de seguir sin la página. Una
orden que quedó sin enlazar muestra en la revisión **ENLAZAR CON LA PÁGINA Y ENVIAR**: pide el PIN, busca la orden
por su número, se elige entrada o salida y se envía.

### Comprobar órdenes (lo que no se envió)

En la pantalla principal, **COMPROBAR ÓRDENES** revisa todas las carpetas de `Informes` y muestra de cada una si ya
está enviada, si quedó sin terminar (sin internet) o si se hizo sin la página. Las hechas sin la página se buscan
por su número (la carpeta `2567` corresponde a `OS-2567`). **ENVIAR TODO LO PENDIENTE** lo manda todo; las que no
aparecen se enlazan a mano, y las de ensayo se pueden **ocultar** (no se borran). La pantalla principal avisa
cuántas órdenes hay sin enviar. Se envía el reporte guardado de cada carpeta, con el hardware del equipo que se
probó, aunque se mande desde otro PC.

Al elegir una orden en la página (p. ej. OS-2567), si ya hay una carpeta con sus pruebas hechas sin la página
(`2567`), el programa ofrece usarla en vez de empezar de cero, y si ya están todas las pruebas, la envía.

## Actualizar (en cada USB o PC)

Doble clic en **`ACTUALIZAR.bat`**. Compara con la carpeta pública de Google Drive y baja **solo los archivos que
cambiaron** (comprueba cada uno con SHA-256). No toca `Informes`, `Levantamientos`, `config.json` ni `WIFI.xml`. Si `PRUEBAS.exe`
está abierto, el anterior queda como `PRUEBAS.exe.viejo`. La primera vez revisa todo (1-2 minutos); después tarda
unos segundos.

### Actualizar una memoria USB desde un PC

Con la memoria conectada, doble clic en **`ACTUALIZAR_USB.bat`** (se puede bajar de la carpeta de Drive y dejar
en el escritorio). Busca las memorias conectadas y la carpeta de PRUEBAS que tengan (en la raíz o un nivel adentro;
si no hay, crea `PRUEBASv2`), y baja de Drive **solo lo que falta o es diferente**, igual que `ACTUALIZAR.bat`. Si
hay varias memorias, pregunta cuál. También se puede arrastrar una carpeta encima del .bat para actualizar esa.

## Compilar y publicar (solo en el PC de desarrollo)

```
py -m pip install nuitka pillow zstandard
py construir_exe.py            (compila también los programas propios: necesita Rust; solo esos: --propias)
py construir_exe.py --win7     (los de Windows 7: ver los requisitos al comienzo de construir_exe.py)
py publicar.py
```

`publicar.py` copia lo que cambió a `Z:\Mi unidad\PRUEBASv2` (Google Drive para escritorio lo sube) y escribe
`version.json`, la lista que usa `ACTUALIZAR.bat`. `py publicar.py --ver` muestra qué se publicaría sin copiar, y
`py publicar.py --sobrantes` lista lo que hay en Drive y no es parte del programa.
