# Prompt para el chat de la página de órdenes: evidencia, reportes, equipos de red y cuenta de equipos

Copia todo lo que sigue y pégalo en el chat de la página. Reemplaza al mensaje anterior de temperaturas y fotos: si ya hiciste esa
parte, deja lo que esté igual y agrega lo que falte.

---

Gracias, el programa ya quedó ajustado a tu respuesta. La versión 1.6 de LEVANTAMIENTO manda más cosas y hay cinco puntos que
necesito en la página. Lo que no menciono aquí sigue igual. Si algo no encaja con cómo está hecha, dímelo antes de inventar otra forma.

## 1. Temperaturas del equipo

En `poliza_equipo`, dentro de `equipo`:

```json
"temperaturas": {"cpu": 48, "gpu": 41, "uso": 8, "frenado": false, "nota": ""}
```

- `cpu` y `gpu`: grados centígrados enteros, o `null` si no se pudo leer. El bloque puede llegar `{}` o no llegar.
- `uso`: porcentaje de uso del procesador en ese momento, o `null`. Muéstralo al lado: 80 °C con el procesador ocupado es normal; con
  5 % de uso, no. `frenado`: se estaba frenando por calor. `nota`: por qué no se pudo leer.
- Guárdalo con el equipo y en cada levantamiento del historial. Un `null` no borra el dato anterior. Muestra también las horas de uso
  y la temperatura de cada disco, que ya llegan en `discos[]`. No calcules otra calificación: los avisos ya llegan en `hallazgos`.

## 2. Reportes y fotos de cada equipo

En `archivos` de `poliza_equipo` ahora llegan, en este orden y siempre dentro del máximo de 10:

| Nombre | Tipo | Qué es |
|---|---|---|
| `ficha-SERIE.pdf` | PDF | La ficha del equipo, con todas las fotos por dentro |
| `informe-SERIE.pdf` | PDF | El informe completo de hardware |
| `discos-SERIE.jpg` | JPEG | Estado de los discos |
| `temperaturas-SERIE.jpg` | JPEG | Temperaturas medidas |
| `teclado-SERIE.jpg`, `sonido-SERIE.jpg` | JPEG | Pruebas que hizo el técnico, si las hizo |
| `foto-1-SERIE.jpg`… | JPEG | Fotos que tomó el técnico, las que quepan |

Cualquiera puede faltar, menos la ficha. Necesito:

1. Ver las fotos en miniatura, con su nombre (Discos, Temperaturas, Teclado, Sonido, Foto 1…), y abrirlas grandes; y los dos PDF con un
   botón cada uno. En la ficha del equipo **y dentro de la orden OD, en cada equipo de la lista**.
2. Que cada levantamiento del historial conserve los suyos: los de una visita nueva no reemplazan los anteriores.
3. Que sean privados, con URL firmadas que vencen, igual que las fichas.

## 3. Acción nueva: `poliza_reporte`, el reporte general de la visita

El programa la llama después de enviar equipos, para dejar el reporte general en la orden:

```json
{
  "orden_id": "uuid", "empresa": "Empresa Ejemplo", "envio_id": "uuid", "pc": "USB taller", "memoria": "a1b2c3d4e5f6",
  "programa": "LEVANTAMIENTO", "version": "1.6", "fecha": "2026-12-28 16:30:00", "tecnico": "Nombre", "equipos": 14,
  "archivos": [{"nombre": "Reporte Empresa Ejemplo.pdf", "tipo": "application/pdf", "tam": 40000},
               {"nombre": "Inventario Empresa Ejemplo.csv", "tipo": "text/csv", "tam": 9000},
               {"nombre": "Programas Empresa Ejemplo.csv", "tipo": "text/csv", "tam": 300000}]
}
```

- Llega `orden_id` **o** `cliente_id`, nunca ambos, igual que en `poliza_equipo`, con los mismos permisos y rechazos (404 y 409).
- Responde `{"ok":true,"subir":{"0":"URL firmada","1":"…","2":"…"}}`. Después el programa sube los archivos y llama a
  `poliza_confirmar` con ese `envio_id`, igual que con los equipos.
- **Varios técnicos llenan la misma orden con memorias distintas**, y cada reporte trae solo los equipos de su memoria. Guarda uno por
  orden + `memoria` (identifica cada USB; `pc` y `tecnico` se pueden repetir o venir vacíos): el nuevo reemplaza al anterior de
  esa misma memoria y nunca borra el de otro compañero.
- Muéstralos en la orden OD (o en la empresa, si llegó `cliente_id`), con el técnico, la fecha y cuántos equipos trae.
- Agrega en la orden y en la empresa un botón **Reporte completo** que arme la página con los equipos de **todas** las memorias (PDF y
  Excel): total, cuántos por tipo y por calificación, y la lista con sus hallazgos. Ese es el que se entrega a la empresa.

Mientras no exista esta acción, el programa sube los equipos normalmente y deja el reporte general pendiente.

## 4. Cuenta de equipos entre todas las memorias

El programa muestra cuántos equipos hay en su memoria y cuántos lleva la orden en total. Para eso usa `levantados`, que ya mandas en
`listar` y `buscar`. Necesito:

1. Que `levantados` cuente **equipos distintos** de esa orden, sin importar qué memoria, PC o técnico los mandó. Si dos compañeros
   levantan el mismo equipo, cuenta uno.
2. En `poliza_clientes`, agregar a cada empresa `"equipos": 25` (los activos de esa empresa), para cuando se trabaja sin orden.
3. En la orden OD, ver el total y cuántos lleva cada técnico, contra los que cubre la póliza.

## 5. Más tipos de equipo

En la lista **Tipo de equipo**, tanto al crear un equipo a mano en la página como en lo que acepta la API (`equipo.tipo` y `ficha.tipo`),
necesito estos, con este mismo texto:

- **Computadores:** Portátil, Escritorio, Todo en uno, Mini PC, Tableta, Servidor.
- **Red:** Router, Módem, ONT / fibra óptica, Switch, Punto de acceso WiFi, Repetidor WiFi, Firewall, Controlador de red, Convertidor de
  medios, Antena / radioenlace, Patch panel, Rack / gabinete, Almacenamiento en red (NAS).
- **Energía:** UPS, Regulador / estabilizador, PDU / multitoma.
- **Impresión e imagen:** Impresora, Multifuncional, Impresora térmica / POS, Impresora de etiquetas, Plotter, Escáner, Monitor,
  Televisor, Proyector.
- **Telefonía y seguridad:** Teléfono IP, Planta telefónica, Celular, Cámara de seguridad, Grabador DVR / NVR, Control de acceso, Lector
  de huella.
- **Punto de venta y otros:** Lector de código de barras, Cajón monedero, Datáfono, Terminal POS, Cliente liviano, Videoconferencia,
  Base / docking, Disco externo, Otro.

Muéstralos agrupados así. Si llega un tipo que no esté en la lista, guárdalo con ese texto; no rechaces el equipo ni lo cambies a «Otro».
Los que no son computadores llegan con marca, modelo, serie y ficha, y con el resto vacío (`windows: {}`, `discos: []`): en su ficha
esconde las secciones vacías (Windows, discos, programas).

## Pruebas que te pido

1. Un equipo con los 10 archivos: se ven todos en la orden y en el equipo.
2. Dos memorias (`memoria` distinta, mismo `pc`) en la misma OD: quedan los dos reportes, `levantados` da el total sin repetir y el reporte
   completo trae los equipos de las dos.
3. Un reporte nuevo de la misma memoria reemplaza solo el suyo.
4. Un router sin serie, solo con código de inventario: se crea, y al reenviarlo se actualiza.
5. PRUEBAS sigue funcionando igual.

Respóndeme qué quedó igual, qué cambiaste y un ejemplo de respuesta de `poliza_reporte`, con datos inventados y sin la clave.
