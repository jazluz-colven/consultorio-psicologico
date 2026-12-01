# HU-020 · T14 — Servicio de login y bloqueo

Estado: **COMPLETADA — ACEPTADA FUNCIONALMENTE (2026-11-28)**

Fecha: 2026-11-27 · Rama: `main` · Punto de partida: `9526bc8` (T13 cerrada)

Corrección **B1** (2026-11-27): el login pasa a ser atómico con su auditoría
(RF-22/CL-11), según el `plan.md` corregido (§6.1, §8.1, §8.2) y TC-020-030.

Re-revisión `@revisor` (2026-11-28): **APROBADO**. B1 resuelto; transacciones
correctas, sin efectos parciales y sin secretos.

## 1. Alcance ejecutado

Implementación **solo de T14**: servicio de autenticación, ventana de bloqueo,
inserción de intentos, hash ficticio para usuario inexistente, auditoría de
login y creación de sesión. No se implementan T15 ni posteriores, ni rutas,
plantillas, JS, `spec.md`, `plan.md`, `tasks.md`, `MEMORY.md` ni commit.

Cubre: **RF-2, RF-3, RF-6, RF-22 (parte de login), RNF-6, CL-7, CL-11 (parte de
login), D5, D6** y los casos TC-020-013/014/015/016/017/018, la parte de
servicio de TC-020-021, TC-020-030 (login) y la invocación oportunista de
TC-020-035.

## 2. Archivos

Creados:

- `consultorio/services/login_service.py` — API de login sin Flask/HTTP.
- `tests/test_hu_020_login_service.py` — 16 pruebas contra PostgreSQL real.
- `docs/evidencias/hu-020/t14-login.md` — este informe.

Modificados:

- `consultorio/persistence/access_repository.py` — añadidos
  `insert_login_attempt_in_transaction` (normaliza el username y hace el
  `INSERT` sobre la conexión/transacción recibida) e `insert_login_attempt`
  como wrapper compatible que abre su propia transacción y delega; y
  `count_failures_in_window` (SQL PostgreSQL, sin ORM, sin mensajes de usuario).
  No se implementa purga de `login_attempts` (T21).
- `consultorio/services/session_service.py` — añadido
  `create_in_transaction(connection, account, *, absolute_seconds, now=None)`
  que usa `insert_session_in_transaction`; `create(...)` delega en él dentro de
  `transaction_scope`. La API y el comportamiento de `create` no cambian.

La implementación T14 no tocó rutas, plantillas, JS ni `spec.md`. `plan.md` y
`tasks.md` se actualizaron en la corrección documental autorizada de B1; este
informe y `MEMORY.md` se actualizan en el cierre.

## 3. API pública y contrato

`consultorio/services/login_service.py`:

- Constantes estables: `SUCCESS = "success"`,
  `INVALID_CREDENTIALS = "invalid_credentials"`, `BLOCKED = "blocked"`,
  `CSRF_INVALID = "csrf_invalid"`.
- `LoginResult` inmutable (`frozen dataclass`) con `outcome`,
  `account: Account | None` y `session: CreatedSession | None`. No contiene la
  contraseña; `Account` y `CreatedSession` ocultan hash, token y CSRF en `repr`.
- `authenticate(username, password, database, *, csrf_token, csrf_cookie,
  csrf_secret, absolute_seconds, max_attempts=None, window_seconds=None,
  now=None) -> LoginResult`. Los umbrales opcionales toman por defecto
  `Config.LOGIN_MAX_ATTEMPTS` y `Config.LOGIN_WINDOW_SECONDS`; T15 puede pasar
  los valores de configuración explícitamente. El servicio no importa Flask.
- En fallo/bloqueo/CSRF inválido, `account` y `session` son `None`; el
  resultado no revela si la cuenta existe.

Helpers añadidos para la corrección B1:

- `access_repository.insert_login_attempt_in_transaction(connection, username,
  account_id, success, *, attempted_at)` — intento en la transacción del
  llamador.
- `session_service.create_in_transaction(connection, account, *,
  absolute_seconds, now=None)` — reutiliza la generación de token/CSRF de
  `create` y escribe la sesión en la transacción del llamador.

## 4. Atomicidad y decisiones de borde

- **Transacción única del login (RF-22, plan §6.1/§8.2):**
  - **Fallo de credenciales:** `transaction_scope` abre una transacción;
    inserta `login_attempts(success=false)` con
    `insert_login_attempt_in_transaction`; audita `login/failure` con
    `audit_service.write_in_transaction`; el commit se hace al salir del bloque.
    Si la auditoría falla, la excepción sale del bloque, `transaction_scope`
    revierte el intento y la propaga. **No queda intento sin auditoría.**
  - **Éxito:** la misma transacción inserta `login_attempts(success=true)`,
    crea la sesión con `session_service.create_in_transaction` (que usa
    `insert_session_in_transaction`) y audita `login/success` con
    `write_in_transaction`. Si la auditoría falla, el rollback revierte intento
    y sesión y la excepción se propaga. **Nunca se devuelve `SUCCESS` sin
    auditoría ni queda una sesión creada sin auditoría.**
  - **Bloqueo y CSRF inválido:** no hay intento ni sesión; la denegación se
    audita con `audit_service.write` (transacción propia) solo si el
    identificador normalizado no está vacío. No se inventa actor (RF-16).
  - **Limpieza oportunista:** se ejecuta **después del commit** del login
    correcto, **fuera** de la transacción, con captura de excepción; un fallo no
    rompe el login.
- **Ventana inclusiva:** se cuentan fallos en `[now - W, now]` (`>=` y `<=`).
  Con 5 fallos en `T`, en `T + W` sigue bloqueado y en `T + W + 1` se permite.
  TC-020-016 prueba ambos instantes.
- **D6:** solo cuentan los fallos **posteriores** al último
  `login_attempts.success = TRUE` del usuario normalizado. La fila de éxito se
  inserta y confirma en la misma transacción que la sesión y la auditoría y
  actúa como marcador de reinicio. TC-020-018 lo verifica con 3 fallos → éxito →
  4 fallos → éxito.
- **Bloqueo antes de verificar:** al alcanzar el umbral se audita
  `login/denied` con `reason="blocked"` y `actor_account_id=None` (el bloqueo se
  evalúa antes de buscar la cuenta), no se inserta fila, no se verifica la
  contraseña y no se crea sesión. Un intento bloqueado no alarga ni reinicia la
  ventana. TC-020-015/017 lo prueban; el 6.º intento con contraseña correcta
  sigue bloqueado.
- **CSRF primero:** con CSRF inválido no se verifican credenciales y no se crea
  sesión ni intento. Se audita `login/denied`/`csrf_invalid` solo si el
  identificador normalizado no está vacío; si está vacío no se inventa actor
  (RF-16). TC de servicio cubierto.
- **Usuario inexistente:** se verifica contra un hash ficticio scrypt calculado
  de forma perezosa con el mismo coste (`password_service.hash_password`). El
  resultado es el mismo `INVALID_CREDENTIALS` y el mismo objeto que con
  contraseña incorrecta; TC-020-014 compara ambos resultados.
- **Identificador vacío con CSRF válido:** se devuelve `INVALID_CREDENTIALS`
  antes de buscar cuenta, insertar intento o auditar, porque no hay actor
  identificable para la auditoría (RF-16).
- **Auditoría:** fallo y éxito usan `audit_service.write_in_transaction` dentro
  de la transacción del login; bloqueo y CSRF inválido usan
  `audit_service.write`. Un fallo de escritura propaga la excepción para que T15
  lo traduzca a `503`. No se registran contraseñas, hashes, tokens ni CSRF.

## 5. TC ejecutados y resultado real

Entorno: PostgreSQL 16 real en Docker `consultorio-pg-019`
(`127.0.0.1:55432`). `TEST_DATABASE_URL` se construyó en la sesión desde el
contenedor **sin imprimir el DSN**; se retiró `AUTOMATION_WEBHOOK_AUTH_HEADER`.
Sin `skip`, sin `xfail` y sin mocks de base de datos. `monkeypatch` se usó solo
para inyectar fallos (verificar que el bloqueo/CSRF no comprueban contraseña,
forzar el fallo de limpieza y forzar el fallo de auditoría).

- [x] TC-020-013 — credenciales correctas crean sesión y auditan
  `login/success`; sin contraseña en auditoría ni `repr`. **PASS**
- [x] TC-020-014 — usuario inexistente y contraseña incorrecta devuelven el
  mismo resultado; auditoría `login/failure` con el identificador y sin
  contraseña. **PASS**
- [x] TC-020-015 — 5 fallos bloquean; el 6.º con contraseña correcta sigue
  bloqueado y audita `blocked`; no verifica contraseña. **PASS**
- [x] TC-020-016 — a `now + W` sigue bloqueado y a `now + W + 1` permite el
  acceso. **PASS**
- [x] TC-020-017 — los intentos bloqueados no insertan filas ni extienden la
  ventana. **PASS**
- [x] TC-020-018 — un éxito reinicia el conteo de fallos (D6). **PASS**
- [x] TC-020-021 (parte de servicio) — CSRF inválido no crea sesión ni intento,
  no verifica credenciales y devuelve `csrf_invalid`; con usuario vacío no se
  inventa actor. **PASS**
- [x] TC-020-030 (login, éxito) — fallo de auditoría forzado: `pytest.raises`,
  **0 sesiones, 0 intentos, 0 filas de auditoría**. **PASS**
- [x] TC-020-030 (login, fallo) — fallo de auditoría forzado en credenciales
  incorrectas: `pytest.raises`, **0 intentos, 0 sesiones, 0 filas de
  auditoría**. **PASS**
- [x] TC-020-035 (invocación) — una sesión expirada se elimina tras login
  correcto; si `delete_expired` falla, el login sigue siendo `success`.
  **PASS**
- [x] Normalización — `"  PSICOLOGA  "` resuelve la cuenta y el intento y la
  auditoría usan el identificador normalizado. **PASS**
- [x] Identificador vacío con CSRF válido — `INVALID_CREDENTIALS` sin sesión,
  intento ni auditoría. **PASS**
- [x] `LoginResult` es inmutable, no tiene campo de contraseña y no la filtra en
  `repr`. **PASS**

## 6. Recuentos reales

Comandos ejecutados con `py -3.14 -m pytest -q`:

```text
py -3.14 -m pytest -q tests/test_hu_020_login_service.py
16 passed in 13.82s

py -3.14 -m pytest -q
709 passed in 272.95s (0:04:32)
```

- Baseline previa (T13 cerrada, antes de T14): **693 PASS / 0 FAIL / 0 skip**.
- T14 tras la corrección B1: **16 PASS / 0 FAIL / 0 skip**.
- Suite completa tras T14 + corrección B1: **709 PASS / 0 FAIL / 0 skip**
  (693 + 16).
- `git diff --check`: sin errores de espacios.

## 7. Limitaciones y pendientes

- T15 y posteriores **no implementados** (rutas, formulario, mapeo de códigos a
  HTTP 401/429/503, cookie de sesión, CSRF HTTP, etc.).
- La verificación E2E de login desde el navegador queda pendiente de T15.
- La limpieza de `login_attempts` (30 días) es de T21; T14 no la implementa.
- Observaciones no bloqueantes del revisor: el docstring de los tests aún cita
  RF-1 (T14 no lo cubre) y el helper `insert_login_attempt` quedó sin uso; no
  afectan al comportamiento ni a los criterios de aceptación.
- Sin secretos, credenciales, tokens ni datos de pacientes en este informe ni
  en la implementación.

**Estado de la tarea: COMPLETADA — ACEPTADA FUNCIONALMENTE (2026-11-28).**
Revisión técnica **APROBADA**; commit de cierre en `git log` (T14).

## 8. Nota de mantenimiento (2026-12-01, H-1)

Los dos tests de fallo de auditoría de `tests/test_hu_020_login_service.py`
esperan ahora `AuditUnavailable` (y comprueban `__cause__`) en lugar de
`RuntimeError`, porque `login_service` traduce el fallo de auditoría a esa
excepción de dominio para que `/acceso` lo mapee a `503` (corrección H-1 de
T15). Las aserciones de rollback y de ausencia de efectos no cambian.

En la corrección de la re-revisión de T15 (2026-12-01) se añadió una prueba del
helper `_write_login_audit` (auditoría de denegaciones `blocked`/`csrf_invalid`
con `audit_service.write`), por lo que T14 pasa a **17 tests** (16 originales +
1 nuevo de `write`). Esta nota no altera el estado histórico de T14
(`COMPLETADA — ACEPTADA`).
