# T5 — Esquema: cuentas y sesiones (Spec 020)

- **Fecha:** 2026-11-20
- **Rama:** `main`
- **Commit de referencia:** `f68ba82` — `feat(020): T4 configuracion de sesion y reloj UTC`
- **Tarea:** T5 de `specs/020_acceso-por-roles/tasks.md`
- **Cubre:** RF-4, RF-5, RF-21, RNF-2, CL-3, CL-6
- **Pruebas asociadas:** TC-020-003, TC-020-004 (parte de T5), TC-020-005

## 1. Alcance ejecutado

- Ampliado `PG_SCHEMA_STEPS` en `consultorio/persistence/database.py` con los
  pasos **5** (`users`) y **6** (`sessions`) del DDL aprobado en `plan.md §2.2`.
- Los pasos siguen el mecanismo existente: se ejecutan dentro de la transacción
  con `pg_advisory_xact_lock(719019)`, usan `CREATE TABLE/INDEX IF NOT EXISTS` y
  registran su versión en `schema_migrations` con `ON CONFLICT DO NOTHING`.
- No se modificaron los pasos 1..4, ni `appointments` ni `automation_events`.
- No se implementaron repositorios, servicios, rutas, login, CSRF ni auditoría:
  corresponden a T6/T7/T9/T11/T14. No se añadieron dependencias ni ORM.

## 2. DDL aplicado (plan §2.2, pasos 5 y 6)

### Paso 5 — `users`

```sql
CREATE TABLE IF NOT EXISTS users (
    id                   BIGSERIAL PRIMARY KEY,
    username             TEXT        NOT NULL,
    role                 TEXT        NOT NULL,
    password_hash        TEXT        NOT NULL,
    must_change_password BOOLEAN     NOT NULL DEFAULT TRUE,
    password_changed_at  TIMESTAMPTZ,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT users_role_check
        CHECK (role IN ('administrator', 'psychologist'))
);
CREATE UNIQUE INDEX IF NOT EXISTS users_username_lower_key
    ON users (lower(username));
```

### Paso 6 — `sessions`

```sql
CREATE TABLE IF NOT EXISTS sessions (
    id                  BIGSERIAL PRIMARY KEY,
    token_hash          TEXT        NOT NULL UNIQUE,
    account_id          BIGINT      NOT NULL REFERENCES users(id),
    csrf_token          TEXT        NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    absolute_expires_at TIMESTAMPTZ NOT NULL,
    revoked_at          TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS sessions_account_idx
    ON sessions (account_id);
CREATE INDEX IF NOT EXISTS sessions_absolute_expires_idx
    ON sessions (absolute_expires_at);
```

### Nombres reales verificados en PostgreSQL

Comprobados contra `pg_indexes`, `pg_constraint` e `information_schema` en el
esquema aislado de prueba:

| Objeto | Nombre real | Tipo |
|---|---|---|
| PK de `users` | `users_pkey` | índice único `(id)` |
| Único de usuario | `users_username_lower_key` | índice único `lower(username)` |
| CHECK de rol | `users_role_check` | constraint de tabla |
| PK de `sessions` | `sessions_pkey` | índice único `(id)` |
| Único de token | `sessions_token_hash_key` | constraint único `(token_hash)` |
| FK de cuenta | `sessions_account_id_fkey` | `FOREIGN KEY (account_id) REFERENCES users(id)` |
| Índice de cuenta | `sessions_account_idx` | índice `(account_id)` |
| Índice de expiración | `sessions_absolute_expires_idx` | índice `(absolute_expires_at)` |

Versiones registradas en `schema_migrations`: `[1, 2, 3, 4, 5, 6]`.

## 3. Cobertura de pruebas

Archivo nuevo: `tests/test_hu_020_schema.py` (6 casos, PostgreSQL real, esquema
aislado vía `pg_target`, sin mocks ni `skip`/`xfail`).

| Caso | Verificación |
|---|---|
| **TC-020-003** | Doble ejecución de `ensure_schema()` con una cuenta y una sesión existentes: no falla, conserva las filas, no cambia tablas/índices y no duplica marcadores (`[1..6]`). |
| **TC-020-004** (T5) | `administrator` y `psychologist` aceptados; `admin`, `owner`, `Administrator` y cadena vacía rechazados por `users_role_check` (`CheckViolation`), sin persistir filas. |
| **TC-020-005** (usuario) | `Admin` y luego `admin`/`ADMIN`/`aDmIn` rechazados por `users_username_lower_key` (`UniqueViolation`). |
| **TC-020-005** (token/FK) | `token_hash` duplicado rechazado por `sessions_token_hash_key`; `account_id` inexistente rechazado por `sessions_account_id_fkey` (`ForeignKeyViolation`). |
| **Catálogo** | Tablas, columnas/tipos/nulabilidad, defaults, `users_role_check`, FK e índices de cuenta y expiración verificados en los catálogos. |
| **Defaults en inserción** | `must_change_password=TRUE`; `created_at`/`updated_at`/`last_seen_at` no nulos; `revoked_at` nulo; `absolute_expires_at` obligatorio (`NotNullViolation`). |

Se actualizó `tests/test_pg_schema.py` (Spec 019) para el esquema aditivo:

- `EXPECTED_TABLES`: añadidas `users` y `sessions`.
- `EXPECTED_INDEXES`: añadidos los seis objetos de los pasos 5–6.
- `EXPECTED_MIGRATION_VERSIONS`: `[1, 2, 3, 4, 5, 6]`.
- `TC-019-018`: el paso aditivo de prueba usa ahora la versión **7** y la
  expectativa `[1..7]`; se actualizó el comentario a «producción mantiene seis
  pasos». No se debilitaron las comprobaciones de preservación ni de
  idempotencia.
- El número de casos de `test_pg_schema.py` no cambió (4).

## 4. Comandos y resultados reales

Contenedor `consultorio-pg-019` en marcha y `TEST_DATABASE_URL` definida **solo
en la sesión de shell**. El DSN y la contraseña local no se registran en esta
evidencia.

### 4.1 Pruebas de esquema afectadas

```powershell
py -3.14 -m pytest -q tests\test_pg_schema.py tests\test_hu_020_schema.py
```

```text
..........                                                               [100%]
10 passed in 7.20s
EXIT=0
```

| Métrica | Valor |
|---|---|
| PASS | **10** |
| FAIL | **0** |
| skip | **0** |
| Código de salida | **0** |

### 4.2 Suite completa

```powershell
py -3.14 -m pytest -q
```

```text
........................................................................ [ 14%]
........................................................................ [ 29%]
........................................................................ [ 44%]
........................................................................ [ 58%]
........................................................................ [ 73%]
........................................................................ [ 88%]
.........................................................                [100%]
489 passed in 442.73s (0:07:22)
EXIT=0
```

| Métrica | Valor |
|---|---|
| PASS | **489** |
| FAIL | **0** |
| skip | **0** |
| Código de salida | **0** |

Baseline previa: **483 PASS / 0 FAIL / 0 skip**. Total actual:
**483 + 6 = 489 PASS**, sin regresiones observadas.

## 5. Criterios de aceptación de T5

- [x] `users` y `sessions` creadas de forma idempotente (doble ejecución sin
      fallo ni duplicación).
- [x] Rol fuera de `administrator`/`psychologist` rechazado por PostgreSQL.
- [x] Duplicados de usuario ignorando mayúsculas rechazados.
- [x] Duplicados de `token_hash` rechazados.
- [x] FK a `users` rechaza una cuenta inexistente.
- [x] Defaults e índices de cuenta/expiración verificados en catálogos.
- [x] Pasos 1..4 y tablas de 019 intactos.
- [x] Sin dependencias nuevas.

## 6. Nota sobre TC-020-004

Esta tarea cubre únicamente la parte de TC-020-004 relativa a `users.role`. La
parte del `CHECK` de `audit_log` (acción/resultado) se implementará y verificará
en **T6** (pasos 7–9), por lo que TC-020-004 queda completo allí.

## 7. Incidencias y desviaciones

- Ninguna desviación del alcance autorizado.
- No se modificaron `spec.md`, `plan.md`, `tasks.md` ni `MEMORY.md`.
- No se realizó commit.
- No se requiere validación visual: la tarea no modifica interfaz.
