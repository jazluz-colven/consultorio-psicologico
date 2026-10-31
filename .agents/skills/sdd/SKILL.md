---
name: sdd
description: Úsala siempre que trabajes con Spec-Driven Development en este proyecto: constitución, especificaciones, planes, tareas, implementación o validación.
---

# Spec-Driven Development (SDD)

## 1. Principios del flujo

Flujo de trabajo:

Constitución → Spec → Clarificación → Plan → Tareas → Implementación → Validación → Cambio, si procede.

- Respeta `AGENTS.md`, `docs/constitution.md`, las especificaciones aprobadas y los permisos del agente activo.
- No avances a una nueva fase que requiera aprobación sin la autorización explícita del usuario.
- La spec aprobada es la fuente de verdad de los requisitos. No implementes comportamientos que no estén contemplados en ella.
- Si falta una decisión que afecte al alcance, al comportamiento esperado o a los criterios de aceptación, detente y pregunta.
- Si cambian los requisitos, actualiza primero la spec; después, el plan y las tareas; por último, el código y las pruebas que correspondan.
- No confundas una propuesta con una decisión aprobada.
- No declares una fase completada si quedan pendientes verificaciones obligatorias.

## 2. Organización de las especificaciones

Cada especificación reside en su propia carpeta:

`specs/NNN-nombre/`

Archivos esperados:
- `spec.md`: alcance y requisitos.
- `plan.md`: estrategia técnica aprobada.
- `tasks.md`: tareas ejecutables y verificables.

Respeta la estructura existente del repositorio si `AGENTS.md` establece una convención más específica.

## 3. Plantilla de spec (`spec.md`)

```markdown
# Spec NNN — <Nombre>

Estado: borrador | aprobada | implementada

## Contexto y objetivo
## Usuarios
## Historias de usuario
- HU-1. Como <rol>, quiero <acción> para <beneficio>.
## Definiciones
## Requisitos funcionales
## Requisitos no funcionales
## Casos límite
## Fuera de alcance
## Criterios de finalización
## Dudas abiertas
- [NECESITA ACLARACIÓN] <duda>
```

- Omite las secciones que no sean aplicables, excepto las necesarias para comprender y verificar el alcance.
- La spec describe el **qué** y el **por qué**, no la solución técnica.
- No incluyas nombres de archivos, funciones, clases, arquitectura ni detalles de implementación en los requisitos, salvo que sean una restricción explícita del producto.
- Marca como `borrador` toda spec que todavía no haya sido aprobada por el usuario.
- Cambia a `aprobada` únicamente después de recibir aprobación explícita.

## 4. Requisitos funcionales en EARS

Redacta los requisitos en español y con un identificador estable.

Usa la forma que corresponda:

- Evento: `RF-x: CUANDO <evento>, EL SISTEMA DEBE <respuesta observable>.`
- Condición no deseada: `RF-x: SI <condición>, ENTONCES EL SISTEMA DEBE <respuesta observable>.`
- Estado: `RF-x: MIENTRAS <estado>, EL SISTEMA DEBE <comportamiento observable>.`
- Comportamiento permanente: `RF-x: EL SISTEMA DEBE <comportamiento permanente>.`

Reglas:
- Cada requisito debe expresar un comportamiento verificable.
- Evita términos subjetivos como «rápido», «intuitivo» o «bonito» si no están definidos mediante criterios comprobables.
- No mezcles varios comportamientos independientes en un único requisito.
- Incluye condiciones, resultados esperados y restricciones relevantes.
- Los requisitos no funcionales deben incluir una forma de verificación cuando corresponda.
- Mantén la trazabilidad entre historias de usuario, requisitos, tareas y pruebas.

## 5. Plan (`plan.md`)

El plan se crea o actualiza después de aprobar la spec y recibir autorización para planificar.

Debe incluir, según corresponda:

- Enfoque técnico y responsabilidades de los componentes.
- Archivos o módulos que se crearán o modificarán.
- Funciones y lógica de negocio; mantener la lógica separada de la interfaz cuando proceda.
- Algoritmos o pseudocódigo cuando ayuden a aclarar el comportamiento.
- Interfaces, contratos e integración con sistemas externos.
- Decisiones justificadas y alternativas descartadas.
- Estrategia de pruebas adecuada al stack real del proyecto.
- Relación de cada cambio y prueba con los requisitos `RF-x` que cubre.
- Riesgos, migraciones, compatibilidad y tratamiento de errores cuando apliquen.

Para este proyecto Python/Flask, utiliza `pytest` y ejecuta las pruebas con:

`python -m pytest -q`

No introduzcas `node --test` como estrategia de pruebas para código Python. Si una parte concreta del proyecto utiliza otra tecnología, justifica y delimita su estrategia de pruebas.

## 6. Tareas (`tasks.md`)

Formato recomendado:

```markdown
- [ ] **T1. <Descripción concreta>.** RF-x, RF-y
  - Hecho cuando: <comprobación verificable>.
```

- Divide el trabajo en tareas estimadas de 20 a 30 minutos.
- Ordena las tareas por dependencia.
- Cada tarea debe tener un resultado comprobable y requisitos asociados.
- Si se necesitan más de 10 tareas, propone dividir el alcance en entregas o especificaciones más pequeñas antes de continuar.
- No marques una tarea como terminada sin cumplir sus criterios y las validaciones obligatorias.
- No cambies el alcance aprobado solo para facilitar la implementación.

## 7. Implementación

- Implementa una sola tarea aprobada cada vez.
- Antes de modificar código, consulta la spec y el plan aprobados, las tareas, `AGENTS.md`, la constitución y el código relevante.
- Aplica TDD cuando sea apropiado: prueba que falla, implementación mínima y prueba satisfactoria.
- No fuerces TDD en tareas exclusivamente documentales ni en cambios donde no resulte aplicable; justifica cómo se verificará el resultado.
- Ejecuta las pruebas previstas en el plan. Para la suite del proyecto, utiliza `python -m pytest -q`.
- No añadas dependencias, funcionalidades ni cambios de arquitectura fuera del alcance autorizado.
- En cambios visuales, sigue las instrucciones de diseño y QA del proyecto, incluida la validación con Chrome DevTools cuando esté disponible y corresponda.
- Actualiza únicamente las tareas que realmente hayan quedado completadas.
- Detente al terminar la tarea asignada; no continúes automáticamente con la siguiente.

## 8. Validación y cierre

- Comprueba los criterios de aceptación y la trazabilidad de los requisitos.
- Informa de las pruebas ejecutadas y sus resultados reales.
- Distingue entre aprobado, fallido y no verificado; no presentes una comprobación pendiente como satisfactoria.
- Para cambios visuales, valida los estados relevantes, la consola y las vistas de escritorio y móvil cuando corresponda y las herramientas estén disponibles.
- No inventes capturas, resultados de pruebas ni evidencias.
- La revisión técnica no equivale a la aceptación funcional del usuario.
- Si se detecta un incumplimiento, corrige únicamente dentro del alcance aprobado o solicita autorización para modificarlo.

## 9. Memoria y responsabilidades

- Al cerrar cada fase SDD, el coordinador debe evaluar si es necesario actualizar `MEMORY.md` con decisiones, estado y próximos pasos.
- Solo el agente autorizado puede modificar la memoria. Si el agente activo no tiene permiso para hacerlo, debe informar al coordinador en lugar de intentar eludir sus restricciones.
- No guardes secretos, credenciales ni datos personales de pacientes en la memoria.
- Respeta la separación de responsabilidades: el planificador especifica y planifica; el implementador ejecuta tareas autorizadas; el revisor valida; el coordinador gestiona el flujo y las aprobaciones.
- Esta skill no concede permisos adicionales ni reemplaza las reglas de los agentes.
