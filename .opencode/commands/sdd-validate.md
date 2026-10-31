---
description: SDD - valida cada requisito de una spec mediante pruebas y Chrome DevTools sin corregir defectos
agent: revisor
---

Usa la skill `sdd`.

## Objetivo

Validar el cumplimiento de la especificación:

`specs/$1/spec.md`

La revisión debe contrastar los requisitos aprobados con la implementación, las pruebas automatizadas y, cuando corresponda, el comportamiento real de la aplicación en el navegador.

## Contexto obligatorio

Consulta:
- `AGENTS.md`
- `docs/constitution.md`
- `MEMORY.md`
- `specs/$1/spec.md`
- `specs/$1/plan.md`
- `specs/$1/tasks.md`
- El código, las pruebas y las evidencias existentes relacionadas con la especificación.

No supongas que una tarea marcada como completada demuestra que el requisito está cumplido. Comprueba la implementación y las evidencias disponibles.

## 1. Validación requisito por requisito

Recorre todos los requisitos funcionales (RF) de `specs/$1/spec.md`, sin omitir ninguno.

Para cada RF, informa de:

- **Requisito:** identificador y comportamiento esperado.
- **Trazabilidad:** tarea, componente o archivo relacionado, cuando pueda determinarse.
- **Pruebas:** pruebas automatizadas que verifican el requisito.
- **Ejecución:** comando utilizado y resultado real.
- **Evidencia adicional:** comprobaciones de integración o navegador, cuando correspondan.
- **Resultado:** `CUMPLE`, `INCUMPLE` o `NO VERIFICABLE`.
- **Justificación:** evidencia concreta que sustenta el resultado.

No inventes pruebas, resultados, archivos, capturas ni relaciones de trazabilidad.

## 2. Pruebas automatizadas

- Sigue la estrategia de pruebas definida en `specs/$1/plan.md`.
- Para el proyecto Python/Flask, utiliza `pytest`.
- Ejecuta las pruebas pertinentes y, cuando corresponda, la suite del proyecto:

  `python -m pytest -q`

- Si una prueba falla, informa de su nombre, el resultado observado y el requisito afectado, cuando pueda establecerse la relación.
- Si no existe una prueba que cubra un requisito, indícalo expresamente.
- No uses `node --test` como comando general de pruebas de este proyecto.
- No modifiques pruebas ni código para conseguir que la validación pase.

## 3. Validación de interfaz con Chrome DevTools

Para los requisitos que impliquen interfaz o comportamiento del navegador:

- Utiliza el MCP de Chrome DevTools si está disponible y tienes acceso a él.
- Abre la aplicación y reproduce los escenarios necesarios para verificar los criterios del requisito.
- Comprueba los estados relevantes de la interfaz, la consola del navegador y los errores de red cuando correspondan.
- Verifica escritorio y móvil. Para móvil, utiliza un viewport de **375 × 812 px** cuando sea compatible con la herramienta.
- Comprueba mensajes de validación, estados de carga, éxito, error y vacío cuando el requisito los contemple.
- Considera las reglas visuales del proyecto, incluida la paleta Serenidad Natural, solo cuando estén relacionadas con los criterios evaluados.
- Registra capturas y evidencias en la ubicación indicada por `AGENTS.md`, si la herramienta lo permite.

Si Chrome DevTools no está disponible, la aplicación no puede iniciarse o no se puede reproducir un escenario, marca el requisito afectado como `NO VERIFICABLE` cuando no exista evidencia suficiente para emitir un resultado.

No declares que una comprobación visual se realizó si no pudiste ejecutarla.

## 4. Criterios de finalización

Comprueba cada criterio de finalización de la spec y relaciona su resultado con las pruebas o evidencias correspondientes.

Revisa también:
- Cobertura de todos los RF.
- Casos límite y errores contemplados por la especificación.
- Requisitos no funcionales verificables.
- Integridad de datos y protección de información cuando correspondan.
- Errores conocidos y regresiones detectadas durante la validación.

No añadas criterios nuevos ni amplíes el alcance aprobado.

## 5. Restricciones

- NO escribas ni modifiques código, pruebas, especificaciones, planes o tareas.
- NO corrijas defectos ni ejecutes acciones que alteren los datos de la aplicación.
- NO marques tareas como completadas.
- Si un escenario puede crear, cancelar o modificar citas reales, utiliza datos de prueba y un entorno seguro autorizado.
- No expongas datos personales de pacientes en capturas ni informes.
- Si necesitas una herramienta o permiso que no tienes, informa de la limitación.

## 6. Veredicto final

Emite uno de estos veredictos:

**VEREDICTO: APROBADO**

Únicamente si todos los requisitos y criterios obligatorios están verificados y cumplen la spec, y no quedan validaciones obligatorias pendientes.

**VEREDICTO: CAMBIOS NECESARIOS**

Si existe al menos un requisito obligatorio incumplido, una prueba obligatoria fallida o una condición obligatoria que no puede verificarse con la evidencia disponible.

En el informe, distingue claramente entre:
- Incumplimientos demostrados.
- Requisitos no verificables.
- Pruebas o herramientas no disponibles.
- Mejoras opcionales que no bloquean el cumplimiento.

Termina con un resumen de los RF cumplidos, incumplidos y no verificables, los criterios de finalización y las evidencias obtenidas.

NO arregles nada. Presenta los resultados y espera instrucciones del usuario.
