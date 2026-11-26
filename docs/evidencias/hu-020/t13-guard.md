# HU-020 · T13 — Guard interno, roles y cabeceras

Estado: **ACEPTADA FUNCIONALMENTE** (2026-11-26). La re-revisión del `@revisor`
emitió `APROBADO` y la usuaria aceptó T13; se registra el cierre técnico y el
commit de la tarea.

Fecha: 2026-11-24 (corrección B1/N6: 2026-11-25) · Rama: `main` · Punto de
partida: `ab9db9c`

## 1. Alcance ejecutado

Implementación de una única puerta de acceso para las rutas internas
(agenda 011/012 y gestión 018), sin implementar la agenda, el login, el logout,
el cambio obligatorio ni la protección de 018 (T14–T19).

Archivos creados:

- `consultorio/web/access.py` — guard, roles, cabeceras y política de `next`.
- `tests/test_hu_020_access_guard.py` — 36 pruebas contra PostgreSQL real (29
  originales + B1 + 6 de N6).
- `docs/evidencias/hu-020/t13-guard.md` — este informe.

No se modificó ningún archivo prohibido (`spec.md`, `MEMORY.md`,
`consultorio/__init__.py`, `consultorio/web/admin.py`, `config.py`,
`access_content.py`, `tests/expected_content.py`). Las modificaciones de
`plan.md`/`tasks.md` que aparecen en el árbol son las aplicadas previamente por
el planificador (B2), no por esta tarea. El token de 018 se conserva (su
retirada es T20).

## 2. Diseño aplicado

API pública en `consultorio/web/access.py`:

- `INTERNAL_ROLES = ("administrator", "psychologist")`.
- `current_session()`: lee la cookie `session_service.SESSION_COOKIE_NAME`,
  obtiene la BD con `consultorio.web.persistence.get_database()` y delega en
  `session_service.validate(..., idle_seconds=current_app.config["SESSION_IDLE_SECONDS"])`.
  No ejecuta SQL ni abre conexiones propias.
- `require_session(...)`: orden obligatorio:
  1. sin sesión → `401` (`ACCESS_SESSION_EXPIRED` + enlace `/acceso`);
  2. `must_change_password`: `GET`/`HEAD` → `303 /cambio-obligatorio`; método
     mutable → `403` (auditado `must_change_password`);
  3. rol no autorizado → `403` (auditado `role_denied`);
  4. CSRF inválido en método no exento → `403` (auditado `csrf_invalid`);
  5. si pasa, deja `SessionContext` en `flask.g.access_session` y lo devuelve.
- `login_required(...)`: decorador equivalente para rutas sueltas; añade las
  mismas cabeceras tanto al éxito como a las denegaciones.
- `protect_internal_blueprint(bp, *, audit_action=None)`: registra
  `before_request` + `after_request`; debe llamarse **antes** de
  `app.register_blueprint(bp)`.
- `deny(reason, status)`: centraliza cuerpo, código y cabeceras; `401` muestra
  `ACCESS_SESSION_EXPIRED` y enlace a `/acceso`, `403` muestra `ACCESS_DENIED`;
  no usa plantillas nuevas ni revela datos de terceros.
- `safe_next(value, *, default="/interno")`: solo acepta rutas locales que
  empiecen por `/` y no por `//` ni contengan `\`; cualquier otro valor devuelve
  el `default`.

Interpretación de `methods` (documentada en el docstring):

- Se interpreta como **métodos seguros exentos de CSRF** (por defecto
  `("GET",)`). Cualquier método no incluido exige el campo `csrf_token` válido de
  la sesión. `protect_internal_blueprint` usa `("GET", "HEAD", "OPTIONS")` como
  seguros.
- La comprobación de `must_change_password` considera seguros de redirección
  únicamente `GET`/`HEAD`; el resto se deniega como mutable.

Auditoría de denegaciones (**corregido, B1**):

- Solo se audita cuando existe un `SessionContext` identificable, mediante
  **`audit_service.write`** (modo estricto, no `write_best_effort`) con
  `AuditEntry(action="access_denied", result="denied", reason=..., actor_username=..., actor_account_id=...)`.
- **Propagación (fail-closed):** si la escritura de auditoría falla, el guard
  **no** silencia la excepción; se propaga al manejador global de errores
  (`PersistenceUnavailable` → `503`, cualquier otro fallo → `500`). La
  denegación no se presenta como correcta sin su fila de auditoría.
- **`401` sin sesión no se audita** (RF-16: ninguna entrada sin actor
  identificable; no se inventa `anonymous`). Esto no cambia con B1: no hay
  escritura que pueda fallar en ese caso.
- El `303` de `must_change_password` en `GET`/`HEAD` no es una denegación y no
  se audita.
- `audit_action` se acepta por contrato, pero el guard **no** audita la acción de
  negocio; lo hará el handler/servicio en T18/T19. El guard solo audita
  denegaciones.
- **No se ha cambiado** el modo de auditoría de logout ni de las lecturas
  internas (best-effort, D8 no adoptada): siguen fuera del alcance de T13.

Cabeceras (RNF-14): `Cache-Control: no-store` y `Referrer-Policy: no-referrer`
en `200/303/401/403/429` (vía `after_request` del blueprint y de forma directa en
`deny`/`login_required`). No se añade ni duplica `X-Content-Type-Options`.

Desviación documentada (mínima): `require_session` se anota como
`SessionContext | Response` en lugar de `SessionContext`, para reflejar que en
una denegación devuelve la `Response` de `deny` (contrato de comportamiento de
la tarea). El resto de firmas coincide con la API requerida.

## 3. Cobertura RF / TC

- RF-1 y RF-10: cobertura del **guard sobre un blueprint de test**, no E2E de
  las rutas reales (T18/T23/T25).
- RF-7, RF-11: cobertura por diseño y prueba del guard sobre el blueprint de
  test; su verificación E2E queda pendiente (T23–T25).
- RF-12: **PARCIAL en T13** — se verifica la autorización por rol, pero no la
  visualización u ocultación de acciones según el rol (T17/T18).
- RF-19: **PARCIAL en T13** (ver más abajo).
- RNF-3 (CSRF en métodos mutables), RNF-14 (cabeceras).
- CL-1, CL-5, CL-10.
- D16 (códigos 401/403/303 y política de `next` local).
- TC-020-022 (sin cookie → 401 + mensaje + enlace), TC-020-023
  (`must_change` GET 303 / POST 403), TC-020-024 (rol no autorizado → 403
  auditado), TC-020-036 (cabeceras en 200/303/401/403/429), TC-020-040
  (blueprint de test tipo agenda con fecha pasada y futura sin restricciones).

RF-7/RF-11 quedan **cubiertos por diseño y por la prueba del guard**
(blueprint exclusivamente de test); su verificación E2E sigue **pendiente**
hasta que existan 011/012 (T23–T25), tal como fija el plan. Del mismo modo,
RF-1/RF-10 se declaran cubiertos solo en lo que respecta al guard sobre el
blueprint de test, **no** como E2E de las rutas reales de agenda/018
(T18/T23/T25).

**RF-12 queda PARCIAL en T13:** la prueba verifica la autorización por rol (rol
autorizado → acceso; rol no autorizado → `403` auditado `role_denied`), pero
**no** la visualización u ocultación de acciones según el rol en la interfaz;
esa parte corresponde a T17/T18 y **no** se declara cubierta aquí.

**RF-19 queda PARCIAL en T13** (plan §7.3 y nota de `tasks.md`): se cumple el
cuerpo contractual del `403` con `ACCESS_DENIED` y sin datos de terceros, pero
la «vía para iniciar sesión o volver a una pantalla segura» se resuelve y
verifica en T15 (`/acceso`), T17 (`/interno` y salida) y T18 (enlaces en 018),
y se confirma en el cierre (T26–T28). **No se modifica el copy.**

**Exenciones de `must_change_password` diferidas (N3):** el guard de T13 **no**
exime `/cambio-obligatorio` ni `/salir`. T16/T17 deben mantener esas rutas fuera
del blueprint protegido o registrar una exención explícita antes de aplicar el
guard; de lo contrario la marca activa produciría un bucle de redirección y
dejaría `/salir` inaccesible. T13 no las implementa.

## 4. Pruebas exigidas y ejecutadas

Entorno: PostgreSQL 16 local (`consultorio-pg-019`). `TEST_DATABASE_URL` se
construyó en la propia sesión desde la configuración del contenedor **sin
imprimir el DSN**. `AUTOMATION_WEBHOOK_AUTH_HEADER` se eliminó del entorno antes
de la suite.

Casos cubiertos (**36 pruebas, todas PASS**; las 29 originales se mantienen):

1. Sin cookie → 401, `ACCESS_SESSION_EXPIRED`, enlace `/acceso`, cabeceras y
   cero filas de auditoría.
2. Cookie inválida y sesión expirada en absoluto → 401 y cero auditoría.
3. `must_change_password` GET → 303 `Location: /cambio-obligatorio`, cabeceras,
   sin auditoría ni ejecución de la vista.
4. `must_change_password` POST → 403 sin ejecutar la vista y auditoría
   `access_denied`/`must_change_password` con actor.
5. Rol no autorizado → 403 sin ejecutar la vista y auditoría `role_denied`.
6. `administrator` y `psychologist` autorizados → 200.
7. POST sin CSRF / CSRF de otra sesión → 403 sin efectos y auditoría
   `csrf_invalid`; POST con CSRF válido → 200 y sin auditoría de negocio.
8. Blueprint tipo agenda con `?date=2000-01-01` y `?date=2099-01-01` → 200 (sin
   restricciones por fecha).
9. Cabeceras presentes en 200/303/401/403/429 (429 con ruta de test).
10. `login_required` en ruta suelta: éxito y denegación con cabeceras.
11. `safe_next` acepta rutas locales y rechaza `//`, `http(s)://`, `\`, vacío,
    `None` y `javascript:`.
12. La auditoría de denegación guarda `action`/`result`/`reason` y
    `actor_username`/`actor_account_id`, sin token de sesión, CSRF, hash ni PII.

Pruebas añadidas en la corrección (B1 + N6):

13. **B1 — fallo de auditoría en una denegación con actor:** se fuerza
    `audit_service.insert_audit` a lanzar `PersistenceUnavailable`; una
    denegación por rol responde **503**, no ejecuta el handler y no deja fila
    de auditoría. `monkeypatch` se usa **solo** para forzar este fallo; el resto
    de pruebas usan la BD real.
14. **N6 — `g.access_session`:** una ruta protegida lee
    `g.access_session.account.username` y devuelve el valor (`psicologa`).
15. **N6 — `HEAD` con `must_change_password`:** 303 `Location:
    /cambio-obligatorio`, cabeceras internas y cero auditoría.
16. **N6 (CL-1) — método mutable con sesión expirada:** `POST /guard/mutate` con
    el CSRF válido de esa sesión → 401, sin ejecutar el handler y sin auditoría.
17. **N6 — `csrf_token` vacío en POST:** 403 sin efectos y auditoría
    `csrf_invalid`.
18. **N6 — `HEAD` en ruta protegida por blueprint:** 200 y cabeceras internas
    (los métodos seguros del blueprint ya incluyen `HEAD`).
19. **N6 — `HEAD` con `login_required(methods=("GET", "HEAD", "OPTIONS"))`:**
    200 y cabeceras. El default de `login_required` **no cambia**: los
    llamadores que necesiten `HEAD`/`OPTIONS` deben pasarlos explícitamente. No
    se añaden exenciones para `/cambio-obligatorio` ni `/salir` (T16/T17).

Comandos y resultados exactos (2026-11-25):

```text
py -3.14 -m pytest -q tests/test_hu_020_access_guard.py
36 passed in 8.62s

py -3.14 -m pytest -q
693 passed in 285.22s (0:04:45)
```

Nota de entorno: una ejecución intermedia de la suite completa falló una sola
prueba (`test_cancellation_service.py::test_tc_d010_17_...`) por un error
transitorio de red del entorno Docker/Windows —`psycopg.OperationalError:
Address already in use`— no relacionado con T13. La prueba pasó en aislamiento
y la suite completa se repitió en verde (**693 PASS**). No se modificó ninguna
prueba para ocultarlo.

- Baseline previa: **657 PASS / 0 FAIL / 0 skip** (T12).
- T13 tras la primera implementación: **686 PASS** (29 pruebas propias).
- T13 corregida (B1/N6): **693 PASS / 0 FAIL / 0 skip**; **36 pruebas** en el
  archivo de la tarea (29 mantenidas + 7 nuevas).
- Sin `skip`, `xfail` ni mocks de BD; `monkeypatch` solo en la prueba B1 de
  fallo de auditoría.

## 5. Limitaciones, hallazgos y pendientes

- **Hallazgo (B1) — cabeceras en el 503 de auditoría por ruta suelta:** cuando
  una denegación de una ruta con `login_required` (sin blueprint) propaga
  `PersistenceUnavailable`, el manejador global construye el `503` y la
  respuesta **no** lleva `Cache-Control: no-store` ni
  `Referrer-Policy: no-referrer`, porque no hay `after_request` de blueprint que
  las añada. La prueba B1 verifica este comportamiento actual. Añadir esas
  cabeceras a los manejadores globales de error está **fuera del alcance de
  T13**; debe revisarse/corregirse **antes del cierre (T26)** (ver §6, H2).
- No se implementan T14–T19 (login, bloqueo, `/acceso`, cambio obligatorio,
  logout/landing, protección/auditoría de 018) ni T20 (retirada del token).
- **RF-19 parcial en T13** (ver §3): cuerpo del `403` cubierto; vía segura en
  T15/T17/T18 y cierre.
- **N3:** las exenciones de `/cambio-obligatorio` y `/salir` se difieren a
  T16/T17; T13 no las añade.
- RF-7/RF-11: cobertura por diseño + prueba del guard; E2E pendiente de 011/012
  (fase B, bloqueada).
- El estado final de T13 se refleja en `tasks.md`; este informe no declara el
  cierre de la tarea.
- Sin secretos, credenciales, tokens ni datos de pacientes en este informe ni en
  la implementación.

## 6. Notas de cierre

### H2 — 503 sin cabeceras de privacidad en denegación con `login_required`

El `503` construido por `PersistenceUnavailable` en una denegación de una ruta
protegida **solo** con `login_required` (sin blueprint) **no** lleva
`Cache-Control: no-store` ni `Referrer-Policy: no-referrer`, porque no hay
`after_request` de blueprint que las añada al manejador global. La prueba B1
**documenta y fija este comportamiento actual** (no se oculta ni se relaja) y
debe revisarse/corregirse (p. ej. añadiendo las cabeceras en los manejadores
globales de error) **antes del cierre (T26)**. Ese cambio está fuera del alcance
de T13.

### H3 — Vía segura del `403` genérico

La «vía para iniciar sesión o volver a una pantalla segura» del `403` genérico
(`ACCESS_DENIED`) queda asignada a T17/T18 (y se confirma en T26–T28). **No se
declara cubierta por T13.**

### H4 — Default de métodos seguros en `login_required`

El default de `login_required` (`methods=("GET",)`) exime **solo** `GET`. Los
llamadores que necesiten `HEAD`/`OPTIONS` deben pasarlos explícitamente o usar
el blueprint protegido (`protect_internal_blueprint` usa
`("GET", "HEAD", "OPTIONS")` como seguros).
