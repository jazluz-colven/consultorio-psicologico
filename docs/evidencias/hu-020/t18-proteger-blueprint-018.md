# HU-020 — T18 — Proteger el blueprint 018 con sesión, rol y CSRF

Estado: **ACEPTADA FUNCIONALMENTE (2026-12-04)**. Implementación con TDD
(RED 12 fallos → GREEN 12 PASS), regresión y suite completa en verde. Revisor
técnico **APROBADO**; commit de cierre en `main`; sin push.

**Corrección de alcance de la evidencia (2026-12-04, misma sesión):** la
primera versión declaraba PASS de TC-020-025 («matriz §14.2 completa») sin que
la prueba cubriera todos los huecos. Se añadió
`test_tc_020_025_matriz_csrf_y_reprogramar_018` para cubrir reprogramar con
ambos roles, `must_change` en reprogramar, POST con y sin CSRF (incluido token
ajeno) y la referencia inexistente anónima/`must_change`. No se modificó
producción: las pruebas nuevas pasaron sin revelar defectos. Recuentos finales:
**13 tests T18** y suite **766/0/0**.

Fecha: 2026-12-04 · Rama: `main` · Punto de partida: `9a8563e` (T17 aceptada).
Autorización: coordinación, T18; T19 no autorizada.

## 1. Alcance y límites

- **Solo T18**: se sustituye el token compartido por sesión + rol + CSRF en el
  blueprint `/admin` de la Spec 018.
- **T19 no implementada**: no se añade auditoría de acciones
  (`appointment_detail`, `appointment_cancel`, `appointment_reschedule`).
  El guard sí audita las denegaciones que ya definía T13.
- **Token no retirado**: `CONSULTORIO_ADMIN_TOKEN` sigue existiendo en
  `config.py` (su retirada es T20). En `web/admin.py` ya **no se lee** ninguna
  vía de token.
- Se conservan sin cambios las rutas, reglas de negocio, estados, literales y
  flujos de 010/018.

## 2. Requisitos cubiertos

- **RF-1** — sin sesión válida, `/admin/*` deniega (`401`) sin mostrar datos de
  citas ni de pacientes.
- **RF-8** — `administrator` y `psychologist` acceden al detalle (`200`).
- **RF-9** — ambos roles cancelan y reprograman (`200`).
- **RF-10** — una denegación no ejecuta el handler ni revela la existencia o
  los datos del recurso.
- **RF-13** — toda acción mutable exige el `csrf_token` de la sesión; ausente o
  ajeno → `403` sin efectos.
- **RF-18** — se conservan reglas, estados, literales y flujos de 018.
- **RF-19** — `401` ofrece `/acceso`; `403` conserva `ACCESS_DENIED` y ofrece la
  vía segura; detalle y resultado enlazan a `/interno` (`back_button`).
- **RNF-3** — CSRF ligado a la sesión y validado en el servidor.
- **CL-2** — doble envío de cancelar/reprogramar no duplica efectos.
- **CL-5** — ambos roles internos son los autorizados; el resto se deniega.

Casos: **TC-020-025**, **TC-020-026**, **TC-020-027**, **TC-020-028**, además
de la cobertura 018 adaptada (TC-018-002/003/004/006/008/012/013/019).

**Cobertura de la matriz §14.2 (TC-020-025):**

- `test_tc_020_025_matriz_rol_y_ruta_018`: anónimo `401` en detalle/cancelar/
  reprogramar; `must_change` GET `303` y POST cancelar `403`; ambos roles
  detalle `200`, referencia inexistente `404` y cancelación `200`.
- `test_tc_020_025_matriz_csrf_y_reprogramar_018` (añadida en la corrección):
  anónimo `401` en referencia inexistente y en cancelar/reprogramar con y sin
  CSRF; `must_change` `303` en referencia inexistente y `403` en cancelar y
  reprogramar con y sin CSRF (sin efectos); ambos roles con referencia
  inexistente `404`, cancelar y reprogramar sin CSRF/token ajeno `403`
  (`csrf_invalid`) sin efectos, y con CSRF válido `200` con efecto persistido
  (cancelación y alta de la nueva cita).

## 3. Implementación

### 3.1 Guard (`consultorio/web/admin.py`)

- Eliminados `_check_token()` y `import hmac`; ninguna ruta lee ya
  `?token=`, `X-Admin-Token` ni el campo `admin_token`.
- `protect_internal_blueprint(bp)` se aplica **una sola vez a nivel de módulo**,
  al final de `admin.py`. `create_app` importa el módulo antes de
  `app.register_blueprint(admin_bp)`, por lo que el guard queda registrado antes
  del alta y no se acumula al crear varias apps.
- El guard aporta:
  - sin sesión → `401` con `ACCESS_SESSION_EXPIRED` y enlace `/acceso`;
  - `must_change_password` GET → `303 /cambio-obligatorio`;
  - `must_change_password` POST → `403` sin efectos;
  - rol no interno → `403`; CSRF ausente/ajeno → `403 ACCESS_DENIED`;
  - auditoría de denegaciones y cabeceras `no-store`/`no-referrer`.
- `_render_detail` recibe `csrf_token=g.access_session.session.csrf_token` y
  `back_button=ADMIN_BACK_BUTTON`; se retiró `admin_token` del contexto.
- `ADMIN_ACCESS_DENIED` dejó de usarse en el módulo: se retiró **solo el
  import**; el literal permanece en `admin_content.py` (T20).

### 3.2 Plantillas

- `templates/admin/appointment_detail.html`: ambos formularios llevan
  `<input type="hidden" name="csrf_token" value="{{ csrf_token }}">`; se
  eliminó `admin_token`; se añadió el enlace `back_button` a
  `url_for('auth.internal_home')` (`/interno`). Resumen, catálogo, horas y
  guard de doble envío intactos.
- `templates/admin/result.html`: el enlace de vuelta pasa de
  `appointments.index` a `auth.internal_home` (`/interno`), conservando
  `back_button` y el contenido. Los `401/403` reales siguen renderizándose con
  `deny()`, no con esta plantilla.

### 3.3 JavaScript

- `static/js/admin.js`: se conserva el guard de doble envío y el envío nativo
  del formulario. El CSRF viaja en el campo oculto; el script no genera, lee ni
  guarda tokens y no usa almacenamiento de cliente. El comentario deja explícito
  que los `401/403` los renderiza el servidor con sus cabeceras y que el
  formulario conserva el campo CSRF.

## 4. Archivos

Modificados:

- `consultorio/web/admin.py`
- `templates/admin/appointment_detail.html`
- `templates/admin/result.html`
- `static/js/admin.js`
- `tests/test_admin_routes.py` (esquema de token → cuentas/sesiones reales)
- `tests/test_hu_018.py` (adaptación de regresión: sesión + CSRF)
- `tests/test_pg_resilience.py` (TC-019-010 de 018: sesión en vez de token)
- `specs/020_acceso-por-roles/tasks.md` (estado T18)
- `MEMORY.md` (estado y acuerdos)

Creados:

- `docs/evidencias/hu-020/t18-proteger-blueprint-018.md`

No se modificaron `spec.md` ni `plan.md`.

## 5. Pruebas y resultados

Entorno: PostgreSQL real del contenedor `consultorio-pg-019`
(`TEST_DATABASE_URL` derivada sin imprimirla). Sin `skip`, `xfail` ni mocks de
base de datos. Los mocks de `automation_service`/servicios existentes de la
suite 018 se conservan y no sustituyen persistencia.

| Comando | Resultado |
|---|---|
| `pytest tests/test_admin_routes.py -q` (baseline antes de T18) | **9 passed** |
| `pytest tests/test_admin_routes.py -q` (RED antes de implementar) | **12 failed** |
| `pytest tests/test_admin_routes.py -q` (GREEN) | **12 passed** |
| Regresión: `test_admin_routes` + `test_hu_018` + `test_hu_020_access` + `test_hu_020_access_guard` + `test_hu_020_logout_internal` + `test_hu_020_password_change` + `test_hu_020_login_service` + `test_hu_010` | **128 passed** |
| `pytest tests/test_admin_routes.py -q` (tras cubrir los huecos de TC-020-025) | **13 passed** |
| `pytest -q` (suite completa, corrida final) | **766 passed, 0 failed, 0 skipped** |

La suite completa parte del baseline de T17 (762 PASS) y suma 4 pruebas netas
(9 → 13 en `test_admin_routes.py`); `test_hu_018.py` y `test_pg_resilience.py`
mantienen su recuento y solo cambian el mecanismo de acceso. La corrida final se
ejecutó con `py -3.14 -m pytest -q` en **357,66 s** contra PostgreSQL real, sin
`skip`.

## 6. Criterios de aceptación

- [x] Sin sesión: `/admin/citas/<id>` GET, referencia inexistente y POST
      cancelar/reprogramar → `401` (con y sin CSRF).
- [x] `must_change_password`: GET (incluida referencia inexistente) →
      `303 /cambio-obligatorio`; POST cancelar y reprogramar (con y sin CSRF) →
      `403` sin efectos.
- [x] `administrator` y `psychologist`: detalle `200`; referencia inexistente
      `404`; cancelar y reprogramar `200` con CSRF y efecto persistido.
- [x] Matriz §14.2 con y sin CSRF en cada POST; token ajeno → `403`.
- [x] Denegaciones sin efectos y sin datos de paciente.
- [x] `401` conserva `ACCESS_SESSION_EXPIRED` y enlace `/acceso`.
- [x] `403` conserva `ACCESS_DENIED` y enlace seguro.
- [x] Cabeceras `no-store` y `no-referrer` en respuestas internas.
- [x] Detalle con formularios que incluyen `csrf_token`; sin `admin_token` en HTML.
- [x] `?token=` y `X-Admin-Token` no autorizan sin sesión ni sustituyen al CSRF.
- [x] CSRF ausente/ajeno → `403` sin cancelar y auditoría
      `access_denied/denied` `reason=csrf_invalid`.
- [x] Cancelación y reprogramación conservan literales y reglas 010/018.
- [x] Detalle y resultado enlazan a `/interno`.
- [x] `admin.js` sin almacenamiento de cliente y con guard de doble envío.
- [x] Suite completa en verde sin `skip`/`xfail`.

## 7. Limitaciones y pendientes

- **T19** — auditoría de acciones (`appointment_detail`, `appointment_cancel`,
  `appointment_reschedule`) todavía no implementada.
- **T20** — `CONSULTORIO_ADMIN_TOKEN` sigue en `config.py`; su retirada y la
  limpieza de textos de token quedan para T20.
- **T27** — validación visual (escritorio y móvil) pendiente; en esta tarea no
  se dispuso de navegador/MCP, así que no se declara verificada. La comprobación
  realizada es funcional con el cliente de Flask y la suite automatizada.
- **Fase B (T23–T25)** — la agenda 011/012 sigue bloqueada; RF-7/RF-11
  permanecen como cobertura de guard, sin E2E de agenda.

## 8. Revisión y aceptación

- Revisor técnico: **APROBADO (2026-12-04)**, sin defectos bloqueantes. Su
  entorno no pudo re-ejecutar la suite por falta de PostgreSQL; coordinación
  verificó **13 PASS** en `test_admin_routes.py` y **766/0/0** en la suite
  completa.
- Aceptación funcional: **2026-12-04**.
- Commit de cierre en `main`; **sin push**.
