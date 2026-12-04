# HU-020 — T17 — Cierre de sesión y landing interna

Estado: **ACEPTADA FUNCIONALMENTE (2026-12-03)**. Implementación **PASS**
(2026-12-02; corrección D18 2026-12-03). Revisión técnica: **APROBADO**; los dos
hallazgos no bloqueantes se corrigieron. Aceptación funcional: usuaria,
2026-12-03. **Commit de cierre `8074547`; sin push.**

Fecha: 2026-12-02 (corrección 2026-12-03) · Rama: `main` · Punto de partida:
`3fc6ef9` (T16 aceptada). Autorización: usuaria, 2026-12-02.

Alcance: **solo T17**. No se implementó T18, no se modificó `web/admin.py` ni
se retiró el token. No se hizo commit ni push.

## 1. Requisitos y criterios cubiertos

- **RF-1** — `/interno` exige sesión válida: sin sesión responde `401` con
  `ACCESS_SESSION_EXPIRED` y enlace a `/acceso`.
- **RF-4** — `POST /salir` invalida solo la sesión actual; otra sesión de la
  misma cuenta sigue válida (CL-12).
- **RF-12** — la landing muestra únicamente las acciones comunes del rol
  interno: enlace a la portada y cierre de sesión; no lista pacientes ni citas.
- **RF-14** — el logout registra `logout/success` con cuenta, acción, instante
  y resultado.
- **RF-19** — el `403` genérico conserva `ACCESS_DENIED` y ofrece una vía segura
  (`/acceso`), sin revelar recursos ni datos de terceros.
- **RF-22** — el logout es la excepción aprobada: la sesión se invalida aunque
  falle la auditoría; el fallo se registra en el canal de errores.
- **CL-12** — cerrar una sesión no revoca las demás sesiones simultáneas.
- **D15/D18** — landing mínima; si la BD no permite revocar, la cookie se borra
  igualmente y se avisa con un literal existente.
- Casos: **TC-020-033** (logout revoca aunque falle la auditoría) y
  **TC-020-036** (cabeceras de privacidad).

## 2. Implementación

### 2.1 Rutas

- `POST /salir` en el blueprint público `auth`, fuera del blueprint protegido
  (N3), por lo que sigue disponible con `must_change_password` activo.
  - Sin sesión → `401`.
  - CSRF ausente o ajeno → `403 ACCESS_DENIED`, sin revocar, con auditoría
    `access_denied/denied` (`reason='csrf_invalid'`).
  - Sesión válida + CSRF válido → revoca solo esa sesión, audita
    `logout/success` best-effort, borra `consultorio_session` con
    `Max-Age=0`/expiración y mismos atributos, y redirige `303 /acceso`.
  - Fallo de auditoría → se registra `WARNING` sin secretos; la revocación y el
    borrado de cookie continúan.
  - Fallo de BD al revocar → se borra la cookie, se redirige a
    `/acceso?notice=logout_failed` y se muestra `ACCESS_OPERATION_FAILED`; no
    se escribe un éxito falso (D18).
- `GET /interno` con `login_required(methods=("GET","HEAD","OPTIONS"))`.
  - Sin sesión → `401`; con marca → `303 /cambio-obligatorio`; ambos roles
    internos → `200`.
  - Extiende `base.html`, muestra el nombre del sitio, un enlace a la portada y
    el formulario de cierre con el CSRF de la sesión.
  - No lista pacientes, citas ni datos clínicos.

### 2.2 Vía segura del 403 (H3/RF-19)

- `_denial_body()` añade el enlace `Iniciar sesión` (`/acceso`) también a los
  `403`; con sesión válida, `/acceso` redirige a `/interno`, por lo que la vía
  segura nunca sale del sitio.
- El literal contractual `ACCESS_DENIED` no cambia.

### 2.3 Interfaz

- `templates/auth/internal_home.html`: landing mínima.
- `templates/auth/login.html`: aviso de logout fallido usando
  `ACCESS_OPERATION_FAILED`; no se añadió copy nuevo.
- `static/css/main.css`: reutiliza `.access__notice` de T16.

## 3. Archivos

Modificados:

- `consultorio/web/access.py`
- `consultorio/web/auth.py`
- `templates/auth/login.html`

Creados:

- `templates/auth/internal_home.html`
- `tests/test_hu_020_logout_internal.py`
- `docs/evidencias/hu-020/t17-logout-interno.md`

No se modificaron `spec.md` ni `plan.md`. `MEMORY.md` y `tasks.md` solo
contienen la autorización de T17, no el cierre: el estado final lo gestiona el
coordinador. Esta corrección no modificó `spec.md`, `plan.md`, `MEMORY.md` ni
`tasks.md`.

## 4. Comandos ejecutados y resultados reales

Entorno: PostgreSQL 16 real en Docker `consultorio-pg-019`
(`127.0.0.1:55432`). `TEST_DATABASE_URL` se construyó desde las variables del
contenedor **sin imprimir el DSN**. Se retiró `AUTOMATION_WEBHOOK_AUTH_HEADER`
(ajena a T17). Sin `skip`, sin `xfail`; los `monkeypatch` solo fuerzan fallos de
auditoría, revocación o resolución de sesión.

Ejecución original (2026-12-02) y reejecución tras la corrección D18
(2026-12-03), siempre contra el PostgreSQL real:

```text
py -3.14 -m pytest -q tests/test_hu_020_logout_internal.py
15 passed in 7.40s
```

```text
py -3.14 -m pytest -q tests/test_hu_020_access.py tests/test_hu_020_password_change.py tests/test_hu_020_access_guard.py
73 passed in 33.42s
```

```text
py -3.14 -m pytest -q
762 passed in 344.62s (0:05:44)
```

- T17: **15 PASS / 0 FAIL / 0 skip** (14 originales + 1 de resolución de sesión).
- Regresión T15/T16/guard: **73 PASS**.
- Suite completa: **762 PASS / 0 FAIL / 0 skip** (747 + 15).
- Los 15 tests cubren: `/interno` sin sesión, con marca y ambos roles; CSRF
  ausente/ajeno; logout válido; revocación de solo la sesión actual; logout con
  marca; cookie según `Secure`; fallo de auditoría best-effort; fallo de BD al
  revocar y al resolver la sesión con aviso; ausencia de secretos; y vía segura
  del `403`.

## 5. Criterios de aceptación de T17

- [x] `/interno` exige sesión y responde `401` sin ella.
- [x] Con `must_change_password`, `/interno` redirige a `/cambio-obligatorio`.
- [x] Administrador y psicólogo acceden a `/interno`.
- [x] `/salir` exige sesión y CSRF; el CSRF inválido no revoca.
- [x] El logout revoca solo la sesión actual (CL-12).
- [x] La cookie de sesión se borra con `Max-Age=0` y atributos coherentes.
- [x] La auditoría del logout es best-effort; el fallo no impide el cierre.
- [x] Si la BD no revoca, la cookie se borra y se muestra un aviso existente.
- [x] Si la BD no resuelve la sesión al entrar en `/salir`, la cookie también se
      borra, se muestra el aviso y no se audita un éxito falso (D18).
- [x] `403` con vía segura y sin cambio de literal.
- [x] Cabeceras `no-store`/`no-referrer` en las respuestas.
- [x] Sin `skip`, `xfail` ni mocks de base de datos.

## 6. Limitaciones y pendientes

- **Enlace a 018:** no existe una ruta de listado 018 ni una cita conocida que
  enlazar desde la landing. No se inventó un ID ni una ruta rota. El enlace
  operativo a 018 queda para T18/011; `/interno` enlaza a la portada y permite
  cerrar sesión.
- **Validación visual:** pendiente de T27, junto con el resto de pantallas de
  acceso.
- No se modificó `web/admin.py`, no se retiró el token y no se implementó T18.
- Sin secretos, credenciales, DSN ni datos de pacientes en este informe.

## 7. Revisión técnica y corrección de hallazgos (2026-12-03)

Veredicto del revisor: **APROBADO**, primero con dos hallazgos no bloqueantes y,
tras corregir el D18 y la evidencia, **APROBADO** en la revisión acotada final.

### 7.1 Hallazgo D18 — resolución de sesión fuera del manejo de fallo

- **Problema:** `POST /salir` resolvía `current_session()` antes del `try` de
  revocación. Si PostgreSQL fallaba en esa resolución, la
  `PersistenceUnavailable` llegaba al handler global y devolvía `503` sin borrar
  la cookie, incumpliendo `plan.md §4.3` (D18).
- **Corrección:** `current_session()` queda envuelto en
  `try/except PersistenceUnavailable`. Ante ese fallo se registra un `WARNING`
  con solo `type(exc).__name__` (sin mensaje, DSN, token ni CSRF), se borra la
  cookie con `_delete_session_cookie()` y se responde `303
  /acceso?notice=logout_failed`. No se escribe auditoría: no hay actor
  resoluble ni éxito real.
- **Sin cambios** en el fallo de revocación ya probado: la cookie se borra, se
  avisa y no se audita un éxito falso.
- **Test añadido:** `test_post_salir_resolution_failure_clears_cookie_and_redirects_with_notice`
  con `monkeypatch` sobre `auth.current_session`; verifica `303`, `Location` con
  `notice=logout_failed`, cookie borrada con sus atributos, aviso visible al
  seguir el redirect, sesión no revocada, ausencia de auditoría y de secretos en
  el log.

### 7.2 Hallazgo de evidencia — documentos de cierre

- Se corrigió el párrafo que afirmaba que no se había modificado `MEMORY.md` ni
  `tasks.md`: en realidad solo contienen la autorización de T17, no el cierre.
  `spec.md` y `plan.md` no se tocaron.
- Recuentos actualizados tras la corrección: T17 **15 PASS**, regresión
  T15/T16/guard **73 PASS**, suite completa **762 PASS**.
- Aceptación funcional registrada el **2026-12-03**. Commit de cierre
  `8074547`; sin push; no se implementó T18.
