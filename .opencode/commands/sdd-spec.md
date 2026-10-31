---
description: SDD - aclara una idea y redacta una especificación funcional en estado borrador
agent: planificador
---

Usa la skill `sdd`.

NO escribas código ni modifiques archivos de implementación en ningún momento.

## Entrada

El usuario invoca el comando con este formato:

`/sdd-spec 002-nombre Descripción inicial de la idea`

- El primer argumento es el identificador de la carpeta, por ejemplo `002-nombre`.
- El texto restante es la idea inicial.
- La carpeta destino es `specs/<identificador>/`.
- Si falta el identificador o la idea inicial, pregunta al usuario antes de continuar.

## Contexto obligatorio

Antes de entrevistar al usuario, consulta:
- `AGENTS.md`
- `docs/constitution.md`
- `MEMORY.md`
- Las especificaciones relacionadas que existan.

Consulta el código únicamente para comprender el comportamiento actual cuando sea necesario. No lo modifiques.

Si un archivo obligatorio no existe o no puedes leerlo, informa de ello y continúa solo si no compromete la precisión de la especificación.

## Entrevista

1. Haz preguntas de UNA EN UNA.
2. Identifica ambigüedades sobre el objetivo, los usuarios, el comportamiento esperado, los casos límite, los errores y lo que queda fuera del alcance.
3. Formula como máximo 5 preguntas, priorizando las decisiones que afecten al alcance o a los criterios de aceptación.
4. No preguntes de nuevo algo que ya esté claramente definido en el contexto disponible.
5. No inventes decisiones por el usuario. Si persiste una ambigüedad importante, documéntala como `[NECESITA ACLARACIÓN]`.

## Redacción de la spec

Cuando tengas información suficiente, crea o actualiza únicamente:

`specs/<identificador>/spec.md`

Sigue la plantilla de la skill `sdd` y redacta los requisitos funcionales en EARS, en español, con identificadores estables y criterios verificables.

La especificación debe describir el QUÉ y el POR QUÉ. No incluyas stack, arquitectura, nombres de archivos, clases, funciones ni instrucciones de implementación como requisitos funcionales.

Establece `Estado: borrador`. No marques la spec como aprobada sin autorización explícita del usuario.

No crees ni modifiques `plan.md`, `tasks.md`, código, pruebas ni otros archivos.

## Cierre

Presenta un resumen breve del alcance, las dudas abiertas y la ubicación de la spec.

Solicita al usuario que revise y apruebe la especificación o indique los cambios necesarios.

No avances a la planificación hasta recibir aprobación explícita.