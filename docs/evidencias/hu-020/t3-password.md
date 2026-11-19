# T3 — Servicio de contraseñas (Spec 020)

- **Fecha:** 2026-11-19
- **Rama:** `main`
- **Commit de referencia:** `f00fcfe` — `feat(020): T2 contenido contractual de acceso`
- **Tarea:** T3 de `specs/020_acceso-por-roles/tasks.md`
- **Cubre:** RF-20, RNF-1, RNF-11, RNF-15, CL-13
- **Pruebas asociadas:** TC-020-006, TC-020-007

## 1. Alcance ejecutado

- Creado `consultorio/services/password_service.py` con `hash_password`,
  `verify_password` y `validate_password`. Solo biblioteca estándar
  (`hashlib`, `hmac`, `secrets`, `base64`); sin Flask, HTTP, base de datos,
  logging de secretos ni dependencias nuevas.
- Creado `tests/test_password_service.py` con TC-020-006 (hash y verificación)
  y TC-020-007 (política). Los parámetros scrypt se leen del módulo bajo prueba
  (`SCRYPT_N`, `SCRYPT_R`, `SCRYPT_P`, `SCRYPT_DKLEN`, `SALT_BYTES`); no se
  duplican en el test.
- No se modificaron `spec.md`, `plan.md`, `tasks.md`, `MEMORY.md`, rutas,
  plantillas, CSS ni código de otras tareas.

## 2. Contrato implementado

### 2.1 Constantes de coste

| Constante | Valor |
|---|---|
| `SCRYPT_N` | `2**14` (16384) |
| `SCRYPT_R` | `8` |
| `SCRYPT_P` | `1` |
| `SCRYPT_DKLEN` | `32` |
| `SALT_BYTES` | `16` |

### 2.2 Funciones públicas

| Función | Contrato |
|---|---|
| `hash_password(password: str) -> str` | Sal aleatoria de 16 bytes (`secrets.token_bytes`), `hashlib.scrypt` con los parámetros centralizados, Base64 estándar y formato versionado `scrypt$n=16384,r=8,p=1$<salt_b64>$<digest_b64>`. No aplica la política. |
| `verify_password(password: str, stored_hash: str) -> bool` | Parsea el formato versionado y deriva con los `n/r/p` **almacenados**; compara con `hmac.compare_digest`. Devuelve `False` ante formato inválido, prefijo desconocido, Base64 inválido, parámetros no positivos o cualquier error de parseo; nunca propaga la excepción ni registra contraseña/hash. |
| `validate_password(password: str, username: str, previous_hash: str \| None = None) -> list[str]` | Devuelve todos los códigos aplicables en orden estable: `too_short` (`len(password) < 12`, incluye vacía o solo espacios cortos), `same_as_username` (`password.lower() == username.lower()`) y `same_as_initial` (`previous_hash` no nulo y `verify_password` verdadero). Un hash previo inválido no añade `same_as_initial`. Lista vacía = válida. |

### 2.3 Códigos estables de política

`too_short` → `same_as_username` → `same_as_initial`.
No se devuelven mensajes ni se crean literales nuevos; la traducción a textos
corresponde a la capa web con `access_content` (plan §3.2).

## 3. Contenido de las pruebas

### TC-020-006 — Hash y verificación (21 casos)

- El hash no contiene la contraseña y usa el formato versionado correcto.
- Sal y digest decodificados tienen `SALT_BYTES` y `SCRYPT_DKLEN` bytes.
- Dos hashes de la misma contraseña son distintos (sal y digest difieren).
- Verificación correcta devuelve `True`; contraseña incorrecta devuelve `False`.
- Un hash creado con parámetros distintos (n = `SCRYPT_N // 2`) verifica
  correctamente: se usan los parámetros almacenados y no los del módulo.
- 14 variantes inválidas devuelven `False` sin excepción: vacío, sin partes,
  truncado, prefijo desconocido, parámetros ausentes/no numéricos/no positivos,
  Base64 inválido y digest que no coincide.
- Un hash válido truncado devuelve `False` sin excepción.

### TC-020-007 — Política (11 casos)

- Rechazo por longitud: `""`, `"short"`, `"   "` y 11 caracteres → `["too_short"]`.
- Contraseña válida → lista vacía.
- Igual al usuario ignorando mayúsculas (`Administrator`, `ADMINISTRATOR`) →
  `["same_as_username"]`.
- Igual a la inicial/temporal mediante hash previo → `["same_as_initial"]`;
  una contraseña distinta → lista vacía.
- Hash previo inválido no añade `same_as_initial`.
- `previous_hash=None` no bloquea por inicial.
- Múltiples incumplimientos devuelven la lista completa en orden:
  `["too_short", "same_as_username", "same_as_initial"]` y
  `["too_short", "same_as_username"]`.

## 4. Comandos y resultados reales

Contenedor `consultorio-pg-019` en marcha y `TEST_DATABASE_URL` definida
**solo en la sesión de shell** (el DSN y la contraseña local no se registran en
esta evidencia).

### 4.1 Prueba propia de la tarea

```powershell
py -3.14 -m pytest -q tests\test_password_service.py
```

```text
................................                                         [100%]
32 passed in 1.38s
EXIT=0
```

| Métrica | Valor |
|---|---|
| PASS | **32** |
| FAIL | **0** |
| skip | **0** |
| Código de salida | **0** |
| Duración reportada por pytest | **1.38 s** |

### 4.2 Suite completa

```powershell
py -3.14 -m pytest -q
```

```text
........................................................................ [ 16%]
........................................................................ [ 33%]
........................................................................ [ 50%]
........................................................................ [ 67%]
........................................................................ [ 84%]
..................................................................       [100%]
426 passed in 273.01s (0:04:33)
EXIT=0
```

| Métrica | Valor |
|---|---|
| PASS | **426** |
| FAIL | **0** |
| skip | **0** |
| Código de salida | **0** |
| Duración reportada por pytest | **273.01 s** (≈ 4 min 33 s) |
| Duración de pared (incluye arranque) | 274.03 s |

Comparación con la suite tras T2: 394 PASS → **426 PASS** (+32 pruebas de T3),
**0 FAIL** y **0 skip**. Sin regresiones.

Intérprete: Python 3.14.6, pytest 9.1.1 (`py -3.14`; el `python` del PATH no
tiene pytest).

## 5. Archivos creados

| Archivo | Cambio |
|---|---|
| `consultorio/services/password_service.py` | **Creado**: constantes, `hash_password`, `verify_password`, `validate_password`. |
| `tests/test_password_service.py` | **Creado**: TC-020-006 y TC-020-007 (32 casos). |
| `docs/evidencias/hu-020/t3-password.md` | **Creado**: esta evidencia. |

## 6. Incidencias / observaciones

- `specs/020_acceso-por-roles/plan.md` ya tenía un cambio local sin commit
  (corrección de §3.2 a códigos estables) **antes** de iniciar T3. T3 no lo
  modificó; se dejó tal cual.
- El contenedor `consultorio-pg-019` ya estaba en marcha
  (`127.0.0.1:55432->5432/tcp`); no se cambió configuración ni credenciales.
- No se usó `skip` en ningún caso.
- No se registran contraseñas, hashes reales ni secretos en esta evidencia.

## 7. Conclusión

**PASS** — `password_service` implementa hash scrypt versionado con sal única,
verificación con parámetros almacenados y sin propagar errores, y una política
que devuelve todos los códigos estables en el orden aprobado. TC-020-006 y
TC-020-007 pasan (32/32) y la suite completa queda en **426 PASS / 0 FAIL /
0 skip**, sin regresiones respecto a 394 PASS de T2.

> Estado de T3: **PASS registrado en evidencia**. No se marca la casilla en
> `tasks.md`; la revisión y el marcado corresponden al coordinador. No se
> realizó commit ni push.
