---
description: SDD - revisa una especificación como QA independiente sin modificarla ni resolver hallazgos
agent: revisor
---

Usa la skill `sdd`.

## Objetivo

Realizar una revisión independiente de calidad de la especificación:

`specs/$1/spec.md`

## Contexto

Lee la especificación completa y consulta:
- `docs/constitution.md`
- `AGENTS.md`
- Las especificaciones relacionadas, si existen y son relevantes.

No asumas decisiones que no estén documentadas. Si falta un archivo necesario, indícalo.

## Revisión obligatoria

Identifica únicamente problemas demostrables en estas categorías:

1. **Ambigüedades y verificabilidad:** requisitos que admiten varias interpretaciones, carecen de resultados observables o no pueden comprobarse objetivamente.
2. **Contradicciones internas:** requisitos incompatibles entre sí, estados imposibles o criterios de aceptación contradictorios.
3. **Casos límite y errores:** escenarios relevantes que podrían afectar al comportamiento esperado y que no estén cubiertos por los requisitos.
4. **Conflictos con la constitución:** requisitos que contradicen explícitamente principios de `docs/constitution.md`.
5. **Trazabilidad y coherencia:** historias de usuario, requisitos funcionales, requisitos no funcionales y criterios de finalización ausentes, inconexos o inconsistentes.

Comprueba que los requisitos funcionales utilicen EARS cuando corresponda y tengan identificadores estables.

## Restricciones

- NO modifiques ningún archivo.
- NO escribas ni reescribas requisitos.
- NO propongas soluciones ni cambios de redacción.
- NO avances a la planificación ni a la implementación.
- No informes como defectos las preferencias personales ni las mejoras opcionales.
- No inventes hallazgos: cada observación debe estar respaldada por una referencia concreta a la sección o al identificador del requisito.

## Formato de salida

Presenta una lista numerada, agrupada por las cinco categorías anteriores.

Para cada hallazgo indica:
- **Referencia:** sección o identificador del requisito.
- **Hallazgo:** qué problema se detectó.
- **Justificación:** por qué afecta a la claridad, consistencia o verificabilidad.

Si una categoría no presenta problemas, indícalo expresamente.

Si no encuentras problemas demostrables, declara que no se detectaron hallazgos en esta revisión. No afirmes que la spec está aprobada únicamente por ese resultado.

Termina con:

**ESTADO DE REVISIÓN:** HALLAZGOS DETECTADOS

o

**ESTADO DE REVISIÓN:** SIN HALLAZGOS DETECTADOS

No continúes hasta recibir nuevas instrucciones del usuario.
