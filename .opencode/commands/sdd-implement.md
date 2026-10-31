---
description: SDD - implementa una única tarea aprobada con TDD y trazabilidad de requisitos
agent: implementador
---

Usa la skill `sdd`.

## Entrada

Uso esperado:

`/sdd-implement 002-nombre T3`

- `$1`: identificador de la especificación.
- `$2`: identificador de la única tarea que se implementará.

## Contexto obligatorio

Lee:
- `AGENTS.md`
- `docs/constitution.md`
- `MEMORY.md`
- `specs/$1/spec.md`
- `specs/$1/plan.md`
- `specs/$1/tasks.md`
- El código y las pruebas existentes que sean relevantes.

## Condiciones previas

Antes de modificar archivos, verifica que:

1. La spec tiene `Estado: aprobada`.
2. El plan y las tareas han sido revisados y aprobados por el usuario.
3. La tarea `$2` existe en `specs/$1/tasks.md` y todavía no está completada.
4. Sus dependencias están completadas.
5. La tarea es coherente con la spec y el plan aprobados.

Si falta una aprobación, hay dependencias pendientes o existe una contradicción que impide implementar correctamente, no escribas código. Informa del bloqueo y espera instrucciones.

No apruebes documentos ni cambies el alcance por tu cuenta.

## Procedimiento de implementación

### 1. Delimitar la tarea

- Identifica el resultado esperado, los criterios `Hecho cuando:`, las validaciones y los RF asociados.
- Inspecciona la implementación existente antes de modificarla.
- No incluyas trabajo de otras tareas, aunque parezca conveniente.

### 2. Aplicar TDD cuando corresponda

1. Escribe o adapta las pruebas que verifican el comportamiento esperado.
2. Ejecuta las pruebas pertinentes y comprueba que fallan por la ausencia del comportamiento esperado, no por errores de configuración o defectos ajenos.
3. Implementa el cambio mínimo necesario.
4. Ejecuta las pruebas de nuevo y comprueba que pasan.
5. Refactoriza cuando sea necesario, manteniendo las pruebas en verde.

No fuerces TDD en tareas exclusivamente documentales ni cuando no sea técnicamente aplicable. En esos casos, realiza las comprobaciones adecuadas y explica el motivo.

### 3. Validar el cambio

- Utiliza la estrategia definida en `specs/$1/plan.md`.
- Ejecuta las pruebas pertinentes y la suite del proyecto cuando corresponda:

  `python -m pytest -q`

- Informa de los comandos realmente ejecutados y sus resultados.
- No utilices `node --test` como comando general de pruebas para este proyecto Python.
- Si modificas la interfaz, valida los estados relevantes, la consola del navegador y las vistas de escritorio y móvil mediante Chrome DevTools cuando esté disponible.
- Registra las evidencias visuales en la ubicación establecida por `AGENTS.md`, cuando corresponda.
- No inventes resultados ni declares una validación satisfactoria si no se ha ejecutado.

### 4. Actualizar la tarea

Marca `$2` como completada en `specs/$1/tasks.md` únicamente si:
- Se cumple su criterio `Hecho cuando:`.
- Las validaciones obligatorias han pasado.
- No quedan defectos conocidos que impidan cumplir el alcance de la tarea.

Si las pruebas fallan, la herramienta necesaria no está disponible o una validación obligatoria queda pendiente, no marques la tarea como completada. Informa de su estado real y de los bloqueos.

No modifiques la spec ni el plan aprobados. Si descubres que necesitan cambios, detente y comunica la discrepancia.

## Restricciones

- Implementa exclusivamente `$2`.
- No comiences otra tarea.
- No amplíes el alcance ni añadas dependencias sin autorización.
- No modifiques tareas ajenas a la asignada.
- Respeta las reglas de privacidad y no registres datos personales de pacientes en las evidencias.
- No edites `MEMORY.md` si tus permisos no lo permiten; informa al coordinador para que lo actualice.

## Informe final

Al terminar, presenta:

1. **Tarea:** identificador y descripción.
2. **RF cubiertos:** identificadores y comportamiento implementado.
3. **Archivos modificados:** ruta y propósito.
4. **Pruebas:** comandos ejecutados y resultados reales.
5. **Validación visual:** resultado y ubicación de las evidencias, si aplica.
6. **Estado:** completada, parcial o bloqueada.
7. **Pendientes:** defectos, verificaciones pendientes o discrepancias detectadas.

Después del informe, DETENTE. No empieces la siguiente tarea ni avances automáticamente a otra fase.
