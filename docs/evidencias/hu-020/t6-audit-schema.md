# T6 — Esquema: intentos y auditoría (Spec 020)

> Trazabilidad: **Spec 020 → `plan.md §2.2` (pasos 7, 8 y 9) → T6**.
> Cubre: **RF-6, RF-14, RF-15, RF-16, RNF-8**.
> Fecha: 2026-11-20. Rama: `main`. Commit de partida: `8f273b5` (T5).
> Estado: **PASS**.

## Alcance

Esta tarea crea **solo el esquema** de `login_attempts` y `audit_log`, con su
catálogo de acciones/resultados, los índices de consulta y las FK opcionales de
actor. No implementa repositorios, servicios, login, auditoría funcional, CSRF
ni consultas (T7/T12/T14/T21).

- [x] Pasos 7, 8 y 9 añadidos al final de `PG_SCHEMA_STEPS`; pasos 1..6 intactos.
- [x] Sin ORM ni dependencias nuevas.
- [x] Sin cambios en `appointments` ni `automation_events`.
- [x] Doble ejecución idempotente.
- [x] Catálogo exacto de `plan.md §2.2` (10 acciones, 5 resultados).

## DDL aplicado

### Paso 7 — `login_attempts`

```sql
CREATE TABLE IF NOT EXISTS login_attempts (
    id          BIGSERIAL PRIMARY KEY,
    username    TEXT        NOT NULL,
    account_id  BIGINT      REFERENCES users(id),
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    success     BOOLEAN     NOT NULL
);
CREATE INDEX IF NOT EXISTS login_attempts_window_idx
    ON login_attempts (lower(username), attempted_at);
```

### Paso 8 — `audit_log`

```sql
CREATE TABLE IF NOT EXISTS audit_log (
    id               BIGSERIAL PRIMARY KEY,
    occurred_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor_account_id BIGINT      REFERENCES users(id),
    actor_username   TEXT        NOT NULL,
    action           TEXT        NOT NULL,
    result           TEXT        NOT NULL,
    resource_type    TEXT,
    resource_id      TEXT,
    reason           TEXT,
    CONSTRAINT audit_log_action_check CHECK (action IN (
        'login','logout','password_change','account_provisioned',
        'password_reset','agenda_view','appointment_detail',
        'appointment_cancel','appointment_reschedule','access_denied'
    )),
    CONSTRAINT audit_log_result_check CHECK (result IN (
        'success','denied','failure','partial','pending'
    ))
);
CREATE INDEX IF NOT EXISTS audit_log_occurred_idx
    ON audit_log (occurred_at);
CREATE INDEX IF NOT EXISTS audit_log_actor_idx
    ON audit_log (actor_account_id, occurred_at);
CREATE INDEX IF NOT EXISTS audit_log_resource_idx
    ON audit_log (resource_type, resource_id);
```

### Paso 9 — índice de purga (idempotente)

```sql
CREATE INDEX IF NOT EXISTS audit_log_occurred_idx
    ON audit_log (occurred_at);
```

## Catálogos verificados

- Acciones (`audit_log_action_check`): `login`, `logout`, `password_change`,
  `account_provisioned`, `password_reset`, `agenda_view`,
  `appointment_detail`, `appointment_cancel`, `appointment_reschedule`,
  `access_denied`.
- Resultados (`audit_log_result_check`): `success`, `denied`, `failure`,
  `partial`, `pending`.

Nombres reales de restricciones/índices comprobados contra PostgreSQL:

| Objeto | Nombre real |
|---|---|
| PK `login_attempts` | `login_attempts_pkey` |
| FK `login_attempts.account_id → users(id)` | `login_attempts_account_id_fkey` |
| Índice ventana | `login_attempts_window_idx` |
| PK `audit_log` | `audit_log_pkey` |
| FK `audit_log.actor_account_id → users(id)` | `audit_log_actor_account_id_fkey` |
| CHECK acción | `audit_log_action_check` |
| CHECK resultado | `audit_log_result_check` |
| Índice ocurrencia | `audit_log_occurred_idx` |
| Índice actor | `audit_log_actor_idx` |
| Índice recurso | `audit_log_resource_idx` |

## Cobertura

- **TC-020-003** (`test_tc_020_003_double_run_is_idempotent_and_preserves_rows`):
  doble `ensure_schema()` con una cuenta, un intento y una fila de auditoría;
  no falla, conserva las filas, no duplica marcadores y las versiones son
  `[1..9]`.
- **TC-020-004** (`test_tc_020_004_action_catalogue_is_enforced_by_postgres`,
  `test_tc_020_004_result_catalogue_is_enforced_by_postgres`): las 10 acciones
  y los 5 resultados válidos se aceptan; valores fuera del catálogo se rechazan
  con `CheckViolation` en `audit_log_action_check` / `audit_log_result_check`.
- Contrato de catálogo (`test_tc_020_login_attempts_catalog_and_fk`,
  `test_tc_020_audit_log_catalog_and_fk`): columnas, tipos, nulabilidad,
  `DEFAULT now()`, `BIGSERIAL`, FK opcionales (`NULL` aceptado, cuenta
  inexistente rechazada con `ForeignKeyViolation`) y los cuatro índices con sus
  definiciones reales.

Sin mocks de BD, sin `skip` y sin `xfail`.

## Comandos y resultados

`TEST_DATABASE_URL` se definió solo en la sesión de PowerShell a partir del
contenedor local `consultorio-pg-019`; el DSN no se imprime ni se registra.

```powershell
py -3.14 -m pytest -q tests\test_pg_schema.py tests\test_hu_020_schema.py tests\test_hu_020_audit_schema.py
```

Resultado: **15 passed** (13.61 s).

```powershell
py -3.14 -m pytest -q
```

Resultado: **494 passed, 0 failed, 0 skipped** (394.98 s).

Baseline previo: 489 PASS / 0 FAIL / 0 skip. Diferencia: **+5 tests**
(corresponden a los casos nuevos de este archivo).

## Incidencias y desviaciones

- Ninguna desviación funcional ni de alcance.
- `tests/test_pg_schema.py` y `tests/test_hu_020_schema.py` se actualizaron al
  esquema final `[1..9]`; en TC-019-018 el paso aditivo de prueba usa la
  versión **10** y espera `[1..10]`, sin debilitar la cobertura.
- No se modificaron `spec.md`, `plan.md`, `tasks.md` ni `MEMORY.md`.
- No se realizó commit (el bookkeeping y el commit quedan a cargo del
  coordinador).
