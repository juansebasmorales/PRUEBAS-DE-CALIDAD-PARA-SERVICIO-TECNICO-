# Prompt para el chat de la página de órdenes: levantamiento de equipos de empresas con póliza

Copia todo lo que sigue y pégalo en el chat de la página.

---

Vamos a empezar a manejar **empresas con póliza de mantenimiento** y necesito que cada empresa quede en la página con **sus equipos**, levantados **desde una orden** (ya creamos la orden de tipo OD para esto). El levantamiento lo hace un programa nuevo, `LEVANTAMIENTO.exe`, hermano de PRUEBAS: va en la misma memoria USB y usa la misma conexión que ya hicimos (misma URL `…/pagos/taller/api/pruebas`, misma clave `tp_`, `v: 1`, subida por URL firmada y confirmación).

**Antes de programar, revisa cómo está hecha hoy la página** (clientes, equipos, órdenes, permisos y la API de PRUEBAS). Si ya existe una tabla de clientes o de equipos, úsala; no dupliques. Si algo de este contrato no encaja, dímelo antes de inventar otra forma, porque el programa ya está hecho así y habría que ajustar los dos.

Hay **dos formas de agregar equipos y necesito las dos**: por la orden de la visita (lo normal) y directo a la empresa, sin orden.

## Cómo se trabaja

1. En la página, el administrador crea la empresa cliente (o marca un cliente que ya existe) y le pone su póliza. Luego crea **una sola orden OD para la visita**, a nombre de esa empresa.
2. El técnico va a la empresa, conecta la memoria en cada equipo y abre `LEVANTAMIENTO.exe`. El programa detecta solo el hardware, los discos, la batería, Windows, el antivirus, los programas instalados y las licencias.
3. El técnico elige la **orden de la visita** (de la lista o escribiendo el número), o la empresa si no hay orden, y completa lo que el PC no traiga: código de inventario, sede, área, responsable o puesto, estado físico y una revisión rápida.
4. Al guardar, el programa manda el equipo a esa orden: queda **asociado a la orden y guardado en la empresa** de la orden. Si no hay internet, queda en la memoria y se manda después, incluso desde otro PC.
5. Si vuelve a levantar el mismo equipo, **se actualiza**; no se crea otro. En otra visita se usa otra OD: el equipo es el mismo y queda asociado a las dos.

Ojo con las palabras: «empresa» aquí es el **cliente con póliza**, no el taller dueño de la clave `tp_`. La clave sigue diciendo a qué taller pertenece todo, y nunca debe ver ni tocar datos de otro taller.

## Contrato (lo que el programa ya envía)

Todas son `POST` a la misma URL, con `{"v":1,"clave":"tp_…","accion":"…", …}`. Responden `{"ok":true, …}` o `{"ok":false,"motivo":"texto para el técnico"}` con los mismos códigos de hoy (401, 404, 409, 413, 429, 5xx). El programa le muestra `motivo` al técnico tal cual.

### 1. Las órdenes: `listar` y `buscar`, las que ya usa PRUEBAS

El programa usa las mismas dos acciones para elegir la orden. Lo único que se necesita es que **incluyan también las OD abiertas**:

- `listar` con `{"texto":"","solo_pruebas":false,"limite":100}`: que salgan las OD, y que `texto` las encuentre por número o cliente.
- `buscar` con `{"orden":"OD-0012"}` o `{"orden":"12"}`: con el prefijo, solo esa. Si es solo el número y hay una OS y una OD
  iguales, devuelve las dos.
- En cada orden, `orden` va con su prefijo (`"OD-0012"`). Agrega `"tipo_orden":"OD"` (u `"OS"`). Una OD puede venir sin equipo ni
  lista de pruebas: que eso no la saque de la lista ni dañe la respuesta.
- `cliente` puede ser el nombre de la empresa si es empresa; si es persona, solo el primer nombre, como hoy.

Dime cómo quedó hecha la orden OD (prefijo exacto, estados y cómo se relaciona con el cliente) si es distinto de esto.

### 2. `poliza_clientes`: empresas para agregar equipos sin orden

Pide `{"texto":"filtro opcional por nombre o NIT"}` y responde
`{"ok":true,"clientes":[{"id":"uuid","nombre":"Empresa Ejemplo S.A.S.","poliza":{"id":"uuid","nombre":"Póliza anual"}}]}`.
Solo clientes que son empresa y están activos, por nombre, máximo 100. `poliza` puede ser `null`. Sin teléfonos, correos ni direcciones.

### 3. `poliza_equipo`: crear o actualizar un equipo

```json
{
  "orden_id": "uuid", "empresa": "Empresa Ejemplo", "envio_id": "uuid", "pc": "USB taller", "programa": "LEVANTAMIENTO", "version": "1.2",
  "fecha": "2026-12-28 10:30:00", "tecnico": "Nombre",
  "equipo": {
    "marca": "LENOVO", "modelo": "ThinkPad L14", "serie": "PFDEMO01", "huella": "32 letras y números, o vacío",
    "tipo": "Portátil", "nombre_red": "PC-01", "en_dominio": false, "placa": "LENOVO 20X", "bios": "R1ABC",
    "procesador": "Intel Core i5",
    "ram": {"gb": 16, "modulos": 1, "ranuras": 2, "detalle": "16 GB DDR4 3200 MHz - 1 modulo(s)"},
    "video": ["Intel UHD Graphics"],
    "discos": [{"modelo": "SSD X", "gb": 512, "tipo": "SSD", "bus": "NVMe", "unidades": "C:", "salud": "Bueno",
                "vida": 95, "horas": 1200, "temperatura": 40, "motivos": []}],
    "disco_sistema": {"gb": 476, "libre_gb": 200},
    "bateria": {"salud": 90, "diseno_mwh": 45000, "actual_mwh": 40500, "ciclos": "120"},
    "temperaturas": {"cpu": 48, "gpu": 41, "uso": 8, "frenado": false, "nota": ""},
    "windows": {"nombre": "Microsoft Windows 11 Pro 64 bits (build 26200)", "version": "25H2", "compilacion": 26200,
                "edicion": "Professional", "servidor": false, "activado": true, "licencia": "Activado",
                "instalado": "2025-03-01", "ultima_actualizacion": "2026-12-11"},
    "office": {"resultado": "OK", "texto": "Office: activado"},
    "seguridad": {"antivirus": [{"nombre": "Windows Defender", "activo": true}], "tpm": "2.0", "cifrado": "No"},
    "software": {
      "programas": [{"nombre": "AutoCAD 2025", "version": "25.0", "editor": "Autodesk", "fecha": "2025-03-01",
                     "componente": false, "uso": "Diseño", "licencia": "Licencia del fabricante"}],
      "licencias": [{"producto": "Windows, Professional edition", "tipo": "OEM (de fábrica)", "estado": "Activado",
                     "vence_dias": null}],
      "windows_de_fabrica": true, "arranque": ["OneDrive"], "cortafuegos": "Activo", "reinicio_pendiente": false
    },
    "red": {"cable": ["Intel Ethernet"], "wifi": ["Intel Wi-Fi 6"]},
    "monitores": [{"marca": "AOC", "modelo": "27B30H", "serie": "XXXX", "ano": 2023}],
    "impresoras": ["EPSON L3150 Series"], "controladores_error": []
  },
  "ficha": {"codigo": "INV-001", "sede": "Principal", "area": "Contabilidad", "responsable": "Auxiliar contable",
            "nombre_red": "PC-01", "tipo": "Portátil", "estado_fisico": "Bueno", "observaciones": ""},
  "revision": {"pantalla": "Bien", "teclado": "Falla", "mouse": "Bien", "sonido": "Sin revisar", "red": "Bien",
               "cargador": "No tiene"},
  "calificacion": "Requiere atención",
  "hallazgos": [{"nivel": "atencion", "texto": "Teclado: falla", "accion": "Reparar o cambiar: teclado"}],
  "archivos": [{"nombre": "ficha-PFDEMO01.pdf", "tipo": "application/pdf", "tam": 21000},
               {"nombre": "foto-1-PFDEMO01.jpg", "tipo": "image/jpeg", "tam": 300000}]
}
```

- `orden_id` es el `id` que devolvieron `listar` o `buscar`. **La empresa sale de la orden**, no del programa.
- Si el equipo se agrega sin orden, en vez de `orden_id` llega `"cliente_id": "uuid"` (el de `poliza_clientes`). Siempre llega
  **uno de los dos**, nunca ambos. Con `cliente_id` el equipo queda en la empresa sin orden y la respuesta trae `"orden": null`.
- `empresa` es el nombre que el técnico escribió en su memoria: es solo informativo. No crees clientes con ese texto.

Valores fijos:

- `tipo`: Portátil, Escritorio, Todo en uno, Mini PC, Tableta, Servidor, equipos de red y demás (lista completa en `PROMPT_PAGINA_TEMPERATURAS.md`), Otro. Manda el de `ficha`, porque el técnico lo pudo corregir; igual con `nombre_red`.
- `estado_fisico`: Bueno, Regular, Malo.
- `revision`: Sin revisar, Bien, Falla, No tiene.
- `calificacion`: Bueno, Requiere atención, Crítico.
- `hallazgos[].nivel`: critico, atencion, sugerencia.
- `salud` del disco: Bueno, En riesgo, Malo, Sin dato.
- `software.programas`: todo lo instalado, normalmente entre 50 y 300 filas. `componente: true` son librerías y controladores
  (muéstralos aparte o escondidos). `licencia` con texto quiere decir «este programa necesita licencia, hay que confirmarla»; no
  quiere decir que sea ilegal. `fecha` puede venir vacía.
- `software.licencias[].tipo`: OEM (de fábrica), Retail (comprada), Volumen (KMS), Volumen (MAK), Suscripción, Prueba o
  evaluación, u otro texto.
- Con los programas, el envío de un equipo pesa entre 20 y 100 KB. **Acepta hasta 1 MB** en esta acción para que no dé 413.
- Cualquier dato puede llegar vacío, en `null` o en `{}` (por ejemplo `bateria` en un equipo de escritorio): no rechaces el equipo por eso.

Responde:

```json
{"ok": true, "equipo_id": "uuid", "orden": "OD-0012", "resultado": "creado", "subir": {"0": "URL firmada para PUT"}}
```

`resultado` es `creado` o `actualizado`. `subir` funciona igual que en `enviar`: la clave es la posición del archivo.

**Cómo reconocer que es el mismo equipo** (dentro del mismo cliente, el de la orden o el de `cliente_id`, en este orden):

1. Por `serie` + `marca`, sin importar mayúsculas, si trae serie.
2. Si no trae serie, por `huella` (identifica la placa base; sirve para los equipos armados).
3. Si no trae ninguna, por `ficha.codigo`.

Reglas:

- Asocia el equipo a la orden sin repetirlo: una orden OD tiene muchos equipos, y un equipo puede estar en muchas órdenes.
- Si la orden no existe o es de otro taller: 404. Si está cerrada o anulada, o su cliente no es una empresa: 409 con un motivo claro.
- Si la orden es OS (la normal, de un solo equipo): 409 con el motivo «Esta orden no es de levantamiento». Así un número
  equivocado no mete equipos donde no van.
- Guarda qué levantamiento se hizo en cada orden, para que la orden vieja siga mostrando cómo estaba el equipo ese día.
- El mismo `envio_id` repetido **no duplica nada**: responde lo mismo, con URL nuevas para los archivos que falten. El programa reintenta con el mismo `envio_id` si se corta internet.
- Si el código de inventario ya lo tiene **otro** equipo de esa empresa, responde 409 con un motivo claro.
- Si la serie ya está en **otra** empresa del mismo taller, no lo muevas solo: responde 409 y di en cuál está.
- Al actualizar, no borres lo que se haya escrito a mano en la página ni las otras órdenes del equipo. Guarda la fecha de cada levantamiento para ver el historial.
- Este programa solo crea o actualiza equipos, los asocia a la orden y sube su ficha. No puede borrar ni cambiar nada más.

### 4. `poliza_confirmar`: ya se subió la ficha

Pide `{"envio_id":"uuid"}` y responde `{"ok":true,"pendientes":[]}`. En `pendientes` van las posiciones de los archivos que no llegaron; el programa lo vuelve a intentar.

## Lo que necesito ver en la página

0. **Dentro de la orden OD**: la lista de equipos levantados en esa visita, cuántos van, su calificación, sus fichas PDF y un
   enlace a cada equipo de la empresa. Quitar un equipo de la orden no lo borra de la empresa.
1. **Empresas con póliza**: crear y editar empresa (nombre, NIT, contacto, sedes) y su póliza: nombre, fecha de inicio y fin, cuántos equipos cubre, cada cuánto es el mantenimiento y estado (activa, vencida, suspendida).
2. **Equipos de la empresa**: lista con código, tipo, marca y modelo, serie, sede, área, responsable, calificación (verde, naranja, rojo) y fecha del último levantamiento. Con buscador, filtros por sede, área y calificación, y exportar a Excel.
3. **Ficha del equipo**: todos los datos, hallazgos, PDF de la ficha, historial de levantamientos y sus órdenes de servicio. Poder editar la ubicación, dar de baja (sin borrar) y **agregar equipos a mano** desde la empresa o desde la orden OD: PC, impresoras, routers, UPS, lo que sea.
4. **Resumen de la empresa**: total de equipos, cuántos van contra los que cubre la póliza, cuántos hay de cada calificación y la lista de recomendaciones, para armar la cotización. Si se pasan del cupo, avisa pero no bloquees el levantamiento.
5. **Programas y licencias**: en la ficha del equipo, la lista de programas con buscador y sus licencias. En la empresa, una vista
   que agrupe por programa (en cuántos y en cuáles equipos está) y otra con los que necesitan licencia, donde el administrador
   pueda marcar cada una como confirmada, falta o no aplica, y anotar cuándo vence. Eso lo escribe la página: un levantamiento
   nuevo no lo borra. Al volver a levantar, la lista de programas se reemplaza completa y se ve qué se instaló o se quitó.
6. **Crear orden desde el equipo**: que la orden tome cliente, marca, modelo y serie, y quede enlazada a ese equipo. La búsqueda por serie que hace PRUEBAS debe seguir funcionando igual para esas órdenes.
7. Permisos: el técnico ve y levanta; crear empresas, pólizas y dar de baja es del administrador.

## Privacidad

- El programa **no manda** claves de producto (ni completas ni los últimos dígitos), usuarios de Windows, contraseñas, correos, direcciones IP, archivos ni capturas de pantalla (las imágenes de discos, temperaturas y pruebas las dibuja el programa con sus propios datos). No agregues campos para eso.
- `responsable` es opcional; puede ser solo el puesto. Si el PC trae el nombre de quien lo usa, el programa lo propone y el técnico lo revisa antes de guardar. Solo lo ve quien tenga acceso a esa empresa.
- Las fichas PDF van en almacenamiento privado, con URL firmadas que vencen.
- La clave `tp_` no debe quedar en registros ni en mensajes de error.

## Pruebas que te pido antes de darlo por listo

1. Crear un equipo, y volver a enviarlo con otro `envio_id`: debe quedar uno solo, actualizado, y una sola vez en la orden.
   Enviarlo después con otra OD de la misma empresa: sigue siendo uno solo, asociado a las dos órdenes.
   Con `cliente_id` (sin orden) también se crea, y si después llega con una OD, es el mismo equipo.
2. Repetir el mismo `envio_id`: no cambia nada.
3. Dos equipos armados sin serie y con `huella` distinta: quedan dos.
4. Una clave de otro taller no ve ni modifica estas órdenes ni empresas (404). Con una orden OS o una OD cerrada responde 409.
5. Un equipo de escritorio con `bateria: {}` y campos vacíos se guarda bien.
6. Un equipo con 300 programas se guarda bien, y al volver a enviarlo con 299 quedan 299.
7. Las acciones de PRUEBAS (`probar`, `buscar`, `listar`, `enviar`, `confirmar`) siguen funcionando igual.

Cuando termines, respóndeme con un archivo para el chat del programa que diga: qué quedó igual a este contrato, qué cambiaste y por qué, y un ejemplo real de respuesta de cada acción (con datos inventados y sin la clave).
