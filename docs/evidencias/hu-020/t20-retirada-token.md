# HU-020 — T20 — Retirada total del token

Estado: **IMPLEMENTADA — PASS; REVISIÓN TÉCNICA APROBADA; ACEPTADA FUNCIONALMENTE (2026-12-07)**.

Fecha: 2026-12-07 · Rama: `main` · Punto de partida: `8763960` (cierre T19),
árbol limpio · Sin commit ni push.

## 1. Alcance y límites

- **Solo T20**: retirada total de `CONSULTORIO_ADMIN_TOKEN` y de sus vías de
  autorización (`?token=`, `X-Admin-Token`, campo `admin_token`).
- **Cubre**: RF-17, CL-4, D10 (plan §9.1-§9.2).
- **Corte seco**: no se deja ninguna rama «modo token» ni convivencia con la
  sesión. La variable de entorno, si sigue definida, se ignora y solo produce
  un `WARNING` fijo; no rompe el arranque y no habilita nada.
- **Fuera de alcance**: T21 (retención, consulta técnica y mantenimiento) y T22
  (documentación operativa y runbook) no se tocaron. Tampoco se modificaron
  `spec.md` ni `plan.md`.
- **No** se eliminó el CSRF (`csrf_token`) ni las pruebas de regresión que
  demuestran que el token antiguo no autoriza.

## 2. Cambios

### 2.1 `consultorio/config.py`

- Eliminada por completo la lectura y el comentario de
  `CONSULTORIO_ADMIN_TOKEN` de `Config`.
- `TestConfig` ya no hereda el atributo (se comprueba con `hasattr` en tests).
- No se introdujo ninguna rama «modo token».

### 2.2 `consultorio/__init__.py`

- Al inicio de `create_app`, si `CONSULTORIO_ADMIN_TOKEN` está **presente** en
  `os.environ`, se registra exactamente:

  ```text
  CONSULTORIO_ADMIN_TOKEN está definida y ya no se usa; retírala del entorno.
  ```

- Se lee el entorno directamente porque el atributo ya no existe en `Config`.
- No se registra el valor de la variable.
- El aviso se ejecuta también al crear la app con `TestConfig`.

### 2.3 `consultorio/web/admin.py`

- Solo se actualizó el docstring para dejar de describir la retirada como
  trabajo futuro. No había lectura de token: T18 ya la había eliminado y no se
  encontraron vías activas.

### 2.4 `tests/test_access_config.py`

- Eliminado `CONSULTORIO_ADMIN_TOKEN` del payload de `_config_payload` y de las
  aserciones que esperaban su valor.
- `CONSULTORIO_ADMIN_TOKEN` se **mantiene** en `ACCESS_ENV_VARS` (lista de
  limpieza de entorno de los subprocesos) por higiene/seguridad, aunque la
  configuración ya no la consuma: `_clean_env()` sigue eliminando cualquier
  valor heredado del entorno del operador, de modo que no puede filtrarse al
  proceso aislado ni al informe de pytest (RNF-7). El comentario del test lo
  deja explícito como variable retirada.
- `test_test_config_is_local_and_does_not_inherit_admin_token` comprueba que
  `Config` y `TestConfig` **no** exponen el atributo retirado.

### 2.5 `tests/test_token_retirement.py` (nuevo, TC-020-037)

- `Config` y `TestConfig` no exponen `CONSULTORIO_ADMIN_TOKEN`.
- Con `CONSULTORIO_ADMIN_TOKEN=legacy-token` en el entorno:
  - `create_app(TestConfig)` no falla;
  - se registra el `WARNING` literal exacto con `caplog` y se comprueba que el
    valor `legacy-token` **no** aparece en el log
    (`assert LEGACY_TOKEN not in caplog.text`);
  - `GET /admin/citas/<id>` anónimo responde `401`, también con
    `?token=legacy-token` y con la cabecera `X-Admin-Token: legacy-token`.
- Sin la variable no se registra ese `WARNING`.
- No usa mocks de PostgreSQL. Como el entorno del operador define
  `DATABASE_URL` (Neon), la prueba fija `TestConfig.DATABASE_URL = ""` con
  `monkeypatch` para que el arranque no abra conexión remota; el arranque ya
  tolera la ausencia de base de datos.

### 2.6 `tests/test_admin_routes.py`

- Sin cambios: conserva TC-020-026 y CL-4 sobre `?token=`, `X-Admin-Token` y
  ausencia de `admin_token` en el HTML como regresión válida. No había
  referencias a `Config.CONSULTORIO_ADMIN_TOKEN`.

## 3. Búsqueda de residuos

Comandos usados (sin `specs/` ni `docs/evidencias/`):

```powershell
Get-ChildItem -Recurse -File -Include *.py,*.html,*.js |
  Select-String -Pattern 'CONSULTORIO_ADMIN_TOKEN|admin_token|X-Admin-Token|\?token='
```

Resultado:

- **Código de producción**: solo el aviso intencional de `consultorio/__init__.py`.
  No quedan usos en `consultorio/web/admin.py`, plantillas, `static/js/admin.js`,
  `consultorio/content/admin_content.py` ni `tests/expected_content.py`.
- **Tests**: las apariciones son las comprobaciones de regresión y de retirada
  (`test_admin_routes.py`, `test_access_config.py`, `test_token_retirement.py`).
  No son vías activas de autorización.
- **`csrf_token`**: intacto en formularios, servicios, rutas y pruebas.

## 4. Pruebas ejecutadas (PostgreSQL real)

Entorno: `py -3.14`, contenedor `consultorio-pg-019`, `TEST_DATABASE_URL`
definida desde el contenedor, `AUTOMATION_WEBHOOK_AUTH_HEADER` eliminada del
entorno. Sin `skip`, `xfail` ni mocks de base de datos.

Corrección acotada de T20 (sin cambios funcionales ni de alcance): se reejecutó
la verificación indicada por coordinación con PostgreSQL real.

| # | Comando | Resultado |
|---|---|---|
| 0 | `py -3.14 -m pytest -q tests/test_token_retirement.py tests/test_access_config.py` | **53 passed** (21.26 s) |
| 1 | `py -3.14 -m pytest -q tests/test_token_retirement.py tests/test_access_config.py tests/test_admin_routes.py` | **73 passed** (145.66 s) |
| 2 | `py -3.14 -m pytest -q tests/test_admin_routes.py tests/test_hu_018.py tests/test_cancellation_service.py tests/test_hu_010.py tests/test_hu_019.py` | **80 passed** (194.44 s) |
| 3 | `py -3.14 -m pytest -q` | **777 passed** (1125.53 s) |

Sin FAIL. La suite completa pasa de 773 a 777 pruebas por las cuatro pruebas
nuevas de `test_token_retirement.py`.

## 5. Evidencia por caso

- [x] `Config`/`TestConfig` sin `CONSULTORIO_ADMIN_TOKEN`.
- [x] Variable definida: arranque correcto + `WARNING` literal exacto, y el
      valor `legacy-token` se comprueba ausente del log (`caplog.text`).
- [x] `CONSULTORIO_ADMIN_TOKEN` se mantiene en la lista de limpieza de entorno
      de los subprocesos de `test_access_config.py` pese a estar retirada.
- [x] Variable definida: `GET /admin/citas/<id>` anónimo `401` sin token, con
      `?token=` y con `X-Admin-Token`.
- [x] Variable ausente: no se registra el `WARNING`.
- [x] Sin usos activos de `?token=`, `X-Admin-Token` ni `admin_token` en código
      de producción, plantillas, JS ni contenido.
- [x] CSRF y pruebas de regresión del token antiguo conservados.
- [x] TC-020-038 (regresión de 004/005/006/010/017/018/019) cubierto por la
      suite completa en verde.

## 6. Pendientes y notas

- **Pendiente T22**: `docs/operaciones/postgresql.md` (aprox. línea 508) aún
  menciona `CONSULTORIO_ADMIN_TOKEN` entre las variables manuales de Render. Su
  actualización corresponde a T22 y **no** se modificó aquí.
- No se implementaron retención, consulta técnica ni runbook (T21/T22 no
  autorizadas).
- Los tests de regresión que usan `?token=`/`X-Admin-Token` se conservan por
  indicación expresa de la tarea; el plan §9.1 habla de eliminar «sus tests»,
  pero aquí son pruebas negativas de que el token ya no autoriza, no usos
  activos.
- Sin commit ni push. T19 no se reabrió.

## 7. Revisión

- Revisor: **APROBADO (2026-12-07)**, sin defectos bloqueantes. Reejecutó
  53/73/80 pruebas y la suite completa **777 PASS** contra PostgreSQL real.
  Observaciones informativas: el aviso se emite por presencia de la variable
  (incluida cadena vacía) en cada `create_app`; se conservan las pruebas
  negativas de `?token=`/`X-Admin-Token` como regresión de CL-4; los tiempos
  de la evidencia son los del implementador.
- Aceptación funcional: **ACEPTADA (2026-12-07)** por la usuaria.
- Commit de cierre en `main`; **sin push**.
