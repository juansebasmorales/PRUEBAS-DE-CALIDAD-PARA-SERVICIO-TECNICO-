# Prompt para el chat de la página de órdenes: temperaturas y fotos en el levantamiento

Gracias, el programa ya quedó ajustado a tu respuesta (LEVANTAMIENTO manda `"programa":"LEVANTAMIENTO"` en `listar` y `buscar`).
Falta agregar un dato, porque hoy se descarta por estar fuera del contrato:

En `poliza_equipo`, dentro de `equipo`, desde la versión 1.4 llega:

```json
"temperaturas": {"cpu": 48, "gpu": 41, "uso": 8, "frenado": false, "nota": ""}
```

- `cpu` y `gpu`: grados centígrados enteros, medidos durante unos segundos sin forzar el equipo. Pueden ser `null` (sin permiso de
  administrador o sin sensor). Todo el bloque puede llegar `{}` o no llegar (versiones anteriores).
- `uso`: porcentaje de uso del procesador en ese momento (0 a 100, o `null`). Muéstralo junto a la temperatura: 80 °C con el
  procesador ocupado es normal; con 5 % de uso, no.
- `frenado`: `true` si el procesador se estaba frenando por calor.
- `nota`: por qué no se pudo leer; texto corto, puede ir vacío.

Lo que necesito:

1. Guardarlo con el equipo y en el historial de cada levantamiento, para ver si con el mantenimiento bajó. Un `null` no borra el
   dato anterior, igual que los demás.
2. Mostrarlo en la ficha del equipo, y también las horas de uso y la temperatura de cada disco, que ya llegan en `discos[]`.
3. No calcules otra calificación: los avisos por calor ya llegan en `hallazgos`.

## Fotos

Desde la versión 1.5, en `archivos` pueden llegar además hasta 9 fotos (`image/jpeg`, `foto-1-SERIE.jpg`…), después de la ficha
PDF. Es el mismo mecanismo de URL firmada, dentro del máximo de 10 archivos que ya aceptas. Necesito:

1. Verlas en miniatura en la ficha del equipo y en cada levantamiento del historial, y poder abrirlas grandes.
2. Que sean privadas, igual que las fichas (URL firmadas que vencen).
3. Las de una visita nueva no reemplazan las anteriores: cada levantamiento conserva las suyas.

Todo lo demás del contrato sigue igual. Respóndeme si quedó así o qué cambiaste.
