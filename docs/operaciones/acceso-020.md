# Acceso 020: cuentas, aprovisionamiento y corte seguro

> Trazabilidad: Spec 020 (`specs/020_acceso-por-roles/spec.md`), RF-20, RNF-7 y
> RNF-11, decisiones D10 y D17 → `plan.md` §9.3, §9.4, §10, §11, §13.1 y §14.3
> (TC-020-039/TC-020-042) → `tasks.md` T22 → este documento.
> Verificación relacionada: `docs/operaciones/auditoria-020.md`.

Este documento explica cómo crear y restablecer las **dos cuentas internas** de
la Spec 020 y cómo ejecutar el **corte seguro** del acceso por sesión en
producción (Neon + Render). El aprovisionamiento y el restablecimiento se hacen
siempre por un **procedimiento operativo externo** (consola), nunca por HTTP ni
desde la aplicación web.

## 1. Alcance y reglas permanentes

- [x] Exactamente **dos cuentas**, una por rol, sin interfaz de gestión de
      usuarios.
- [x] Aprovisionamiento y restablecimiento solo desde consola con
      `access_service`, nunca por una ruta web.
- [x] Ninguna contraseña temporal, hash, token ni DSN con credenciales se
      documenta, se registra en logs o se incluye en un commit.
- [x] El corte en producción sigue un orden obligatorio y tiene una regla
      bloqueante (ver §8).

Las cuentas son:

| Usuario | Rol (`users.role`) | Uso |
|---|---|---|
| `admin` | `administrator` | Acceso de administración |
| `psicologa` | `psychologist` | Acceso de la psicóloga |

No se crean más cuentas ni se asigna más de un rol por cuenta (RF-21). El
esquema lo garantiza con `CHECK (role IN ('administrator','psychologist'))` y el
índice único `lower(username)`.

## 2. Requisitos previos

1. Estar en la raíz del repositorio.
2. Tener `DATABASE_URL` definida **solo en la sesión** de PowerShell y apuntando
   a la base correcta (Neon en producción; el contenedor local en desarrollo).
   No se imprime ni se copia el DSN en documentos, chat o evidencia.
3. Haber aplicado antes las migraciones del esquema (pasos 5..9 de
   `PG_SCHEMA_STEPS`) en la base de destino. En producción esto es el paso 1 del
   runbook (§8); no se aprovisiona sobre un esquema incompleto.
4. Disponer de Python 3.14 (`py -3.14`) y de las dependencias del proyecto
   (`psycopg`, ver `docs/operaciones/postgresql.md`).

Comprobar que la variable está definida **sin mostrar su valor**:

```powershell
if ($env:DATABASE_URL) { "DATABASE_URL definida" } else { "DATABASE_URL NO definida" }
```

## 3. Invocación segura desde consola (sin dejar la temporal en el historial)

Los servicios implicados son:

- `access_service.provision_account(username, role, temporary_password, database)`
- `access_service.reset_password(username, temporary_password, database)`

Ambos viven en `consultorio.services.access_service` y se invocan desde un
procedimiento operativo externo. La contraseña temporal **se pide con
`getpass`** y nunca se escribe en la línea de comandos, en un archivo ni en el
historial de PowerShell.

### 3.1 Plantilla copiable

Copiar el bloque completo en una consola de PowerShell desde la raíz del
repositorio. Solo se editan los valores **no secretos** de las tres primeras
variables (`operation`, `username`, `role`). La temporal se introduce en el
prompt interactivo y no se muestra.

```powershell
@'
import getpass

from consultorio.config import Config
from consultorio.persistence.database import Database, DatabaseTarget
from consultorio.services import access_service

# --- Valores NO secretos: editar solo estas tres líneas ---
operation = "provision"          # "provision" para alta, "reset" para restablecer
username = "admin"               # "admin" o "psicologa"
role = "administrator"           # "administrator" o "psychologist" (solo en "provision")

def run() -> None:
    temporary = getpass.getpass("Contraseña temporal (no se muestra): ")

    target = DatabaseTarget.from_config(Config)
    database = Database(target)

    if operation == "provision":
        result = access_service.provision_account(username, role, temporary, database)
    elif operation == "reset":
        result = access_service.reset_password(username, temporary, database)
    else:
        raise SystemExit("operation debe ser 'provision' o 'reset'")

    # Nunca se imprime la contraseña; solo el resultado/estado.
    if isinstance(result, str):
        print(f"Resultado: {result}")
    else:
        print(
            f"Cuenta: {result.username} | rol: {result.role} | "
            f"must_change_password: {result.must_change_password}"
        )

run()
'@ | py -3.14 -
```

Notas de uso:

- El bloque se envía por `stdin` (`py -3.14 -`); la temporal no aparece en la
  línea de comandos ni en el historial.
- `DatabaseTarget.from_config(Config)` toma `DATABASE_URL` de la sesión y
  `Database` abre la conexión de forma perezosa; el servicio aplica el esquema de
  forma idempotente antes de escribir.
- La salida solo muestra el usuario, el rol y `must_change_password`; nunca la
  contraseña ni el hash.

### 3.2 Aprovisionar las dos cuentas

Ejecutar la plantilla dos veces cambiando solo las líneas no secretas:

1. `operation = "provision"`, `username = "admin"`, `role = "administrator"`.
2. `operation = "provision"`, `username = "psicologa"`,
   `role = "psychologist"`.

Cada ejecución pide la temporal por `getpass`. El servicio valida el rol y la
política, guarda el hash scrypt, marca `must_change_password=TRUE` y audita
`account_provisioned/success` con `reason='provisioning'` en la misma
transacción. El valor devuelto puede ser:

| Resultado | Significado | Acción |
|---|---|---|
| objeto `Account` | Alta correcta | Entregar la temporal por canal seguro |
| `invalid_role` | Rol fuera de `administrator`/`psychologist` | Corregir el valor no secreto |
| `invalid_password` | Temporal incumple la política | Elegir otra temporal |
| `account_exists` | Ya existe una cuenta con ese usuario | **No sobrescribir**; usar reset (§3.3) |

Las dos cuentas deben quedar con **un rol cada una**:
`admin → administrator` y `psicologa → psychologist`.

### 3.3 Restablecer una contraseña temporal

Ejecutar la plantilla con `operation = "reset"` y el `username` de la cuenta
(`admin` o `psicologa`). El valor `role` no se usa en este caso.

`access_service.reset_password(username, temporary_password, database)`:

- actualiza el hash y vuelve a fijar `must_change_password=TRUE`;
- deja `password_changed_at=NULL`;
- **revoca todas las sesiones activas** de la cuenta (D13);
- audita `password_reset/success` con `reason='manual_reset'`;
- rechaza reutilizar la contraseña anterior (`invalid_password`).

Resultados posibles, además del objeto `Account`: `account_not_found` (la cuenta
no existe; no se crea implícitamente) e `invalid_password` (política incumplida
o igual a la anterior).

## 4. Política de contraseñas y cambio obligatorio

La política es la de la Spec 020 (RNF-15) y la aplica `password_service`:

- Longitud **≥ 12 caracteres**.
- Distinta del **identificador de usuario**.
- Distinta de la **contraseña temporal anterior** (en el reset se comprueba
  contra el hash vigente).
- No se exigen mayúsculas, dígitos ni símbolos obligatorios.

Reglas de cambio obligatorio:

- Toda alta y todo reset dejan `must_change_password=TRUE`.
- En el **primer acceso** y **tras un reset**, la sesión solo puede cambiar la
  contraseña; cualquier otra función del área interna se deniega sin efectos
  (RF-20, CL-13).
- Un reset **revoca todas las sesiones** de la cuenta; el cambio obligatorio se
  conserva hasta que la persona fije una contraseña nueva válida y distinta.
- El cambio exitoso vuelve a dejar `must_change_password=FALSE` y rota la sesión
  actual.

## 5. Idempotencia y duplicados

- `provision_account` **no sobrescribe** una cuenta existente: devuelve
  `account_exists` y no audita ni modifica nada.
- Para corregir la contraseña de una cuenta existente se usa siempre
  `reset_password` (§3.3), nunca un segundo alta.
- No se borran cuentas desde la aplicación; una baja o cambio de rol es una
  decisión operativa nueva, fuera de esta spec.

## 6. Entrega de temporales y prohibiciones

- La temporal se entrega a la persona por un **canal seguro fuera del
  repositorio** (por ejemplo, gestor de contraseñas o canal acordado con la
  usuaria). No se envía por correo sin cifrar ni se deja en un archivo del
  proyecto.
- La documentación usa **marcadores literales** y nunca valores reales:
  `<TEMPORAL_ADMIN>` y `<TEMPORAL_PSICOLOGA>`.
- Está prohibido **documentar, loguear o commitear** contraseñas temporales,
  hashes, tokens o DSN con credenciales.
- El aprovisionamiento no crea cuentas al arrancar la aplicación: solo se
  ejecuta cuando la persona operadora lanza el procedimiento.

## 7. Verificación con SQL de solo lectura (sin secretos)

Tras provisionar o resetear, comprobar el estado con consultas **de solo
lectura** en el SQL Editor de Neon (o equivalente). No devuelven contraseñas ni
hashes.

```sql
-- Migraciones aplicadas (deben aparecer 1..9)
SELECT version, applied_at FROM schema_migrations ORDER BY version;

-- Cuentas y estado del cambio obligatorio (sin hash)
SELECT username, role, must_change_password, created_at, updated_at
  FROM users
 ORDER BY username;

-- Sesiones activas por cuenta
SELECT u.username, count(*) AS active_sessions
  FROM sessions s
  JOIN users u ON u.id = s.account_id
 WHERE s.revoked_at IS NULL
   AND s.absolute_expires_at > now()
 GROUP BY u.username
 ORDER BY u.username;

-- Rastro de aprovisionamiento y reset
SELECT occurred_at, actor_username, action, result, reason
  FROM audit_log
 WHERE action IN ('account_provisioned', 'password_reset')
 ORDER BY occurred_at DESC
 LIMIT 20;
```

Resultado esperado: versiones `1..9`; exactamente `admin/administrator` y
`psicologa/psychologist` con `must_change_password = TRUE` tras el alta; y una
fila de auditoría por operación. La consulta técnica y la retención se detallan
en `docs/operaciones/auditoria-020.md`.

## 8. Runbook de corte seguro en producción (Neon/Render)

> **Regla bloqueante:** **no se despliega la 020 sin las cuentas provisionadas**.
> El nuevo despliegue retira la autorización por token; si las cuentas no
> existen, el área de administración queda **inaccesible** y no hay vía de
> recuperación por token. Si fallan los pasos 1–2, **se detiene el corte** y se
> mantiene la versión anterior.

Orden obligatorio; no se altera sin aprobación:

### Paso 1 — Migraciones del esquema (pasos 5..9)

Ejecutar `PG_SCHEMA_STEPS` (pasos 5..9: `users`, `sessions`, `login_attempts`,
`audit_log` e índice de purga) contra la base real de Neon, dentro del advisory
lock existente `719019`, y verificar el registro en `schema_migrations`.

- Las tablas son **aditivas**: la versión anterior de la aplicación sigue
  funcionando mientras se migra.
- No se modifica ningún paso 1..4 ni las tablas de citas.
- Verificar con la consulta `SELECT version, applied_at FROM schema_migrations
  ORDER BY version;` (deben aparecer `1..9`).

No existe una CLI para ejecutar solo los pasos 5..9. `Database.ensure_schema()`
aplica **todos** los pasos `1..9` de `PG_SCHEMA_STEPS` de forma idempotente y en
una sola transacción bajo el advisory lock `719019`; como `1..4` ya están
aplicados (Spec 019), reaplicarlos no cambia nada y solo añade `5..9`. Ejecutar
con `DATABASE_URL` apuntando a la base de destino (sin imprimir el DSN):

```powershell
@'
from consultorio.config import Config
from consultorio.persistence.database import Database, DatabaseTarget

Database(DatabaseTarget.from_config(Config)).ensure_schema()
'@ | py -3.14 -
```

Después, verificar en `schema_migrations` que están las versiones `1..9` (ver
§7).

### Paso 2 — Aprovisionar las dos cuentas en la base real

Con `DATABASE_URL` apuntando a Neon y el procedimiento de §3, crear:

- `admin` con rol `administrator`;
- `psicologa` con rol `psychologist`.

Cada una con su `<TEMPORAL_ADMIN>` / `<TEMPORAL_PSICOLOGA>` entregada por canal
seguro, `must_change_password=TRUE` y auditoría `account_provisioned`. Sin
secretos en el repositorio. Verificar con el SQL de solo lectura de §7.

### Paso 3 — Desplegar la versión con acceso por sesión

Solo después de completar los pasos 1 y 2. El despliegue retira la autorización
por token en todas las rutas internas (RF-17) y activa el acceso con usuario,
sesión, rol y CSRF.

### Paso 4 — Verificar el acceso y la retirada de las vías de token

En la web desplegada:

1. Iniciar sesión con `admin` y con `psicologa`.
2. Completar el **cambio obligatorio** en el primer acceso de cada cuenta.
3. Comprobar que el área interna responde con sesión y rol.
4. Comprobar que las vías antiguas del token ya **no autorizan**:
   - `?token=` en la URL,
   - cabecera `X-Admin-Token`,
   - campo de formulario `admin_token`.

Registrar la evidencia sin incluir valores de token.

### Paso 5 — Retirar `CONSULTORIO_ADMIN_TOKEN` del entorno de Render

Eliminar `CONSULTORIO_ADMIN_TOKEN` de **Environment** en Render, reiniciar el
servicio y confirmar que la aplicación arranca sin la variable. La 020 ya no la
usa; no debe recrearse. Un aviso de arranque puede indicar que la variable sigue
definida: es una señal para retirarla, no una vía de acceso.

## 9. Rollback

- Revertir el despliegue a la versión anterior (con token) si el corte debe
  deshacerse.
- Si ya se ejecutó el **paso 5** y se retiró `CONSULTORIO_ADMIN_TOKEN` del
  entorno, revertir al artefacto con token exige **restaurar la variable desde
  el gestor de secretos**. Esta documentación no registra ningún valor de token.
- Las tablas nuevas (`users`, `sessions`, `login_attempts`, `audit_log`) son
  **aditivas**: pueden quedar sin uso en el rollback y **no se borran datos**.
- El rollback no restaura tokens ni contraseñas en la documentación; solo
  revierte el artefacto desplegado.

## 10. Variables de entorno en Render

Variables que la 020 **sí** usa y deben conservarse (valores como secretos en
Render, nunca en el repositorio):

- `DATABASE_URL` (endpoint directo de Neon, TLS obligatorio).
- `SECRET_KEY` / `CSRF_SECRET` (al menos uno; `CSRF_SECRET` es el dedicado).
- `SESSION_IDLE_SECONDS`, `SESSION_ABSOLUTE_SECONDS`, `LOGIN_MAX_ATTEMPTS`,
  `LOGIN_WINDOW_SECONDS`, `SESSION_COOKIE_SECURE`, `AUDIT_RETENTION_DAYS` (valores
  validados por `config.py`).

**No debe conservarse** `CONSULTORIO_ADMIN_TOKEN`: la 020 ya no la usa y debe
quedar retirada del entorno (paso 5). No se recrea.

## 11. Verificación de este documento

- `tests/test_hu_020_operations_docs.py` comprueba que este documento existe,
  tiene trazabilidad, describe `provision_account` y `reset_password`, contiene
  ambos marcadores `<TEMPORAL_ADMIN>` / `<TEMPORAL_PSICOLOGA>`, el canal seguro,
  los cinco pasos en orden, la regla bloqueante y la retirada de
  `CONSULTORIO_ADMIN_TOKEN`, y que no incluye secretos ni DSN con credenciales.
- Las pruebas de aprovisionamiento y reset están en
  `tests/test_hu_020_access_service.py` (TC-020-004, TC-020-005 y T8).
- La consulta y la retención de auditoría se verifican en
  `tests/test_hu_020_retention.py`, `tests/test_hu_020_maintenance_scripts.py`,
  `tests/test_hu_020_audit_query.py` y
  `docs/operaciones/auditoria-020.md`.

Para ejecutar las pruebas documentales con PostgreSQL real:

```powershell
py -3.14 -m pytest -q tests\test_hu_020_operations_docs.py
```
