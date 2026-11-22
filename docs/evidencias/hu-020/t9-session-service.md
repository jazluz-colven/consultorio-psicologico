# T9 — Sesiones: alta y validación (Spec 020)

> Trazabilidad: **Spec 020 (`specs/020_acceso-por-roles/spec.md`, RF-2, RF-4,
> RF-5, RNF-2, RNF-4, RNF-5, CL-1, CL-3, CL-10) → `plan.md` §4 (sesión), §19
> (reloj inyectable), §13 (archivos) → `tasks.md` T9 → código → tests → esta
> evidencia**.
> Fecha: 2026-11-21. Rama: `main`. Commit de partida: `b7d142e` (T8).
> Estado: **PASS** — revisión técnica **APROBADA** (incluidas las correcciones
> H-2/H-3) y aprobación funcional de la usuaria el 2026-11-21, condicionada a
> esas correcciones. Commit de cierre: `feat(020): T9 sesiones alta y validacion`.

## 1. Alcance ejecutado

Se implementa **exclusivamente** el alta y la validación de sesión de T9, sin
rotación, revocación, limpieza (T10), rutas web (T11–T14) ni ningún cambio en
`spec.md`, `plan.md`, `tasks.md` o `MEMORY.md`:

- [x] `persistence/access_repository.py`: modelo `Session` y helpers
      `insert_session_in_transaction`, `insert_session`,
      `find_by_token_hash` y `touch`; docstring del módulo actualizado.
- [x] `services/session_service.py`: `SESSION_COOKIE_NAME`, `CreatedSession`,
      `SessionContext`, `hash_token`, `create` y `validate`.
- [x] Token opaco (`secrets.token_urlsafe(32)`) con solo SHA-256 en BD.
- [x] Expiración por inactividad (1800 s) y absoluta (28800 s) leídas del
      registro y del reloj inyectable `access_time.now_utc()`.
- [x] Una única escritura (`touch`) por validación correcta; ningún `UPDATE`
      en sesión ausente, revocada, inactiva o expirada en absoluto.
- [x] Sin Flask, cookies de Flask ni HTTP; sin secretos en logs ni en `repr`.
- [x] Sin dependencias nuevas.

## 2. API final

### 2.1 Repositorio (`consultorio/persistence/access_repository.py`)

| Elemento | Contrato |
|---|---|
| `Session` | `@dataclass(frozen=True)` con `id`, `token_hash` (`repr=False`), `account_id`, `csrf_token` (`repr=False`), `created_at`, `last_seen_at`, `absolute_expires_at`, `revoked_at`. |
| `insert_session_in_transaction(connection, token_hash, account_id, csrf_token, *, created_at, last_seen_at, absolute_expires_at)` | `INSERT ... RETURNING id` parametrizado y lectura de la fila; devuelve `Session`. Los errores de PostgreSQL no se traducen. |
| `insert_session(token_hash, account_id, csrf_token, database, *, created_at, last_seen_at, absolute_expires_at)` | Envuelve el helper en `transaction_scope`; un commit o rollback completo. |
| `find_by_token_hash(token_hash, database)` | Lectura por hash; `Session \| None`. |
| `touch(session_id, seen_at, database)` | `UPDATE sessions SET last_seen_at = %s WHERE id = %s AND revoked_at IS NULL AND absolute_expires_at > %s` con `(seen_at, session_id, seen_at)`; `True` solo si `rowcount == 1`. Una sesión en el instante exacto de expiración no se actualiza. |
| `transaction_scope`, helpers de cuenta y `insert_audit` | Conservados sin cambios de contrato. |

`database` es el último parámetro posicional y acepta `Database` o
`DatabaseTarget`.

### 2.2 Servicio (`consultorio/services/session_service.py`)

| Elemento | Valor / contrato |
|---|---|
| `SESSION_COOKIE_NAME` | `"consultorio_session"` |
| `Session` | Importado del repositorio (no se duplica el modelo). |
| `CreatedSession` | `token` (`repr=False`) + `session`. |
| `SessionContext` | `session` + `account`. |
| `hash_token(token)` | `hashlib.sha256(token.encode("utf-8")).hexdigest()` |
| `create(account, database, *, absolute_seconds, now=None)` | `CreatedSession`; `now` ausente ⇒ `access_time.now_utc()`. |
| `validate(token, database, *, idle_seconds, now=None)` | `SessionContext \| None`; `now` ausente ⇒ `access_time.now_utc()`. La duración absoluta se lee del `absolute_expires_at` almacenado; no es un parámetro. |

`validate` ya no recibe `absolute_seconds`: la caducidad real es el
`absolute_expires_at` fijado al crear la sesión y se evalúa con
`now >= absolute_expires_at`. `create` conserva `absolute_seconds` y sigue
fijando ese instante al crear.

### 2.3 Semántica de validación

1. `token` `None` o vacío ⇒ `None`.
2. Buscar por SHA-256; ausente ⇒ `None`.
3. `revoked_at IS NOT NULL` ⇒ `None`.
4. `now >= absolute_expires_at` ⇒ `None`.
5. `now - last_seen_at > idle_seconds` ⇒ `None` (estrictamente mayor: a los
   1800 s exactos sigue validando y a los 1801 s no).
6. Cargar la cuenta con `get_by_id`; ausente ⇒ `None`.
7. `touch(session_id, now)`; `False` ⇒ `None`.
8. Devolver `SessionContext` con `last_seen_at = now`.

## 3. Comportamiento verificado

- Token válido resuelve la sesión, la cuenta, el rol y `must_change_password`;
  `last_seen_at` se actualiza en la fila.
- A los 1800 s exactos de inactividad la sesión valida; a los 1801 s devuelve
  `None` y no se escribe `last_seen_at`.
- Tras actividad cada 30 min, a las 8 h exactas (`now >= absolute_expires_at`)
  devuelve `None` aunque la inactividad esté en el límite, sin `touch`.
- Sesión revocada (marcada por SQL) no valida; el `token_hash` almacenado es
  SHA-256 hex de 64 caracteres y distinto del token de la cookie.
- Token `None`, vacío o desconocido ⇒ `None` y ninguna escritura.
- `create` persiste `account_id`, `csrf_token`, `created_at`, `last_seen_at` y
  `absolute_expires_at`; el token en claro no aparece en la fila.
- Dos creaciones generan token, hash y CSRF distintos.
- `CreatedSession`, `Session` y `SessionContext` no exponen token, `token_hash`,
  `csrf_token` ni `password_hash` en `repr`/`str`.
- El repositorio rechaza `token_hash` duplicado con `UniqueViolation`
  (constraint `sessions_token_hash_key`) sin traducir el error.
- `touch` actualiza `last_seen_at` de una sesión activa y no expirada y devuelve
  `False` para id desconocido, revocado o expirado sin modificar la fila. Justo
  antes de `absolute_expires_at` devuelve `True` y actualiza; en el instante
  exacto de expiración devuelve `False` y conserva `last_seen_at`.
- Servicio y repositorio aceptan `DatabaseTarget` directamente.

## 4. Pruebas

Archivos nuevos contra PostgreSQL real (`pg_target` + `Database`), sin `skip`,
`xfail` ni mocks de BD:

- `tests/test_hu_020_session_repository.py` — **10 casos**.
- `tests/test_hu_020_session_service.py` — **11 casos**.

| TC | Caso de prueba | Verificación |
|---|---|---|
| TC-020-008 | `test_valid_token_resolves_account_role_and_refreshes_last_seen` | Sesión + cuenta + rol + `must_change_password`; `last_seen_at` actualizado en BD. |
| TC-020-009 | `test_idle_expiry_boundary_is_strictly_greater_than_the_limit` | 1800 s válido con `touch`; 1801 s `None` sin escritura. |
| TC-020-010 | `test_absolute_expiry_rejects_even_with_recent_activity` | Actividad cada 30 min; a las 8 h exactas `None` sin `touch`. |
| TC-020-011 | `test_revoked_session_is_rejected_and_cookie_token_is_not_stored` | Revocada no valida; `token_hash` SHA-256 ≠ token de cookie. |
| RNF-4 | `test_two_creations_generate_distinct_tokens_hashes_and_csrf` | Tokens, hashes y CSRF distintos. |
| RNF-7 | `test_reprs_hide_tokens_hashes_and_csrf` | Sin secretos en `repr`/`str`. |
| — | `test_missing_empty_and_unknown_tokens_return_none_without_writes` | `None`/vacío/desconocido sin escrituras. |
| — | `test_create_persists_expected_values_and_hides_the_clear_token` | Persistencia exacta; token no almacenado. |
| — | `test_session_cookie_name_is_the_contract_value` | `"consultorio_session"`. |
| — | `test_hash_token_is_sha256_hex` | Vector SHA-256 conocido y 64 hex. |
| — | `test_service_accepts_database_target_directly` | `DatabaseTarget` en servicio. |
| — | `test_touch_rejects_absolute_expiry_instant_and_updates_just_before` | `touch` justo antes de `absolute_expires_at` ⇒ `True` y actualiza; en el instante exacto ⇒ `False` sin cambiar `last_seen_at`. |
| — | Repositorio: insert/find/touch/repr/duplicado/`DatabaseTarget` | 10 casos de la capa de datos. |

## 5. Comandos y resultados reales

Contenedor `consultorio-pg-019` en marcha en `127.0.0.1:55432`.
`TEST_DATABASE_URL` se construyó **solo en la sesión de shell** a partir del
entorno del contenedor. El DSN y la contraseña local no se imprimen ni se
registran.

### 5.1 Pruebas nuevas (ejecución final)

```powershell
py -3.14 -m pytest -q tests\test_hu_020_session_repository.py tests\test_hu_020_session_service.py
```

```text
.....................                                                    [100%]
21 passed in 30.78s
```

| Métrica | Valor |
|---|---|
| PASS | **21** |
| FAIL | **0** |
| skip | **0** |
| Duración | **30.78 s** |
| Código de salida | **0** |

La primera ejecución detectó un error del propio test
(`created.account_id` en lugar de `created.session.account_id`); se corrigió el
test y no fue un defecto del servicio.

### 5.2 Suite completa

```powershell
py -3.14 -m pytest -q
```

```text
........................................................................ [ 13%]
........................................................................ [ 26%]
........................................................................ [ 39%]
........................................................................ [ 53%]
........................................................................ [ 66%]
........................................................................ [ 79%]
........................................................................ [ 92%]
......................................                                   [100%]
542 passed in 530.68s (0:08:50)
```

| Métrica | Valor |
|---|---|
| PASS | **542** |
| FAIL | **0** |
| skip | **0** |
| Duración | **530.68 s (0:08:50)** |
| Código de salida | **0** |

El total parte de 521 (T8), más 20 de T9 y 1 nuevo caso de `touch` endurecido
para esta corrección.

Baseline previo: **521 PASS / 0 FAIL / 0 skip** (T8). Total actual:
**521 + 20 + 1 = 542 PASS**, sin regresiones. La variable externa
`AUTOMATION_WEBHOOK_AUTH_HEADER` se retiró del shell antes de la suite completa.

## 6. Criterios de finalización de T9

- [x] `access_repository` expone `insert_session`, `find_by_token_hash` y
      `touch` sin alterar los helpers existentes.
- [x] `session_service.create` genera token y CSRF opacos y guarda solo el
      SHA-256.
- [x] `session_service.validate` aplica inactividad y duración absoluta con
      `access_time.now_utc()`.
- [x] A los 30 min sin actividad y a las 8 h con actividad la sesión deja de
      validar.
- [x] El `token_hash` ≠ token de la cookie.
- [x] Una validación correcta hace una sola escritura; los rechazos no
      escriben.
- [x] TC-020-008..011 cubiertos en verde.
- [x] Suite completa en verde, sin regresiones.

## 7. Incidencias, desviaciones y estado

- **Sin desviaciones funcionales ni de alcance.** No se implementaron T10
  (`rotate`, `revoke`, `revoke_all_for_account`, `delete_expired`), ni rutas
  web, ni T11–T14.
- El contenedor `consultorio-pg-019` estaba detenido al empezar; se inició
  Docker Desktop y el contenedor para ejecutar las pruebas. No afecta al
  código.
- **Bookkeeping completado por el coordinador:** `tasks.md` marca T9 como
  COMPLETADA y `MEMORY.md` registra el estado. Commit de cierre:
  `feat(020): T9 sesiones alta y validacion`.
- **No se modificaron `spec.md` ni `plan.md`.** `tasks.md` y `MEMORY.md` solo
  reciben el bookkeeping de cierre de T9.
- No se requiere validación visual: la tarea no modifica interfaz, plantillas,
  estilos ni navegación.

## 8. Revisión técnica

- `@revisor` emitió **APROBADO** sin hallazgos bloqueantes y reprodujo la suite
  de T9 y la completa. La usuaria aprobó T9 condicionado a las correcciones no
  bloqueantes siguientes.
- **H-1 — conteo por archivo de la evidencia:** ya estaba corregido; se mantiene
  en 10 + 11 tras añadir el nuevo caso de `touch`.
- **H-2 — `absolute_seconds` redundante en `validate`:** corregido. La firma es
  ahora `validate(token, database, *, idle_seconds, now=None)`; la caducidad
  absoluta se evalúa con el `absolute_expires_at` almacenado
  (`now >= absolute_expires_at`). `create` conserva `absolute_seconds`.
- **H-3 — `touch` podía refrescar una sesión expirada en absoluto:** corregido.
  El `UPDATE` exige `revoked_at IS NULL AND absolute_expires_at > %s`, de modo
  que una sesión en el instante exacto de expiración no se actualiza. Se añadió
  `test_touch_rejects_absolute_expiry_instant_and_updates_just_before`.
- **H-4 — sin prueba de interleaving concurrente de revocación:** sigue como
  limitación no bloqueante, fuera del alcance de T9.
- **No se modificaron `spec.md` ni `plan.md`**; `tasks.md` y `MEMORY.md` solo
  recogen el bookkeeping de cierre de T9.
- La aprobación funcional de la usuaria quedó condicionada a corregir H-2/H-3;
  ambas correcciones se aplicaron y `@revisor` emitió un segundo **APROBADO**.
- Verificación final del coordinador: **21 passed** en 30.78 s y **542 passed**
  en la suite completa, 0 FAIL, 0 skip.
