# T7 — Repositorio de cuentas (Spec 020)

> Trazabilidad: **Spec 020 → `plan.md §2.2` (tabla `users`), §3.1/§3.2
> (contraseñas), §13.1 (archivo nuevo) → `tasks.md` T7 → código → tests →
> esta evidencia**.
> Cubre: **RF-2, RF-20, RF-21, CL-6**.
> Fecha: 2026-11-20. Rama: `main`. Commit de partida: `04ed842` (T6).
> Estado: **PASS**.

## 1. Alcance ejecutado

Se crea `consultorio/persistence/access_repository.py` con **solo la parte de
cuentas** de la Spec 020. No incluye sesiones, intentos de login ni auditoría
(T9/T12/T14).

- [x] SQL PostgreSQL parametrizado (`%s`, `INSERT ... RETURNING id`,
      `rowcount`), sin ORM y sin dependencias nuevas.
- [x] Sin mensajes de usuario, sin códigos HTTP y sin lógica de negocio.
- [x] Errores de unicidad/rol de PostgreSQL **sin traducir** (propagados).
- [x] `password_hash` excluido de `repr`/`str` (`field(repr=False)`).
- [x] `Database`/`DatabaseTarget` como último parámetro, con el patrón `_scope`
      de `appointments_repository.py` (`ensure_schema()`, transacción/commit,
      cierre de la instancia temporal).
- [x] No se modificaron `spec.md`, `plan.md`, `tasks.md` ni `MEMORY.md`.

## 2. API implementada

| Función / tipo | Contrato |
|---|---|
| `normalize_username(value)` | `strip()` + `lower()`; canónico para guardar y buscar. |
| `Account` (`@dataclass(frozen=True)`) | `id`, `username`, `role`, `password_hash` (`repr=False`), `must_change_password`, `password_changed_at`, `created_at`, `updated_at`. |
| `get_by_username(username, database)` | Normaliza y busca con `lower(username) = %s`; `None` si no existe. |
| `get_by_id(account_id, database)` | Devuelve la cuenta o `None`. |
| `insert_account(username, role, password_hash, database, *, must_change_password=True)` | Normaliza el usuario, `password_changed_at` queda `NULL`, devuelve la cuenta insertada. |
| `update_password(account_id, password_hash, database, *, must_change_password, password_changed_at)` | Un solo `UPDATE` de hash, marca, instante y `updated_at = now()`; `None` si el id no existe. |
| `mark_password_changed(account_id, password_hash, changed_at, database)` | Reutiliza `update_password` con `must_change_password=False` y `password_changed_at=changed_at`; una sola operación SQL efectiva. |

El recurso de base de datos va al final de cada función, como en el resto de la
capa de persistencia.

## 3. Cobertura de pruebas

Archivo nuevo: `tests/test_hu_020_account_repository.py` (**13 casos**,
PostgreSQL real vía `pg_target` + `Database(pg_target)`, sin mocks, `skip` ni
`xfail`).

| Caso | Verificación |
|---|---|
| `test_insert_account_persists_administrator_and_psychologist` | Alta de `administrator` y `psychologist`: rol correcto, `must_change_password=True`, `password_changed_at is None`, timestamps no nulos y datos persistidos. |
| `test_insert_account_normalizes_spaces_and_case` | `"  PsicoLoga  "` se guarda como `psicologa`. |
| `test_get_by_username_normalizes_case_and_spaces` | `"  ADMIN "` encuentra la cuenta insertada como `"  Admin "`; el username almacenado es `admin`. |
| `test_get_by_username_unknown_returns_none` | Usuario inexistente → `None`. |
| `test_get_by_id_found_and_unknown_returns_none` | `get_by_id` encontrado / no encontrado. |
| `test_get_by_username_normalized_lookup_does_not_duplicate` | Variantes de mayúsculas/espacios resuelven a la misma cuenta; solo hay una fila. |
| `test_duplicate_username_ignoring_case_raises_unique_violation` | `UniqueViolation` de PostgreSQL en `users_username_lower_key` (sin traducir); no se persiste el duplicado. |
| `test_update_password_manual_reset_keeps_must_change` | Restablecimiento: `must_change_password=True`, `password_changed_at=None`, hash nuevo y `updated_at` avanzado. |
| `test_update_password_unknown_id_returns_none` | Id inexistente → `None`, sin filas. |
| `test_mark_password_changed_clears_flag_and_records_instant` | Cambio exitoso: `must_change_password=False`, `password_changed_at` igual al instante UTC recibido, hash nuevo. |
| `test_mark_password_changed_unknown_id_returns_none` | Id inexistente → `None`, sin filas. |
| `test_account_repr_and_str_do_not_expose_password_hash` | `repr`/`str` no contienen el hash ni el nombre del campo. |
| `test_repository_accepts_database_target_directly` | El repositorio acepta `DatabaseTarget` y resuelve el `_scope` (esquema/transacción/cierre). |

No se añadieron pruebas de sesiones, intentos ni auditoría (T9/T12/T14).

## 4. Comandos y resultados reales

Contenedor `consultorio-pg-019` en marcha en `127.0.0.1:55432` y
`TEST_DATABASE_URL` construida **solo en la sesión de shell** a partir del
entorno del contenedor. El DSN y la contraseña local no se imprimen ni se
registran.

### 4.1 Pruebas nuevas

```powershell
py -3.14 -m pytest -q tests\test_hu_020_account_repository.py
```

```text
.............                                                            [100%]
13 passed in 4.83s
```

| Métrica | Valor |
|---|---|
| PASS | **13** |
| FAIL | **0** |
| skip | **0** |
| Código de salida | **0** |

### 4.2 Suite completa

```powershell
py -3.14 -m pytest -q
```

```text
........................................................................ [ 14%]
........................................................................ [ 28%]
........................................................................ [ 42%]
........................................................................ [ 56%]
........................................................................ [ 71%]
........................................................................ [ 85%]
........................................................................ [ 99%]
...                                                                      [100%]
507 passed in 237.54s (0:03:57)
```

| Métrica | Valor |
|---|---|
| PASS | **507** |
| FAIL | **0** |
| skip | **0** |
| Duración | **237.54 s (0:03:57)** |
| Código de salida | **0** |

Baseline previo: **494 PASS / 0 FAIL / 0 skip**. Total actual:
**494 + 13 = 507 PASS**, sin regresiones observadas.

## 5. Criterios de finalización de T7

- [x] Buscar `"  Admin "` encuentra la cuenta `admin`.
- [x] El hash nunca aparece en la representación pública (`repr`/`str`).
- [x] Duplicado por mayúsculas/espacios rechazado por PostgreSQL.
- [x] Restablecimiento y cambio exitoso modelados sin lógica de negocio.
- [x] Sin mensajes de usuario, códigos HTTP ni dependencias nuevas.
- [x] Suite completa en verde.

## 6. Incidencias y desviaciones

- Ninguna desviación funcional ni de alcance.
- No se modificaron `spec.md`, `plan.md`, `tasks.md` ni `MEMORY.md`.
- No se realizó commit (el bookkeeping y el commit quedan a cargo del
  coordinador).
- No se requiere validación visual: la tarea no modifica interfaz.
