# HU-020 — T19 — Auditoría de las acciones 018

Estado: **IMPLEMENTADA - PASS (2026-12-05); REVISIÓN TÉCNICA APROBADA;
ACEPTADA FUNCIONALMENTE (2026-12-07)**. Implementación y pruebas ejecutadas
contra PostgreSQL real; suite completa en verde. Commit de cierre en `main`;
sin push.

Fecha: 2026-12-05 · Rama: `main` · Autorización: coordinación, solo T19.

## 1. Alcance y límites

- **Solo T19**: auditoría de `appointment_detail`, `appointment_cancel` y
  `appointment_reschedule` sobre las rutas 018 ya protegidas por T18.
- **Detalle (lectura)**: auditoría **best-effort** (`write_best_effort`, D8 no
  adoptada). Un fallo de inserción deja `WARNING` y la página continúa.
- **Cancelación y reprogramación (mutables)**: **fail-closed**. Un fallo de
  auditoría impide confirmar la acción y responde
  `503 ACCESS_OPERATION_FAILED` con `Cache-Control: no-store` y
  `Referrer-Policy: no-referrer`.
- **T20 no tocada**: `CONSULTORIO_ADMIN_TOKEN` sigue existiendo en
  `config.py` y no se retiró ninguna vía de token en esta tarea.
- **Sin cambios de negocio**: se conservan rutas, literales, reglas y estados
  de 010/018. La reprogramación no se rediseña: solo se añade el rastro de
  auditoría alrededor del flujo existente.
- No se modificaron `spec.md` ni `plan.md`.

## 2. Requisitos cubiertos

- **RF-14** — cada acción 018 queda atribuida a la cuenta autenticada de la
  sesión (`actor_username`/`actor_account_id`), nunca a datos del formulario.
- **RF-16** — sin sesión identificable no se ejecuta la acción ni se escribe
  una fila de acción; las denegaciones siguen siendo responsabilidad del guard
  (T13).
- **RF-18** — se conservan los flujos y literales de 018.
- **RF-22** — fail-closed en acciones mutables: cancelación y reprogramación no
  se confirman sin su rastro de auditoría.
- **CL-8** — catálogo cerrado de `action`/`result`/`reason`; no hay texto libre
  ni datos de paciente en la auditoría.
- **CL-11** — un fallo de auditoría en una mutación no produce efectos
  parciales; en reprogramación, si falla el cierre final tras los efectos, la
  fila queda visible como `pending` y la respuesta es `503`.
- **D9** — el detalle es lectura: no se bloquea por auditoría.

Casos: **TC-020-031**, **TC-020-032**, **TC-020-030** y **TC-020-043**.

## 3. Implementación

### 3.1 Contrato y persistencia

- `consultorio/services/audit_service.py`
  - Nueva `update_result(audit_id, *, result, reason, database)`: valida
    `audit_id` entero positivo, `result ∈ {success, partial}` y `reason` en el
    catálogo cerrado (o `None`). Traduce cualquier fallo del UPDATE a
    `AuditUnavailable`. No crea una segunda fila: cierra la existente.
- `consultorio/persistence/access_repository.py`
  - Nueva `update_audit_result(audit_id, result, reason, database)`:
    `UPDATE audit_log SET result = %s, reason = %s WHERE id = %s`; devuelve
    `True` solo si actualizó exactamente una fila.
- `consultorio/persistence/appointments_repository.py`
  - `update_appointment_status_with_pending_event(..., audit_entry=None)`.
    Cuando se recibe `audit_entry`, el `INSERT` de `audit_log` se ejecuta
    **dentro de la misma transacción**, después del `UPDATE` de estado y del
    `INSERT` del evento pendiente. Cualquier fallo revierte los tres cambios.
    El import de `access_repository` y el de `AuditUnavailable` son diferidos
    para no acoplar la capa de persistencia en tiempo de importación.
  - **Solo** la llamada `access_repo.insert_audit(...)` está envuelta: un fallo
    de ese `INSERT` se traduce a `AuditUnavailable` conservando `__cause__`.
    Los fallos del `UPDATE` de estado o del `INSERT` del evento conservan su
    tipo original (por ejemplo `UniqueViolation`), sin ocultarse como
    “auditoría no disponible”.
- `consultorio/services/appointment_service.py`
  - `cancel_appointment(..., audit_entry=None)` reenvía la entrada al
    repositorio sin capturar excepciones: `AuditUnavailable`,
    `PersistenceUnavailable` y cualquier otro error se propagan con su propio
    tipo. Los llamadores 010/017/018 sin `audit_entry` mantienen el
    comportamiento previo.

### 3.2 Rutas (`consultorio/web/admin.py`)

- `_appointment_audit(...)`: actor desde `g.access_session`; recurso
  `resource_type="appointment"` y `resource_id=str(cita_id)`; sin PII.
- `_write_audit_strict(...)`: inserción en su propia transacción; traduce
  fallos a `AuditUnavailable` y conserva `PersistenceUnavailable` para el
  handler global.
- `_render_operation_failed()`: `503` con `ACCESS_OPERATION_FAILED` y las
  cabeceras internas.
- **Detalle**: siempre `write_best_effort`; `success` si la cita existe y
  `failure`/`not_found` si no. La respuesta (`200`/`404`) no depende de la
  auditoría.
- **Cancelación**:
  - cita inexistente → `failure`/`not_found`; ya cancelada →
    `failure`/`validation_error`, sin llamar al servicio;
  - éxito → `success` insertado en la transacción de cancelación;
  - carrera que devuelve `APPOINTMENT_NOT_FOUND`/`ALREADY_CANCELLED` → fila
    `failure` con `not_found`/`validation_error`;
  - fallo de auditoría → `503` sin cancelar.
- **Reprogramación**:
  - tras validar datos y comprobar disponibilidad, y **antes** de cancelar,
    se inserta una única fila `appointment_reschedule`/`pending`;
  - se ejecuta el flujo existente (cancelar y crear);
  - cierre en la misma fila: `success`, o `partial` con `slot_taken`,
    `not_found`, `validation_error`, `create_failed` o
    `persistence_unavailable`;
  - si falla el `pending`, no hay efectos (`503`);
  - si falla el cierre final después de los efectos, la fila queda `pending`
    visible y la respuesta es `503`.

## 4. Archivos

Modificados:

- `consultorio/persistence/access_repository.py`
- `consultorio/persistence/appointments_repository.py`
- `consultorio/services/appointment_service.py`
- `consultorio/services/audit_service.py`
- `consultorio/web/admin.py`
- `tests/test_admin_routes.py` (7 pruebas T19)
- `specs/020_acceso-por-roles/tasks.md` (estado T19)
- `MEMORY.md` (estado y decisiones)

Creados:

- `docs/evidencias/hu-020/t19-auditoria-acciones-018.md`

No se modificaron `spec.md`, `plan.md`, `config.py` ni las plantillas/JS de
018.

## 5. Pruebas y resultados

Entorno: PostgreSQL real del contenedor `consultorio-pg-019`
(`TEST_DATABASE_URL` derivada sin imprimirla). Sin `skip`, `xfail` ni mocks de
base de datos. La mayoría de los fallos se fuerzan con `monkeypatch` sobre los
puntos reales de inserción/cierre; la prueba de fallo no-auditoría usa una
violación `UNIQUE(event_id)` real y no sustituye la persistencia.

Comandos ejecutados con `py -3.14` (PostgreSQL real `consultorio-pg-019`,
`TEST_DATABASE_URL` derivada sin imprimirla, sin `skip`/`xfail`):

| Comando | Resultado |
|---|---|
| `py -3.14 -m pytest -q tests/test_admin_routes.py -k "tc_020_032 or tc_020_030 or tc_020_031 or tc_020_043"` | **7 passed, 13 deselected** |
| `py -3.14 -m pytest -q tests/test_admin_routes.py tests/test_hu_018.py tests/test_cancellation_service.py tests/test_hu_010.py` | **75 passed** |
| `py -3.14 -m pytest -q` (suite completa) | **773 passed, 0 failed, 0 skipped** (353,59 s) |

La suite parte del baseline de T18 (**766 PASS**), suma las 5 pruebas iniciales
de T19 y las 2 pruebas deterministas añadidas para cerrar la brecha de
cobertura (`773 PASS`). No se registró una corrida RED separada: las pruebas se
validaron forzando cada fallo y comprobando el rollback, el `503`, el `WARNING`,
el tipo original del error no-auditoría y la ausencia de datos de paciente.

Evidencia funcional cubierta por las pruebas:

- cancelación correcta: una fila `appointment_cancel/success` y evento
  `appointment.cancelled` (TC-020-031);
- fallo del `INSERT` de auditoría en cancelación: cita `confirmed`, sin evento
  y sin fila de auditoría; `503` (TC-020-031/030);
- fallo del `pending` en reprogramación: sin cancelar, sin crear y sin eventos;
  `503` (TC-020-030);
- reprogramación correcta: la fila `pending` ya existe cuando se invoca la
  cancelación y se cierra a `success` (TC-020-032);
- carrera de slot: una única fila `partial/slot_taken` (TC-020-032);
- fallo de persistencia al crear la cita nueva: cita original `cancelled`, sin
  cita nueva y una única fila `partial/persistence_unavailable`; la excepción
  llega al handler global y responde `503` con `MSG_PERSISTENCE_UNAVAILABLE`
  (no `ACCESS_OPERATION_FAILED`), con las cabeceras internas y sin PII
  (`test_tc_020_032_reprogramacion_parcial_persistencia_indisponible`);
- fallo genérico al crear la cita nueva: cita original `cancelled`, sin cita
  nueva y una única fila `partial/create_failed`; con `TESTING=True` el test
  client propaga el `RuntimeError` tras cerrar la fila, sin PII
  (`test_tc_020_032_reprogramacion_parcial_creacion_fallida`);
- fallo del cierre final: efectos persistidos, fila `pending` visible y `503`
  (TC-020-032);
- detalle: `success`, `failure/not_found` y, con el `INSERT` forzado a fallar,
  la página sigue respondiendo y el `WARNING` solo incluye acción, actor, razón
  y clase de excepción (TC-020-043);
- fallo no-auditoría real (`UNIQUE(event_id)` en el evento pendiente): la
  excepción conserva su tipo (`UniqueViolation`) y **no** se presenta como
  `AuditUnavailable`; la cita queda `confirmed` y no hay fila de auditoría
  (TC-020-031).

## 6. Criterios de aceptación

- [x] El detalle registra `appointment_detail` con actor de sesión y recurso
      `appointment`/id interno.
- [x] Un fallo de auditoría en el detalle no impide abrir la cita y deja
      `WARNING` sin PII.
- [x] La cancelación correcta registra `appointment_cancel/success` en la misma
      transacción que el estado y el evento.
- [x] Un fallo de auditoría en cancelación deja la cita `confirmed`, sin evento
      y sin fila; responde `503`.
- [x] La reprogramación escribe `pending` antes de los efectos y cierra la
      misma fila a `success` o `partial`.
- [x] `slot_taken`, `not_found`, `validation_error`, `create_failed` y
      `persistence_unavailable` se mapean al catálogo cerrado.
- [x] Un fallo del `pending` impide cancelar/crear y responde `503`.
- [x] Un fallo del cierre final deja `pending` visible y responde `503`.
- [x] Las respuestas `503` llevan `ACCESS_OPERATION_FAILED`, `no-store` y
      `no-referrer`.
- [x] No hay datos de paciente, token, CSRF ni hash en las filas ni en los
      `WARNING`.
- [x] Los llamadores 010/017/018 sin `audit_entry` conservan su
      comportamiento.
- [x] Un fallo del `UPDATE` de estado o del evento pendiente conserva su tipo
      original y **no** se etiqueta como `AuditUnavailable`.
- [x] Suite completa en verde sin `skip`/`xfail` ni mocks de PostgreSQL.

## 7. Limitaciones y pendientes

- **Cierre final de reprogramación**: si el UPDATE de cierre falla tras los
  efectos, la operación ya ocurrió y la fila queda `pending`. Es la decisión
  documentada en el plan §8.3 para no ocultar el rastro; la respuesta es `503`.
- **`create_failed` / `persistence_unavailable`**: la brecha de cobertura no
  bloqueante señalada por el revisor queda **cubierta por**
  `test_tc_020_032_reprogramacion_parcial_creacion_fallida` y
  `test_tc_020_032_reprogramacion_parcial_persistencia_indisponible`, que
  ejercitan la ruta HTTP real, el cierre de la fila y la respuesta/propagación
  correspondiente. `create_failed` agrupa cualquier excepción genérica de
  creación (el catálogo no permite más detalle) y `PersistenceUnavailable`
  conserva su razón propia. No se modificó producción para añadir estas
  pruebas.
- **Validación visual**: T19 no modifica interfaz; no se ejecutó navegador/MCP
  ni se declara verificación visual.
- **T20** — `CONSULTORIO_ADMIN_TOKEN` sigue en `config.py`; su retirada no forma
  parte de esta tarea.
- **Fase B (T23–T25)** — la agenda 011/012 sigue bloqueada; RF-7/RF-11
  permanecen sin E2E de agenda.

## 8. Revisión y aceptación

- Revisor inicial: **APROBADO (2026-12-05)**, sin defectos bloqueantes.
  Reejecutó las 5 pruebas T19, la regresión 018/010 (73 PASS) y la suite
  completa (771 PASS) contra PostgreSQL real.
- Seguimiento (2026-12-07): la cobertura no bloqueante de
  `partial/create_failed` y `partial/persistence_unavailable` quedó cerrada
  con dos pruebas deterministas.
- Re-revisión focalizada: **APROBADO (2026-12-07)**, sin defectos bloqueantes.
  Reejecutó 7 pruebas T19, la regresión 018/010 (75 PASS) y la suite completa
  (773 PASS). Confirmó que las pruebas ejercitan las ramas reales, que el
  `503` de persistencia es del handler global y que no se tocó producción.
  Hallazgos no bloqueantes que siguen abiertos por diseño: posible `pending`
  sin cierre si falla la cancelación intermedia; `update_result` traduce
  `PersistenceUnavailable` a `AuditUnavailable`.
- Aceptación funcional: **ACEPTADA (2026-12-07)** por la usuaria.
- Commit de cierre en `main`; **sin push**.
