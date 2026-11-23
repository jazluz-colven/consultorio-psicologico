# T11 — Servicio CSRF (Spec 020)

> Trazabilidad: **Spec 020 (`specs/020_acceso-por-roles/spec.md`: RF-13, RNF-3,
> RNF-7, CL-1, CL-2, D4) → `plan.md` §1.2 (responsabilidades), §5.1–§5.2
> (CSRF), §14.3 (TC-020-019/020/021) → `tasks.md` T11 → código → tests →
> esta evidencia**.
> Fecha: 2026-11-23. Rama: `main`. Commit de partida: `a9f2bf5` (T10).
> Estado: **ACEPTADA FUNCIONALMENTE** (2026-11-23). Implementada, probada y
> revisada `APROBADO`; incluida en el commit de cierre de T11.

## 1. Alcance ejecutado

Se implementa **exclusivamente** el servicio CSRF de T11, sin Flask, HTTP,
cookies, base de datos, `localStorage`, rutas, plantillas ni JavaScript:

- [x] `consultorio/services/csrf_service.py` nuevo.
- [x] `new_session_token`, `validate_session_token`, `new_login_token`,
      `validate_login_token` y el dataclass `LoginToken`.
- [x] Solo biblioteca estándar (`secrets`, `hmac`, `hashlib`, `dataclasses`);
      sin dependencias nuevas.
- [x] Docstring del módulo con el contrato y las referencias RF-13/RNF-3/RNF-7.
- [x] Sin logs de nonce, token, firma ni secreto; sin secreto por defecto
      embebido.
- [x] Sin cambios en `config.py`, `session_service.py`,
      `access_repository.py` ni en la base de datos.
- [x] Sin marcar T11 como completada en `tasks.md`.

## 2. API final

Módulo: `consultorio/services/csrf_service.py`.

| Elemento | Contrato |
|---|---|
| `LoginToken` | `@dataclass(frozen=True)` con `nonce: str` y `token: str`, ambos `field(repr=False)` (RNF-7). |
| `new_session_token() -> str` | `secrets.token_urlsafe(32)` ⇒ 32 bytes aleatorios URL-safe (43 caracteres), impredecible y distinto en cada llamada. |
| `validate_session_token(expected: str \| None, provided: str \| None) -> bool` | `False` si cualquiera es `None`, vacío o no es `str`. `True` solo con igualdad exacta mediante `hmac.compare_digest` sobre bytes UTF-8. No lanza excepción con entradas ausentes, vacías o ajenas. |
| `new_login_token(secret: str) -> LoginToken` | `nonce = secrets.token_urlsafe(32)`; `signature = HMAC-SHA256(secret, nonce)` en hexadecimal minúsculas (64 caracteres); `token = f"{nonce}.{signature}"`. `secret` obligatorio no blanco; `ValueError` claro sin incluir el valor del secreto. |
| `validate_login_token(token: str \| None, cookie_nonce: str \| None, secret: str) -> bool` | Exige `secret` válido (`ValueError` si falta). `False` si `token`/`cookie_nonce` son `None`, vacíos o no `str`, o si el formato no es exactamente `nonce.signature` (un punto, ambas partes no vacías). Verifica la coincidencia `cookie_nonce == nonce` y la firma HMAC-SHA256 con `hmac.compare_digest`, combinando ambas comparaciones con `&` (ambas se evalúan; sin cortocircuito). No guarda ni marca el nonce como usado. |

## 3. Semántica verificada

### 3.1 Token de sesión (RF-13, RNF-3)

1. Generación con `secrets.token_urlsafe(32)`; formato `[A-Za-z0-9_-]{43}`.
2. Dos llamadas producen valores distintos.
3. `validate_session_token` devuelve `True` solo con igualdad exacta.
4. `None`, cadena vacía, cadena ajena, longitud distinta y tipos no `str`
   devuelven `False` sin excepción.
5. La comparación se hace sobre bytes UTF-8 con `hmac.compare_digest`, por lo
   que una entrada no ASCII no provoca `TypeError`. Esto se verificó por
   inspección del código (`csrf_service.py:54-56`); no hay un test específico
   de token de sesión Unicode (el test Unicode cubre el secreto de login).

### 3.2 Token de login por doble envío firmado (D4, RF-13, RNF-3)

1. Estructura exacta `nonce.signature`; el nonce es URL-safe de 32 bytes y la
   firma es hexadecimal minúscula de 64 caracteres.
2. La firma se calcula con `hmac.new(secret_utf8, nonce_utf8, sha256).hexdigest()`
   y coincide con un cálculo independiente en las pruebas.
3. `validate_login_token` exige campo y cookie: el nonce del token debe
   coincidir con `cookie_nonce` **y** la firma debe ser válida. Ambas
   comparaciones se ejecutan y se combinan sin cortocircuito.
4. Se rechazan (`False`): token ausente/vacío/no `str`, cookie
   ausente/vacía/ajena/no `str`, firma manipulada, secreto distinto, token de
   otro nonce, formato sin punto, con dos puntos, con nonce vacío o con firma
   vacía.
5. No se persiste ni se consume el nonce: la prevención de replay de sesión
   corresponde al guard/sesión (T13/T15), no a T11.

### 3.3 Secreto obligatorio (RNF-7, D4)

- `new_login_token` y `validate_login_token` lanzan `ValueError` con `None`,
  cadena vacía o solo espacios; el mensaje es genérico y no contiene el valor
  probado.
- No hay secreto por defecto embebido.
- Unicode: el mismo secreto Unicode funciona de forma consistente.
- Espacios: solo se rechaza un secreto completamente en blanco; el secreto se
  firma exactamente como se recibe. Un secreto con espacios internos o en los
  extremos produce una firma distinta de la de su versión recortada y no se
  acepta con el secreto recortado.

## 4. Matriz RF/TC → prueba

Archivo nuevo: **`tests/test_hu_020_csrf_service.py` — 48 casos** (parametrizados),
sin `skip`, `xfail` ni mocks de red/BD.

| RF / RNF / CL / TC | Casos de prueba | Verificación |
|---|---|---|
| RNF-3, RF-13 | `test_new_session_token_is_32_url_safe_bytes_and_unique`, `test_validate_session_token_accepts_the_same_token` | Formato de 43 caracteres URL-safe, unicidad e igualdad exacta. |
| RNF-3, TC-020-019 (parte servicio) | `test_validate_session_token_rejects_invalid_input` | Token ausente, vacío, ajeno, longitud distinta, `None` y tipos no `str` ⇒ `False` sin excepción. |
| RF-13, RNF-3, D4 | `test_new_login_token_has_nonce_dot_signature_format`, `test_new_login_token_is_unique_per_call` | Formato `nonce.signature`, nonce URL-safe, firma hex de 64 y cálculo HMAC independiente; tokens distintos por llamada. |
| RNF-7 | `test_login_token_repr_hides_nonce_and_token` | `repr(LoginToken)` sin nonce ni token. |
| RF-13, TC-020-021 (parte servicio) | `test_validate_login_token_accepts_matching_field_and_cookie`, `test_validate_login_token_rejects_malformed_token` | Correcto ⇒ `True`; sin punto, dos puntos, nonce vacío, firma vacía, vacío, `None` y tipos no `str` ⇒ `False`. |
| RF-13, TC-020-020 (parte servicio) | `test_validate_session_token_rejects_invalid_input` (caso `("a"*43, "b"*43)`), `test_validate_login_token_rejects_missing_empty_or_foreign_cookie`, `test_validate_login_token_rejects_a_cookie_from_another_token` | Token de sesión ajeno, cookie ausente/vacía/ajena y token de login de otro nonce ⇒ `False`. |
| RF-13, RNF-3 | `test_validate_login_token_rejects_a_tampered_signature`, `test_validate_login_token_rejects_a_different_secret` | Firma manipulada o secreto distinto ⇒ `False`. |
| RNF-7, D4 | `test_new_login_token_requires_a_non_blank_secret`, `test_new_login_token_requires_a_secret_value`, `test_validate_login_token_requires_a_non_blank_secret`, `test_validate_login_token_requires_a_secret_value` | `ValueError` con vacío/espacios/`None`; el mensaje no contiene el valor probado. |
| RNF-3, RNF-7 | `test_unicode_secret_is_supported_consistently`, `test_secret_whitespace_is_signed_exactly_and_not_trimmed` | Secreto Unicode consistente; espacios firmados exactamente y sin recorte. |
| CL-1 | Cubierto a nivel de servicio por el rechazo de token/cookie ausentes o inválidos | La sesión expirada/cerrada y el 401/403 son T13/T15/T18. |
| CL-2 | Cubierto a nivel de servicio por una validación determinista y sin estado del token | La idempotencia del doble envío en cancelar/reprogramar es T18. |

## 5. Comandos y resultados reales

Entorno: contenedor `consultorio-pg-019` en marcha en `127.0.0.1:55432`.
`TEST_DATABASE_URL` se construyó **solo en la sesión de shell** a partir del
entorno del contenedor (contraseña codificada con `EscapeDataString`); el DSN y
la contraseña no se imprimen ni se registran. Se retiró
`AUTOMATION_WEBHOOK_AUTH_HEADER` del shell antes de la suite completa.

### 5.1 Fase RED (antes de implementar)

```powershell
py -3.14 -m pytest -q tests\test_hu_020_csrf_service.py
```

```text
E   ModuleNotFoundError: No module named 'consultorio.services.csrf_service'
1 error in 0.41s
```

La prueba detectó la ausencia del módulo antes de implementarlo.

### 5.2 Pruebas T11 (GREEN, ejecución final)

```powershell
py -3.14 -m pytest -q tests\test_hu_020_csrf_service.py
```

```text
................................................                         [100%]
48 passed in 0.16s
```

| Métrica | Valor |
|---|---|
| PASS | **48** |
| FAIL | **0** |
| skip | **0** |
| Duración | **0.16 s** |
| Código de salida | **0** |

Nota de transparencia: dos aserciones iniciales comprobaban `secret not in
message` también para `""` (una cadena vacía es subcadena de cualquier texto).
Se corrigieron para aplicar esa comprobación solo a secretos no vacíos; no se
relajó ninguna comprobación del comportamiento del servicio.

### 5.3 Suite completa

```powershell
py -3.14 -m pytest -q
```

```text
........................................................................ [ 11%]
........................................................................ [ 23%]
........................................................................ [ 35%]
........................................................................ [ 47%]
........................................................................ [ 59%]
........................................................................ [ 71%]
........................................................................ [ 83%]
........................................................................ [ 95%]
..........................                                               [100%]
602 passed in 240.65s (0:04:00)
```

| Métrica | Valor |
|---|---|
| PASS | **602** |
| FAIL | **0** |
| skip | **0** |
| Duración | **240.65 s (0:04:00)** |
| Código de salida | **0** |

Baseline T10: **554 PASS / 0 FAIL / 0 skip**. Total actual:
**554 + 48 = 602 PASS**, sin regresiones.

### 5.4 Verificación del coordinador y revisión técnica

- Coordinador: T11 **48 passed** en 0.12 s; suite completa **602 passed** en
  247.91 s, 0 FAIL, 0 skip, con PostgreSQL real.
- Revisor: veredicto **APROBADO**, sin hallazgos bloqueantes. Señaló tres
  imprecisiones de evidencia (recuento de archivos, alcance de la prueba
  Unicode y atribución de TC-020-020), corregidas en este informe sin cambiar
  código ni pruebas.
- Aprobación funcional de la usuaria: **2026-11-23**.
- Limitaciones aceptadas: el enforcement HTTP, la asociación a la sesión
  cargada, el 403 y la auditoría pertenecen a T13/T15/T18; la fase RED ya no es
  reproducible porque el módulo existe.

## 6. Criterios de implementación de T11

- [x] `new_session_token` genera 32 bytes URL-safe impredecibles y distintos.
- [x] `validate_session_token` compara exactamente con `hmac.compare_digest` y
      no lanza excepción con entradas ausentes, vacías o de tipo ajeno.
- [x] `new_login_token` produce `nonce.signature` con firma HMAC-SHA256 hex de
      64 caracteres y secreto obligatorio sin valor por defecto.
- [x] `validate_login_token` exige campo y cookie, valida nonce y firma en
      tiempo constante y rechaza formatos malformados.
- [x] `repr(LoginToken)` no expone nonce ni token.
- [x] Unicode y espacios del secreto se manejan según el contrato (solo se
      rechaza un secreto en blanco; no se recorta el valor firmado).
- [x] Sin dependencias nuevas, sin logs sensibles y sin secretos embebidos.
- [x] Suite completa en verde, sin regresiones.

## 7. Alcance parcial y pendientes

- **TC-020-019:** la parte de servicio (rechazo de token ausente/vacío/ajeno)
  está cubierta. El **403 sin efectos** en `POST` internos pertenece a
  **T13/T15/T18**.
- **TC-020-020:** la parte de servicio está cubierta por el caso de token de
  sesión ajeno `("a"*43, "b"*43)` y por los casos de cookie de login ajena
  (⇒ `False`). El **403** y la asociación a la sesión cargada pertenecen a
  **T13/T18**.
- **TC-020-021:** la parte de servicio (doble envío ausente, formato inválido,
  firma manipulada ⇒ `False`) está cubierta. El **403**, la cookie
  `consultorio_csrf` y la ruta `/acceso` pertenecen a **T15**.
- **CL-1 y CL-2:** cubiertos solo en la parte de servicio (rechazo
  determinista). La sesión expirada/cerrada (T13) y la idempotencia del doble
  envío en rutas (T18) quedan pendientes de sus tareas.
- **Replay de sesión:** fuera de T11; corresponde al guard/sesión (T13/T15).
- No se requiere validación visual: la tarea no modifica interfaz, plantillas,
  estilos ni navegación.

## 8. Confirmaciones de alcance

- **No se realizó commit** (`git status` muestra tres archivos sin seguimiento:
  `consultorio/services/csrf_service.py`,
  `tests/test_hu_020_csrf_service.py` y este informe).
- **No se modificaron** `specs/020_acceso-por-roles/spec.md` ni `plan.md`.
  El bookkeeping de cierre actualizó `tasks.md` (T11 completada) y `MEMORY.md`.
- **T11 marcada como COMPLETADA** en `tasks.md` tras la aprobación funcional
  de la usuaria (2026-11-23).
- El commit de cierre incluye el servicio, los tests, este informe, `tasks.md`
  y `MEMORY.md`.
- No se implementaron T12–T28, rutas web, plantillas, JavaScript, cookies,
  auditoría, Flask/HTTP, base de datos ni `localStorage`.
