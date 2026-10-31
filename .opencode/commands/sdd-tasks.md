---
description: SDD - descompone un plan técnico aprobado en tareas pequeñas, verificables y trazables
agent: planificador
---

Usa la skill `sdd`.

## Objetivo

Generar el archivo:

`specs/$1/tasks.md`

A partir de:
- `AGENTS.md`
- `docs/constitution.md`
- `MEMORY.md`
- `specs/$1/spec.md`
- `specs/$1/plan.md`

Consulta el código y las pruebas existentes cuando sea necesario para comprender las dependencias y evitar tareas redundantes.

## Condiciones previas

Antes de generar las tareas, comprueba que:

1. `spec.md` existe y tiene `Estado: aprobada`.
2. `plan.md` existe y contiene una estrategia técnica suficientemente definida.
3. No existen dudas abiertas ni decisiones pendientes que impidan descomponer el trabajo.
4. El plan contempla una estrategia de implementación y validación para todos los requisitos funcionales.
5. Las tareas propuestas respetan la constitución y las convenciones del proyecto.

Si alguna condición no se cumple, NO generes ni modifiques `tasks.md`. Informa de los bloqueos y solicita la aclaración o autorización correspondiente.

No apruebes la spec ni el plan por tu cuenta.

## Reglas de descomposición

- Divide el trabajo en tareas pequeñas, independientes cuando sea posible y con dependencias explícitas.
- Estima entre 20 y 30 minutos por tarea.
- Ordena las tareas según sus dependencias técnicas y funcionales.
- Procura no superar 10 tareas.
- Si el alcance requiere más de 10 tareas, NO generes una lista excesivamente fragmentada: presenta una propuesta para dividir la spec en entregas o especificaciones más pequeñas y espera autorización.
- No combines cambios independientes en una tarea solo para reducir el número de tareas.
- No crees tareas que amplíen el alcance aprobado.
- Incluye tareas de pruebas y validación; no des por cubiertos los requisitos solo porque se haya implementado el código.
- Cada tarea debe poder completarse y verificarse por separado siempre que sea viable.
- No marques ninguna tarea como completada al crear el archivo.

## Formato obligatorio de `tasks.md`

Usa checkboxes y el siguiente formato:

```markdown
# Tareas — Spec NNN: <Nombre>

## T1. <Descripción concreta>
- [ ] **T1. <Descripción>.** RF-1, RF-2
  - Dependencias: ninguna
  - Hecho cuando: <resultado observable y verificable>.
  - Validación: <prueba o comprobación que demuestra el cumplimiento>.

## T2. <Descripción concreta>
- [ ] **T2. <Descripción>.** RF-2
  - Dependencias: T1
  - Hecho cuando: <resultado observable y verificable>.
  - Validación: <prueba o comprobación que demuestra el cumplimiento>.
```

Adapta los identificadores y las dependencias al trabajo real. No dupliques innecesariamente los encabezados de tarea si la lista queda más clara usando solo los elementos de checklist.

Cada tarea debe incluir:
- Un identificador único y estable: `T1`, `T2`, etc.
- Una descripción concreta.
- Los RF cubiertos; si una tarea es transversal, explica su relación con los requisitos o la validación.
- Sus dependencias, o `ninguna`.
- Una línea `Hecho cuando:` con una condición comprobable.
- La validación necesaria para demostrar que se completó.

## Criterios específicos del proyecto

- Utiliza los comandos de prueba definidos en el plan y las convenciones del proyecto. Para la suite Python, la referencia es `python -m pytest -q`.
- Cuando corresponda, separa las tareas de lógica de negocio, persistencia, rutas y presentación de acuerdo con el plan aprobado.
- Para cambios de interfaz, incluye la validación visual y responsive con Chrome DevTools cuando esté disponible.
- Considera los estados de carga, éxito, error y vacío cuando sean pertinentes.
- Incluye las comprobaciones de privacidad, integridad de datos y manejo de errores que exijan los requisitos.
- No inventes archivos, funciones, dependencias ni pruebas que contradigan el plan.

## Trazabilidad obligatoria

Al final de `tasks.md`, añade una matriz que relacione cada RF con una o más tareas y sus validaciones.

Todos los RF de `spec.md` deben quedar cubiertos. Si un requisito no puede asociarse a una tarea verificable, detente y comunica el bloqueo.

## Restricciones

- NO escribas ni modifiques código.
- NO modifiques `spec.md` ni `plan.md`.
- NO inicies la implementación.
- NO marques tareas como completadas.
- Respeta los permisos del agente activo.

## Cierre

Después de generar `tasks.md`, informa:
- Ruta del archivo.
- Número total de tareas y estimación de esfuerzo.
- Cobertura de los RF.
- Dependencias principales.
- Riesgos o bloqueos pendientes.

La generación de tareas no autoriza la implementación. Espera la aprobación explícita del usuario antes de avanzar a la siguiente fase.
