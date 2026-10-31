---
description: SDD - consulta la fase, el estado y el siguiente paso de una especificación
agent: coordinador
---

Usa la skill `sdd`.

## Objetivo

Consultar el estado actual de la especificación:

`specs/$1/`

No modifiques ningún archivo.

## Contexto obligatorio

Lee los archivos que existan:
- `AGENTS.md`
- `MEMORY.md`
- `specs/$1/spec.md`
- `specs/$1/plan.md`
- `specs/$1/tasks.md`

Consulta `docs/constitution.md` cuando sea necesario para determinar las condiciones del flujo SDD.

Si la carpeta o algún archivo no existe, indícalo claramente. No inventes estados ni deduzcas que una fase fue aprobada por el simple hecho de que exista su documento.

## 1. Fase actual y estado

Identifica la fase alcanzada en el flujo:

Constitución → Spec → Clarificación → Plan → Tareas → Implementación → Validación → Cambio, si procede.

Indica:
- **Fase actual:** la fase más avanzada que pueda confirmarse con evidencia.
- **Estado de la spec:** el estado declarado en `spec.md`, si existe.
- **Estado del plan:** existente, pendiente, incompleto o pendiente de aprobación, según la evidencia disponible.
- **Estado de las tareas:** existente, pendiente, incompleto o pendiente de aprobación, según corresponda.
- **Bloqueos:** dudas abiertas, aprobaciones pendientes, dependencias sin completar o validaciones obligatorias pendientes.

Distingue los estados documentados de los que no pueden confirmarse.

## 2. Tareas completadas y pendientes

Si existe `tasks.md`, calcula el número de tareas completadas frente al total.

Usa el formato:

`Tareas completadas: X de Y`

Incluye las tareas pendientes y bloqueadas cuando las haya.

No cuentes como completadas las tareas que estén sin marcar o cuyo estado no pueda verificarse. Si no hay tareas, indícalo en lugar de mostrar `0 de 0` como si existiera un plan de tareas.

## 3. Siguiente paso exacto

Recomienda una única acción inmediata, respetando las aprobaciones y dependencias del flujo SDD.

Cuando sea apropiado, indica el comando disponible que corresponde ejecutar, por ejemplo:

- `/sdd-constitution` — proponer los principios de la constitución.
- `/sdd-spec <identificador> <idea inicial>` — iniciar una especificación.
- `/sdd-review-spec <identificador>` — revisar la calidad de una spec.
- `/sdd-plan <identificador>` — generar el plan técnico.
- `/sdd-tasks <identificador>` — generar las tareas.
- `/sdd-implement <identificador> <tarea>` — implementar una única tarea aprobada.
- `/sdd-validate <identificador>` — validar el cumplimiento de la spec.
- `/sdd-change <identificador> <cambio>` — proponer un cambio de requisitos.

Usa únicamente nombres de comandos que existan realmente en la configuración del proyecto. Si el nombre o la disponibilidad no pueden confirmarse, indícalo y no inventes un comando.

Antes de recomendar un comando, verifica sus condiciones previas. Si falta una aprobación o hay un bloqueo, el siguiente paso debe ser resolverlo, no avanzar a la fase siguiente.

Incluye el comando completo con los argumentos que puedan determinarse a partir del contexto. No inventes una descripción de cambio ni una decisión de negocio que el usuario no haya proporcionado.

## Formato de respuesta

Responde de forma breve:

1. **Fase y estado:** resumen y evidencia.
2. **Progreso:** tareas completadas de un total, pendientes y bloqueadas.
3. **Siguiente paso:** acción concreta, motivo y comando correspondiente.
4. **Bloqueos:** solo si existen.

Si no hay evidencia suficiente para determinar la fase o el siguiente paso, explica qué información falta.

## Restricciones

- NO crees, edites ni elimines archivos.
- NO ejecutes tareas de implementación.
- NO apruebes especificaciones, planes o tareas.
- NO afirmes que una prueba se ejecutó si no hay evidencia de ello.
- Respeta las reglas y los permisos del agente activo.

Limítate a informar del estado actual y DETENTE.