---
description: SDD - propone un cambio de requisitos actualizando primero la spec y esperando aprobación
agent: planificador
---

Usa la skill `sdd`.

## Objetivo

Gestionar un nuevo requisito o un cambio de requisito en:

`specs/$1/spec.md`

Texto del cambio solicitado por el usuario:

$ARGUMENTS

## Contexto obligatorio

Antes de proponer cambios, consulta:
- `AGENTS.md`
- `docs/constitution.md`
- `MEMORY.md`
- `specs/$1/spec.md`
- `specs/$1/plan.md`, si existe.
- `specs/$1/tasks.md`, si existe.
- Las partes relevantes del código y las pruebas, solo para identificar posibles impactos, sin modificarlos.

Si la especificación no existe, informa del problema y solicita instrucciones. No crees otra spec automáticamente.

## 1. Analizar el cambio

Determina si la solicitud implica:
- Un requisito funcional nuevo.
- La modificación de un requisito existente.
- La eliminación o sustitución de un comportamiento aprobado.
- Cambios en casos límite, restricciones, criterios de finalización o fuera de alcance.

Identifica los RF relacionados y los posibles conflictos con otros requisitos.

Si la petición es ambigua y no puede traducirse de forma segura a requisitos verificables, haz una pregunta de aclaración antes de editar la spec.

No inventes reglas de negocio ni amplíes la solicitud más allá de lo necesario para expresarla correctamente.

## 2. Actualizar únicamente la spec

Modifica `specs/$1/spec.md` para reflejar el cambio solicitado.

- Redacta los nuevos requisitos o las modificaciones en EARS, en español.
- Conserva identificadores estables de los requisitos existentes siempre que sea posible.
- Añade o actualiza los casos límite y las condiciones de error pertinentes.
- Actualiza los criterios de finalización afectados.
- Actualiza la sección de fuera de alcance cuando sea necesario para aclarar qué no cubre el cambio.
- Comprueba la coherencia con las historias de usuario y los demás requisitos.
- Registra las dudas que continúen abiertas mediante `[NECESITA ACLARACIÓN]`.

No cambies requisitos no relacionados con la solicitud.

### Estado de la spec

- Si la spec está en estado `borrador`, conserva ese estado.
- Si la spec estaba `aprobada` o `implementada`, el cambio invalida la aprobación anterior para el alcance modificado. Establece `Estado: borrador` y explica que se requiere una nueva aprobación.
- No marques la spec como aprobada por tu cuenta.

## 3. Identificar impactos posteriores

Sin modificar otros archivos, indica qué secciones de los siguientes documentos tendrán que revisarse después de aprobar el cambio:

- `plan.md`: archivos o componentes afectados, lógica de negocio, interfaces, persistencia, decisiones técnicas, riesgos y estrategia de pruebas.
- `tasks.md`: tareas nuevas, tareas que deben modificarse o dividirse, dependencias y criterios de validación.
- Código y pruebas: módulos potencialmente afectados, regresiones que deberán verificarse e impacto sobre los RF relacionados.

Distingue los impactos confirmados de los que solo pueden determinarse al revisar el plan técnico.

## 4. Mostrar el diff y solicitar aprobación

Antes de terminar:

1. Muestra el diff de `specs/$1/spec.md` respecto a su contenido anterior.
2. Resume los RF añadidos, modificados o retirados.
3. Enumera las secciones de `plan.md` y `tasks.md` que deberán revisarse.
4. Expón las dudas abiertas y los riesgos detectados.

Si no puedes obtener un diff real, indícalo expresamente y muestra el contenido anterior y el propuesto de forma comparativa, sin afirmar que generaste un diff real.

Solicita aprobación explícita del usuario para aceptar el cambio de requisitos.

## Restricciones

- NO escribas ni modifiques código.
- NO modifiques `plan.md` ni `tasks.md`.
- NO modifiques pruebas, configuración ni otros documentos.
- NO implementes el cambio ni avances a la planificación.
- No apruebes la spec automáticamente.
- Respeta los permisos del agente activo.

Después de mostrar el diff y los impactos, DETENTE y espera la respuesta del usuario.
