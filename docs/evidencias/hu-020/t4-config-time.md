# T4 — Configuración de sesión, bloqueo y reloj (Spec 020)

- **Fecha:** 2026-11-19
- **Rama:** `main`
- **Commit de referencia:** `399308a` — `feat(020): T3 servicio de contraseñas con scrypt`
- **Tarea:** T4 de `specs/020_acceso-por-roles/tasks.md`
- **Cubre:** RF-5, RF-6, RNF-2, RNF-5, RNF-6, RNF-9, CL-1
- **Pruebas asociadas:** precondiciones de TC-020-009 y TC-020-010

## 1. Alcance ejecutado

- Ampliado `consultorio/config.py` con los parámetros de sesión, bloqueo,
  cookie segura, retención de auditoría y secretos CSRF. Los valores inválidos
  de seguridad de acceso **abortan la carga** con `ValueError`; los límites
  operativos `DATABASE_*` y `AUTOMATION_TIMEOUT_SECONDS` conservan intacto su
  comportamiento tolerante.
- Creado `consultorio/services/access_time.py` con `now_utc()` y el context
  manager `freeze()` para pruebas deterministas.
- Creados `tests/test_access_config.py` y `tests/test_access_time.py`.
- No se implementaron sesiones, esquema, login, CSRF, rutas, plantillas ni
  servicios de sesión: corresponden a T5/T9/T11/T14.
- No se eliminó `CONSULTORIO_ADMIN_TOKEN`.

## 2. Contrato implementado

### 2.1 Parámetros y valores por defecto

| Atributo | Defecto | Validación |
|---|---|---|
| `SESSION_IDLE_SECONDS` | `1800` | entero > 0 |
| `SESSION_ABSOLUTE_SECONDS` | `28800` | entero > 0 y > `SESSION_IDLE_SECONDS` |
| `LOGIN_MAX_ATTEMPTS` | `5` | entero > 0 |
| `LOGIN_WINDOW_SECONDS` | `900` | entero > 0 |
| `SESSION_COOKIE_SECURE` | `True` | booleano habitual |
| `AUDIT_RETENTION_DAYS` | `365` | entero > 0 |
| `SECRET_KEY` | cadena vacía | leído del entorno; nunca embebido |
| `CSRF_SECRET` | cadena vacía | leído del entorno; nunca embebido |

Reglas de carga:

- Variable ausente: se aplica el defecto documentado.
- Variable definida vacía, no entera, cero o negativa: `ValueError` con el
  nombre de la variable y sin incluir secretos.
- `SESSION_ABSOLUTE_SECONDS <= SESSION_IDLE_SECONDS`: `ValueError`.
- `SESSION_COOKIE_SECURE` acepta `true/false`, `1/0`, `yes/no` y `on/off` sin
  distinguir mayúsculas; cualquier otro valor lanza `ValueError`.
- `APP_ENV` normalizado a `production` con `SESSION_COOKIE_SECURE=False`:
  `RuntimeError`.
- `APP_ENV=production` sin `CSRF_SECRET` ni `SECRET_KEY`: `RuntimeError`.
- `APP_ENV=production` con `CSRF_SECRET` o `SECRET_KEY`: la carga continúa.

### 2.2 `TestConfig`

- `TESTING = True`.
- `SESSION_COOKIE_SECURE = False` (HTTP local de pruebas).
- `CSRF_SECRET = "test-csrf-secret-not-for-production"` (valor fijo, no
  productivo y sin relación con un secreto real).
- Se mantiene `CONSULTORIO_ADMIN_TOKEN`.

### 2.3 Reloj inyectable

| Elemento | Contrato |
|---|---|
| `now_utc() -> datetime` | Devuelve un `datetime` aware con `tzinfo=UTC`; mientras hay un `freeze()` activo devuelve el instante congelado. |
| `freeze(instant: datetime \| None = None)` | Context manager. Sin argumento congela en `2026-11-18T10:00:00Z`; con argumento usa ese instante. Normaliza los aware a UTC y rechaza los naive con `ValueError`. Restaura el estado anterior al salir, incluso con excepción. |
| `FIXED_INSTANT` | `2026-11-18T10:00:00Z` (plan §19). |

El módulo no usa Flask, base de datos, dependencias externas ni
`datetime.utcnow()`.

## 3. Pruebas ejecutadas

### 3.1 `tests/test_access_config.py` (49 casos)

- Defectos exactos de los ocho atributos.
- Lectura correcta de valores válidos del entorno (incluidos `CSRF_SECRET` y
  `SECRET_KEY`).
- Rechazo de texto, vacío, espacios, cero y negativo en cada entero de
  seguridad (25 combinaciones).
- Rechazo de `SESSION_ABSOLUTE_SECONDS <= SESSION_IDLE_SECONDS` (igual, menor
  y límites por defecto incompatibles).
- Rechazo de booleanos inválidos (`maybe`, vacío, espacios, `2`).
- Aceptación de las diez variantes booleanas habituales.
- Producción con cookie insegura: `RuntimeError` sin filtrar el secreto.
- Producción segura con `CSRF_SECRET` y con `APP_ENV` normalizado.
- Producción sin `CSRF_SECRET` ni `SECRET_KEY`: `RuntimeError`.
- Producción con solo `SECRET_KEY`: carga correcta.
- `TestConfig` local, con secreto CSRF fijo y `CONSULTORIO_ADMIN_TOKEN`
  presente pero **vacío**: el subproceso no hereda secretos operativos.

Cada caso se ejecuta en un proceso Python limpio para comprobar la carga real
del módulo sin recargar `consultorio.config` dentro de la sesión de pytest.
El entorno del subproceso elimina `CONSULTORIO_ADMIN_TOKEN`,
`AUTOMATION_WEBHOOK_AUTH_HEADER` y `AUTOMATION_WEBHOOK_URL` además de las
variables de acceso, para que un fallo nunca pueda volcar un secreto heredado
en el reporte de pytest (RNF-7).

### 3.2 `tests/test_access_time.py` (8 casos)

- `now_utc()` devuelve un `datetime` aware UTC.
- `freeze()` sin argumento devuelve `2026-11-18T10:00:00Z`.
- `freeze(instant)` usa el instante dado y lo normaliza a UTC.
- Restauración del reloj real tras el contexto.
- Restauración incluso cuando el cuerpo lanza una excepción.
- Restauración del congelado anterior tras una excepción anidada.
- Rechazo de `datetime` naive con `ValueError`.
- Verificación AST de que el módulo no llama a `datetime.utcnow()`.

No se usaron `skip` ni `xfail`. Las pruebas no dependen de la fecha real ni
del orden de ejecución.

## 4. Comandos y resultados reales

Contenedor `consultorio-pg-019` en marcha y `TEST_DATABASE_URL` definida
**solo en la sesión de shell**. El DSN y la contraseña local no se registran
en esta evidencia.

### 4.1 Pruebas propias de la tarea

```powershell
py -3.14 -m pytest -q tests\test_access_config.py tests\test_access_time.py
```

```text
.........................................................                [100%]
57 passed in 18.84s
EXIT=0
```

| Métrica | Valor |
|---|---|
| PASS | **57** |
| FAIL | **0** |
| skip | **0** |
| Código de salida | **0** |

### 4.2 Suite completa

```powershell
py -3.14 -m pytest -q
```

```text
........................................................................ [ 14%]
........................................................................ [ 29%]
........................................................................ [ 44%]
........................................................................ [ 59%]
........................................................................ [ 74%]
........................................................................ [ 89%]
...................................................                      [100%]
483 passed in 181.71s (0:03:01)
EXIT=0
```

| Métrica | Valor |
|---|---|
| PASS | **483** |
| FAIL | **0** |
| skip | **0** |
| Código de salida | **0** |

Baseline previa: **426 PASS / 0 FAIL / 0 skip**. Total actual:
**426 + 57 = 483 PASS**, sin regresiones observadas.

## 5. Criterios de aceptación de T4

- [x] Valores por defecto correctos.
- [x] Configuraciones inválidas rechazadas al cargar.
- [x] `SESSION_ABSOLUTE_SECONDS` mayor que `SESSION_IDLE_SECONDS`.
- [x] `SESSION_COOKIE_SECURE` validado y obligatorio en producción.
- [x] Secreto CSRF exigido en producción si no hay `SECRET_KEY`.
- [x] Reloj congelado devuelve el instante fijado y restaura el reloj real.
- [x] Sin dependencias nuevas.
- [x] Sin cambios en `DATABASE_*` ni `AUTOMATION_TIMEOUT_SECONDS`.
- [x] `CONSULTORIO_ADMIN_TOKEN` conservado.

## 6. Nota sobre TC-020-009 y TC-020-010

Esta tarea valida únicamente las **precondiciones de configuración y reloj**
que necesitan esas pruebas. La verificación funcional completa de las sesiones
(expiración por inactividad, duración absoluta y comportamiento real de la
cookie) depende de `session_service` y del esquema, y se completará en **T9**
(TC-020-008/009/010/011). En T4 no se simulan sesiones ni se crean tablas.

## 7. Incidencias y desviaciones

- Ninguna desviación del alcance autorizado.
- No se modificaron `spec.md`, `plan.md`, `tasks.md` ni `MEMORY.md`.
- No se realizó commit.
- No se requiere validación visual: la tarea no modifica interfaz.

## 8. Corrección de higiene/seguridad (RNF-7)

- **Hallazgo:** `_clean_env()` no eliminaba `CONSULTORIO_ADMIN_TOKEN` del
  entorno del subproceso. Como `_config_payload()` devolvía ese atributo en el
  JSON, un fallo de aserción podía exponer un token real heredado en el
  reporte de pytest.
- **Corrección en `tests/test_access_config.py`:** el entorno aislado ahora
  elimina `CONSULTORIO_ADMIN_TOKEN`, `AUTOMATION_WEBHOOK_AUTH_HEADER` y
  `AUTOMATION_WEBHOOK_URL`, además de las variables de acceso.
- **Prueba ajustada:** `test_test_config_is_local_and_does_not_inherit_admin_token`
  verifica que `TestConfig` sigue exponiendo el atributo
  `CONSULTORIO_ADMIN_TOKEN` y que su valor es la cadena vacía con el entorno
  limpio. No se imprime ni registra ningún valor de secreto.
- **Alcance:** solo cambiaron las pruebas y esta evidencia. No se modificó
  código de producción, `spec.md`, `plan.md`, `tasks.md` ni `MEMORY.md`.
- **Resultados tras la corrección:** 57 PASS en las pruebas de la tarea y
  483 PASS en la suite completa, con 0 FAIL y 0 skip.
