# T2 — Contenido contractual de acceso (Spec 020)

- **Fecha:** 2026-11-19
- **Rama:** `main`
- **Commit de referencia:** `532ba3e` — `docs(020): T1 PASS con baseline 392/0/0`
- **Tarea:** T2 de `specs/020_acceso-por-roles/tasks.md`
- **Cubre:** RF-3, RF-5, RF-6, RF-19, RF-20, RNF-12, D17
- **Prueba asociada:** TC-020-002

## 1. Alcance ejecutado

- Creado `consultorio/content/access_content.py`: solo constantes `str` con los
  **20 textos contractuales** de la sección «Textos contractuales aprobados
  (2026-11-18)» de la spec 020 (tabla base Q-13 + tabla complementaria). Sin
  lógica, sin imports y sin dependencias externas.
- Reflejadas las mismas 20 constantes y valores en `tests/expected_content.py`,
  en un bloque marcado `--- HU-020 ... ---`. No se modificó ninguna constante
  existente.
- Creado `tests/test_access_content.py` (TC-020-002) con los 20 literales
  hardcodeados (no lee el Markdown en tiempo de ejecución).

## 2. Tabla de los 20 textos contractuales

| # | Constante | Uso (spec 020) | Texto exacto |
|---|---|---|---|
| 1 | `ACCESS_PAGE_TITLE` | Título del acceso | Acceso al consultorio |
| 2 | `ACCESS_LABEL_USERNAME` | Etiqueta de identificador | Usuario |
| 3 | `ACCESS_LABEL_PASSWORD` | Etiqueta de contraseña | Contraseña |
| 4 | `ACCESS_LOGIN_BUTTON` | Botón de acceso | Iniciar sesión |
| 5 | `ACCESS_LOGOUT_BUTTON` | Botón de cierre | Cerrar sesión |
| 6 | `ACCESS_INVALID_CREDENTIALS` | Credenciales incorrectas | Usuario o contraseña incorrectos. |
| 7 | `ACCESS_SESSION_EXPIRED` | Sesión expirada | Tu sesión expiró. Inicia sesión de nuevo. |
| 8 | `ACCESS_ACCOUNT_LOCKED` | Bloqueo por intentos | Demasiados intentos. Inténtalo de nuevo más tarde. |
| 9 | `ACCESS_DENIED` | Acceso denegado | No tienes acceso a esta sección. |
| 10 | `ACCESS_PASSWORD_CHANGE_TITLE` | Título del cambio obligatorio | Cambio obligatorio de contraseña |
| 11 | `ACCESS_PASSWORD_CHANGE_NOTICE` | Aviso del cambio obligatorio | Por seguridad, debes cambiar la contraseña inicial antes de continuar. |
| 12 | `ACCESS_LABEL_CURRENT_PASSWORD` | Etiqueta de contraseña actual | Contraseña actual |
| 13 | `ACCESS_LABEL_NEW_PASSWORD` | Etiqueta de nueva contraseña | Nueva contraseña |
| 14 | `ACCESS_LABEL_REPEAT_PASSWORD` | Etiqueta de repetición | Repite la nueva contraseña |
| 15 | `ACCESS_PASSWORD_CHANGE_BUTTON` | Botón de cambio | Cambiar contraseña |
| 16 | `ACCESS_PASSWORD_MISMATCH` | Contraseñas no coinciden | Las contraseñas no coinciden. |
| 17 | `ACCESS_PASSWORD_SAME_AS_INITIAL` | Nueva contraseña igual a la inicial o temporal | La nueva contraseña debe ser distinta de la inicial. |
| 18 | `ACCESS_PASSWORD_TOO_SHORT` | Nueva contraseña sin longitud mínima | La nueva contraseña debe tener al menos 12 caracteres. |
| 19 | `ACCESS_PASSWORD_SAME_AS_USERNAME` | Nueva contraseña igual al usuario | La nueva contraseña no puede ser igual al usuario. |
| 20 | `ACCESS_OPERATION_FAILED` | Operación no completada | No pudimos completar la operación. Inténtalo de nuevo. |

Comprobación adicional (ejecución puntual, no persistida en el repo): se
extrajeron las dos tablas de `spec.md` y se compararon con las constantes del
módulo — **20 filas en la spec / 20 constantes en el módulo**, `missing=[]`,
`extra=[]`. Los literales coinciden carácter por carácter.

## 3. Archivos creados / modificados

| Archivo | Cambio |
|---|---|
| `consultorio/content/access_content.py` | **Creado**: docstring + 20 constantes `ACCESS_` (sin lógica ni imports). |
| `tests/expected_content.py` | **Modificado**: bloque `--- HU-020 ... ---` con las mismas 20 constantes. Sin cambios en constantes previas. |
| `tests/test_access_content.py` | **Creado**: TC-020-002 (textos + espejo + conjunto exacto de constantes + ausencia de lógica/imports). |
| `docs/evidencias/hu-020/t2-content.md` | **Creado**: esta evidencia. |

No se modificaron `spec.md`, `plan.md`, `tasks.md`, `MEMORY.md`, plantillas,
rutas, CSS ni código de lógica.

## 4. Contenido de TC-020-002

`tests/test_access_content.py` verifica:

1. Los 20 literales de la spec están hardcodeados en el test (no lee Markdown).
2. `access_content.<CONSTANTE>` coincide con el texto de la spec.
3. `expected_content.<CONSTANTE>` coincide con el mismo texto.
4. El conjunto de constantes `ACCESS_` exportadas por el módulo es exactamente
   el de las 20 esperadas (sin sobrantes ni faltantes).
5. Los 20 valores son distintos entre sí (no se reutilizó ningún literal
   existente) y todas las constantes existen también en el espejo.
6. El módulo no contiene imports (`ast`) y sus sentencias de primer nivel son
   solo el docstring y asignaciones (sin funciones, clases ni llamadas).

## 5. Comandos y resultados reales

Contenedor de pruebas arrancado (`docker start consultorio-pg-019`) y
`TEST_DATABASE_URL` definida **solo en la sesión de shell** (el DSN y la
contraseña local **no se registran** en esta evidencia).

### 5.1 Prueba propia de la tarea

```powershell
py -3.14 -m pytest -q tests\test_access_content.py
```

```text
..                                                                       [100%]
2 passed in 0.05s
EXIT=0
```

| Métrica | Valor |
|---|---|
| PASS | **2** |
| FAIL | **0** |
| skip | **0** |
| Código de salida | **0** |

### 5.2 Suite completa

```powershell
py -3.14 -m pytest -q
```

```text
........................................................................ [ 18%]
........................................................................ [ 36%]
........................................................................ [ 54%]
........................................................................ [ 73%]
........................................................................ [ 91%]
..................................                                       [100%]
394 passed in 164.81s (0:02:44)
EXIT=0
```

| Métrica | Valor |
|---|---|
| PASS | **394** |
| FAIL | **0** |
| skip | **0** |
| Código de salida | **0** |
| Duración reportada por pytest | **164.81 s** (≈ 2 min 45 s) |
| Duración de pared (incluye arranque) | ≈ 165.86 s |

Comparación con el baseline tras T1: 392 PASS → **394 PASS** (+2 pruebas de
TC-020-002), **0 FAIL** y **0 skip**. Sin regresiones.

Intérprete: Python 3.14.6, pytest 9.1.1 (`py -3.14`; el `python` del PATH es
3.15 sin pytest).

## 6. Incidencias / observaciones

- El daemon de Docker Desktop estaba detenido al inicio; se arrancó y se
  levantó el contenedor `consultorio-pg-019` (`127.0.0.1:55432->5432/tcp`) sin
  cambiar configuración ni credenciales. No es un fallo funcional.
- La contraseña local del contenedor se obtuvo del propio contenedor para
  definir `TEST_DATABASE_URL` en la sesión; **no se transcribe** aquí.
- El intérprete reportado es Python 3.14.6 (misma observación que T1 respecto a
  la revisión 3.14.8 de `AGENTS.md`); no afecta al resultado.

## 7. Conclusión

**PASS** — Los 20 textos contractuales de la Spec 020 coinciden carácter por
carácter con la spec, con `consultorio/content/access_content.py` y con el
espejo `tests/expected_content.py`; el módulo no contiene lógica ni
dependencias externas. TC-020-002 pasa (2/2) y la suite completa queda en
**394 PASS / 0 FAIL / 0 skip**.

> Estado de T2: **PASS registrado en evidencia**. No se marca la casilla en
> `tasks.md`; la revisión y el marcado corresponden al coordinador. No se
> realizó commit ni push.
