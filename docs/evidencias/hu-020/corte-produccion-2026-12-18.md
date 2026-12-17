# Evidencia — Corte de producción de la Spec 020 (Neon/Render)

> Trazabilidad: `specs/020_acceso-por-roles/spec.md` (RF-17, RF-20, RNF-7,
> RNF-15, D10, D13) → `plan.md` §9.4 → `docs/operaciones/acceso-020.md` §8 →
> este documento.
>
> Fecha de ejecución: **2026-12-18**.
> Entorno: Neon `neondb` (PostgreSQL 18.7) y Render
> `https://consultorio-psicologico-z1o5.onrender.com`.
> Resultado: **PASS operativo**. Sin secretos en esta evidencia.

## 1. Alcance ejecutado

- [x] Paso 1: migraciones del esquema en Neon y verificación de `1..9`.
- [x] Paso 2: aprovisionamiento de `admin` y `psicologa` con temporales
      introducidas por `getpass`.
- [x] Paso 3: despliegue de la versión 020 en Render.
- [x] Paso 4: login y cambio obligatorio de ambas cuentas; retirada efectiva de
      las vías de autorización por token.
- [x] Paso 5: retirada de `CONSULTORIO_ADMIN_TOKEN` del entorno de Render y
      reinicio del servicio.
- [x] Verificación externa posterior al reinicio.

No se modificaron `specs/`, el esquema de citas ni las tablas `1..4`.

## 2. Ejecución

### 2.1 Paso 1 — Migraciones

La `DATABASE_URL` de la sesión apuntaba al endpoint **pooler** de Neon. Para
evitar el fallo documentado de `ensure_schema()` por `statement_timeout`, la
operación usó el endpoint **directo** derivado en memoria; no se imprimió ni se
persistió el DSN.

Estado previo comprobado en solo lectura:

- `schema_migrations`: `1,2,3,4`.
- Tablas 020: ausentes.
- `users`: 0 filas.
- `audit_log`: 0 filas.

Ejecución:

```text
ensure_schema=OK
```

Estado posterior:

- `schema_migrations`: `1,2,3,4,5,6,7,8,9`.
- `users`, `sessions`, `login_attempts`, `audit_log`: presentes.
- `users`: 0 filas.
- `audit_log`: 0 filas.

### 2.2 Paso 2 — Aprovisionamiento

Las temporales se introdujeron en una ventana local con `getpass`; no se
enviaron por el chat, no se guardaron en archivos y no se incluyeron en esta
evidencia.

Verificación en solo lectura:

| Cuenta | Rol | `must_change_password` | `password_changed_at` |
|---|---|---|---|
| `admin` | `administrator` | `True` | `NULL` |
| `psicologa` | `psychologist` | `True` | `NULL` |

- Auditoría: `account_provisioned/success` = **2**.
- Sesiones: **0**.

### 2.3 Paso 3 — Despliegue

- Push a `origin/main`: `a8effd4..ebcba7a`.
- `origin/main` verificado en `ebcba7a`.
- Render sirvió la nueva versión: `/acceso` → **200**.
- La página de acceso contiene campo de contraseña y CSRF, y no contiene
  `admin_token`.

### 2.4 Paso 4 — Acceso y retirada de vías por token

La persona operadora inició sesión con ambas cuentas y completó el cambio
obligatorio. Verificación en Neon:

| Cuenta | Rol | `must_change_password` | `password_changed_at` |
|---|---|---|---|
| `admin` | `administrator` | `False` | registrado después de `created_at` |
| `psicologa` | `psychologist` | `False` | registrado después de `created_at` |

Auditoría observada:

| Acción | Resultado | Cantidad |
|---|---|---:|
| `account_provisioned` | `success` | 2 |
| `login` | `success` | 4 |
| `login` | `failure` | 1 |
| `password_change` | `success` | 2 |
| `logout` | `success` | 4 |

- Sesiones activas al cierre: **0** en ambas cuentas.
- El único `login/failure` no bloqueó el acceso posterior; no se investigó más
  porque no afectó al corte.

Pruebas externas con un valor ficticio de sonda (sin usar el token real):

| Vía | Resultado |
|---|---|
| Sin token | **401** |
| `?token=` | **401** |
| Cabecera `X-Admin-Token` | **401** |
| Campo `admin_token` | **401** |

### 2.5 Paso 5 — Retirada de `CONSULTORIO_ADMIN_TOKEN`

La persona operadora eliminó `CONSULTORIO_ADMIN_TOKEN` en **Environment** de
Render y guardó los cambios para reiniciar/replegar el servicio. La retirada y
el reinicio fueron confirmados por la operadora.

Verificación externa posterior:

| Comprobación | Resultado |
|---|---|
| `/` | **200** |
| `/acceso` | **200** |
| `/admin/citas/999999` sin token | **401** |
| `?token=` | **401** |
| Cabecera `X-Admin-Token` | **401** |
| Campo `admin_token` | **401** |

No fue posible leer el valor de las variables de entorno de Render desde esta
sesión (sin API/CLI). La comprobación se limita a la retirada confirmada por la
operadora y al comportamiento externo del servicio.

## 3. Seguridad

- No se documentaron contraseñas temporales, contraseñas nuevas, hashes, tokens
  reales ni DSN con credenciales.
- La sonda de token usada en las pruebas era un valor ficticio.
- Las temporales se introdujeron de forma interactiva y no quedaron en el
  historial de comandos ni en archivos del repositorio.
- El DSN directo se usó solo en memoria.

## 4. Limitaciones

- La ejecución de los pasos 3 y 5 dependió del panel de Render; no se dispone de
  Render CLI/API en el entorno.
- No se capturaron logs de Render en esta evidencia; el arranque se verificó por
  las respuestas HTTP externas.
- Un `login/failure` quedó registrado antes de los accesos correctos; no afectó
  al resultado del corte.

## 5. Estado

**PASS operativo.** Migraciones `1..9`, cuentas con cambio obligatorio
completado, despliegue activo, vías por token en **401** y servicio operativo
tras retirar `CONSULTORIO_ADMIN_TOKEN`.

Pendiente administrativo: commit y push de esta evidencia y de la actualización
de `MEMORY.md`.
