# Evidencia T22 — Documentación operativa, runbook de corte y verificación de secretos (Spec 020)

> Trazabilidad: `specs/020_acceso-por-roles/spec.md` (RF-20, RNF-7, RNF-11, D10,
> D17) → `plan.md` §9.3, §9.4, §10, §11, §13.1, §14.3 (TC-020-039 y
> TC-020-042 parte) → `tasks.md` T22 → este documento.
> Fecha de ejecución: **2026-12-10**. Aceptación funcional: **2026-12-17**.
> Rama: `main`. Commit de cierre en `main`; sin push.

## 1. Alcance ejecutado

- [x] Nuevo `docs/operaciones/acceso-020.md` con:
  - trazabilidad a Spec 020 / plan / T22;
  - las dos cuentas (`admin`/`administrator`, `psicologa`/`psychologist`);
  - `access_service.provision_account` y `access_service.reset_password`
    invocados desde consola, nunca por HTTP;
  - procedimiento reproducible con here-string de PowerShell a `py -3.14 -`,
    `getpass`, `DatabaseTarget.from_config(Config)` y `Database`;
  - marcadores `<TEMPORAL_ADMIN>` y `<TEMPORAL_PSICOLOGA>`;
  - entrega por canal seguro y prohibición de documentar/loguear/commitear;
  - política de contraseñas, cambio obligatorio y reset con revocación de
    sesiones;
  - idempotencia y uso de reset ante duplicados;
  - runbook de corte Neon/Render con los cinco pasos en orden;
  - regla bloqueante, rollback, SQL de solo lectura y enlace a
    `docs/operaciones/auditoria-020.md`.
- [x] `docs/operaciones/postgresql.md` actualizado: tablas `users`, `sessions`,
      `login_attempts`, `audit_log`, migraciones `1..9`, retirada de la
      referencia a `CONSULTORIO_ADMIN_TOKEN` y enlace al procedimiento de
      cuentas y corte.
- [x] `tests/test_hu_020_operations_docs.py` ampliado con las pruebas de T22.
- [x] Sin rutas web, UI de usuarios ni cambios de esquema.

No se modificaron `specs/`, `MEMORY.md` ni `tasks.md`.

## 2. Archivos creados y modificados

| Archivo | Cambio |
|---|---|
| `docs/operaciones/acceso-020.md` | Nuevo: cuentas, aprovisionamiento, reset, política, entrega segura y runbook de corte. |
| `docs/operaciones/postgresql.md` | Tablas nuevas y migraciones `1..9`; advertencia de Render sin la variable del token; enlace a `acceso-020.md`. |
| `tests/test_hu_020_operations_docs.py` | 18 pruebas nuevas de T22 (se mantienen las 6 de T21). |
| `docs/evidencias/hu-020/t22-documentacion-operativa-runbook.md` | Este documento. |

## 3. Criterios T22

- [x] **RF-20 / D17:** el documento exige cambio obligatorio en el primer acceso
      y tras reset; la temporal no habilita el área interna.
- [x] **RNF-7:** no se documentan ni registran contraseñas, hashes, tokens ni
      DSN con credenciales.
- [x] **RNF-11:** no se añaden dependencias; el procedimiento usa el stack
      existente (solo biblioteca estándar del proyecto).
- [x] **D10:** corte seco sin convivencia con el token y retirada de la variable
      de entorno.
- [x] Las dos cuentas tienen exactamente un rol cada una.
- [x] El aprovisionamiento y el reset son operativos externos, no HTTP.
- [x] La temporal se pide con `getpass` y no queda en el historial de shell.
- [x] El runbook contiene los cinco pasos en el orden obligatorio.
- [x] Existe la regla bloqueante de no desplegar sin cuentas provisionadas.
- [x] Existe rollback documentado y las tablas nuevas son aditivas.
- [x] La verificación usa SQL de solo lectura, sin secretos.
- [x] Aceptación funcional de la usuaria (2026-12-17).

## 4. Resultados reales de pruebas

Entorno: contenedor `consultorio-pg-019` operativo; `TEST_DATABASE_URL`
definida solo en la sesión de PowerShell; sin `skip`, `xfail` ni mocks de base
de datos. Docker Desktop no respondía al inicio de la sesión; se inició y se
levantó el contenedor antes de ejecutar (recuperación de entorno, no un fallo
funcional).

### 4.1 Pruebas focalizadas T22

```text
py -3.14 -m pytest -q tests\test_hu_020_operations_docs.py
24 passed in 0.09s
```

(6 pruebas de T21 + 18 nuevas de T22.)

### 4.2 Regresión T8 (aprovisionamiento y reset)

```text
py -3.14 -m pytest -q tests\test_hu_020_access_service.py
14 passed in 9.01s
```

### 4.3 Suite completa

```text
py -3.14 -m pytest -q
855 passed in 376.36s (0:06:16)
```

**855 PASS / 0 FAIL / 0 SKIP.** Baseline previa conocida: 837 PASS; el
incremento es exactamente de **18 pruebas nuevas** de T22, sin regresiones.

## 5. Verificación de secretos

Comando ejecutado (PowerShell + `Select-String`). El comando agrupa por archivo
y muestra **solo nombres y recuentos**; nunca imprime los valores coincidentes:

```powershell
$files = Get-ChildItem -Path . -Recurse -File -Include *.md,*.py,*.txt,*.yaml,*.yml,*.json,*.ps1 |
  Where-Object { $_.FullName -notmatch '\\\.git\\' }
$patterns = [ordered]@{
  'DSN_credenciales' = 'postgres(ql)?://[^\s]*:[^\s]*@'
  'hash_scrypt'      = 'scrypt\$n=\d+,r=\d+,p=\d+\$[A-Za-z0-9+/=]+\$[A-Za-z0-9+/=]+'
  'token_asignacion' = 'CONSULTORIO_ADMIN_TOKEN\s*=\s*[^`\s]+'
  'bearer_largo'     = 'Bearer\s+[A-Za-z0-9._-]{10,}'
}
foreach ($name in $patterns.Keys) {
  $matches = $files | Select-String -Pattern $patterns[$name]
  "=== $name ==="
  if ($matches) {
    $matches | Group-Object Path | Select-Object Name, Count
    "TOTAL=" + $matches.Count
  } else {
    "TOTAL=0"
  }
}
```

Resultados y clasificación (sin valores sensibles):

| Patrón | Coincidencias | Clasificación |
|---|---|---|
| DSN con credenciales embebidas | 20 | 17 en documentación con marcadores (`<usuario>`, `<contraseña>`, `password-local` o `local-placeholder`) y 3 en tests (`tests/conftest.py` 1 y `tests/test_pg_resilience.py` 2) con DSN ficticios; ninguno es una credencial real. |
| Hash scrypt real | 0 | Sin hashes en documentación, tests ni evidencia. |
| Asignación de token | 4 | 2 valores ficticios de prueba (`legacy-token` en evidencia T20 y `test-admin-token` en `specs/018`) y 2 patrones de código `os.environ.get(...)` en `specs/018`; ninguno es un token real. |
| `Bearer` largo | 0 | Sin tokens portadores. |

Comprobación focalizada de los archivos T22 (booleanos, sin valores):

```text
docs\operaciones\acceso-020.md                        -> DSN_credenciales=False hash_scrypt=False bearer=False
docs\operaciones\postgresql.md                        -> DSN_credenciales=True  hash_scrypt=False bearer=False
tests\test_hu_020_operations_docs.py                  -> DSN_credenciales=False hash_scrypt=False bearer=False
docs\evidencias\hu-020\t22-documentacion-operativa-runbook.md -> DSN_credenciales=False hash_scrypt=False bearer=False
```

- `acceso-020.md`, el test y esta evidencia no contienen DSN con credenciales,
  hashes ni tokens.
- `postgresql.md` conserva 4 placeholders de DSN de la Spec 019 (`<usuario>` /
  `<contraseña>`, `password-local` y `local-placeholder`); no son credenciales y
  no se introdujeron en T22.
- Los placeholders de test quedan clasificados como valores ficticios; no se
  eliminaron porque son fixtures existentes.

## 6. Limitaciones declaradas

- T22 entrega y prueba la **documentación y el runbook**; la ejecución real de
  la migración en Neon, el despliegue en Render, el login de ambos roles y la
  retirada de la variable de entorno las realiza **la usuaria** desde los
  paneles. No se afirma su ejecución.
- No se aprovisionaron cuentas reales ni se tocó ninguna base de producción
  durante esta tarea.
- No se modificaron el esquema ni las rutas web.

## 7. Estado

**PASS técnico.** 24/24 pruebas documentales T22, 14/14 de regresión T8 y suite
completa **855/0/0** con PostgreSQL real. Revisión de secretos sin hallazgos de
credenciales reales. Revisor **APROBADO** tras corregir los hallazgos no
bloqueantes. Aceptada funcionalmente por la usuaria (2026-12-17). Commit de
cierre en `main`; sin push. Pendiente la ejecución operativa del corte en
Neon/Render.
