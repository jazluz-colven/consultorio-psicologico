---
description: SDD - genera el plan técnico de una especificación aprobada
agent: planificador
---

Usa la skill `sdd`.

## Objetivo

Generar el plan técnico de la especificación:

`specs/$1/spec.md`

El archivo de salida será:

`specs/$1/plan.md`

## Contexto obligatorio

Antes de planificar, lee:
- `AGENTS.md`
- `docs/constitution.md`
- `MEMORY.md`
- `specs/$1/spec.md`
- El código y las pruebas existentes que sean relevantes para la especificación.

No escribas código ni modifiques archivos de implementación.

## Condiciones previas

Antes de generar el plan, verifica que:

1. La spec existe y tiene `Estado: aprobada`.
2. No contiene dudas abiertas que impidan definir una solución técnica coherente.
3. El alcance y los requisitos son suficientemente claros y verificables.
4. El plan respeta la constitución y las decisiones aprobadas del proyecto.

Si alguna condición no se cumple, NO generes ni modifiques `plan.md`. Informa de los bloqueos y solicita la aclaración o aprobación que corresponda.

No cambies el estado de la spec por tu cuenta.

## Contenido obligatorio de `plan.md`

Incluye las siguientes secciones:

### 1. Objetivo y alcance técnico
Resume cómo se implementará el comportamiento aprobado, sin añadir requisitos nuevos.

### 2. Arquitectura y responsabilidades
Describe los componentes implicados y la separación entre lógica de negocio, rutas/controladores, persistencia y presentación, según corresponda al código existente.

### 3. Archivos que se crean o modifican
Para cada archivo, indica:
- Ruta.
- Si se crea o modifica.
- Responsabilidad del cambio.
- RF que cubre.
- Pruebas relacionadas.

Prioriza la estructura existente del proyecto. No inventes archivos ni dupliques componentes sin justificación.

### 4. Lógica de negocio y algoritmo
Describe las funciones o servicios necesarios, sus entradas, salidas, efectos secundarios y errores esperados.

- Mantén la lógica de negocio separada de la interfaz cuando corresponda.
- Prefiere funciones deterministas y fáciles de probar.
- Cuando la lógica dependa de la fecha actual, inyecta la fecha como parámetro —por ejemplo, `today`— en lugar de consultar directamente el reloj dentro de la lógica.
- No fuerces funciones puras cuando la operación requiera persistencia, integración externa u otros efectos secundarios.
- Incluye pseudocódigo cuando ayude a entender las decisiones o el flujo.

### 5. Interfaz y experiencia de usuario
Cuando haya cambios de interfaz, describe:
- Estados inicial, carga, éxito, error y vacío, según correspondan.
- Validaciones y mensajes visibles en español.
- Comportamiento responsive para escritorio y móvil.
- Integración con el backend mediante los mecanismos existentes.
- Compatibilidad con la paleta Serenidad Natural y las reglas de diseño del proyecto.

Si no hay cambios visuales, indica que esta sección no aplica y justifica por qué.

### 6. Persistencia e integridad de datos
Cuando corresponda, define las operaciones de base de datos, restricciones de integridad, transacciones, concurrencia y tratamiento de errores.

No propongas cambios de esquema ni migraciones sin justificar su necesidad y su relación con los requisitos aprobados.

### 7. Decisiones técnicas
Para cada decisión relevante, indica:
- Decisión propuesta.
- Justificación.
- Alternativa considerada y motivo para descartarla.

Distingue las decisiones derivadas de la constitución de las decisiones que todavía requieran aprobación del usuario.

### 8. Estrategia de pruebas
Define cómo se verificará cada requisito mediante pruebas apropiadas al stack real del proyecto.

- Usa `pytest` para las pruebas Python.
- El comando de referencia para la suite es `python -m pytest -q`.
- Incluye pruebas unitarias, de integración, de rutas, de persistencia o de interfaz cuando sean pertinentes.
- Considera casos límite, errores, privacidad e integridad de datos cuando apliquen.
- Para cambios visuales, contempla la validación con Chrome DevTools, consola del navegador, estados de la interfaz y vistas de escritorio/móvil, si la herramienta está disponible.
- No uses `node --test` como estrategia general de pruebas para este proyecto Python.

### 9. Matriz de trazabilidad
Incluye todos los RF de la spec y relaciona cada uno con:
- Componentes o archivos responsables.
- Estrategia de pruebas.
- Criterio verificable de cumplimiento.

Ningún RF puede quedar sin cobertura planificada. Si algún requisito no tiene una estrategia de implementación o verificación clara, detente y comunica el bloqueo en lugar de inventar una solución.

### 10. Riesgos y dependencias
Registra riesgos técnicos, dependencias externas, compatibilidad y supuestos que puedan afectar la implementación.

No conviertas supuestos no aprobados en decisiones definitivas.

## Restricciones

- NO escribas ni modifiques código.
- NO modifiques `spec.md`, `tasks.md` ni otros archivos del proyecto.
- NO añadas requisitos ni amplíes el alcance aprobado.
- NO generes `tasks.md` automáticamente.
- Respeta las convenciones y los permisos del agente activo.

## Cierre

Una vez generado `plan.md`, informa:
- Ruta del archivo creado o actualizado.
- Decisiones técnicas principales.
- Cobertura de los RF.
- Riesgos o bloqueos pendientes.
- Confirmación de que no se ha escrito código.

El plan debe quedar sujeto a revisión y aprobación explícita del usuario. No inicies la generación de tareas ni la implementación hasta recibir autorización.