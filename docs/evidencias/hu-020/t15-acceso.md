# HU-020 · T15 — Ruta `/acceso` y formulario

Estado: **COMPLETADA — ACEPTADA FUNCIONALMENTE (2026-12-01)**

Fecha: 2026-12-01 · Rama: `main` · Punto de partida: `a4ed755` (T14 aceptada)
Revisión técnica: `@revisor` **APROBADO** · Aceptación funcional: usuaria, 2026-12-01
Validación visual: **PASS** (2026-12-01) — escritorio 1280×900 y móvil 390×844;
capturas en esta carpeta.

Alcance original: **solo el cierre de T15**. La implementación de T15 ya
existía en el worktree (sin commit); en esa sesión únicamente se corrigió una
aserción defectuosa de `tests/test_hu_020_access.py`.

Corrección posterior (2026-12-01): se aplican los hallazgos de la revisión
técnica **H-1** (fallo de auditoría mapeado a `503`) y **H-2** (trazabilidad
TC-020-021), ver §4. En esta corrección el implementador no modificó la
plantilla, el JS, el CSS, `spec.md` ni `MEMORY.md`; `plan.md` y `tasks.md` los
actualizó `@planificador` en H-1/H-2 (trazabilidad) y el implementador no los
tocó. El commit de cierre se autorizó tras la aceptación funcional; sin push.

## 1. Requisitos y criterios cubiertos

- **RF-2** — acceso con cuentas/roles: `POST /acceso` autentica mediante
  `login_service.authenticate` y crea sesión solo con credenciales correctas.
- **RF-3** — mensajes de acceso: se muestran los literales contractuales
  `ACCESS_INVALID_CREDENTIALS`, `ACCESS_ACCOUNT_LOCKED`,
  `ACCESS_DENIED`, `ACCESS_OPERATION_FAILED` según el resultado real.
- **RF-13** — CSRF: el formulario embebe `csrf_field` con token firmado y la
  ruta rechaza con `403` un token ausente, manipulado o con cookie distinta.
- **RF-19** — vía segura de inicio de sesión: `/acceso` es el destino público
  de entrada; la sesión válida redirige a `/interno` (o
  `/cambio-obligatorio` si la cuenta lo requiere).
- **RNF-2** — cookies: `consultorio_csrf` (`HttpOnly=False`, `SameSite=Lax`,
  `Secure` según configuración, `Path=/`) y `consultorio_session`
  (`HttpOnly=True`, misma política). Sin `Domain` ni `Max-Age`.
- **RNF-12** — textos de interfaz desde `access_content`.
- **CL-10** — el formulario público nunca se convierte en `401` por una cookie
  desconocida o expirada: responde `200` con el formulario.
- **D3** — entrada real al sistema por `/acceso`.
- **D15** — destino `/interno` como pantalla segura.
- Casos: **TC-020-013, TC-020-014, TC-020-021** (y partes HTTP de
  TC-020-030/036). TC-020-019 es el POST interno de T18, no de T15.

## 2. Archivos de T15 en el worktree

Creados (implementación preexistente de T15, no modificados en esta sesión):

- `consultorio/web/auth.py` — blueprint `auth_bp` con `GET`/`POST /acceso`,
  mapeo de resultados a `303/401/403/429/503`, cookies y cabeceras
  `Cache-Control: no-store` / `Referrer-Policy: no-referrer`.
- `templates/auth/login.html` — formulario con `csrf_field`, etiquetas,
  `autocomplete`, `role="alert"` y script `auth.js`.
- `static/js/auth.js` — guard anti doble envío: `preventDefault`, botón
  `disabled = true`, `aria-busy` y `form.submit()`.
- `tests/test_hu_020_access.py` — 18 pruebas HTTP contra PostgreSQL real.

Modificados (preexistentes de T15):

- `consultorio/__init__.py` — registro de `auth_bp`.
- `static/css/main.css` — estilos `.access-*`.

Modificado en esta sesión:

- `tests/test_hu_020_access.py` — sustituida únicamente la aserción defectuosa
  de `test_auth_js_has_the_double_submit_guard`.

## 3. Incidencia corregida

Falló `test_auth_js_has_the_double_submit_guard` porque la aserción
`assert "csrf" not in script.lower()` se cumplía por el comentario del script
(que menciona «CSRF»), no por un comportamiento, y por tanto era demasiado
estricta y no verificaba el requisito real.

Corrección (test única): se reemplazó por comprobaciones concretas de ausencia
de generación/almacenamiento/reescritura de token en cliente:

- `new_login_token` no aparece en el script (no se genera token en cliente).
- `document.cookie` no aparece (no se lee/escribe cookie desde JS).
- `csrf_token` no aparece (no se reescribe el campo oculto).
- se mantienen `localStorage`, `sessionStorage` e `import ` ausentes.

Se conservan las aserciones válidas existentes (`preventDefault`,
`disabled = true`, `aria-busy`, `form.submit()`). No es un defecto funcional de
la implementación: el JS ya cumplía el requisito; la prueba era la defectuosa.

## 4. Corrección autorizada H-1/H-2 (2026-12-01)

Motivo: revisión técnica de T15. Dos hallazgos:

- **H-1 — fallo de auditoría del login no mapeado a `503`.** `web/auth.py`
  capturaba solo `PersistenceUnavailable`, pero el plan §8.2 exige `503` también
  ante fallo de auditoría. Solución autorizada (**opción A**): `login_service`
  traduce cualquier fallo de `audit_service.write`/`write_in_transaction` a
  `AuditUnavailable` (`consultorio/errors.py`) preservando la causa, y `/acceso`
  captura `AuditUnavailable` junto a `PersistenceUnavailable` para responder
  `503` con `ACCESS_OPERATION_FAILED`. **No** se captura `Exception` genérica y
  `AuditUnavailable` **no** se registra como error handler global. La
  atomicidad y el rollback del login no cambian.
- **H-2 — trazabilidad.** TC-020-019 corresponde al POST interno (T18); T15
  cubre **TC-020-021** (CSRF del login) en su parte HTTP. Se corrigió el
  docstring y el comentario de sección de `tests/test_hu_020_access.py`.

Archivos modificados en esta corrección:

- `consultorio/errors.py` — nueva excepción de dominio `AuditUnavailable` con
  docstring; no registrada como error handler global.
- `consultorio/services/login_service.py` — ambos helpers de auditoría traducen
  el fallo a `AuditUnavailable` con `raise ... from exc`; docstrings
  actualizados.
- `consultorio/web/auth.py` — `except (PersistenceUnavailable, AuditUnavailable)`;
  el log sigue mostrando solo `type(exc).__name__`; docstrings actualizados.
- `tests/test_hu_020_login_service.py` — los dos tests de fallo de auditoría
  esperan `AuditUnavailable` y comprueban `__cause__`; se mantienen las
  aserciones de rollback/sin efectos.
- `tests/test_hu_020_access.py` — el test de fallo de auditoría fuerza
  `RuntimeError` (falla si falta la traducción) y espera `503`, literal,
  cabeceras, sin cookie de sesión, sin intento/sesión/auditoría y log con
  `AuditUnavailable`; nueva prueba del mapeo directo de
  `PersistenceUnavailable` a `503`; docstring corregido a TC-020-021.

Pruebas añadidas en la corrección de la re-revisión (2026-12-01, sin cambiar
comportamiento): faltaba cobertura del helper `_write_login_audit`, que audita
las denegaciones `blocked`/`csrf_invalid` con `audit_service.write` (frente a
`_write_login_audit_in_transaction`, ya cubierto).

- `tests/test_hu_020_login_service.py::test_audit_failure_on_csrf_denial_uses_write_and_leaves_no_effects`
  — CSRF inválido con `audit_service.write` forzado a fallar: espera
  `AuditUnavailable`, `__cause__` es la excepción original y **0 filas** en
  `login_attempts`, `sessions` y `audit_log`.
- `tests/test_hu_020_access.py::test_write_audit_failure_on_csrf_denial_returns_503`
  — el mismo helper vía HTTP: `503`, `ACCESS_OPERATION_FAILED`, cabeceras de
  privacidad, sin cookie de sesión y **0 intentos/sesiones/auditoría**; el log
  contiene `AuditUnavailable` y no el mensaje original, el usuario ni la
  contraseña.

El implementador no tocó `specs/` ni `MEMORY.md`; `specs/020_acceso-por-roles/plan.md`
y `tasks.md` fueron actualizados por `@planificador` en H-1/H-2. Sin commit ni
push.

## 5. Comandos ejecutados y resultados reales

Entorno: PostgreSQL 16 real en Docker `consultorio-pg-019`
(`127.0.0.1:55432`). `TEST_DATABASE_URL` se construyó en la sesión desde las
variables del contenedor **sin imprimir el DSN**; se retiró
`AUTOMATION_WEBHOOK_AUTH_HEADER`. Sin `skip`, sin `xfail` y sin mocks de base de
datos (solo `monkeypatch` para forzar el fallo de auditoría del caso `503`).

```text
py -3.14 -m pytest -q tests/test_hu_020_access.py
16 passed in 9.82s
```

```text
py -3.14 -m pytest -q
725 passed in 342.56s (0:05:42)
```

- Baseline T14: **709 PASS / 0 FAIL / 0 skip**.
- T15 (antes de H-1/H-2): **16 PASS / 0 FAIL / 0 skip**.
- Suite completa (antes de H-1/H-2): **725 PASS / 0 FAIL / 0 skip** (709 + 16).

Corrección H-1/H-2 (2026-12-01), mismo entorno PostgreSQL real:

```text
py -3.14 -m pytest -q tests/test_hu_020_login_service.py tests/test_hu_020_access.py
33 passed in 24.89s
```

```text
py -3.14 -m pytest -q
726 passed in 330.99s (0:05:30)
```

- T14 login (tras H-1/H-2): **16 PASS**.
- T15 acceso (tras H-1/H-2): **17 PASS** (16 previas + 1 nueva de mapeo de
  `PersistenceUnavailable` a `503`).
- Suite completa (tras H-1/H-2): **726 PASS / 0 FAIL / 0 skip** (725 + 1 nueva).

Corrección de la re-revisión (2026-12-01), mismo entorno PostgreSQL real: se
añade la prueba del helper `_write_login_audit` (denegaciones
`blocked`/`csrf_invalid` con `audit_service.write`) en servicio y en HTTP.

```text
py -3.14 -m pytest -q tests/test_hu_020_login_service.py tests/test_hu_020_access.py
35 passed in 30.64s
```

```text
py -3.14 -m pytest -q
728 passed in 329.99s (0:05:29)
```

- T14 login: **17 PASS** (16 originales + 1 nueva de `audit_service.write`).
- T15 acceso: **18 PASS** (17 HTTP + 1 estática de `auth.js`).
- Suite completa: **728 PASS / 0 FAIL / 0 skip** (726 + 2 nuevas).
- Sin `skip`, sin `xfail` y sin mocks de base de datos.

## 6. Validación visual (2026-12-01)

Método: Chrome headless del sistema mediante `playwright-core` y
`executablePath`; servidor local en `http://127.0.0.1:5000`. Escritorio
1280×900 y móvil 390×844 con emulación de dispositivo (sin `--window-size`).

| Comprobación | Resultado |
|---|---|
| Escritorio | **PASS** — sin overflow horizontal (`scrollWidth=1280`); tarjeta 504×387; fondo `#F7F3EA`, texto `#30454B`, botón `#3D5A4E`. |
| Móvil 390 px | **PASS** — sin overflow (`scrollWidth=390`); tarjeta 354×387; cabecera y formulario legibles. |
| Error de credenciales | **PASS** — `401`, literal «Usuario o contraseña incorrectos.», `role=alert`, usuario conservado y sin cookie de sesión. |
| Estado enviando | **PASS** — botón `disabled`, `aria-busy=true`, formulario `aria-busy=true`; estilo `#E8D5B5`/`#30454B`, cursor `not-allowed`. |
| Cookies | **PASS** — `consultorio_csrf` presente (`HttpOnly=false`, `SameSite=Lax`, `Path=/`); sin `consultorio_session` tras el error. |

Evidencias:

![Acceso en escritorio](t15-acceso-desktop.png)

![Acceso en móvil de 390 px](t15-acceso-mobile.png)

![Error de credenciales](t15-acceso-error-desktop.png)

![Estado enviando](t15-acceso-enviando-desktop.png)

## 7. Limitaciones y pendientes

- **Validación visual:** realizada y documentada en §6. La comprobación E2E
  funcional completa (login correcto contra backend real y doble envío real)
  queda para T27 (demo y evidencias visuales).
- `/interno` (T17) y `/cambio-obligatorio` (T16) aún no existen; T15 solo emite
  el `Location` correspondiente.
- RF-7/RF-11 siguen **PENDIENTE E2E** (T23–T25).
- T15 **ACEPTADA FUNCIONALMENTE** por la usuaria (2026-12-01), tras revisión
  técnica **APROBADA** y validación visual **PASS**. Commit de cierre `b58703d`;
  sin push.
- Sin secretos, credenciales, DSN ni datos de pacientes en este informe.
