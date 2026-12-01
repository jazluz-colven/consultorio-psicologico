# Plan 020 — Acceso interno con usuarios, sesión y roles

> Trazabilidad: **Spec 020 (`specs/020_acceso-por-roles/spec.md`, aprobada
> 2026-11-18) → este plan → `tasks.md` → código → tests → evidencia → commit**.
> Constitución: `docs/constitution.md` (#1 sin dependencias sin justificar, #3
> lógica ≠ interfaz, #5 integridad en persistencia, #6 idioma).
> Ruta canónica de las specs: `/specs`.

> **Estado: aprobado por la usuaria el 2026-11-18.**
> Con la aprobación del plan, las tareas de `tasks.md` quedan **autorizadas**
> para su ejecución. Ninguna tarea está completada: el estado de cada una se
> actualiza solo con evidencia (PASS/FAIL). La spec 020 está aprobada desde
> 2026-11-18. D6 **aprobada** y D8 **no adoptada** (§18).

> **Baseline que debe verificarse antes de implementar:** última evidencia
> conocida de la suite completa contra PostgreSQL real: **392 PASS / 0 FAIL /
> 0 skip** (Spec 019, T18, 2026-11-17). No se asume: la primera tarea debe
> ejecutar `python -m pytest -q` con `TEST_DATABASE_URL` y registrar el número
> real. Si el número difiere, se detiene la implementación y se informa antes
> de tocar código.

> **Dependencia crítica:** las Specs 011/012 **no tienen plan, tareas ni
> código**. La agenda aún no existe. Este plan implementa la capa de acceso y
> protege las rutas internas existentes de la Spec 018, y deja un guard
> reutilizable para 011/012. **No se inventa ni se implementa la agenda.**
> RF-7 y RF-11 quedan cubiertos por diseño y por pruebas del guard, pero su
> verificación end-to-end queda **pendiente** hasta que 011/012 existan
> (ver §1.3 y §15). Por ello la Spec 020 **no podrá declararse cerrada al
> 100%** en esta entrega.

---

## 0. Alcance y fases

La Spec 020 sustituye el token compartido de la Spec 018 por cuentas, sesión,
roles, CSRF y auditoría atribuible. Es un cambio transversal de seguridad, no
una funcionalidad de agenda.

### 0.1 Qué cambia

- Acceso con **usuario interno + contraseña**, dos cuentas y exactamente un rol
  por cuenta (`administrator`, `psychologist`) — RF-2, RF-21.
- Sesión **en servidor** (no una cookie firmada autocontenida) con invalidación
  real, inactividad de 30 min, duración total de 8 h y sesiones simultáneas —
  RF-4, RF-5.
- CSRF en toda acción mutable, cookie `HttpOnly`/`SameSite` restrictivo/
  `Secure` en producción — RF-13, RNF-2, RNF-3.
- Bloqueo por 5 intentos fallidos / 15 min por cuenta, configurable — RF-6.
- Cambio obligatorio de contraseña en primer acceso y tras restablecimiento
  manual, con política de ≥12 caracteres — RF-20, RNF-15.
- Auditoría persistente con actor, acción, instante UTC y resultado; retención
  de 12 meses; fail-closed en acciones mutables (excepción: cierre de sesión) y
  lecturas internas con auditoría best-effort (D8 no adoptada) — RF-14, RF-16,
  RF-22, RNF-8.
- Retirada total de `CONSULTORIO_ADMIN_TOKEN` y de sus tres vías de entrega
  (`?token=`, `X-Admin-Token`, campo `admin_token`) — RF-17.
- Cabeceras `Cache-Control: no-store` y `Referrer-Policy: no-referrer` en
  páginas internas, incluidas las de acceso denegado — RNF-14.

### 0.2 Qué no cambia

- Reglas de negocio, estados, flujos y literales de las Specs 004/005/006/010/
  017/018, salvo el **mecanismo de acceso** y el literal de acceso denegado que
  la propia Spec 020 sustituye.
- La atomicidad de la cancelación de la Spec 010 y la persistencia PostgreSQL
  de la Spec 019.
- La paleta Serenidad Natural, la tipografía y las reglas de texto.
- Firmas de negocio de `cancel_appointment()` y `create_booking()`: solo se
  añade un parámetro opcional de auditoría, sin alterar su contrato actual.
- El portal del paciente (Spec 017) y las notificaciones n8n: en producción
  siguen deshabilitadas y no forman parte de esta spec.

### 0.3 Fases de entrega

La Fase A se divide en tres subfases para que ninguna entrega supere 10 tareas.
El alcance y la numeración de T1–T22 no cambian.

| Fase | Contenido | Dependencia | Criterio de salida |
|---|---|---|---|
| **A1 — Fundamentos de acceso** | T1–T10: baseline, contenido contractual, política y hash de contraseñas, configuración/reloj, esquema de cuentas y sesiones, esquema de intentos y auditoría, repositorio de cuentas, aprovisionamiento/restablecimiento, alta/validación de sesión y rotación/limpieza | Ninguna adicional | Esquema idempotente y con restricciones verificadas; dos cuentas con **un** rol cada una; sesiones creadas, validadas, expiradas, rotadas y limpiadas; TC-020-001..012 y 035 en verde |
| **A2 — Enforcement de acceso y protección de 018** | T11–T19: CSRF, auditoría transaccional y fail-closed, guard/roles/cabeceras, login y bloqueo, `/acceso`, cambio obligatorio, logout/landing, protección y auditoría de las rutas 018 | A1 | 018 accesible solo con sesión, rol y CSRF; fail-closed de auditoría en mutaciones verificado con la excepción de logout; auditoría de lectura best-effort documentada; el token ya no autoriza en `web/admin.py`; TC-020-013..033, 036 y 043 en verde |
| **A3 — Retirada del token y operación** | T20–T22: retirada total del token, retención/consulta/mantenimiento y documentación operativa con el runbook de corte | A2 | Ninguna vía de token activa (incluida la variable de entorno); purga y consulta técnica documentadas y probadas; runbook de corte en producción entregado; TC-020-034/035/037/039 en verde |
| **B — Integración con agenda 011/012** | T23–T25 | 011/012 aprobadas, planificadas e implementadas; reconciliación documental de 011 | Guard aplicado a las rutas de agenda, auditoría de consulta de agenda y matriz rol × ruta de agenda verificada. **Bloqueada.** |
| **C — Cierre** | T26–T28: QA, demo, evidencia, trazabilidad y solicitud de aceptación | A (y B para cierre completo) | Informe QA con PASS/FAIL; aceptación **parcial** posible al cerrar A y **completa** solo con B. |

**Regla de cierre:** al terminar A se puede aceptar el acceso y la protección
de 018 con la limitación explícita de 011/012. **No se declarará la Spec 020
cerrada al 100% mientras T23–T25 sigan bloqueadas.**

---

## 1. Enfoque técnico y responsabilidades por capa

### 1.1 Arquitectura

Se mantiene Flask + capas `web/` → `services/` → `persistence/`, sin ORM y sin
dependencias nuevas. La autenticación y la sesión se resuelven con biblioteca
estándar:

```text
consultorio/
├── config.py                     # sesión, bloqueo, cookies, secreto CSRF;
│                                 # retirada de CONSULTORIO_ADMIN_TOKEN
├── content/
│   ├── access_content.py         # NUEVO: literales 020 + etiquetas funcionales
│   └── admin_content.py          # retirada del literal de token (acceso 018)
├── persistence/
│   ├── access_repository.py      # NUEVO: users, sessions, login_attempts,
│   │                             # audit_log; SQL PostgreSQL sin ORM
│   └── database.py               # + pasos 5..9 del esquema
├── services/
│   ├── password_service.py       # NUEVO: scrypt, sal, verificación, política
│   ├── session_service.py        # NUEVO: crear/rotar/validar/revocar/limpiar
│   ├── login_service.py          # NUEVO: credenciales, rate limit, auditoría
│   ├── csrf_service.py           # NUEVO: token de sesión + token de login
│   ├── audit_service.py          # NUEVO: contrato, inserción, consulta, purga
│   └── access_time.py            # NUEVO: reloj UTC inyectable
├── web/
│   ├── access.py                 # NUEVO: guard, roles, cabeceras, denegación
│   ├── auth.py                   # NUEVO: /acceso, /salir, /cambio-obligatorio,
│   │                             # /interno
│   └── admin.py                  # protección por sesión/rol, sin token
├── templates/
│   ├── auth/login.html           # NUEVO
│   ├── auth/change_password.html # NUEVO
│   ├── auth/internal_home.html   # NUEVO (landing mínima)
│   └── errors/access_denied.html # NUEVO
├── static/
│   ├── js/auth.js                # NUEVO: guard de doble envío/estados
│   └── css/…                     # estilos con tokens existentes
└── tests/
    ├── test_hu_020_access.py
    ├── test_access_content.py
    ├── test_access_persistence.py
    ├── test_access_schema.py
    ├── test_password_service.py
    ├── test_session_service.py
    ├── test_login_service.py
    ├── test_csrf_service.py
    ├── test_access_guard.py
    ├── test_access_routes.py
    ├── test_authorization_matrix.py
    ├── test_audit_service.py
    ├── test_access_headers.py
    ├── test_token_retirement.py
    └── test_access_regression.py
```

### 1.2 Responsabilidades

| Capa | Responsabilidad | No debe hacer |
|---|---|---|
| `content/access_content.py` | Literales contractuales aprobados y etiquetas funcionales; espejo en `tests/expected_content.py` | Decidir permisos ni contener lógica |
| `config.py` | Leer límites, cookie y secreto CSRF; valores seguros por defecto | Guardar secretos ni contraseñas |
| `persistence/access_repository.py` | SQL de cuentas, sesiones, intentos y auditoría; transacciones | Reglas de negocio, mensajes ni códigos HTTP |
| `persistence/database.py` | Pasos de esquema 5..9 idempotentes, con el advisory lock existente | Crear usuarios o contraseñas |
| `password_service.py` | Hash/verificación scrypt y política de contraseñas | Conocer HTTP, sesión o auditoría |
| `session_service.py` | Alta, rotación, validación, expiración y revocación | Decidir roles ni renderizar |
| `login_service.py` | Credenciales, bloqueo por intentos, creación de sesión y auditoría de acceso | Renderizar formularios |
| `csrf_service.py` | Generar/validar tokens CSRF de sesión y de login | Autenticar usuarios |
| `audit_service.py` | Contrato de entrada, inserción transaccional, consulta técnica y purga | Guardar PII clínica ni datos de paciente |
| `web/access.py` | Guard reutilizable, roles, `must_change_password`, cabeceras y respuestas de denegación | Consultar la BD directamente |
| `web/auth.py` | Rutas de acceso, cierre, cambio obligatorio y landing | Implementar reglas de negocio |
| `web/admin.py` | Rutas 018 protegidas y auditadas | Conservar el token o lógica de sesión |
| `templates/` y `static/js/` | Formularios etiquetados, estados reales y guard de doble envío | Decidir autorización |

### 1.3 Cómo se cubren RF-7 y RF-11 con 011/012 ausentes

RF-7 (autorizar la consulta de agenda solo a administrador y psicólogo) y RF-11
(permitir fechas pasadas y futuras sin restricciones nuevas) se refieren a
rutas que **no existen**. El plan los resuelve así:

1. **Contrato de integración:** `web/access.py` expone
   `protect_internal_blueprint(bp, *, audit_action=None)` y el decorador
   `@login_required(roles=INTERNAL_ROLES)`. Cualquier blueprint de agenda de
   011/012 deberá registrar ese guard; la aplicación no admitirá rutas internas
   sin él.
2. **Prueba del guard con una ruta de prueba:** la suite registra un blueprint
   **exclusivamente de test** que simula dos rutas de agenda (hoy y fecha
   arbitraria) y verifica matriz de roles, denegación, cabeceras, auditoría y
   ausencia de restricción por fecha. Ese blueprint **no** es producto ni
   implementa 011/012; solo demuestra que el guard satisface RF-7/RF-11.
3. **Cobertura declarada como parcial:** RF-7 y RF-11 quedan
   **`CUBIERTO POR DISEÑO + PRUEBA DEL GUARD`** y **`VERIFICACIÓN E2E
   PENDIENTE`**. No se marcarán como cumplidos hasta T23–T25.
4. **Sin invención de agenda:** no se crean rutas `/agenda`, plantillas,
   consultas de agenda ni reglas de fecha en esta spec.

### 1.4 Flujo de una petición interna

```text
request → after_request (cabeceras internas)
        → guard:
            cookie de sesión ausente/inválida/expirada/revocada
                → 401 + mensaje + enlace a /acceso
                  (no se audita: no hay actor identificable — RF-16)
            must_change_password
                → GET: 303 /cambio-obligatorio
                → POST: 403 sin efectos
            rol no autorizado
                → auditoría de denegación → 403 + mensaje
            CSRF inválido (solo POST)
                → auditoría de denegación → 403 sin efectos
        → handler:
            auditoría de la acción
                → mutación: fail-closed (rollback + 503), excepción logout
                → lectura (`agenda_view`, `appointment_detail`): best-effort;
                  si falla el insert, WARNING y la lectura continúa (D8 no adoptada)
            → servicio/repositorio existente
```

---

## 2. Modelo de datos y migraciones

### 2.1 Decisiones de modelado

- **Una sola tabla de cuentas con columna `role`** y `CHECK (role IN
  ('administrator','psychologist'))`. Un rol por cuenta por construcción; no hay
  tabla de roles ni relación N:M que pudiera permitir dos roles.
- **Usuario como identificador interno** con índice único sobre
  `lower(username)`. Se normaliza a minúsculas y `trim` al comparar y al
  insertar; no se permiten duplicados por mayúsculas.
- **Sesión opaca en servidor:** se guarda **solo el SHA-256 del token**. Quien
  lea la tabla no puede reconstruir la cookie. El token se genera con
  `secrets.token_urlsafe(32)`.
- **Auditoría con actor textual + FK opcional:** `actor_username` es `NOT NULL`
  para preservar el rastro aunque la cuenta se elimine; `actor_account_id` es
  `NULL`-able. Decisión D7 (§15).
- **Fechas en `TIMESTAMPTZ`** (precedente 019) y en la aplicación siempre
  `datetime.now(timezone.utc)`. Los tests inyectan un reloj fijo mediante
  `access_time.py`; no se usa `datetime.utcnow()`.
- **Sin borrado de cuentas ni de auditoría por parte de la aplicación**; la
  purga solo afecta a auditoría > 12 meses y sesiones/intentos caducados.

### 2.2 Pasos de esquema (idempotentes, `schema_migrations`)

Se amplía `PG_SCHEMA_STEPS` en `consultorio/persistence/database.py` con los
pasos 5..9. Cada paso usa `CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT
EXISTS`, se ejecuta dentro del advisory lock existente `719019` y registra su
versión en `schema_migrations`. **No se modifica ningún paso 1..4.**

| Paso | Contenido |
|---|---|
| 5 | `users` + índice único `lower(username)` |
| 6 | `sessions` + índices de cuenta y expiración |
| 7 | `login_attempts` + índice de ventana |
| 8 | `audit_log` + índices de consulta |
| 9 | Índice de purga de auditoría (`occurred_at`) si no se creó en 8 |

```sql
-- Paso 5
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

-- Paso 6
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

-- Paso 7
CREATE TABLE IF NOT EXISTS login_attempts (
    id          BIGSERIAL PRIMARY KEY,
    username    TEXT        NOT NULL,
    account_id  BIGINT      REFERENCES users(id),
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    success     BOOLEAN     NOT NULL
);
CREATE INDEX IF NOT EXISTS login_attempts_window_idx
    ON login_attempts (lower(username), attempted_at);

-- Paso 8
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

-- Paso 9 (idempotente; mismo índice si el paso 8 ya lo creó)
CREATE INDEX IF NOT EXISTS audit_log_occurred_idx
    ON audit_log (occurred_at);
```

### 2.3 Restricciones que la BD garantiza

- Un `role` fuera del catálogo: rechazado por `users_role_check`.
- Un resultado o acción de auditoría fuera del catálogo: rechazado por
  `audit_log_*_check`.
- Dos sesiones con el mismo `token_hash`: rechazado por `UNIQUE`.
- Dos cuentas con el mismo usuario ignorando mayúsculas: rechazado por el
  índice único.
- Una cuenta que no existe no puede tener sesión ni intento con FK: rechazado.

### 2.4 Compatibilidad y migración de datos

- **No hay migración de datos de usuario:** no existían cuentas ni sesiones. El
  token no se convierte en cuenta.
- `users` no se siembra desde el esquema. Las dos cuentas se crean con el
  procedimiento operativo (§9).
- Las tablas nuevas no afectan a `appointments`, `automation_events` ni a los
  pasos 1..4. Un despliegue con datos de 018/019 sigue funcionando.
- Rollback documentado: las tablas nuevas son aditivas; revertir la aplicación
  deja tablas sin uso, no rompe datos existentes.

---

## 3. Credenciales y contraseñas

### 3.1 Hash

- `hashlib.scrypt(password, salt=salt, n=2**14, r=8, p=1, dklen=32)`; sal de 16
  bytes con `secrets.token_bytes(16)`; comparación con `hmac.compare_digest`.
- Formato almacenado:
  `scrypt$n=16384,r=8,p=1$<salt_b64>$<digest_b64>` (Base64 estándar). El
  prefijo permite migrar parámetros en el futuro sin romper hashes viejos.
- Parámetros centralizados en `password_service.py` como constantes; los tests
  los leen del módulo, no los duplican.
- `scrypt` es biblioteca estándar y cumple #1 de la constitución. **No se añade
  `passlib`, `argon2-cffi` ni `bcrypt`.**

### 3.2 Política de contraseñas (`validate_password`)

`validate_password` no devuelve textos: devuelve incumplimientos como **códigos
estables**. La capa web los traduce con `access_content`.

| Regla | Comprobación | Código estable | Constante en `access_content.py` |
|---|---|---|---|
| Longitud mínima 12 | `len(password) >= 12` | `too_short` | `ACCESS_PASSWORD_TOO_SHORT` |
| Distinta del usuario | `password.lower() != username.lower()` | `same_as_username` | `ACCESS_PASSWORD_SAME_AS_USERNAME` |
| Distinta de la inicial/temporal | `verify_password(password, previous_hash)` debe devolver `False` | `same_as_initial` | `ACCESS_PASSWORD_SAME_AS_INITIAL` |

**Contrato de `validate_password`:**

- Devuelve `list[str]` con los **códigos estables** de todos los incumplimientos
  aplicables, en este orden: `too_short`, `same_as_username`,
  `same_as_initial`. Lista vacía = contraseña válida.
- Una contraseña vacía o compuesta solo por espacios incumple la longitud
  mínima y se representa con el código `too_short`; **no se crea un literal
  nuevo** ni una regla adicional.

> **Fuente de verdad de los literales:** la Spec 020 (`specs/020_acceso-por-roles/spec.md`,
> tabla de textos contractuales aprobada 2026-11-18). Este plan no duplica el
> texto como contrato: referencia la constante de `access_content.py`, cuyo
> espejo es `tests/expected_content.py`.

- Se validan **todas** las reglas y se devuelven todos los incumplimientos
  visibles a la vez; el servicio devuelve la lista de códigos y la capa web los
  traduce con `access_content`.
- No se impone composición (mayúsculas/símbolos) porque la spec no lo pide;
  añadirlo sería una regla no aprobada.

### 3.3 Cambio obligatorio

- `must_change_password = TRUE` al crear la cuenta y al restablecer.
- Con la marca activa, el guard solo permite `GET/POST
  /cambio-obligatorio` y `POST /salir`; cualquier otra ruta interna responde
  `303` (GET) o `403` (POST) **sin ejecutar el handler**.

> **Exención no incluida en el guard de T13 (N3):** el guard de T13 **no**
> exime `/cambio-obligatorio` ni `/salir`. T16/T17 deben mantener esas rutas
> **fuera del blueprint protegido** o registrar una **exención explícita**
> antes de aplicar el guard. Si se aplica el guard sin esa exención, la marca
> activa provoca un bucle de redirección (`303 /cambio-obligatorio`) y deja
> `/salir` inaccesible.
- El cambio exitoso actualiza `password_hash`, `password_changed_at`,
  `must_change_password = FALSE`, `updated_at`, **rota el token de sesión**
  (nuevo token, misma cuenta) y registra `password_change/success`.
- El cambio fallido no modifica nada y se audita `password_change/failure` con
  `reason = validation_error`.

## 4. Sesión

### 4.1 Creación

```text
login válido
  → generar token (secrets.token_urlsafe(32))
  → token_hash = sha256(token).hexdigest()
  → csrf_token = secrets.token_urlsafe(32)
  → INSERT sessions(absolute_expires_at = now + SESSION_ABSOLUTE)
  → Set-Cookie: consultorio_session=<token>; HttpOnly; SameSite=Lax;
                Secure=<config>; Path=/
```

- **No se usa la cookie de sesión de Flask** (`session`) para autenticar: la
  verdad está en PostgreSQL. Esto permite revocar de verdad y no depende de
  `SECRET_KEY` para la autenticidad.
- La cookie no lleva `Domain` ni `Max-Age`: es de sesión de navegador; la
  expiración real la impone el servidor.

### 4.2 Validación y ventana deslizante

- En cada petición autenticada:
  1. `sha256(token)` → buscar sesión.
  2. Rechazar si no existe, `revoked_at IS NOT NULL`, o
     `now >= absolute_expires_at`.
  3. Rechazar si `now - last_seen_at > SESSION_IDLE` (30 min por defecto).
  4. Actualizar `last_seen_at = now` (una escritura por petición autenticada).
- `SESSION_IDLE` y `SESSION_ABSOLUTE` se leen de configuración; valores por
  defecto 1800 s y 28800 s. Se validan con los helpers existentes de
  `config.py` (enteros positivos).
- **Sesiones simultáneas permitidas:** no se borran otras sesiones de la cuenta
  al iniciar una nueva. Sí se revocan todas al restablecer contraseña (D13).

### 4.3 Cierre y revocación

- `POST /salir` con CSRF válido: `UPDATE sessions SET revoked_at = now()` y
  borrar la cookie (`Set-Cookie` con `Max-Age=0`), **aunque la auditoría falle**
  (excepción de RF-22). La auditoría es best-effort.
- Si PostgreSQL no responde en el logout: se intenta la revocación; si tampoco
  es posible, se borra igualmente la cookie y se responde `303 /acceso` con un
  aviso de que la sesión pudo no cerrarse en servidor. **Limitación declarada**
  (D18): sin BD no hay revocación real.
- Revocación administrativa: `session_service.revoke_all_for_account(account_id)`
  se usa en restablecimiento manual y en cambio de contraseña forzado.

### 4.4 Limpieza

- `session_service.delete_expired(now)` elimina sesiones con
  `absolute_expires_at < now - 1 día` o revocadas hace más de 1 día.
- Se invoca de forma **oportunista** tras un login correcto, con captura de
  excepción para no romper el login, y queda documentada para ejecución
  operativa periódica (§10).

## 5. CSRF

### 5.1 Dos mecanismos, un contrato

| Contexto | Token | Validación |
|---|---|---|
| Formularios autenticados | `sessions.csrf_token` (32 bytes URL-safe) | Se compara con la sesión cargada, `hmac.compare_digest` |
| Formulario de login (sin sesión) | Doble envío firmado: `nonce.signature` | `signature = HMAC-SHA256(secret, nonce)` |

- `login` usa doble envío firmado porque aún no hay sesión. El nonce va en una
  cookie `consultorio_csrf` (`HttpOnly=False`, `SameSite=Lax`, `Secure` según
  config) y en un campo oculto; el servidor verifica que campo y cookie
  coinciden y que la firma es válida.
- Secreto: `CSRF_SECRET` si está definido; si no, se deriva de `SECRET_KEY`.
  Si ninguno existe, la aplicación **no arranca** en producción (`RuntimeError`
  con mensaje claro) y en tests se exige un valor de test. No hay secreto por
  defecto embebido.
- Validación en **todo** `POST/PUT/PATCH/DELETE` interno. Un fallo devuelve
  `403` con `ACCESO_DENEGADO`, audita `access_denied` con
  `reason = csrf_invalid` y **no ejecuta** el handler.
- El token de sesión se rota al cambiar contraseña y al iniciar sesión.

### 5.2 Frontend

- `templates/auth/login.html` incluye `{{ csrf_field() }}` (macro) y
  `static/js/auth.js` reenvía el campo tal cual; no genera tokens en cliente.
- Los formularios de 018 (detalle, cancelar, reprogramar) incluyen el campo
  `csrf_token` desde `access_content`/context processor, y `static/js/admin.js`
  lo envía. **No se guarda ningún token en `localStorage`.**

---

## 6. Login, bloqueo y enumeración

### 6.1 Flujo

```text
POST /acceso (usuario, contraseña, csrf)
  → validar CSRF de login
  → normalizar username (trim + lower)
  → contar intentos fallidos en la ventana [now-15min, now]
        (solo los posteriores al último intento con success=TRUE, D6)
        si >= 5 → auditar login/denied (reason=blocked) → 429 mensaje bloqueo
                  (sin insertar intento, sin verificar contraseña)
  → buscar cuenta por lower(username)
  → verificar contraseña con scrypt (o hash ficticio si no existe, para
    tiempo constante)
  → fallo → TRANSACCIÓN ÚNICA: INSERT login_attempts(success=false) +
            audit_log login/failure (reason=invalid_credentials)
            → si falla la auditoría: rollback de intento y auditoría + propagar
              → 503 (sin intento, sin auditoría)
            → commit OK → 401 mensaje genérico
  → éxito → TRANSACCIÓN ÚNICA: INSERT login_attempts(success=true) (reinicia
            el conteo de fallos de la cuenta, D6) + crear sesión +
            audit_log login/success
            → si falla la auditoría: rollback de intento y sesión + propagar
              → 503 (sin sesión, sin intento, sin auditoría)
            → commit OK → limpieza oportunista de sesiones (§4.4, fuera de la
              transacción y best-effort) → 303 /interno (o /cambio-obligatorio
              si aplica)
```

- **Atomicidad del login (RF-22):** iniciar sesión es una **acción mutable**
  (spec, «Acción mutable»; RF-22). El intento y su auditoría se escriben en una
  **sola transacción**; en el éxito la sesión participa de esa misma
  transacción. Si la auditoría falla, se revierte todo el conjunto y se propaga
  el error; **nunca** queda sesión o intento sin auditoría. La limpieza
  oportunista de sesiones es posterior al commit y no puede romper el login.
- **CSRF inválido y bloqueo:** no insertan fila en `login_attempts`. La
  auditoría de la denegación mantiene el tratamiento ya definido en §5.1 y §8.2
  (el bloqueo se audita como `login/denied` con el identificador introducido,
  RF-15).

- **Mensaje único** ante usuario inexistente y contraseña incorrecta:
  `Usuario o contraseña incorrectos.` No se revela si la cuenta existe.
- Cuando la cuenta no existe se verifica contra un hash ficticio precalculado
  del mismo coste para reducir la diferencia temporal. Es una medida de
  mitigación, no una garantía absoluta; se declara como tal.
- El bloqueo se evalúa **antes** de verificar la contraseña.
- Cuenta bloqueada con contraseña correcta: sigue bloqueada hasta que expire la
  ventana (D6).
- **El login correcto reinicia el conteo/ventana de fallos de esa cuenta
  (D6 APROBADA, 2026-11-18).** Se implementa contando solo los fallos
  posteriores al último `login_attempts` con `success = TRUE` de la cuenta: el
  éxito ya se registra (§6.2) y actúa como marcador de reinicio. Los fallos
  anteriores a ese éxito dejan de contar.
- Un intento bloqueado no inserta fila (§6.2) y, por tanto, no alarga ni
  reinicia la ventana: el bloqueo vigente solo termina al expirar el plazo.
- Los parámetros 5 y 15 min se leen de configuración
  (`LOGIN_MAX_ATTEMPTS`, `LOGIN_WINDOW_SECONDS`).

### 6.2 Registro de intentos

- Toda verificación de credenciales que llega a comprobar contraseña inserta una
  fila, sea éxito o fallo, con `username` normalizado y `account_id` cuando se
  conoce.
- Los intentos bloqueados **no** insertan fila: si lo hicieran, un atacante
  podría extender indefinidamente el bloqueo con peticiones vacías. El bloqueo
  se refleja en auditoría.
- `login_attempts` se purga con la misma rutina de mantenimiento
  (`> 30 días`), documentada en §10.

## 7. Guard, rutas y códigos de respuesta

### 7.1 API del guard (`consultorio/web/access.py`)

```python
INTERNAL_ROLES: tuple[str, ...] = ("administrator", "psychologist")

def current_session() -> SessionContext | None
def require_session(*, roles: tuple[str, ...] = INTERNAL_ROLES,
                    audit_action: str | None = None,
                    methods: tuple[str, ...] = ("GET",)) -> SessionContext
def login_required(*, roles=INTERNAL_ROLES, audit_action=None,
                   methods=("GET",)) -> Callable
def protect_internal_blueprint(bp: Blueprint, *,
                               audit_action: str | None = None) -> None
def deny(reason: str, status: int) -> Response
```

- `protect_internal_blueprint` registra un `before_request` en el blueprint:
  resuelve sesión, aplica `must_change_password`, rol y CSRF, y deja el
  `SessionContext` en `flask.g.access_session` para que el handler audite la
  acción concreta.
- El decorador `login_required` se ofrece para rutas sueltas o blueprints que no
  puedan usar el `before_request` global.
- `audit_action` es el nombre de la acción de negocio a auditar cuando la
  petición llega al handler (p. ej. `appointment_detail`). La auditoría de la
  acción la hace el handler/servicio para poder incluir `resource_id` y
  resultado real; el guard solo audita denegaciones.
- `deny` centraliza el cuerpo, el código y las cabeceras para que toda
  denegación sea homogénea y auditable.

### 7.2 Rutas nuevas

| Método | Ruta | Acceso | Comportamiento |
|---|---|---|---|
| GET | `/acceso` | Público | Formulario de login; si ya hay sesión válida → `303 /interno` |
| POST | `/acceso` | Público + CSRF | Autentica; errores 401/429; éxito `303 /interno` o `/cambio-obligatorio` |
| POST | `/salir` | Sesión + CSRF | Revoca y `303 /acceso`; auditoría best-effort |
| GET | `/cambio-obligatorio` | Sesión con marca | Formulario de cambio; sin marca → `303 /interno` |
| POST | `/cambio-obligatorio` | Sesión con marca + CSRF | Valida política, actualiza, rota sesión, audita; `303 /interno` |
| GET | `/interno` | Sesión + rol + sin marca | **Landing mínima** con enlaces a 018 y cierre de sesión (D17) |

- Ninguna ruta interna es accesible sin sesión. `/interno` no es un panel de
  administración: no lista pacientes ni citas; solo orienta y permite cerrar
  sesión.
- **Sin redirecciones abiertas:** el parámetro `next` solo se acepta si empieza
  por `/` y no por `//`; en cualquier otro caso se ignora y se va a `/interno`.

### 7.3 Códigos y mensajes

| Situación | Código | Cuerpo |
|---|---|---|
| Sin sesión / sesión inválida o expirada | `401` | `Tu sesión expiró. Inicia sesión de nuevo.` + enlace `/acceso` |
| Rol no autorizado | `403` | `No tienes acceso a esta sección.` |
| CSRF inválido | `403` | `No tienes acceso a esta sección.` |
| `must_change_password` en GET | `303` | `Location: /cambio-obligatorio` |
| `must_change_password` en POST | `403` | `No tienes acceso a esta sección.` (sin efectos) |
| Credenciales incorrectas | `401` | `Usuario o contraseña incorrectos.` |
| Bloqueo activo | `429` | `Demasiados intentos. Inténtalo de nuevo más tarde.` |
| Error de persistencia o auditoría en acción mutable | `503` | `No pudimos completar la operación. Inténtalo de nuevo.` |

- Los literales viven en `consultorio/content/access_content.py` y su espejo en
  `tests/expected_content.py`. Cambiar uno exige PR de spec primero.
- Los códigos `401/403/429/503` son los ya usados por el proyecto (018/019);
  no se introduce un esquema nuevo.

> **RF-19 — vía segura (parcial en T13):** T13 cumple el cuerpo del `403` con
> `ACCESS_DENIED` (`No tienes acceso a esta sección.`), pero la «vía para iniciar
> sesión o volver a una pantalla segura» de RF-19 queda **parcial** en T13. Debe
> resolverse y verificarse en T15 (`/acceso`), T17 (`/interno` y salida) y T18
> (enlaces en las páginas 018), y confirmarse en el cierre (T26–T28). **No se
> modifica el texto contractual.**

### 7.4 Cabeceras de páginas internas

- `after_request` del blueprint protegido (y de `auth`) añade:
  - `Cache-Control: no-store`
  - `Referrer-Policy: no-referrer`
- Se aplican también a `401/403/429`. Se mantiene `X-Content-Type-Options`
  si ya lo añade la app; no se duplica.
- `/acceso` también lleva `no-store` para no cachear el formulario con token
  CSRF.

---

## 8. Auditoría

### 8.1 Contrato de entrada (`audit_service.AuditEntry`)

```python
@dataclass(frozen=True)
class AuditEntry:
    action: str            # catálogo de §2.2
    result: str            # success | denied | failure | partial | pending
    actor_username: str    # siempre presente
    actor_account_id: int | None
    resource_type: str | None = None   # "appointment" | None
    resource_id: str | None = None     # referencia de cita, nunca PII
    reason: str | None = None          # código corto, no texto libre
    occurred_at: datetime | None = None  # UTC; por defecto now(UTC)
```

- `reason` usa el catálogo cerrado: `invalid_credentials`, `blocked`,
  `csrf_invalid`, `session_expired`, `role_denied`, `must_change_password`,
  `validation_error`, `slot_taken`, `not_found`, `audit_unavailable`,
  `persistence_unavailable`, `create_failed`, `manual_reset`, `provisioning`.
- **Prohibido** guardar nombre, teléfono, correo, motivo de consulta o cualquier
  dato clínico. `resource_id` es la referencia interna de la cita ya usada en
  018; no se añaden campos de paciente.
- **Acciones con sesión:** `actor_username` se toma de la sesión/cuenta
  autenticada, nunca del formulario.
- **Login (éxito, fallo, bloqueo o CSRF inválido):** no hay sesión; la entrada
  usa el **identificador introducido normalizado** (`trim + lower`) y, en el
  éxito, la cuenta resuelta. Si el identificador normalizado está vacío, **no**
  se crea entrada (RF-16) y no se inventa un actor. Se registra el identificador,
  nunca la contraseña (RF-15).
- **Denegaciones de acceso sin sesión (RF-16):** una denegación por cookie
  ausente, inválida, expirada o revocada responde `401` pero **no** se audita,
  porque no existe actor identificable. **No** se usa un actor ficticio
  (`anonymous` u otro). El **login es la excepción prevista por RF-15**: en
  fallo, bloqueo o CSRF inválido se audita el identificador introducido, no una
  sesión inexistente. Las denegaciones **con sesión identificable** (rol no
  autorizado, CSRF inválido, `must_change_password` en método mutable) sí se
  auditan como `access_denied` (§8.4).

### 8.2 Modos de escritura

| Modo | Uso | Garantía |
|---|---|---|
| `write(entry)` | Acciones no transaccionales (cambio de contraseña y denegaciones) | Inserta y confirma; si falla, propaga |
| `write_in_transaction(conn, entry)` | Acciones que participan en una transacción única: cancelación 010, reprogramación y **login (intento + sesión + auditoría)** | Inserta en **la misma** transacción; el commit/rollback decide ambos efectos. En login, el rollback revierte intento y, en el éxito, también la sesión |
| `write_best_effort(entry)` | Logout (excepción de RF-22) y lecturas internas (`agenda_view`, `appointment_detail`) | Captura el error, registra un `WARNING` en el log de aplicación y no impide la operación |

**Fail-closed (RF-22):** en acciones mutables, si `write` o
`write_in_transaction` fallan, se hace `rollback` del efecto de negocio y se
responde `503` con el mensaje de error de operación. Nunca «éxito con auditoría
perdida». **El login es una acción mutable y está incluido**: si falla la
auditoría, se revierten el intento y —en el éxito— la sesión creada, y se
propaga el error. La **única excepción de RF-22 sigue siendo el cierre de
sesión** (§8.5); las lecturas internas no son acciones mutables y mantienen su
auditoría best-effort (D8 no adoptada).

> **Nota técnica — fallo de auditoría en login (H-1):** `login_service` traduce
> cualquier fallo de `audit_service.write`/`write_in_transaction` a
> `AuditUnavailable` (definido en `consultorio/errors.py`), preservando la causa.
> La ruta `/acceso` mapea `PersistenceUnavailable` y `AuditUnavailable` a `503`
> con `ACCESS_OPERATION_FAILED`, **sin** capturar `Exception` genérica. Coherente
> con RF-22/CL-11 y TC-020-030: el login sigue siendo fail-closed y no deja
> sesión, intento ni auditoría parciales.

> **Alcance de `access_denied` (RF-16):** `write(entry)` audita las denegaciones
> **con sesión identificable** (rol no autorizado, CSRF inválido y
> `must_change_password` en método mutable). El `401` por cookie
> ausente/inválida/expirada/revocada **no** se audita: no hay actor
> identificable y RF-16 prohíbe entradas sin actor; no se inventa un actor
> (`anonymous`).

> **D8 NO ADOPTADA (2026-11-18).** No se extiende el fail-closed a las lecturas
> internas. Para `agenda_view` y `appointment_detail` la auditoría es
> **best-effort**: el handler usa `write_best_effort(entry)` (o una captura
> equivalente de la excepción del `INSERT`). Si el insert de auditoría falla, se
> registra un `WARNING` en el log de aplicación —acción, actor y `reason`, sin
> datos de paciente— y **la lectura continúa** con su respuesta normal. El
> contrato fail-closed de las mutaciones no cambia.

### 8.3 Integración con 018 y atomicidad

**Cancelación (Spec 010/018).** La cancelación ya es una transacción única en
`appointments_repository.update_appointment_status_with_pending_event`. Se
añade un parámetro opcional `audit_entry: AuditEntry | None = None`:

- si se pasa, el `INSERT audit_log` ocurre dentro de la misma transacción, tras
  el `UPDATE` del estado;
- si el `INSERT` falla, se hace `rollback` y no se cancela;
- la firma actual sigue funcionando para llamadas sin auditoría (tests viejos),
  pero **las rutas web de 020 siempre pasan `audit_entry`**.

**Reprogramación (Model A: cancelar + crear).** Son dos transacciones
distintas, por lo que no hay atomicidad única posible sin rediseñar 010.
Estrategia en dos fases (D9):

1. Antes de ejecutar efectos, `write(AuditEntry(action='appointment_reschedule',
   result='pending', ...))`. Si falla → `503`, no se toca nada.
2. Se ejecuta la cancelación + creación con sus transacciones actuales.
3. Al finalizar, `UPDATE audit_log SET result='success'|'partial'` según hayan
   ido ambos pasos, con `reason` si hubo fallo parcial.

- Limitación declarada: entre 1 y 3 puede quedar un registro `pending` si el
  proceso muere. La consulta técnica los muestra; no se ocultan.
- Si el paso 3 falla tras efectos correctos, se responde `503` aunque la cita
  se haya modificado: el estado real manda y el `pending` queda visible para
  investigación. Se documenta en la evidencia.

### 8.4 Acciones auditadas

| Acción | Momento | Resultado |
|---|---|---|
| `login` | Cada verificación de credenciales / bloqueo | `success`, `failure`, `denied` |
| `logout` | Cierre de sesión | `success` (best-effort) |
| `password_change` | Cambio obligatorio/voluntario | `success`, `failure` |
| `account_provisioned` | Procedimiento operativo | `success` |
| `password_reset` | Restablecimiento manual | `success` |
| `agenda_view` | Consulta de agenda (011/012, fase B) | `success`, `denied`; **best-effort** en lectura (D8 no adoptada) |
| `appointment_detail` | Apertura detalle 018 | `success`, `not_found`; **best-effort** en lectura (D8 no adoptada) |
| `appointment_cancel` | Cancelación 018 | `success`, `failure` |
| `appointment_reschedule` | Reprogramación 018 | `pending`, `success`, `partial` |
| `access_denied` | Guard **con sesión identificable**: rol no autorizado, CSRF inválido y `must_change_password` en método mutable. El **401 sin sesión no se audita** (RF-16: no hay actor) | `denied` |

### 8.5 Excepción de logout

- Orden: **revocar primero**, auditar después con `write_best_effort`.
- Si la revocación falla por BD caída, se borra la cookie y se informa del
  riesgo; no se bloquea al usuario dentro de la aplicación.
- No se invierte el orden para «garantizar auditoría»: dejaría sesiones vivas.

### 8.6 Consulta técnica (sin pantalla)

- `audit_service.query(filters)` con filtros por rango UTC, actor, acción y
  resultado; devuelve filas ordenadas por `occurred_at DESC` con `LIMIT`
  obligatorio (por defecto 200, máximo 1000).
- Se expone como función de biblioteca y como comando documentado en
  `docs/operaciones/auditoria-020.md` (script de solo lectura). **No hay ruta
  web ni plantilla de auditoría**: la spec prohíbe pantalla.
- La consulta no modifica datos y no requiere rol adicional.

---

## 9. Retirada del token y arranque seguro

### 9.1 Qué se elimina

- `CONSULTORIO_ADMIN_TOKEN` de `config.py` (lectura y validación).
- Las tres vías de `web/admin.py`: `?token=` en GET, cabecera
  `X-Admin-Token` y campo oculto `admin_token`. Se eliminan también sus tests y
  el literal de token de `admin_content.py`/`expected_content.py` que la 020
  sustituye.
- Ningún `if token` residual. Si quedara una rama «modo token», se considera
  incumplimiento de RF-17.

### 9.2 Corte

- Es un **corte seco**, sin convivencia (RF-17): en el mismo commit que activa
  sesión/roles se retira el token.
- Al arrancar con `CONSULTORIO_ADMIN_TOKEN` definido, la aplicación **no falla**
  (para no romper despliegues que aún la tengan en el entorno) pero **la ignora**
  y registra un `WARNING`: `CONSULTORIO_ADMIN_TOKEN está definida y ya no se
  usa; retírala del entorno.` Esto evita un fallo de arranque por una variable
  obsoleta y deja evidencia operativa. **No** se reactiva el token.
- Un test comprueba que la variable definida no habilita ninguna ruta ni cambia
  respuestas (401 sin sesión igual que sin variable).

### 9.3 Configuración nueva

| Variable | Defecto | Validación |
|---|---|---|
| `SESSION_IDLE_SECONDS` | `1800` | entero > 0 |
| `SESSION_ABSOLUTE_SECONDS` | `28800` | entero > 0 y > idle |
| `LOGIN_MAX_ATTEMPTS` | `5` | entero ≥ 1 |
| `LOGIN_WINDOW_SECONDS` | `900` | entero > 0 |
| `SESSION_COOKIE_SECURE` | `True` | booleano; en test `False` por HTTP local |
| `CSRF_SECRET` | sin defecto | obligatorio si no hay `SECRET_KEY` |
| `AUDIT_RETENTION_DAYS` | `365` | entero ≥ 1 |

- En producción, `SESSION_COOKIE_SECURE=True` no es opcional (RNF-2). El
  arranque falla si `APP_ENV=production` y `SESSION_COOKIE_SECURE=False`.
- Los secretos se leen del entorno; **ninguno** se escribe en el repositorio.

### 9.4 Corte seguro en producción (Neon/Render)

Orden obligatorio; no se altera sin aprobación:

1. **Migraciones del esquema.** Ejecutar `PG_SCHEMA_STEPS` (pasos 5..9) contra
   la base de Neon con el advisory lock existente y verificar el registro en
   `schema_migrations`. Las tablas son aditivas: la versión anterior de la
   aplicación sigue funcionando mientras tanto.
2. **Aprovisionar las dos cuentas en la base real.** Crear `administrator` y
   `psychologist` con `access_service.provision_account`, contraseña temporal
   entregada por canal seguro, `must_change_password=TRUE` y auditoría
   `account_provisioned`. **Sin secretos en el repositorio:** la temporal no se
   escribe en `docs/`, `MEMORY.md`, variables de build ni mensajes de commit.
3. **Desplegar la versión con acceso por sesión.** Solo después de 1 y 2. El
   despliegue retira la autorización por token en todas las rutas internas
   (RF-17).
4. **Verificar en producción.** Iniciar sesión con las dos cuentas, completar el
   cambio obligatorio, comprobar que el área admin responde con sesión y que el
   token antiguo ya **no** autoriza por ninguna vía (`?token=`,
   `X-Admin-Token`, campo `admin_token`). Registrar la evidencia.
5. **Retirar `CONSULTORIO_ADMIN_TOKEN` del entorno de Render.** Reiniciar el
   servicio y confirmar que la aplicación arranca sin la variable.

**Regla bloqueante:** **no se despliega 020 sin las cuentas provisionadas**. El
token deja de autorizar con el nuevo despliegue; si las cuentas no existen, el
área de administración queda **inaccesible** y no hay vía de recuperación por
token. Si los pasos 1–2 fallan, se detiene el corte y se mantiene la versión
anterior.

- Rollback: revertir el despliegue a la versión con token. Las tablas nuevas son
  aditivas y pueden quedar sin uso; no se borran datos en el rollback.
- El runbook completo se entrega en `docs/operaciones/acceso-020.md` (T22).

---

## 10. Aprovisionamiento operativo y restablecimiento

No hay interfaz de gestión de usuarios (fuera de alcance de la Spec 020). Se
documenta en `docs/operaciones/acceso-020.md` y se implementa como función de
servicio invocable desde un script, no desde HTTP.

### 10.1 Crear las dos cuentas

```text
admin:        rol administrator, contraseña temporal, must_change_password=TRUE
psicologa:    rol psychologist,  contraseña temporal, must_change_password=TRUE
```

- `access_service.provision_account(username, role, temporary_password)`:
  valida rol, política de contraseña temporal, inserta con hash scrypt,
  `must_change_password=TRUE` y audita `account_provisioned/success` con
  `reason='provisioning'`.
- Idempotencia: si la cuenta ya existe, **no** se sobrescribe; devuelve error
  controlado y se documenta el procedimiento de restablecimiento.
- La contraseña temporal se entrega por canal seguro fuera del repositorio; la
  documentación usa marcadores `<TEMPORAL_ADMIN>` / `<TEMPORAL_PSICOLOGA>`, sin
  valores reales.
- El script no forma parte de la app web ni abre puertos.

### 10.2 Restablecimiento manual

- `access_service.reset_password(username, temporary_password)`:
  actualiza hash, `must_change_password=TRUE`, `password_changed_at=NULL`,
  `updated_at`, **revoca todas las sesiones de la cuenta** (D13) y audita
  `password_reset/success` con `reason='manual_reset'`.
- Requiere que la cuenta exista; si no, error controlado sin filtrar detalles
  por HTTP (no hay HTTP).
- No se permite restablecer a la misma contraseña anterior (se verifica contra
  el hash previo).

### 10.3 Prohibiciones

- No se guardan contraseñas, hashes ni temporales en `MEMORY.md`, `docs/` ni
  mensajes de commit.
- No se crean cuentas automáticamente al arrancar la aplicación.

---

## 11. Retención y mantenimiento

| Dato | Retención | Mecanismo | Responsable |
|---|---|---|---|
| `audit_log` | 12 meses (`AUDIT_RETENTION_DAYS=365`) | `audit_service.purge_older_than(now)` con `DELETE ... WHERE occurred_at < now - 365 días` por lotes; invocación operativa mensual documentada | Operación (script) |
| `sessions` expiradas/revocadas | 1 día tras expirar/revocar | `session_service.delete_expired(now)` oportunista tras login correcto | Aplicación |
| `login_attempts` | 30 días | `login_service.purge_older_than(now)` en la misma rutina de mantenimiento | Operación (script) |

- La purga de auditoría **no** se ejecuta en cada petición: es un script
  explícito, con `--dry-run`, que informa cuántas filas borraría. Se documenta
  en `docs/operaciones/auditoria-020.md`.
- Antes de la primera purga real se exige copia de seguridad de la BD (política
  operativa existente de 019). Sin copia, el script se niega a borrar.
- La purga no borra por `actor` ni por `result`; solo por antigüedad. Borrar
  selectivamente sería una decisión nueva no cubierta por la spec.

## 12. Seguridad y amenazas

| Amenaza | Mitigación | Verificación |
|---|---|---|
| Enumeración de usuarios | Mensaje único; hash ficticio con coste equivalente; mismo código 401 | Test de respuesta y tiempo cualitativo |
| Fijación de sesión | Token generado en servidor al autenticar; rotación en login y cambio de contraseña; nunca se acepta token del cliente | Test: token previo no válido tras login |
| CSRF | Token de sesión + doble envío firmado en login; validación en todo método mutable | Matriz POST sin/con token |
| Fuerza bruta | 5 intentos / 15 min por cuenta; bloqueo antes de verificar; intentos bloqueados sin fila | Test de ventana y de no extensión |
| Robo de cookie | `HttpOnly`, `SameSite=Lax`, `Secure` en producción; `no-store`; sin token en URL | Inspección de `Set-Cookie` + tests |
| Logs con datos sensibles | Auditoría sin PII clínica; `reason` de catálogo cerrado; errores sin contraseña | Revisión de contrato y test de campos |
| Auditoría evadida | Fail-closed en mutaciones (RF-22); rollback si falla el insert | Test de fallo simulado de auditoría |
| Salto de `must_change_password` | Guard bloquea todo salvo cambio y logout | Matriz GET/POST |
| Redirección abierta | `next` solo local y con `/` inicial, nunca `//` | Test con `next` externo |
| Escalada de rol | Un rol por cuenta por esquema; comprobación en guard | Matriz rol × ruta |

- **Contraseñas en memoria:** se comparan y se descartan; no se registran ni se
  incluyen en `repr` de dataclasses (usar `field(repr=False)` en servicios).
- **Cabeceras:** `no-store` impide que el navegador conserve detalle de cita.
- **Riesgo residual aceptado:** un `pending` de reprogramación puede quedar sin
  cerrar si el proceso muere; se declara y se detecta por consulta técnica.

## 13. Archivos y componentes afectados

### 13.1 Nuevos

| Archivo | Contenido |
|---|---|
| `consultorio/content/access_content.py` | Literales de login, cambio, denegación, bloqueo y error de operación |
| `consultorio/persistence/access_repository.py` | SQL de cuentas, sesiones, intentos y auditoría |
| `consultorio/services/access_time.py` | `now_utc()` inyectable |
| `consultorio/services/password_service.py` | scrypt, política, verificación |
| `consultorio/services/session_service.py` | Alta/validación/rotación/revocación/limpieza |
| `consultorio/services/login_service.py` | Credenciales, bloqueo, alta de sesión |
| `consultorio/services/csrf_service.py` | Token de sesión y de login |
| `consultorio/services/audit_service.py` | Contrato, escritura, consulta, purga |
| `consultorio/services/access_service.py` | Aprovisionamiento y restablecimiento |
| `consultorio/web/access.py` | Guard, roles, cabeceras, denegación |
| `consultorio/web/auth.py` | Rutas `/acceso`, `/salir`, `/cambio-obligatorio`, `/interno` |
| `templates/auth/login.html` | Formulario de acceso |
| `templates/auth/change_password.html` | Cambio obligatorio |
| `templates/auth/internal_home.html` | Landing mínima |
| `templates/errors/access_denied.html` | Denegación sin datos |
| `static/js/auth.js` | Envío y estados de acceso |
| `docs/operaciones/acceso-020.md` | Cuentas, restablecimiento, secretos |
| `docs/operaciones/auditoria-020.md` | Consulta y purga |

### 13.2 Modificados

| Archivo | Cambio |
|---|---|
| `consultorio/__init__.py` | Registrar `auth`; registrar guard en `admin`; retirar `admin_token` del contexto |
| `consultorio/config.py` | Nuevas variables; eliminar `CONSULTORIO_ADMIN_TOKEN` |
| `consultorio/persistence/database.py` | Pasos 5..9 |
| `consultorio/persistence/appointments_repository.py` | Parámetro opcional `audit_entry` |
| `consultorio/web/admin.py` | Guard por sesión/rol; sin token; auditoría de detalle/cancelar/reprogramar; CSRF |
| `consultorio/content/admin_content.py` | Retirar textos de token; enlace a `/acceso` |
| `templates/admin/appointment_detail.html` | Sin campo `admin_token`; con `csrf_token`; enlace de cierre |
| `templates/admin/result.html` | Estados de sesión expirada/denegada |
| `static/js/admin.js` | Enviar CSRF; manejar 401/403 |
| `templates/base.html` | Enlace discreto a `/acceso` si no hay sesión (solo interno) |
| `tests/conftest.py` | Fixtures de cuentas, sesión, CSRF y BD de test |
| `tests/test_admin_routes.py` | Sustituir token por sesión; adaptar TC-018-001 |
| `tests/expected_content.py` | Literales 020 y retirada de textos de token |
| `docs/operaciones/postgresql.md` | Referencia a las tablas nuevas |

---

## 14. Estrategia de pruebas (`pytest`)

### 14.1 Reglas

- **PostgreSQL real**, nunca SQLite: `TEST_DATABASE_URL` obligatoria. Si falta,
  `pytest_configure` falla (comportamiento ya existente en `conftest.py`); **no
  se añade `skip`**.
- Aislamiento por esquema temporal por test (mecanismo 019). Cada test crea su
  esquema, ejecuta `PG_SCHEMA_STEPS` y lo destruye.
- Reloj inyectado: `access_time` con `freeze()` fijo en `2026-11-18T10:00:00Z`
  para expiraciones, bloqueo y ventanas.
- Tests deterministas: nada depende de la fecha real ni de orden de ejecución.
- Nombres `test_hu_020_*` cuando verifican criterios de aceptación.
- Sin mocks de la BD para las reglas de integridad: se prueba contra PostgreSQL.

### 14.2 Matriz rol × ruta (obligatoria)

| Ruta | Anónimo | Sesión `must_change` | `psychologist` | `administrator` |
|---|---|---|---|---|
| `GET /interno` | 401 | 303 cambio | 200 | 200 |
| `GET /admin/citas/<ref>` | 401 | 303 cambio | 200 | 200 |
| `POST /admin/citas/<ref>/cancelar` | 401 | 403 | 200/303 | 200/303 |
| `POST /admin/citas/<ref>/reprogramar` | 401 | 403 | 200/303 | 200/303 |
| `GET /admin/…` inexistente | 401 | 303 | 404 | 404 |

- Se prueba con y sin CSRF en cada POST.
- Se prueba sesión expirada por inactividad y por duración absoluta.

### 14.3 Casos por área

| ID | Área | Caso |
|---|---|---|
| TC-020-001 | Baseline | Suite completa previa sin regresiones; registrar recuento real |
| TC-020-002 | Contenido | Literales de `access_content` coinciden con `expected_content` |
| TC-020-003 | Esquema | Pasos 5..9 idempotentes (doble ejecución) |
| TC-020-004 | Esquema | `CHECK` de rol y de auditoría rechazan valores inválidos |
| TC-020-005 | Esquema | Único `lower(username)` y único `token_hash` |
| TC-020-006 | Password | Hash no contiene la contraseña; verificación correcta/incorrecta |
| TC-020-007 | Password | Política: <12, igual a usuario, igual a temporal |
| TC-020-008 | Sesión | Token válido resuelve cuenta y rol |
| TC-020-009 | Sesión | Expiración por inactividad a los 30 min |
| TC-020-010 | Sesión | Expiración absoluta a las 8 h con actividad |
| TC-020-011 | Sesión | Revocada no valida; token en BD no es el de la cookie |
| TC-020-012 | Sesión | Rotación al cambiar contraseña invalida el token anterior |
| TC-020-013 | Login | Credenciales correctas crean sesión y auditan `success` |
| TC-020-014 | Login | Usuario inexistente y contraseña mala dan el mismo 401/mensaje |
| TC-020-015 | Login | 5 fallos bloquean; el 6.º con contraseña correcta sigue bloqueado |
| TC-020-016 | Login | Tras 15 min el bloqueo expira y permite acceso |
| TC-020-017 | Login | Intentos bloqueados no insertan filas ni extienden la ventana |
| TC-020-018 | Login | Éxito reinicia el conteo de fallos |
| TC-020-019 | CSRF | POST interno sin token → 403 y sin efectos |
| TC-020-020 | CSRF | Token de otra sesión → 403 |
| TC-020-021 | CSRF | Login sin doble envío o firma inválida → 403 |
| TC-020-022 | Guard | Sin cookie → 401 + mensaje + enlace |
| TC-020-023 | Guard | `must_change` GET → 303; POST → 403 sin efectos |
| TC-020-024 | Guard | Rol no autorizado → 403 auditado |
| TC-020-025 | Matriz | Matriz §14.2 completa |
| TC-020-026 | 018 | Detalle accesible con sesión; sin token en URL/cabecera/campo |
| TC-020-027 | 018 | Cancelación con sesión mantiene reglas y literales de 010/018 |
| TC-020-028 | 018 | Reprogramación con sesión mantiene reglas de 018 |
| TC-020-029 | Auditoría | Contrato: campos obligatorios y ausencia de PII |
| TC-020-030 | Auditoría | Fallo de insert de auditoría en acción mutable → rollback y 503. Incluye login: fallo de auditoría en éxito y en fallo → sin sesión, sin intento, sin auditoría y excepción/503 |
| TC-020-031 | Auditoría | Cancelación: auditoría y estado en la misma transacción |
| TC-020-032 | Auditoría | Reprogramación: `pending` → `success`/`partial` |
| TC-020-033 | Auditoría | Logout revoca aunque falle la auditoría |
| TC-020-034 | Retención | Purga borra solo > 365 días; `--dry-run` no borra |
| TC-020-035 | Limpieza | Sesiones expiradas se eliminan tras login correcto |
| TC-020-036 | Cabeceras | `no-store` + `no-referrer` en 200/401/403/429 internos |
| TC-020-037 | Token | Variable definida no habilita nada; no hay ramas de token |
| TC-020-038 | Regresión | 004/005/006/010/017/018/019 siguen PASS |
| TC-020-039 | Operación | Documentos de aprovisionamiento, runbook de corte y auditoría sin secretos |
| TC-020-040 | Agenda | Guard probado con blueprint de test (RF-7/RF-11, pendiente E2E) |
| TC-020-041 | Suite | Suite completa final con recuento y 0 skip |
| TC-020-042 | QA | Informe QA con checklist y capturas |
| TC-020-043 | Auditoría | Lectura (`appointment_detail`/`agenda_view`) con fallo de auditoría continúa y registra `WARNING` (D8 no adoptada) |

### 14.4 Evidencias

- Salida de `python -m pytest -q` antes y después (recuento exacto).
- Log de aplicación del `WARNING` de auditoría best-effort en lectura
  (TC-020-043), sin datos de paciente.
- Capturas: login, error de credenciales, bloqueo, cambio obligatorio, `/interno`,
  detalle 018 autenticado, 403 por rol y 401 sin sesión.
- Capturas en `docs/evidencias/hu-020/` con checkbox en criterios de aceptación.

## 15. Trazabilidad

### 15.1 RF → tareas → pruebas

La numeración se corresponde **exactamente** con `spec.md` (RF-1..RF-22).

| RF | Tema | Tareas | Pruebas |
|---|---|---|---|
| RF-1 | Denegar el área interna sin sesión válida | T13, T17, T18, T23 | TC-020-013/022/025 |
| RF-2 | Inicio de sesión válido con cuenta y rol | T7, T8, T9, T14, T15 | TC-020-006/008/013 |
| RF-3 | Credenciales inválidas sin revelar la cuenta | T2, T14, T15 | TC-020-014 |
| RF-4 | Cierre invalida solo la sesión actual | T9, T10, T17 | TC-020-011/033 |
| RF-5 | Expiración por inactividad (30 min) y total (8 h) | T4, T5, T9 | TC-020-009/010 |
| RF-6 | Bloqueo tras 5 intentos durante 15 min; el éxito reinicia el conteo (D6) | T4, T6, T14 | TC-020-015/016/017/018 |
| RF-7 | Agenda solo para administrador y psicólogo | T13, T23 | TC-020-025/040 (**E2E pendiente**) |
| RF-8 | Detalle de cita 018 para ambos roles | T18, T25 | TC-020-025/026 |
| RF-9 | Cancelar y reprogramar 018 para ambos roles | T18, T25 | TC-020-025/027/028 |
| RF-10 | Acción no permitida: denegar sin efectos ni revelar | T13, T18, T25 | TC-020-024/025 |
| RF-11 | Fechas pasadas y futuras sin restricción nueva | T13, T24 | TC-020-040 (**E2E pendiente**) |
| RF-12 | Mostrar únicamente las acciones del rol (T13 verifica **solo autorización por rol**; **la visualización corresponde a T17/T18**) | T13, T17, T18 | TC-020-025/036 |
| RF-13 | CSRF en toda acción mutable | T11, T15, T16, T18 | TC-020-019/020/021 |
| RF-14 | Auditoría de acciones internas relevantes (lecturas best-effort, D8 no adoptada) | T12, T19, T24 | TC-020-029/031/032/043 |
| RF-15 | Auditoría de intento fallido/denegado sin contraseña | T12, T14 | TC-020-014/029 |
| RF-16 | Auditoría siempre atribuible a una cuenta | T6, T12, T19 | TC-020-029 |
| RF-17 | Retirada total del token compartido | T20 | TC-020-037 |
| RF-18 | Conservar reglas, flujos y literales de 011/012/018 | T18, T19, T26 | TC-020-027/028/038 |
| RF-19 | Mensajes de denegación en español sin datos de terceros | T2, T13, T15, T18 | TC-020-002/022/024 |
| RF-20 | Cambio obligatorio en primer acceso y tras reset | T3, T7, T8, T16, T22 | TC-020-007/023/039 |
| RF-21 | Exactamente un rol por cuenta | T5, T7, T8 | TC-020-004/005 |
| RF-22 | Fail-closed de auditoría en acciones mutables, incluido el login (excepción: cierre de sesión) | T12, T14, T15, T17, T19 | TC-020-030/033 |

### 15.2 RNF y casos límite

La numeración se corresponde **exactamente** con `spec.md`
(RNF-1..RNF-15, CL-1..CL-13).

| RNF/CL | Tema | Tareas | Pruebas |
|---|---|---|---|
| RNF-1 | Hash lento con sal única por cuenta | T3 | TC-020-006 |
| RNF-2 | Cookie `HttpOnly`, `SameSite` restrictivo y `Secure` en producción | T4, T5, T9, T15 | TC-020-008/036 |
| RNF-3 | CSRF impredecible ligado a la sesión | T11, T13, T18 | TC-020-019/020/021 |
| RNF-4 | Identificador de sesión impredecible y renovado al iniciar | T9, T10, T16 | TC-020-008/012 |
| RNF-5 | Expiración e invalidación configurables y en servidor | T4, T9, T10 | TC-020-009/010/011 |
| RNF-6 | Bloqueo configurable, auditable y sin revelar la cuenta | T4, T14 | TC-020-015/016 |
| RNF-7 | Sin secretos en logs, errores ni respuestas | T12, T21, T22 | TC-020-029/039 |
| RNF-8 | Trazabilidad y retención de auditoría (12 meses) | T6, T12, T21 | TC-020-029/034/043 |
| RNF-9 | Instantes en UTC y visualización en `America/Bogota` | T4, T12, T21, T24 | TC-020-029 |
| RNF-10 | Integridad de citas y regresión de specs previas | T1, T25, T26 | TC-020-001/038/041 |
| RNF-11 | Sin dependencias nuevas injustificadas | T3, T22 | Revisión + TC-020-039 |
| RNF-12 | Interfaz en español, contraste AA y estados reales | T2, T15, T27 | TC-020-002 + QA visual |
| RNF-13 | Cobertura `pytest` de toda la funcionalidad | T1, T25, T26, T28 | TC-020-001/041 |
| RNF-14 | `Cache-Control: no-store` y `Referrer-Policy: no-referrer` | T13 | TC-020-036 |
| RNF-15 | Política de contraseñas (≥12, distinta de usuario e inicial/temporal) | T3, T16 | TC-020-007 |
| CL-1 | Sesión expirada o cerrada al enviar una acción mutable | T9, T13 | TC-020-009/022 |
| CL-2 | Doble clic o doble envío en cancelar/reprogramar | T11, T18 | TC-020-019/027 |
| CL-3 | Cookie manipulada, inventada o reutilizada tras cerrar sesión | T5, T9, T10 | TC-020-011 |
| CL-4 | Enlace antiguo `?token=` o cabecera de token compartido | T20 | TC-020-037 |
| CL-5 | Rol válido intentando una acción reservada a otro rol | T13, T18, T25 | TC-020-024/025 |
| CL-6 | Cuenta sin rol o con rol desconocido | T5, T7 | TC-020-004/005 |
| CL-7 | Bloqueo vigente con credenciales correctas | T14 | TC-020-015 |
| CL-8 | Operación concurrente sobre la misma cita | T19 | TC-020-031/032 |
| CL-9 | Fecha inválida, sin citas o cambio rápido de fecha | T24 | TC-020-040 |
| CL-10 | Navegador sin cookies o con cookies bloqueadas | T9, T13, T15 | TC-020-022 |
| CL-11 | Fallo de auditoría o de BD en una acción mutable (incluido login) | T12, T14, T15, T19 | TC-020-030 |
| CL-12 | Cierre de una sesión con otra sesión abierta | T10, T17 | TC-020-011/033 |
| CL-13 | Primer acceso con contraseña inicial o temporal | T3, T16 | TC-020-007/023 |

---

## 16. Riesgos y limitaciones

| Riesgo | Impacto | Mitigación | Estado |
|---|---|---|---|
| 011/012 inexistentes | RF-7/RF-11 no verificables E2E | Guard + blueprint de test; fase B bloqueada; aceptación parcial | **Declarado** |
| Reprogramación no atómica | `pending` huérfano si cae el proceso | Dos fases + consulta técnica + documentación | Aceptado |
| Logout sin BD | Sesión viva en servidor | Revocación best-effort, cookie borrada, aviso | Aceptado |
| Auditoría de lectura perdida (**D8 no adoptada**) | Una consulta interna (`agenda_view`, `appointment_detail`) puede quedar sin fila de auditoría si falla el `INSERT` | `write_best_effort` + `WARNING` en el log de aplicación + revisión periódica de logs; **no** se convierte en fail-closed | **Aceptado (limitación declarada)** |
| Escritura `last_seen_at` por petición | Carga extra en PostgreSQL | Índice por `token_hash`; una escritura simple | Aceptado |
| Sin límite por IP | Ataque distribuido | Bloqueo por cuenta (lo que pide la spec); IP sería una regla nueva | **Fuera de alcance** |
| Sin segundo factor | Robo de contraseña | Sesión corta + bloqueo + auditoría | **Fuera de alcance** |
| Purga manual | Crecimiento de auditoría | Script mensual documentado con copia previa | Aceptado |
| Migración en caliente | Bloqueo breve por DDL | Pasos idempotentes + advisory lock existente | Aceptado |
| Despliegue sin cuentas provisionadas | El token deja de autorizar y el área admin queda **inaccesible** | Runbook §9.4 bloquea el despliegue hasta provisionar las dos cuentas en la base real | **Bloqueante operativo** |
| `Secure=False` en local | Cookie por HTTP | Solo en test/desarrollo; producción falla si es insegura | Aceptado |

## 17. Alternativas descartadas

| Alternativa | Motivo del descarte |
|---|---|
| Cookie de sesión firmada de Flask | No revocable de verdad; la spec exige invalidación en servidor |
| JWT | Requiere dependencia o criptografía casera; no revocable sin lista negra |
| `passlib`/`argon2-cffi`/`bcrypt` | Dependencia nueva sin justificación; `scrypt` es stdlib |
| Tabla `roles` + N:M | Permite dos roles por cuenta; la spec exige exactamente uno |
| Límite por IP | Regla no aprobada; NAT compartido bloquearía usuarios legítimos |
| Contador de intentos en memoria | Se pierde al reiniciar; no sirve con varios procesos |
| Guard solo en `admin` por decorador | Duplicaría lógica y dejaría rutas nuevas sin proteger; se prefiere `before_request` de blueprint |
| Pantalla de auditoría | Prohibida por la spec (consulta técnica) |
| Migración de token a cuenta | El token no identifica persona; rompe la atribución exigida |
| Convivencia token + sesión | RF-17 exige corte seco |
| Auditoría fuera de transacción en cancelación | Permitiría cancelar sin rastro; viola fail-closed |
| Purga de auditoría por cron en la app | Requiere planificador externo; se prefiere script operativo |

## 18. Decisiones y estado de aprobación

> **Plan aprobado por la usuaria el 2026-11-18.** D6 queda **APROBADA** y D8
> **NO ADOPTADA**. Las tareas de `tasks.md` quedan autorizadas; ninguna
> decisión permanece pendiente ni bloquea T14, T12 ni T13. Se mantiene el
> alcance de la spec: fail-closed **solo** en acciones mutables (RF-22).

| ID | Decisión | Estado / justificación |
|---|---|---|
| D1 | Sesiones opacas en tabla `sessions`, no cookie firmada | Aprobada con el plan — define el modelo de seguridad |
| D2 | `scrypt` con parámetros fijos y formato versionado | Aprobada con el plan — coste y migraciones futuras de hash |
| D3 | `SameSite=Lax` + `Secure=True` por defecto (configurable en test) | Aprobada con el plan — navegación y despliegue |
| D4 | CSRF de login por doble envío firmado con `CSRF_SECRET`/`SECRET_KEY` | Aprobada con el plan — variable de entorno nueva |
| D5 | Bloqueo por cuenta normalizada; intentos bloqueados no insertan fila | Aprobada con el plan — semántica de la ventana |
| **D6** | **El login correcto reinicia el conteo/ventana de fallos de la cuenta** | **APROBADA el 2026-11-18** — implementado contando solo los fallos posteriores al último `success` (T14); desbloquea T14 |
| D7 | `actor_username` obligatorio + `actor_account_id` opcional | Aprobada con el plan — modelo de auditoría y FK |
| **D8** | **Fail-closed en lecturas internas** | **NO ADOPTADA (2026-11-18)** — se mantiene el alcance de RF-22 (solo mutaciones); las lecturas usan auditoría best-effort con `WARNING` (§8.2, §16); no bloquea T12/T13 |
| D9 | Reprogramación con auditoría en dos fases | Aprobada con el plan — acepta registro `pending` transitorio |
| D10 | Cortar el token sin convivencia y solo avisar si sigue definido | Aprobada con el plan — despliegue |
| D11 | Entrega en fases A1/A2/A3/B/C con aceptación parcial | Aprobada con el plan — 011/012 faltan |
| D12 | RF-7/RF-11 como «diseño + test del guard», E2E pendiente | Aprobada con el plan — evita cobertura falsa |
| D13 | El restablecimiento revoca todas las sesiones | Aprobada con el plan — comportamiento del reset |
| D14 | Purga mensual por script + limpieza oportunista de sesiones | Aprobada con el plan — responsables operativos |
| D15 | Landing mínima `/interno` sin panel | Aprobada con el plan — ruta y plantilla nuevas |
| D16 | Códigos 401/403/429/503 y política de `next` local | Aprobada con el plan — contrato HTTP |
| D17 | Mensajes literales de §7.3 | Aprobada con el plan — contrato de copy |
| D18 | Logout sin BD: cookie borrada y aviso | Aprobada con el plan — limitación aceptada |

## 19. Criterios de validación del plan

- [x] La spec 020 sigue aprobada y sin contradicciones con este plan.
- [x] Cada RF (RF-1..RF-22), RNF (RNF-1..RNF-15) y CL (CL-1..CL-13) de §15
      tiene al menos una tarea y un TC, sin referencias huérfanas ni números
      equivocados.
- [x] RF-16 se usa solo para «auditoría atribuible a una cuenta» y RF-22 solo
      para el fail-closed de auditoría en acciones mutables (con la excepción de
      logout); las lecturas no se presentan como fail-closed.
- [x] RF-17 cubre la retirada total del token; ninguna referencia al token usa
      RF-21.
- [x] La Fase A está dividida en A1 (T1–T10), A2 (T11–T19) y A3 (T20–T22),
      cada una con ≤10 tareas y criterio de salida verificable.
- [x] El runbook de corte en producción (§9.4) fija el orden migraciones →
      cuentas → despliegue → verificación → retirada de la variable y declara
      que no se despliega sin las cuentas provisionadas.
- [x] Ninguna tarea implementa agenda ni funcionalidad de 011/012.
- [x] El plan no introduce dependencias nuevas.
- [x] Las tareas de `tasks.md` son ejecutables y verificables por separado.
- [x] **D6 queda aprobada** el 2026-11-18 (el éxito reinicia el conteo de
      fallos; desbloquea T14) y **D8 queda no adoptada** (fail-closed solo en
      mutaciones; lecturas best-effort documentadas en §8.2 y §16). Ninguna
      decisión permanece pendiente ni bloquea T12/T13/T14.
- [x] La fase B permanece bloqueada hasta que 011/012 existan.

> **Fin del plan. Aprobado el 2026-11-18. Autoriza la ejecución de
> `tasks.md`; no autoriza implementar nada fuera de sus tareas.**

