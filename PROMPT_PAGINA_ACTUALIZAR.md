# Prompt para el chat de la página de órdenes: actualizar equipos ya levantados

Copia todo lo que sigue y pégalo en el chat de la página.

---

Gracias, quedó muy bien. El programa ya está ajustado a tu respuesta en la versión 1.7: manda siempre `memoria`, fotos de máximo 300 KB
(la de discos puede pesar un poco más si el equipo tiene muchos), `huella` vacía en los equipos que no son computadores, y la `fecha`
del reporte es la del último equipo que incluye, no la hora del envío.

Falta una cosa: varios compañeros usan memorias distintas, y al abrir el programa en un equipo que ya levantó otro, el programa no lo
sabe. Necesito una consulta para reconocerlo y completar lo que le falte. El programa ya la llama; mientras no exista, sigue como hoy.

## Foto nueva: `velocidad-SERIE.jpg`

En `archivos` de `poliza_equipo` llega además la prueba de lectura y escritura del SSD, dentro del mismo máximo de 10. Rótulo:
**Lectura y escritura del SSD**. Va después de la de discos.

## Acción nueva: `poliza_buscar`

```json
{"v": 1, "clave": "tp_…", "accion": "poliza_buscar", "programa": "LEVANTAMIENTO",
 "orden_id": "uuid", "serie": "PFDEMO01", "marca": "LENOVO", "huella": "32 letras y números, o vacío"}
```

- Llega `orden_id` **o** `cliente_id`, nunca ambos. Busca el equipo **solo en esa empresa** (la de la orden), con las mismas reglas de
  `poliza_equipo`: serie + marca, y si no trae serie, `huella`.
- Solo lee: no crea, no cambia y no asocia nada.

Si está:

```json
{"ok": true, "equipo": {
  "equipo_id": "uuid", "fecha": "2026-12-28 09:00:00", "tecnico": "Nombre",
  "ficha": {"codigo": "INV-7", "sede": "Principal", "area": "Ventas", "responsable": "Auxiliar", "nombre_red": "PC-01",
            "tipo": "Portátil", "estado_fisico": "Regular", "observaciones": ""},
  "revision": {"pantalla": "Bien", "teclado": "Bien", "mouse": "Bien", "sonido": "Sin revisar", "red": "Bien", "cargador": "Bien"},
  "tiene": ["ficha", "informe", "discos", "temperaturas", "foto"]
}}
```

- `ficha` con los valores que se ven hoy en la página, incluido lo que se haya corregido a mano allí.
- `fecha`, `tecnico` y `revision`: los del último levantamiento.
- `tiene`: qué clases de archivo tiene ya el equipo, sumando sus levantamientos. Es el comienzo del nombre: `ficha`, `informe`,
  `discos`, `velocidad`, `temperaturas`, `teclado`, `sonido`, `foto`.
- Sin URL de archivos, programas ni datos de contacto de la empresa.

Si no está: `{"ok": true, "equipo": null}`, con código 200. Los errores (401, 404, 409, 429) igual que en `poliza_equipo`.

## Reglas al actualizar un equipo

Confírmame que `poliza_equipo` funciona así, o ajústalo:

1. Un campo de `ficha` que llega vacío **no borra** el que ya tenía el equipo.
2. En la ficha del equipo se ve **la última foto de cada clase**, aunque sea de un levantamiento anterior, con su fecha. Si hoy solo
   llegan las temperaturas, la de discos de ayer sigue visible.
3. Actualizar el mismo equipo en la misma orden no lo repite ni sube `levantados`.

## Pruebas que te pido

1. Un equipo levantado por una memoria se encuentra desde otra, con sus datos y su `tiene`.
2. Un equipo de otra empresa del mismo taller, o de otro taller, responde `equipo: null`.
3. Enviar de nuevo ese equipo solo con la foto de temperaturas: queda uno, y conserva la de discos.

Respóndeme qué quedó igual, qué cambiaste y un ejemplo de respuesta, con datos inventados y sin la clave.
