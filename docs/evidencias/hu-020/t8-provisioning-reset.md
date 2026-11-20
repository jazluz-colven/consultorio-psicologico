# T8 — Aprovisionamiento y restablecimiento (Spec 020)

> Trazabilidad: **Spec 020 (`specs/020_acceso-por-roles/spec.md`, RF-2, RF-20,
> RF-21, RNF-7, D13) → `plan.md` §3 (contraseñas), §8 (auditoría),
> §10 (aprovisionamiento/restablecimiento), §13 (archivos) → `tasks.md` T8 →
> código → tests → esta evidencia**.
> Fecha: 2026-11-20. Rama: `main`. Commit de partida: `af7ca84` (T7).
> Estado: **PASS** — revisión técnica **APROBADA** y aprobación funcional de
> la usuaria el 2026-11-20.

## 1. Alcance ejecutado

Se crea `consultorio/services/access_service.py` con las dos operaciones
operativas de la Spec 020, **sin interfaz web, sin rutas Flask y sin scripts**:

- [x] `provision_account`: valida rol exacto del catálogo y política de
      contraseña, hashea con scrypt, marca `must_change_password=TRUE`, inserta
      la cuenta y audita `account_provisioned/success/provisioning` en la misma
      transacción.
- [x] `reset_password`: busca la cuenta, valida la política contra el hash
      anterior (prohíbe repetir la temporal), actualiza el hash, mantiene
      `must_change_password=TRUE` y `password_changed_at=NULL`, revoca **todas**
      las sesiones activas (D13) y audita
      `password_reset/success/manual_reset` en la misma transacción.
- [x] Duplicados controlados por el índice único `lower(username)` sin
      sobrescribir ni auditar.
- [x] Fail-closed: un fallo de la auditoría revierte el alta o el reset y la
      excepción se propaga (RF-22). No se captura el error de `insert_audit`.
- [x] Sin contraseñas ni hashes en logs (RNF-7).
- [x] No se crean cuentas al importar ni al arrancar.
- [x] Sin dependencias nuevas y sin HTTP/Flask/mensajes de usuario.

Se refactoriza `consultorio/persistence/access_repository.py` para añadir los
helpers transaccionales de T8 y reutilizarlos desde las funciones públicas de
T7, **sin cambiar su contrato observable**.

## 2. API final

### 2.1 Repositorio (`consultorio/persistence/access_repository.py`)

| Función | Contrato |
|---|---|
| `transaction_scope(resource)` | Context manager público de escritura sobre `_scope(resource, write=True)`; un commit o rollback completo y cierre de la instancia temporal creada desde `DatabaseTarget`. |
| `insert_account_in_transaction(connection, username, role, password_hash, *, must_change_password=True)` | Normaliza el usuario, inserta en la conexión dada y devuelve la `Account`. Los errores de PostgreSQL no se traducen. |
| `update_password_in_transaction(connection, account_id, password_hash, *, must_change_password, password_changed_at)` | Un `UPDATE` de hash, marca, instante y `updated_at`; devuelve `None` con `rowcount == 0` **sin rollback explícito**. |
| `revoke_all_sessions_in_transaction(connection, account_id)` | `UPDATE sessions SET revoked_at = now()` solo para `revoked_at IS NULL`; devuelve `rowcount`. |
| `insert_audit(connection, *, actor_account_id, actor_username, action, result, reason=None, resource_type=None, resource_id=None)` | `INSERT INTO audit_log (...) RETURNING id`; `occurred_at` usa el valor por defecto `now()`. El catálogo lo valida PostgreSQL, no Python. |
| `insert_account`, `update_password`, `mark_password_changed` | Funciones públicas T7 conservadas; ahora delegan en las variantes `*_in_transaction` dentro de `transaction_scope`. |

### 2.2 Servicio (`consultorio/services/access_service.py`)

| Elemento | Valor / contrato |
|---|---|
| `ROLE_ADMINISTRATOR` | `"administrator"` |
| `ROLE_PSYCHOLOGIST` | `"psychologist"` |
| `ROLES` | `frozenset({"administrator", "psychologist"})` |
| `INVALID_ROLE` | `"invalid_role"` |
| `ACCOUNT_EXISTS` | `"account_exists"` |
| `INVALID_PASSWORD` | `"invalid_password"` |
| `ACCOUNT_NOT_FOUND` | `"account_not_found"` |
| `provision_account(username, role, temporary_password, database)` | `Account` en éxito o uno de los códigos anteriores. |
| `reset_password(username, temporary_password, database)` | `Account` actualizada en éxito o uno de los códigos anteriores. |

`database` acepta `Database` o `DatabaseTarget` y va al final, como en T7.

## 3. Comportamiento verificado

- Normalización con `normalize_username` (`trim` + `lower`) antes de validar,
  insertar, buscar y auditar.
- Alta de `administrator` y `psychologist`: una fila por cuenta, rol exacto,
  `must_change_password=True`, `password_changed_at=None`, hash scrypt
  verificable y distinto de la contraseña.
- Auditoría con el username canónico y `actor_account_id` de la cuenta;
  `resource_type` y `resource_id` quedan `None`.
- Duplicado (incluidas mayúsculas y espacios) devuelve `ACCOUNT_EXISTS`, no
  sobrescribe rol ni hash y no añade una segunda auditoría.
- Rol inválido devuelve `INVALID_ROLE` sin fila ni auditoría
  (**TC-020-004 / CL-6**).
- Contraseña corta o igual al username devuelve `INVALID_PASSWORD` sin fila ni
  auditoría.
- Reset de cuenta inexistente devuelve `ACCOUNT_NOT_FOUND` sin auditoría.
- Reset correcto: hash nuevo verificable, hash anterior inválido,
  `must_change_password=True`, `password_changed_at=None` y auditoría
  `password_reset/success/manual_reset`.
- Reset revoca todas las sesiones activas de la cuenta y ninguna de otra
  cuenta.
- Reset con la misma contraseña o con una que incumple la política devuelve
  `INVALID_PASSWORD`, sin cambios de hash, sesiones ni auditoría.
- Atomicidad: con `access_service.insert_audit` sustituido por una función que
  lanza `RuntimeError`, el alta no deja cuenta y el reset no deja hash ni
  revocación parcial; la excepción se propaga.
- RNF-7: ni las contraseñas ni los hashes aparecen en `caplog` durante alta y
  reset.

## 4. Pruebas

Archivo nuevo: `tests/test_hu_020_access_service.py` (**14 casos**) contra
PostgreSQL real (`pg_target` + `Database`), sin `skip`, `xfail` ni mocks de la
base de datos. Solo se sustituye la función de auditoría en los casos de
fail-closed.

| # | Caso | Verificación |
|---|---|---|
| 1 | `test_provision_account_creates_both_roles_with_mandatory_change` | Alta de ambos roles, hash verificable, marca obligatoria y auditoría completa. |
| 2 | `test_provision_account_normalizes_username_and_audits_canonical_actor` | `"  Admin "` → `admin` también en la auditoría. |
| 3 | `test_provision_account_duplicate_is_rejected_without_overwrite` | `ACCOUNT_EXISTS`, sin sobrescritura ni segunda auditoría. |
| 4 | `test_provision_account_invalid_role_is_rejected` | TC-020-004 / CL-6: rol inválido sin fila ni auditoría. |
| 5 | `test_provision_account_rejects_short_and_username_passwords` | Política de alta. |
| 6 | `test_reset_password_unknown_account_returns_not_found` | Cuenta inexistente sin auditoría. |
| 7 | `test_reset_password_updates_hash_and_audits_success` | Reset completo y auditoría. |
| 8 | `test_reset_password_revokes_all_sessions_of_the_account_only` | Todas las sesiones de la cuenta y ninguna ajena. |
| 9 | `test_reset_password_rejects_previous_password_without_side_effects` | No se repite la temporal; sin cambios ni auditoría. |
| 10 | `test_reset_password_rejects_policy_violation_without_side_effects` | Política de reset. |
| 11a | `test_provision_account_rolls_back_when_audit_fails` | Alta atómica con auditoría caída. |
| 11b | `test_reset_password_rolls_back_when_audit_fails` | Reset atómico con auditoría caída. |
| 12 | `test_service_never_logs_passwords_or_hashes` | RNF-7 en `caplog`. |
| 13 | `test_service_accepts_database_target_directly` | `DatabaseTarget` aceptado en alta y reset. |

También se reejecutaron los 13 tests de T7 para confirmar que el refactor del
repositorio no cambió su contrato observable.

## 5. Comandos y resultados reales

Contenedor `consultorio-pg-019` en marcha en `127.0.0.1:55432`.
`TEST_DATABASE_URL` se construyó **solo en la sesión de shell** a partir del
entorno del contenedor. El DSN y la contraseña local no se imprimen ni se
registran.

### 5.1 Pruebas nuevas

```powershell
py -3.14 -m pytest -q tests\test_hu_020_access_service.py
```

```text
..............                                                           [100%]
14 passed in 8.60s
```

| Métrica | Valor |
|---|---|
| PASS | **14** |
| FAIL | **0** |
| skip | **0** |
| Duración | **8.60 s** |
| Código de salida | **0** |

Reejecución final tras un ajuste de formato del import:

```powershell
py -3.14 -m pytest -q tests\test_hu_020_access_service.py tests\test_hu_020_account_repository.py
```

```text
...........................                                              [100%]
27 passed in 12.31s
```

### 5.2 Regresión del repositorio T7

```powershell
py -3.14 -m pytest -q tests\test_hu_020_account_repository.py
```

```text
.............                                                            [100%]
13 passed in 4.97s
```

### 5.3 Suite completa

```powershell
py -3.14 -m pytest -q
```

```text
........................................................................ [ 13%]
........................................................................ [ 27%]
........................................................................ [ 41%]
........................................................................ [ 55%]
........................................................................ [ 69%]
........................................................................ [ 82%]
........................................................................ [ 96%]
.................                                                        [100%]
521 passed in 239.47s (0:03:59)
```

| Métrica | Valor |
|---|---|
| PASS | **521** |
| FAIL | **0** |
| skip | **0** |
| Duración | **239.47 s (0:03:59)** |
| Código de salida | **0** |

Baseline previo: **507 PASS / 0 FAIL / 0 skip** (T7). Total actual:
**507 + 14 = 521 PASS**, sin regresiones.

## 6. Criterios de finalización de T8

- [x] `provision_account` y `reset_password` implementados sin interfaz web.
- [x] Dos cuentas pueden quedar con un rol cada una.
- [x] El reset deja `must_change_password=TRUE`, `password_changed_at=NULL` y
      sin sesiones activas.
- [x] El reset prohíbe repetir la contraseña temporal anterior.
- [x] Duplicados controlados sin sobrescritura.
- [x] Auditoría de éxito en la misma transacción y fail-closed si falla.
- [x] Sin contraseñas ni hashes en logs.
- [x] TC-020-004 / CL-6 cubierto para el rol inválido.
- [x] Suite completa en verde.

## 7. Incidencias, desviaciones y estado

- **Sin desviaciones funcionales ni de alcance.** No se implementaron T9, T10,
  T12 ni interfaz web; no se crearon scripts operativos ni rutas Flask.
- La primera ejecución del test nuevo detectó un error del **helper de test**
  que insertaba sesiones con `connection()` sin commit; se corrigió el helper
  para usar `database.transaction()`. No fue un defecto del servicio.
- La primera ejecución de la suite completa encontró 2 fallos ajenos a T8 en
  `tests/test_hu_007.py` y `tests/test_hu_008.py`: el shell tenía definida la
  variable externa `AUTOMATION_WEBHOOK_AUTH_HEADER` (secreto operativo, no
  relacionado con esta tarea) y esos tests exigen el valor por defecto vacío.
  Se repitió la suite con esa variable externa sin definir y quedó
  **521 PASS / 0 FAIL / 0 skip**. No se modificó ningún test para ocultar
  defectos.
- **No se realizó commit.** El bookkeeping y el commit quedan a cargo del
  coordinador.
- **No se modificaron `spec.md`, `plan.md`, `tasks.md` ni `MEMORY.md`.**
- No se modificó `tasks.md` para marcar T8 como completada: la decisión es del
  coordinador tras la revisión.
- No se requiere validación visual: la tarea no modifica interfaz, plantillas,
  estilos ni navegación.

## 8. Revisión y aprobación

- `@revisor` emitió **APROBADO** sin hallazgos bloqueantes; reprodujo
  **27 passed** (T8 + T7) y **521 passed** en la suite completa.
- Observaciones no bloqueantes registradas por el revisor: docstring del
  repositorio desactualizado; captura de `UniqueViolation` más amplia que el
  índice de username; el test de reset no parte de
  `must_change_password=FALSE`; concurrencia de resets no cubierta; precisión
  de trazabilidad de TC-020-004 en esta evidencia. Se dejan para una limpieza
  posterior y no afectan al alcance aprobado de T8.
- La usuaria aprobó T8 el 2026-11-20 e indicó continuar con T9.
