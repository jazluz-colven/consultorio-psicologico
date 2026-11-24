# T12 — Servicio de auditoría y fail-closed (Spec 020)

> Trazabilidad: **Spec 020 (`specs/020_acceso-por-roles/spec.md`: RF-14, RF-15,
> RF-16, RF-22, RNF-7, RNF-8, RNF-9, CL-11, D7, D8 no adoptada) → `plan.md`
> §2.2 (esquema), §8.1–§8.6 (auditoría), §9.3 (config), §11 (retención), §14.3
> (TC-020-029/030/034/043) → `tasks.md` T12 → código → tests → esta evidencia**.
> Fecha: 2026-11-23. Rama: `main`. Commit de partida: `aa4b539` (T11).
> Estado: **ACEPTADA FUNCIONALMENTE** (2026-11-23). Implementada, probada y
> revisada `APROBADO`; incluida en el commit de cierre de T12.

## 1. Alcance ejecutado

Se implementa **exclusivamente** el servicio de auditoría de T12, sin Flask,
HTTP, plantillas, rutas, JavaScript ni pantalla de auditoría:

- [x] `consultorio/services/audit_service.py` nuevo: contrato `AuditEntry`,
      `write`, `write_in_transaction`, `write_best_effort`, `query`,
      `purge_older_than` y el modelo de lectura `AuditRecord`.
- [x] `consultorio/persistence/access_repository.py`: `insert_audit` acepta
      `occurred_at` opcional; nuevos `query_audit` y `delete_audit_before`. SQL
      PostgreSQL (`%s`, sin ORM).
- [x] `tests/test_hu_020_audit_service.py` nuevo: **55 casos** contra
      PostgreSQL real, sin `skip`, `xfail` ni mocks de base de datos.
- [x] `docs/evidencias/hu-020/t12-audit-service.md` (este informe).
- [x] Sin cambios en `config.py`, `session_service.py`, `csrf_service.py`,
      `access_service.py`, `web/`, `templates/` ni `static/`.
- [x] Sin marcar T12 como completada en `tasks.md` (prohibido por la asignación).
- [x] Sin commit, sin push, sin cambios en `spec.md`, `plan.md`, `tasks.md` ni
      `MEMORY.md`.

## 2. API final

Módulo: `consultorio/services/audit_service.py`.

| Elemento | Contrato |
|---|---|
| `AuditEntry` | `@dataclass(frozen=True)`: `action`, `result`, `actor_username`, `actor_account_id: int \| None`, `resource_type: str \| None = None`, `resource_id: str \| None = None`, `reason: str \| None = None`, `occurred_at: datetime \| None = None`. Valida en `__post_init__`. |
| `write(entry, database) -> int` | Una transacción (`transaction_scope`): inserta, confirma y devuelve el id. Cualquier fallo se propaga y hace rollback. |
| `write_in_transaction(connection, entry) -> int` | Inserta en la conexión/transacción recibida; no confirma ni hace rollback. |
| `write_best_effort(entry, database) -> int \| None` | Captura el fallo, emite `WARNING` con acción/actor/reason y **clase** de la excepción, devuelve `None` y no bloquea. Sin `exc_info`. |
| `query(database, *, occurred_from=None, occurred_to=None, actor_username=None, action=None, result=None, limit=200) -> list[AuditRecord]` | Solo lectura; filtros UTC inclusivos, actor, acción y resultado; `occurred_at DESC, id DESC`; `LIMIT` obligatorio (defecto 200, máximo 1000). |
| `purge_older_than(database, *, retention_days=365, now=None) -> int` | Borra solo `audit_log` con `occurred_at < now - retention_days` (comparación estricta); devuelve filas borradas. |
| `AuditRecord` | `@dataclass(frozen=True)` de lectura con `id`, `occurred_at`, actor, acción, resultado, recurso y reason. |

Catálogos cerrados (idénticos a `plan.md §2.2` y a los `CHECK` de PostgreSQL):

- Acciones: `login`, `logout`, `password_change`, `account_provisioned`,
  `password_reset`, `agenda_view`, `appointment_detail`, `appointment_cancel`,
  `appointment_reschedule`, `access_denied`.
- Resultados: `success`, `denied`, `failure`, `partial`, `pending`.
- `reason`: `invalid_credentials`, `blocked`, `csrf_invalid`, `session_expired`,
  `role_denied`, `must_change_password`, `validation_error`, `slot_taken`,
  `not_found`, `audit_unavailable`, `persistence_unavailable`, `create_failed`,
  `manual_reset`, `provisioning`.
- `resource_type`: solo `None` o `"appointment"`.

## 3. Decisiones de contrato e interpretaciones

### 3.1 `occurred_at` y RNF-9

- `None` ⇒ `access_time.now_utc()` en el constructor.
- Aware ⇒ normalizado a UTC con `astimezone(UTC)`.
- Naive ⇒ `ValueError`.
- Un instante conocido con desplazamiento no UTC se almacena y se lee como el
  mismo instante UTC (probado en `test_known_instant_is_stored_and_queried_as_utc`).

### 3.2 Rechazo de «PII conocida» (TC-020-029)

La interpretación aplicada es **contrato cerrado**, no heurísticas sobre el
contenido:

- `AuditEntry` no tiene campos de paciente (nombre, teléfono, correo, motivo de
  consulta ni datos clínicos).
- Al ser un `dataclass` sin `**kwargs`, el constructor generado rechaza
  cualquier campo desconocido con `TypeError` (probado con `patient_name`,
  `phone`, `email` y `clinical_notes`).
- `resource_id` es la referencia interna de la cita, nunca PII.
- Los mensajes de `ValueError` son genéricos y **no repiten el valor rechazado**,
  de modo que un dato sensible mal colocado no se filtra por la excepción.
- No se añaden detectores de nombres o teléfonos: la spec prohíbe PII clínica y
  el contrato la impide por construcción. Esta es la interpretación declarada de
  «rechazo de PII conocida».

### 3.3 `query`

- Rango **inclusivo** en ambos extremos (`occurred_at >= from`,
  `occurred_at <= to`).
- `actor_username` se normaliza con `normalize_username` (trim + lower) para
  comparar con el usuario canónico almacenado.
- `action`/`result` se validan contra el catálogo antes de consultar.
- Orden `occurred_at DESC, id DESC` para que instantes iguales sean
  deterministas.
- `limit` se valida en el servicio (`1..1000`, entero, rechaza `bool`, `None`,
  flotantes y cadenas) y se aplica en SQL con `LIMIT`.
- Devuelve `AuditRecord` (modelo de lectura tipado) y no modifica datos.

### 3.4 `purge_older_than`

- `retention_days` debe ser entero `>= 1` (rechaza `bool`, flotantes, cadenas,
  `None`).
- `now` por defecto `access_time.now_utc()`; un `now` naive se rechaza.
- Corte `now - timedelta(days=retention_days)` con comparación estricta `<`: una
  fila exactamente en el corte se conserva.
- Solo ejecuta `DELETE FROM audit_log`; no toca `users`, `sessions` ni
  `login_attempts` (probado).
- La política de copia previa y el `--dry-run` son de T21; aquí solo se
  implementa y prueba la operación de purga.

### 3.5 Fail-closed / best-effort

- Mutaciones: `write` y `write_in_transaction` **no** silencian el fallo; la
  transacción de negocio puede abortar sin efectos parciales (RF-22, CL-11).
- Lecturas y logout: `write_best_effort` no bloquea, deja `WARNING` y devuelve
  `None` (D8 no adoptada, TC-020-043).
- No se integra todavía con rutas 018, guard, login ni logout: eso es
  T13/T15/T18/T19.

## 4. Matriz RF/TC → prueba

Archivo: `tests/test_hu_020_audit_service.py` — **55 casos**, PostgreSQL real.

| RF / RNF / CL / TC | Casos de prueba | Verificación |
|---|---|---|
| RF-14, RF-16, RNF-8, TC-020-029 | `test_write_persists_all_fields_and_returns_id`, `test_write_defaults_occurred_at_to_now`, `test_audit_entry_is_frozen` | Se persisten cuenta, acción, instante, resultado, recurso y reason; id devuelto; `occurred_at` UTC; dataclass inmutable. |
| RF-14, RF-15, RNF-8 | `test_invalid_entry_is_rejected_without_writing` (21 casos parametrizados) | Acción/resultado/reason fuera de catálogo, actor vacío, `actor_account_id` inválido, `resource_type` inválido, `resource_id` sin tipo o tipo sin id y `occurred_at` naive ⇒ `ValueError` y **cero filas**. |
| RF-16, TC-020-029 | `test_unknown_pii_field_is_rejected_by_constructor` (4 casos) | `patient_name`, `phone`, `email`, `clinical_notes` rechazados por el constructor (`TypeError`). |
| RF-22, CL-11, TC-020-030 | `test_audit_failure_aborts_a_business_effect_without_partial_state`, `test_write_in_transaction_rolls_back_with_the_business_transaction`, `test_write_propagates_forced_failure_without_a_row`, `test_write_propagates_database_error_without_a_row` | Un fallo de auditoría en la misma transacción revierte el efecto de negocio; `write` propaga y no deja fila (fallo forzado y violación real de FK). |
| RF-22, RNF-8 | `test_write_in_transaction_commits_with_the_business_transaction` | La inserción en la transacción del llamante se confirma con ella. |
| RNF-7, TC-020-043 | `test_write_best_effort_swallows_failure_and_warns` | No lanza, devuelve `None`, deja `WARNING` con acción/actor/reason/clase y sin PII del mensaje de excepción. |
| RNF-8, §8.6 | `test_query_filters_and_descending_order`, `test_query_does_not_modify_data`, `test_query_default_limit_is_200_and_max_is_1000`, `test_query_rejects_invalid_limit` (7 casos), `test_query_rejects_naive_bounds_and_unknown_catalogue` | Filtros por rango/actor/acción/resultado, orden descendente, límites 200/1000, rechazo de límites inválidos y de cotas naive/catálogo; no modifica datos. |
| RNF-8, TC-020-034 | `test_purge_deletes_only_rows_older_than_retention`, `test_purge_rejects_invalid_retention_days` (6 casos), `test_purge_rejects_naive_now` | Borra solo lo anterior al corte, conserva el corte exacto y lo reciente, devuelve el conteo, no toca cuentas/sesiones/intentos y valida `retention_days`/`now`. |
| RNF-9 | `test_known_instant_is_stored_and_queried_as_utc` | Instante conocido con offset −05:00 se almacena y consulta como el mismo instante UTC. |
| RNF-7 | `test_no_secret_or_pii_in_logs_or_error_messages` | Ni contraseña, hash, token, CSRF ni PII aparecen en logs ni en mensajes de error. |

## 5. Comandos y resultados reales

Entorno: contenedor `consultorio-pg-019` en marcha en `127.0.0.1:55432`.
`TEST_DATABASE_URL` se construyó **solo en la sesión de shell** a partir del
entorno del contenedor; el DSN y la contraseña no se imprimen ni se registran.
Se retiró `AUTOMATION_WEBHOOK_AUTH_HEADER` antes de ejecutar.

### 5.1 Pruebas T12

```powershell
py -3.14 -m pytest -q tests\test_hu_020_audit_service.py
```

```text
.......................................................                  [100%]
55 passed in 14.98s
```

| Métrica | Valor |
|---|---|
| PASS | **55** |
| FAIL | **0** |
| skip | **0** |
| Duración | **14.98 s** |
| Código de salida | **0** |

### 5.2 Suite completa

```powershell
py -3.14 -m pytest -q
```

```text
........................................................................ [ 10%]
........................................................................ [ 21%]
........................................................................ [ 32%]
........................................................................ [ 43%]
........................................................................ [ 54%]
........................................................................ [ 65%]
........................................................................ [ 76%]
........................................................................ [ 87%]
........................................................................ [ 98%]
.........                                                                [100%]
657 passed in 250.81s (0:04:10)
```

| Métrica | Valor |
|---|---|
| PASS | **657** |
| FAIL | **0** |
| skip | **0** |
| Duración | **250.81 s (0:04:10)** |
| Código de salida | **0** |

Baseline T11: **602 PASS / 0 FAIL / 0 skip**. Total actual:
**602 + 55 = 657 PASS**, sin regresiones.

## 6. Criterios de implementación de T12

- [x] `AuditEntry` frozen con los campos y catálogos aprobados.
- [x] `occurred_at` por defecto UTC; aware normalizado; naive rechazado.
- [x] `actor_username` obligatorio y no vacío; `actor_account_id` `None` o entero positivo.
- [x] `resource_type`/`resource_id` coherentes; sin campos de paciente.
- [x] `write` confirma y devuelve id; propaga cualquier fallo.
- [x] `write_in_transaction` no confirma ni revierte; comparte transacción.
- [x] `write_best_effort` captura, avisa sin PII y no bloquea.
- [x] `query` filtra, ordena, limita (200/1000) y no modifica datos.
- [x] `purge_older_than` borra solo lo anterior al corte y no toca otras tablas.
- [x] SQL en `access_repository`; contrato y validación en el servicio.
- [x] `insert_audit` acepta `occurred_at` opcional sin romper T8.
- [x] Sin Flask, HTTP, plantillas, rutas ni pantalla de auditoría.
- [x] Sin dependencias nuevas, sin secretos y sin PII.

## 7. Incidencias, limitaciones y pendientes

- **Fase RED:** no se registró una ejecución RED separada. El módulo y las
  pruebas se escribieron en la misma sesión y la primera ejecución fue ya en
  verde. Las pruebas de fallo forzado (TC-020-030/043) demuestran que las
  aserciones detectan los comportamientos exigidos; no se declara una fase RED
  no ejecutada.
- **`AuditRecord`:** es un modelo de lectura añadido para tipar el resultado de
  `query`; no amplía el contrato de escritura ni la base de datos.
- **Pendientes de integración (fuera de T12):**
  - **T13/T15/T18:** guard, login, CSRF HTTP, `/acceso`, 401/403, cabeceras y
    protección del blueprint 018.
  - **T19:** auditoría de detalle (best-effort), cancelación (misma transacción)
    y reprogramación (`pending` → `success`/`partial`).
  - **T21:** script de purga con `--dry-run`, copia previa, consulta operativa y
    limpieza oportunista de sesiones e intentos.
  - **T24:** auditoría de `agenda_view` y verificación E2E de RF-11.
- **No se requiere validación visual:** la tarea no modifica interfaz,
  plantillas, estilos ni navegación.

## 8. Confirmaciones de alcance

- **No se realizó commit ni push durante la implementación.** El commit de
  cierre incluye `audit_service.py`, `access_repository.py`, los tests, este
  informe, `tasks.md` y `MEMORY.md`.
- **No se modificaron** `specs/020_acceso-por-roles/spec.md` ni `plan.md`.
- **T12 marcada como COMPLETADA** en `tasks.md` tras la aprobación funcional de
  la usuaria (2026-11-23).
- No se implementaron T13–T28, rutas web, plantillas, JavaScript, cookies,
  pantalla de auditoría, Flask/HTTP ni integración con 018.

## 9. Revisión técnica y aceptación

- Coordinador: T12 **55 passed** en 15.43 s; suite completa **657 passed** en
  252.02 s, 0 FAIL, 0 skip, con PostgreSQL real.
- Revisor: veredicto **APROBADO**, sin hallazgos bloqueantes. Observaciones no
  bloqueantes diferidas:
  1. `actor_username` no se normaliza al almacenar (T13/T14/T19).
  2. `query` no valida `occurred_from <= occurred_to` (mejora opcional).
  3. `actor_username` admite controles/newlines (endurecimiento opcional).
  4. Posible PII en `resource_id` desde llamadores (control en T19).
  5. Purga con un `DELETE` único; el plan menciona «por lotes» (T21 debe
     implementarlo o confirmar la simplificación).
- Aprobación funcional de la usuaria: **2026-11-23**.
