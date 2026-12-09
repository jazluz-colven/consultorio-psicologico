# Evidencia T21 — Retención, consulta y mantenimiento (Spec 020)

> Trazabilidad: `specs/020_acceso-por-roles/spec.md` (RNF-7, RNF-8, RNF-9,
> D14) → `plan.md` §8.6, §11, §13.1 → `tasks.md` T21 → este documento.
> Fecha de ejecución: **2026-12-07**. Rama: `main`. Commit de cierre en `main`;
> sin push.

## 1. Alcance ejecutado

- [x] Purga de `audit_log` con retención configurable (365 días por defecto),
      corte estricto `< now - retención`, `--dry-run` y batching.
- [x] Purga de `login_attempts` con retención de 30 días y `--dry-run`.
- [x] Reutilización de la limpieza de sesiones de un día
      (`session_service.delete_expired`) con `--dry-run`.
- [x] Script operativo `scripts/audit_maintenance.py` con
      `--dry-run`, `--confirm-backup`, `--retention-days` y `--batch-size`.
- [x] Script de consulta de solo lectura `scripts/audit_query.py` con filtros
      de rango UTC, actor, acción, resultado y límite 200/1000.
- [x] Documento `docs/operaciones/auditoria-020.md`.
- [x] Pruebas nuevas: `tests/test_hu_020_retention.py`,
      `tests/test_hu_020_maintenance_scripts.py`,
      `tests/test_hu_020_audit_query.py`,
      `tests/test_hu_020_operations_docs.py`.

No se añadieron rutas web, plantillas, dependencias ni cambios de esquema.

## 2. Archivos modificados

| Archivo | Cambio |
|---|---|
| `consultorio/persistence/access_repository.py` | `count_audit_before`, `delete_audit_before_batch`, `count_login_attempts_before`, `delete_login_attempts_before`, `count_expired_sessions`. |
| `consultorio/services/audit_service.py` | `purge_older_than` con `dry_run` y `batch_size`; validación de lote. |
| `consultorio/services/login_service.py` | `LOGIN_ATTEMPT_RETENTION_DAYS=30` y `purge_older_than`. |
| `consultorio/services/session_service.py` | `SESSION_CLEANUP_RETENTION_DAYS=1` y `dry_run` en `delete_expired`. |
| `scripts/__init__.py` | Paquete de scripts operativos. |
| `scripts/audit_maintenance.py` | Mantenimiento, `MaintenanceReport` y CLI. |
| `scripts/audit_query.py` | Consulta técnica de solo lectura y CLI. |
| `docs/operaciones/auditoria-020.md` | Operación de retención y consulta. |
| `tests/test_hu_020_retention.py` | 25 pruebas de retención (TC-020-034/035). |
| `tests/test_hu_020_maintenance_scripts.py` | 16 pruebas del script (copia, dry-run, batching, códigos y orden de la comprobación de copia). |
| `tests/test_hu_020_audit_query.py` | 13 pruebas de consulta y solo lectura. |
| `tests/test_hu_020_operations_docs.py` | 6 pruebas documentales y de ausencia de secretos. |

## 3. TDD

1. **RED** — `py -3.14 -m pytest -q tests\test_hu_020_retention.py` antes de
   implementar: **3 PASS / 22 FAIL** (faltaban `dry_run`, `batch_size` y
   `login_service.purge_older_than`).
2. **GREEN** — tras implementar repositorio y servicios:
   **25 PASS / 0 FAIL** en `tests/test_hu_020_retention.py`.
3. **REFACTOR** — la limpieza de sesiones quedó centralizada en
   `SESSION_CLEANUP_RETENTION_DAYS`; el script no duplica la regla de un día.

### 3.1 Defecto de coordinación corregido (D-21-1)

La revisión de coordinación detectó que `main()` construía el `Database` y
ejecutaba `ensure_schema()` **antes** de comprobar `--confirm-backup`: una
purga real sin copia podía abrir la base antes de negarse. Corregido así:

- `main()` comprueba `not args.dry_run and not args.confirm_backup` al principio
  y devuelve `EXIT_BACKUP_REQUIRED` (2) **antes** de construir `Database`,
  ejecutar `ensure_schema()` o abrir cualquier conexión.
- `--dry-run` sigue funcionando sin copia y la inyección de `database` para
  tests se mantiene.
- Regresión añadida:
  - `test_cli_without_backup_does_not_touch_injected_database` usa una base
    inyectada que registra llamadas y exige que no haya ninguna;
  - `test_cli_without_backup_does_not_connect_without_dsn` llama a
    `main([], database=None)` con `Config.DATABASE_URL` vacío y exige código 2,
    de modo que cualquier intento de conexión previo cambiaría el resultado.

## 4. Resultados reales con PostgreSQL

Entorno: contenedor `consultorio-pg-019` operativo; `TEST_DATABASE_URL`
definida en la sesión de PowerShell; sin `skip`, `xfail` ni mocks de base de
datos.

### 4.1 Pruebas focalizadas T21

```text
py -3.14 -m pytest -q tests\test_hu_020_retention.py
25 passed in 10.72s

py -3.14 -m pytest -q tests\test_hu_020_maintenance_scripts.py
16 passed in 8.60s

py -3.14 -m pytest -q tests\test_hu_020_audit_query.py
13 passed in 4.57s

py -3.14 -m pytest -q tests\test_hu_020_operations_docs.py
6 passed in 0.06s

py -3.14 -m pytest -q tests\test_hu_020_retention.py tests\test_hu_020_maintenance_scripts.py tests\test_hu_020_audit_query.py tests\test_hu_020_operations_docs.py
60 passed in 24.14s
```

### 4.2 Regresión focalizada

```text
py -3.14 -m pytest -q tests\test_hu_020_audit_service.py tests\test_hu_020_session_lifecycle.py tests\test_hu_020_login_service.py tests\test_token_retirement.py tests\test_hu_020_retention.py tests\test_hu_020_maintenance_scripts.py tests\test_hu_020_audit_query.py tests\test_hu_020_operations_docs.py
148 passed in 59.28s
```

### 4.3 Suite completa

```text
py -3.14 -m pytest -q
837 passed in 369.98s (0:06:09)
```

**837 PASS / 0 FAIL / 0 SKIP.** Baseline previa: 777 PASS; las 60 pruebas
nuevas de T21 no introducen regresiones.

## 5. Criterios de aceptación verificados

- [x] La purga borra **solo** filas estrictamente mayores que la retención;
      la fila exactamente en el corte se conserva.
- [x] `--dry-run` informa del número de filas sin ejecutar ningún `DELETE`
      (verificado contando filas antes y después).
- [x] La purga real sin `--confirm-backup` no borra nada, termina con
      código **2** y no construye/abre la base ni ejecuta `ensure_schema`
      (D-21-1 corregido).
- [x] `--batch-size` no cambia el total borrado ni el corte retenido.
- [x] `retention_days`/`batch_size` inválidos no borran nada y terminan con
      código **1**.
- [x] `login_attempts` usa 30 días por defecto; `sessions` reutiliza la regla
      de un día.
- [x] La consulta devuelve solo las filas filtradas, ordenadas de más reciente
      a más antigua, con tope 200/1000.
- [x] La consulta es de solo lectura: `audit_log`, `login_attempts` y
      `sessions` quedan intactos.
- [x] Instantes naive se rechazan (RNF-9).
- [x] La salida y la documentación no incluyen contraseñas, hashes, tokens ni
      DSN con credenciales.
- [x] No existe ruta web ni plantilla de auditoría.

## 6. Limitaciones declaradas

- El plan §17 descarta un cron interno en la aplicación: la ejecución mensual
  es una tarea operativa externa (manual o programada fuera del proceso web).
- La copia de seguridad es un requisito operativo previo; `--confirm-backup`
  no la crea ni la verifica automáticamente.
- T21 fue **aceptada funcionalmente (2026-12-07)** tras corregir la
  documentación de códigos de salida (NB-1). Las observaciones NB-2..NB-4 del
  revisor se declaran no bloqueantes.

## 7. Estado

**PASS técnico.** Suite completa 837/0/0 con PostgreSQL real. Defecto D-21-1
corregido y con regresión. Revisor **APROBADO (2026-12-07)**, sin defectos
bloqueantes. NB-1 documentado; aceptación funcional de la usuaria
(2026-12-07). Commit de cierre en `main`; sin push.
