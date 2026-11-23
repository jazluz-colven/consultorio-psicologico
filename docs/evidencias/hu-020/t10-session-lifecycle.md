# T10 — Sesiones: rotación, revocación y limpieza (Spec 020)

> Trazabilidad: **Spec 020 (`specs/020_acceso-por-roles/spec.md`: RF-4, RF-20,
> RNF-4, RNF-5, CL-3, CL-12) → `plan.md` §1.2 (responsabilidades), §2.2
> (`sessions`), §4.1–§4.4 (sesión, cierre y limpieza), §11 (retención),
> §14.3 (TC-020-011/012/035) → `tasks.md` T10 → código → tests → esta
> evidencia**.
> Fecha: 2026-11-22. Rama: `main`. Commit de partida: `2b4d1e6` (T9).
> Estado: **PASS** — revisión técnica **APROBADA** (incluidas las correcciones
> H-4/H-8/H-9), aprobación funcional de la usuaria condicionada a ellas y
> correcciones aplicadas. Commit de cierre:
> `feat(020): T10 sesiones ciclo de vida`.

## 1. Alcance ejecutado

Se implementa **exclusivamente** el ciclo de vida de sesión de T10, sin rutas
web, sin Flask/HTTP/cookies, sin CSRF de formularios, sin borrado de cookie y
sin auditoría (T15/T17/T18), y sin modificar `spec.md`, `plan.md`, `tasks.md`
ni `MEMORY.md`:

- [x] `persistence/access_repository.py`: helpers parametrizados
      `rotate_session_in_transaction`, `rotate_session`, `revoke_session`,
      `revoke_account_sessions` y `delete_expired_sessions`; docstring del
      módulo actualizado a T10.
- [x] `services/session_service.py`: `rotate`, `revoke`,
      `revoke_all_for_account` y `delete_expired`, todos con
      `database: DatabaseResource` y reloj inyectable
      `now: datetime | None = None` (por defecto `access_time.now_utc()`);
      docstring del módulo actualizado a T9/T10.
- [x] Rotación atómica en un único `UPDATE ... RETURNING` que invalida el token
      anterior y guarda el nuevo.
- [x] Revocación de una sola sesión y de todas las activas de una cuenta.
- [x] Limpieza de expiradas/revocadas con corte estricto de un día.
- [x] Sin dependencias nuevas; sin secretos en `repr`, logs, tests ni evidencia.
- [x] Contratos T9 (`Session`, `validate`, `touch`, `create`) sin cambios.

## 2. API final

### 2.1 Repositorio (`consultorio/persistence/access_repository.py`)

`database` es el último parámetro posicional y acepta `Database` o
`DatabaseTarget`. Los helpers no contienen reglas de negocio ni mensajes.

| Elemento | Contrato |
|---|---|
| `rotate_session_in_transaction(connection, old_token_hash, new_token_hash, new_csrf_token, *, now)` | `UPDATE sessions SET token_hash, csrf_token, last_seen_at WHERE token_hash = old AND revoked_at IS NULL AND absolute_expires_at > now RETURNING id`; devuelve `Session \| None`. Conserva `id`, `account_id`, `created_at` y `absolute_expires_at`. |
| `rotate_session(old_token_hash, new_token_hash, new_csrf_token, database, *, now)` | Envuelve el helper en `transaction_scope`: un commit o rollback completo. |
| `revoke_session(session_id, revoked_at, database)` | `UPDATE sessions SET revoked_at = %s WHERE id = %s AND revoked_at IS NULL`; `True` solo si `rowcount == 1`. Idempotente. |
| `revoke_account_sessions(account_id, revoked_at, database)` | `UPDATE sessions SET revoked_at = %s WHERE account_id = %s AND revoked_at IS NULL`; devuelve el número de filas actualizadas. |
| `delete_expired_sessions(cutoff, database)` | `DELETE FROM sessions WHERE absolute_expires_at < %s OR (revoked_at IS NOT NULL AND revoked_at < %s)`; devuelve el número de filas borradas. |

Se mantienen sin cambios de contrato `Session`, `insert_session*`,
`find_by_token_hash`, `touch`, `revoke_all_sessions_in_transaction` (T8) y el
resto de helpers de cuentas/auditoría.

### 2.2 Servicio (`consultorio/services/session_service.py`)

| Firma | Contrato |
|---|---|
| `rotate(token: str \| None, database, *, now=None) -> CreatedSession \| None` | Genera token y CSRF nuevos con `secrets.token_urlsafe(32)`, rota en un único `UPDATE` y devuelve `CreatedSession` con el token nuevo. `None`/vacío, desconocido, revocado o expirado en absoluto ⇒ `None` sin efectos. |
| `revoke(session_id: int, database, *, now=None) -> bool` | Revoca solo esa sesión si sigue activa; `True` si cambió una fila; ya revocada o inexistente ⇒ `False` sin efecto. |
| `revoke_all_for_account(account_id: int, database, *, now=None) -> int` | Revoca las sesiones no revocadas de la cuenta; devuelve cuántas actualizó. No toca otras cuentas ni sesiones ya revocadas. |
| `delete_expired(database, *, now=None) -> int` | Borra sesiones con `absolute_expires_at < now - 1 día` o `revoked_at IS NOT NULL AND revoked_at < now - 1 día`; devuelve el número de filas borradas. |

`now` ausente ⇒ `access_time.now_utc()`. El token en claro del resultado sigue
en `CreatedSession.token` con `repr=False`.

## 3. Semántica verificada

### 3.1 Rotación (TC-020-012)

1. `token` `None` o vacío ⇒ `None` sin escritura.
2. Buscar por SHA-256 y aplicar el `UPDATE` condicionado a
   `revoked_at IS NULL AND absolute_expires_at > now`.
3. Sin fila afectada (desconocido, revocado, expirado en el instante exacto) ⇒
   `None`; el token anterior sigue como estaba.
4. Con fila afectada: `token_hash` y `csrf_token` nuevos; `last_seen_at = now`;
   `id`, `account_id`, `created_at` y `absolute_expires_at` intactos.
5. El token anterior deja de validar; el nuevo valida sobre la misma sesión.
6. `repr(CreatedSession)` no expone el token nuevo, `token_hash` ni
   `csrf_token`.

La precondición de `rotate` es que el llamador haya validado la sesión; T16 lo
invocará tras el guard. `rotate` no comprueba inactividad por sí mismo.

### 3.2 Revocación (TC-020-011 / CL-12)

- `revoke` actualiza una sola fila activa; otra sesión de la misma cuenta y las
  sesiones de otras cuentas siguen validando.
- Revocar dos veces devuelve `False` y conserva el `revoked_at` original.
- `revoke_all_for_account` cuenta solo las filas actualizadas, respeta sesiones
  ya revocadas (no reescribe su instante) y no toca otras cuentas.

### 3.3 Limpieza (TC-020-035, nivel servicio)

- Se borran `absolute_expires_at < cutoff` y
  `revoked_at IS NOT NULL AND revoked_at < cutoff`.
- Se conservan activas, no expiradas, recientes y las que están **exactamente**
  en el corte (`<`, no `<=`).
- `cutoff = now - 1 día`; segunda pasada devuelve `0`.

## 4. Matriz TC/RF → prueba

Archivo nuevo contra PostgreSQL real (`pg_target` + `Database`), sin `skip`,
`xfail` ni mocks de BD: **`tests/test_hu_020_session_lifecycle.py` — 12 casos**.

| TC / RF / CL | Caso de prueba | Verificación |
|---|---|---|
| TC-020-012, RF-4, RNF-4 | `test_rotate_invalidates_old_token_and_validates_new` | Token/hash/CSRF nuevos; misma sesión, cuenta, `created_at` y `absolute_expires_at`; `last_seen_at` actualizado; token viejo invalida y nuevo valida. |
| RNF-7 | `test_repr_of_rotated_session_does_not_expose_the_new_token` | `repr`/`str` de `CreatedSession` sin token, hash ni CSRF. |
| CL-3, RF-4 | `test_rotate_missing_empty_or_unknown_token_returns_none_without_effect` | `None`/vacío/desconocido sin cambios ni filas nuevas. |
| RF-4, RF-5 | `test_rotate_revoked_session_returns_none_and_keeps_it_revoked` | Revocada no rota; conserva hash, `revoked_at` y `last_seen_at`. |
| RF-5, RNF-5 | `test_rotate_absolutely_expired_session_returns_none` | En el instante exacto no rota; un segundo antes sí. |
| RNF-5, reloj inyectable | `test_rotate_uses_the_injected_clock_when_now_is_omitted` | `access_time.freeze()` fija `last_seen_at`. |
| TC-020-011, CL-12, RF-4 | `test_revoke_invalidates_only_the_current_session_and_is_idempotent` | Solo la sesión actual invalida; otra de la misma cuenta y otra cuenta siguen válidas; doble revocación sin efecto. |
| RNF-5 | `test_revoke_uses_the_injected_clock_when_now_is_omitted` | `revoked_at` igual al instante congelado. |
| RF-4, RF-20 | `test_revoke_all_for_account_revokes_only_not_revoked_sessions_of_that_account` | Revoca las no revocadas de la cuenta, cuenta 2, preserva la ya revocada y no toca otra cuenta; segunda pasada 0. RF-20 E2E en T16/T22. |
| TC-020-035, §4.4/RNF-5 | `test_delete_expired_removes_only_rows_past_the_one_day_cutoff` | Borra expirada/revocada > 1 día; conserva activas, recientes y el corte exacto; devuelve 2 y luego 0. |
| TC-020-035 | `test_delete_expired_uses_the_injected_clock_when_now_is_omitted` | Corte calculado con el reloj congelado. |
| — | `test_lifecycle_accepts_database_target_directly` | `rotate`/`revoke`/`revoke_all_for_account`/`delete_expired` aceptan `DatabaseTarget`. |

## 5. Comandos y resultados reales

Ejecución tras las correcciones no bloqueantes H-4/H-8/H-9 (2026-11-23).
Contenedor `consultorio-pg-019` en marcha en `127.0.0.1:55432`.
`TEST_DATABASE_URL` se construyó **solo en la sesión de shell** a partir del
entorno del contenedor (contraseña codificada con `EscapeDataString`). El DSN y
la contraseña local no se imprimen ni se registran. Se retiró
`AUTOMATION_WEBHOOK_AUTH_HEADER` del shell antes de la suite completa.

### 5.1 Pruebas T10 (ejecución final)

```powershell
py -3.14 -m pytest -q tests\test_hu_020_session_lifecycle.py
```

```text
............                                                             [100%]
12 passed in 5.89s
```

| Métrica | Valor |
|---|---|
| PASS | **12** |
| FAIL | **0** |
| skip | **0** |
| Duración | **5.89 s** |
| Código de salida | **0** |

Fase RED previa a la implementación reportada por el implementador; no es
reproducible con el estado actual y no forma parte de la evidencia final.

### 5.2 Sesiones T9 + T10 + servicio de acceso (regresión de área)

```powershell
py -3.14 -m pytest -q tests\test_hu_020_session_repository.py tests\test_hu_020_session_service.py tests\test_hu_020_session_lifecycle.py tests\test_hu_020_access_service.py
```

```text
...............................................                          [100%]
47 passed in 28.32s
```

### 5.3 Suite completa

```powershell
py -3.14 -m pytest -q
```

```text
........................................................................ [ 12%]
........................................................................ [ 25%]
........................................................................ [ 38%]
........................................................................ [ 51%]
........................................................................ [ 64%]
........................................................................ [ 77%]
........................................................................ [ 90%]
..................................................                       [100%]
554 passed in 259.45s (0:04:19)
```

| Métrica | Valor |
|---|---|
| PASS | **554** |
| FAIL | **0** |
| skip | **0** |
| Duración | **259.45 s (0:04:19)** |
| Código de salida | **0** |

Baseline T9: **542 PASS / 0 FAIL / 0 skip**. Total actual:
**542 + 12 = 554 PASS**, sin regresiones.

## 6. Criterios de implementación de T10

- [x] `rotate` invalida el token anterior y guarda el nuevo en un único
      `UPDATE` atómico; solo rota sesiones no revocadas y no expiradas.
- [x] Tras rotar, el token viejo no valida y el nuevo sí, sobre la misma
      sesión/cuenta y con el mismo `absolute_expires_at`.
- [x] `revoke` afecta solo a la sesión indicada y es idempotente.
- [x] `revoke_all_for_account` revoca solo las no revocadas de la cuenta y
      devuelve el conteo real.
- [x] `delete_expired` borra expiradas/revocadas > 1 día con corte estricto y
      conserva activas, recientes y el instante exacto.
- [x] `repr(CreatedSession)` no expone el token nuevo.
- [x] TC-020-011, TC-020-012 y TC-020-035 (nivel servicio) en verde.
- [x] Suite completa en verde, sin regresiones.

## 7. Limitaciones y pendientes

- **TC-020-035 E2E:** la **invocación oportunista de `delete_expired` tras un
  login correcto** pertenece a **T14** (servicio de login y bloqueo) y no se
  ejecuta aquí. Esta tarea implementa y prueba únicamente la función de
  limpieza; el criterio E2E «se eliminan tras login» queda pendiente de T14.
- **Borrado de cookie / logout HTTP:** el borde web (`POST /salir`, `Max-Age=0`)
  y su auditoría best-effort pertenecen a **T17/T18** y no se implementan aquí.
- **Rotación en el cambio obligatorio:** la llamada a `rotate` desde el flujo
  `/cambio-obligatorio` es **T16**; aquí solo se ofrece y prueba el servicio.
- **Concurrencia de rotación/revocación:** no se añade prueba de interleaving
  concurrente (fuera del alcance de T10; misma limitación declarada en T9).
- No se requiere validación visual: la tarea no modifica interfaz, plantillas,
  estilos ni navegación.

## 8. Confirmaciones de alcance

- **Bookkeeping completado por el coordinador:** `tasks.md` marca T10 como
  COMPLETADA y `MEMORY.md` registra el estado. Commit de cierre:
  `feat(020): T10 sesiones ciclo de vida`.
- **No se modificaron** `specs/020_acceso-por-roles/spec.md` ni `plan.md`;
  `tasks.md` y `MEMORY.md` solo reciben el bookkeeping de cierre de T10.
- No se implementaron T11–T28, rutas web, cookies, CSRF de formularios,
  auditoría de logout ni dependencias nuevas.

## 9. Revisión técnica

- `@revisor` emitió **APROBADO**, sin hallazgos bloqueantes, y reprodujo
  **12 passed** (T10), **47 passed** (área) y **554 passed** (suite completa).
- Correcciones documentales aplicadas: typo «e es idempotente», trazabilidad de
  limpieza a §4.4/RNF-5, redacción explícita de `revoked_at IS NOT NULL`,
  «no revocadas» en lugar de «activas» y aclaración de que RF-20 E2E queda en
  T16/T22.
- Observaciones no bloqueantes corregidas en esta iteración:
  - **H-8:** el docstring de `rotate` declara la precondición: el llamador debe
    haber validado antes la sesión (ventana de inactividad incluida) y `rotate`
    no vuelve a comprobar `idle_seconds`; está pensado para ejecutarse justo
    después del guard (T16).
  - **H-9:** la rama defensiva de `rotate_session_in_transaction` lanza
    `RuntimeError("Session rotated but not found.")` si la lectura posterior no
    encuentra la fila, de modo que la transacción revierte el `UPDATE` y se
    cumple el contrato «nothing is written»; queda homogeneizada con
    `insert_session_in_transaction`.
  - **H-4:** se sustituye «activas» por «no revocadas» en los docstrings de
    `session_service.revoke_all_for_account`,
    `access_repository.revoke_session` y
    `access_repository.revoke_account_sessions`, y se renombra el test a
    `test_revoke_all_for_account_revokes_only_not_revoked_sessions_of_that_account`.
- `@revisor` emitió un segundo **APROBADO** tras las correcciones H-4/H-8/H-9,
  sin hallazgos bloqueantes, y reprodujo **12 passed** (T10), **47 passed**
  (área) y **554 passed** (suite completa). También se corrigió el último
  docstring de `revoke` («still active» → «not yet revoked»).
- La aprobación funcional de la usuaria quedó condicionada a estas correcciones;
  ya están aplicadas y verificadas.
