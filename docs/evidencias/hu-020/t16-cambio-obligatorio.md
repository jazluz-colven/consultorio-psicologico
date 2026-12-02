# HU-020 — T16 — Cambio obligatorio de contraseña

Estado: **COMPLETADA — ACEPTADA FUNCIONALMENTE (2026-12-02)**.
Revisión técnica: **APROBADO**.

Fecha: 2026-12-02 · Rama: `main` · Punto de partida: `d78c049` (T15 aceptada).
Autorización: usuaria, 2026-12-01.

Alcance original: **solo T16**. No se implementó T17, no se tocó `spec.md` ni
`plan.md`, y no se hizo commit ni push.

## 1. Requisitos y criterios cubiertos

- **RF-13** — CSRF: `POST /cambio-obligatorio` exige el token de la sesión
  (`sessions.csrf_token`) comparado con `hmac.compare_digest`; un token ausente
  o ajeno responde `403 ACCESS_DENIED` y se audita `access_denied/denied` con
  `reason='csrf_invalid'`.
- **RF-20** — cambio obligatorio: mientras `must_change_password=TRUE`, el
  formulario es la única pantalla de cambio; tras un cambio válido la marca pasa
  a `FALSE` y el área interna queda habilitada.
- **RNF-4** — la cookie de sesión se rota en el cambio: se genera un token nuevo
  y un CSRF nuevo; la BD solo guarda el `sha256` del token. El token anterior
  deja de validar (TC-020-012).
- **RNF-15** — política: se rechazan longitud < 12, igualdad con el usuario e
  igualdad con la contraseña inicial/temporal; se acepta una contraseña válida.
  Se muestran **todas** las violaciones a la vez.
- **CL-13** — primer acceso con contraseña inicial/temporal: la sesión queda
  limitada al cambio de contraseña; no hay efectos parciales.
- **D13** — reset manual y cambio forzado comparten el servicio de sesiones; en
  T16 se rota la sesión actual (ver §6).
- Casos: **TC-020-007** (política), **TC-020-012** (rotación invalida el token
  anterior) y **TC-020-023** (marca activa: GET `303` / POST interno `403`, ya
  cubierto por T13 y verificado aquí en el flujo de cambio).

## 2. Implementación

### 2.1 Servicio

- `consultorio/services/session_service.py` — nueva
  `rotate_in_transaction(connection, old_token_hash, now=...)`: misma generación
  de token/CSRF y mismo `UPDATE ... RETURNING` que `rotate`, pero sobre la
  conexión del llamador. `rotate` se refactoriza para delegar en ella dentro de
  su propia transacción; el contrato público no cambia (los tests de T10 siguen
  pasando).
- `consultorio/services/access_service.py` — nueva
  `change_password(account, session_token_hash, current, new, repeat, database,
  now=...)`:
  - evalúa a la vez `invalid_current`, `mismatch`, `too_short`,
    `same_as_username` y `same_as_initial`;
  - un fallo no modifica nada y audita `password_change/failure` con
    `reason='validation_error'` mediante `audit_service.write`;
  - un éxito escribe en **una sola transacción** el hash nuevo,
    `must_change_password=FALSE`, `password_changed_at`, la rotación de la
    sesión y `password_change/success` (`write_in_transaction`);
  - si la sesión no puede rotarse, se revierte la actualización y se devuelve
    `session_expired` sin auditoría;
  - un fallo de auditoría se traduce a `AuditUnavailable` y revierte todo
    (RF-22); no hay «éxito con auditoría perdida»;
  - no se registran contraseñas, hashes ni tokens (RNF-7).

### 2.2 Rutas

- `consultorio/web/auth.py` — `GET`/`POST /cambio-obligatorio` dentro del
  blueprint `auth` (registrado sin `protect_internal_blueprint`), por lo que la
  marca activa **no** provoca el bucle `303 /cambio-obligatorio` (N3).
  - GET sin sesión → `401`; sesión sin marca → `303 /interno`; con marca →
    `200` con formulario y token CSRF de la sesión.
  - POST sin sesión → `401`; sin marca → `303 /interno`; CSRF inválido → `403`
    auditado; violaciones → `400` con todos los literales; éxito → `303
    /interno` con cookie de sesión rotada; fallo de persistencia/auditoría →
    `503 ACCESS_OPERATION_FAILED` sin cookie.
  - Las cabeceras `Cache-Control: no-store` y `Referrer-Policy: no-referrer`
    las añade el `after_request` del blueprint `auth` a todas las respuestas.

### 2.3 Interfaz

- `templates/auth/change_password.html` — aviso, etiquetas, tres campos de
  contraseña, lista de política con los tres literales contractuales, errores
  con `role="alert"`, `csrf_field` oculto y `auth.js` (anti doble envío). No se
  introdujo copy nuevo: solo se usan constantes de `access_content`.
- `static/css/main.css` — `.access__notice` y `.access__policy`, con
  `text-align: justify` y `hyphens: none`, reutilizando la paleta existente.

## 3. Archivos

Modificados:

- `consultorio/services/session_service.py`
- `consultorio/services/access_service.py`
- `consultorio/web/auth.py`
- `static/css/main.css`

Creados:

- `templates/auth/change_password.html`
- `tests/test_hu_020_password_change.py`
- `docs/evidencias/hu-020/t16-cambio-obligatorio.md`

No se modificaron `spec.md` ni `plan.md`; `tasks.md` se actualiza al cierre con
la aceptación.

## 4. Comandos ejecutados y resultados reales

Entorno: PostgreSQL 16 real en Docker `consultorio-pg-019`
(`127.0.0.1:55432`). `TEST_DATABASE_URL` se construyó en la sesión desde las
variables del contenedor **sin imprimir el DSN**. Se retiró la variable de
entorno `AUTOMATION_WEBHOOK_AUTH_HEADER` (ajena a T16) porque dos tests de
configuración de HU-007/HU-008 esperan su valor por defecto vacío. Sin `skip`,
sin `xfail` y sin mocks de base de datos (solo `monkeypatch` para forzar fallos
de auditoría/rotación).

```text
py -3.14 -m pytest -q tests/test_hu_020_password_change.py
19 passed in 11.63s
```

```text
py -3.14 -m pytest -q tests/test_hu_020_session_service.py tests/test_hu_020_session_lifecycle.py tests/test_hu_020_access.py tests/test_hu_020_access_guard.py tests/test_hu_020_access_service.py tests/test_hu_020_login_service.py tests/test_hu_020_csrf_service.py tests/test_hu_020_audit_service.py tests/test_access_content.py
213 passed in 65.24s (0:01:05)
```

```text
py -3.14 -m pytest -q
747 passed in 333.38s (0:05:33)
```

- Baseline T15: **728 PASS / 0 FAIL / 0 skip**.
- T16: **19 PASS / 0 FAIL / 0 skip** (reejecutado por el coordinador:
  `19 passed in 11.82s`).
- Suite completa: **747 PASS / 0 FAIL / 0 skip** (728 + 19).
- Los 19 tests nuevos cubren: GET sin sesión/sin marca/con marca; éxito con
  rotación y auditoría; mismatch; contraseña corta; igual al usuario; igual a la
  inicial; contraseña actual incorrecta; todas las violaciones a la vez; CSRF
  ausente y ajeno; POST sin marca; POST sin sesión; sesión expirada; fallo de
  auditoría con rollback; fallo de rotación con rollback; fallo de auditoría en
  validación; y ausencia de secretos en la página y en la auditoría.

## 5. Criterios de aceptación de T16

- [x] `GET /cambio-obligatorio` con marca activa devuelve el formulario con la
      política visible.
- [x] Sin marca, GET y POST redirigen con `303 /interno`.
- [x] `POST /cambio-obligatorio` valida política, actualiza el hash, limpia la
      marca, rota la sesión y audita `password_change/success`.
- [x] El token de sesión anterior deja de servir tras un cambio válido
      (TC-020-012).
- [x] Un cambio inválido no modifica nada y audita
      `password_change/failure` con `reason='validation_error'`.
- [x] Un fallo de auditoría revierte contraseña, marca y rotación (RF-22).
- [x] La ruta queda fuera del blueprint protegido (N3): no hay bucle.
- [x] Cabeceras de privacidad en `200/303/400/401/403/503`.
- [x] Sin `skip`, `xfail` ni mocks de base de datos.

## 6. Revisión técnica y aceptación

- `@revisor` emitió **APROBADO** para el alcance de T16, sin defectos
  bloqueantes en RF-13, RF-20, RNF-4, RNF-15 ni CL-13.
- La usuaria **aceptó T16** el **2026-12-02**, sobre la implementación revisada.
- La aceptación se registra con **rotación de la sesión actual**. El
  `plan.md §4.3` menciona `revoke_all_for_account(account_id)` en el cambio
  forzado; esa parte **no se declara cumplida** y queda como decisión
  documental posterior. El criterio de cierre de T16 («el token anterior deja
  de servir») sí se cumple.
- Hallazgos no bloqueantes del revisor:
  - falta un test directo del cambio tras `reset_password` con contraseña
    temporal;
  - falta un test de `PersistenceUnavailable` real durante la actualización;
  - el acceso interno E2E se verifica cuando existan T17/T18;
  - la validación visual se difiere a T27.

## 7. Limitaciones y pendientes

- **Validación visual:** no se realizó con Chrome DevTools MCP porque esa
  herramienta no estaba disponible en la sesión del implementador. La
  comprobación visual de la pantalla de cambio corresponde a T27 (demo y
  evidencias visuales). La verificación funcional HTTP sí está cubierta por los
  19 tests.
- `/interno` (T17) aún no existe; T16 solo emite el `Location`.
- `/salir` (T17) no se implementa aquí.
- RF-7/RF-11 siguen **PENDIENTE E2E** (T23–T25).
- Sin secretos, credenciales, DSN ni datos de pacientes en este informe.
