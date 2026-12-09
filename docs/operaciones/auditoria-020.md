# Auditoría 020: consulta técnica y mantenimiento

> Trazabilidad: Spec 020 (`specs/020_acceso-por-roles/spec.md`), RF-14/RF-16,
> RNF-7/RNF-8/RNF-9, D14 → `plan.md` §8.6, §11 y §13.1 → `tasks.md` T21 →
> este documento.
> Evidencia de ejecución: `docs/evidencias/hu-020/t21-retencion-consulta-mantenimiento.md`.

Este documento explica cómo **consultar** el rastro de auditoría y cómo aplicar
la **retención** sin una pantalla web. La Spec 020 prohíbe expresamente una
ruta o plantilla de auditoría: la operación se hace con dos comandos de solo
lectura/purga sobre PostgreSQL.

## 1. Qué se conserva y durante cuánto tiempo

| Dato | Retención | Dónde se aplica | Quién lo ejecuta |
|---|---|---|---|
| `audit_log` | 12 meses (`AUDIT_RETENTION_DAYS=365`) | `scripts.audit_maintenance` | Operación (script mensual) |
| `login_attempts` | 30 días (`LOGIN_ATTEMPT_RETENTION_DAYS=30`) | `scripts.audit_maintenance` | Operación (script mensual) |
| `sessions` expiradas/revocadas | 1 día tras expirar o revocar | `scripts.audit_maintenance` y login correcto | Aplicación y operación |

Reglas permanentes:

- La purga de auditoría es **solo por antigüedad**. Nunca se borra por
  `actor`, `result`, `action` ni por cualquier otro filtro. Hacerlo sería una
  decisión nueva que la spec no cubre.
- La purga **no se ejecuta en cada petición**: es un script explícito.
- La limpieza de sesiones reutiliza la regla de un día de
  `session_service.delete_expired`; el script no la duplica.
- Todos los instantes se comparan en **UTC** con el reloj inyectable
  (`access_time`). La visualización en `America/Bogota` es responsabilidad de
  la interfaz, no de estos scripts.
- El script no imprime usuarios, contraseñas, hashes, tokens ni el DSN. Solo
  muestra recuentos agregados.

## 2. Requisitos previos

1. `DATABASE_URL` debe apuntar a la base correcta (la misma que usa la
   aplicación). No se escribe el DSN en el repositorio ni en este documento.
2. El entorno debe poder importar `psycopg` y el paquete del proyecto
   (`consultorio`), igual que la suite de pruebas.
3. Los scripts se ejecutan desde la raíz del repositorio con Python 3.14:

   ```powershell
   py -3.14 -m scripts.audit_maintenance --dry-run
   ```

4. **Antes de la primera purga real** debe existir una copia de seguridad de
   la base de datos, según la política operativa de la Spec 019. Sin copia, el
   script se niega a borrar.

## 3. Copia de seguridad obligatoria

La purga real exige el indicador `--confirm-backup`. El script lo comprueba
**antes de tocar la base de datos**:

- sin `--confirm-backup` y sin `--dry-run` → no ejecuta ningún `DELETE` y
  termina con código **2**;
- con `--dry-run` no hace falta copia, porque no se borra nada;
- `--confirm-backup` es una confirmación explícita de que la copia existe y se
  ha verificado; no crea la copia por sí solo.

Procedimiento recomendado:

1. Verificar la copia de seguridad de la base (política de 019).
2. Ejecutar primero el mantenimiento en seco.
3. Revisar los recuentos.
4. Ejecutar la purga real con `--confirm-backup`.
5. Registrar la fecha y los recuentos en el parte de operación.

## 4. Mantenimiento: `scripts.audit_maintenance`

### 4.1 Simulación sin borrar (`--dry-run`)

```powershell
py -3.14 -m scripts.audit_maintenance --dry-run
```

Salida esperada (los números dependen de los datos):

```text
Mantenimiento de auditoría (Spec 020 / T21)
Modo: DRY-RUN (no se borra nada)
Auditoría > 365 días: 0 filas se borrarían.
Intentos de acceso > 30 días: 0 filas se borrarían.
Sesiones expiradas/revocadas > 1 día(s): 0 filas se borrarían.
Total: 0 filas se borrarían.
```

`--dry-run` ejecuta únicamente consultas de recuento y **no** ejecuta ningún
`DELETE`. Es obligatorio revisarlo antes de una purga real.

### 4.2 Purga real con copia confirmada

```powershell
py -3.14 -m scripts.audit_maintenance --confirm-backup
```

Orden de ejecución, siempre el mismo:

1. `audit_log` con antigüedad mayor que la retención configurada;
2. `login_attempts` con antigüedad mayor que 30 días;
3. sesiones expiradas o revocadas hace más de un día.

Cada paso usa el mismo instante UTC, de modo que los cortes son coherentes
entre las tres tablas.

### 4.3 Opciones

| Opción | Efecto |
|---|---|
| `--dry-run` | Cuenta las filas que se borrarían; no ejecuta `DELETE`. |
| `--confirm-backup` | Confirma la copia de seguridad; obligatorio para purgar. |
| `--retention-days N` | Días de retención de auditoría. Por defecto, `AUDIT_RETENTION_DAYS` (365). Debe ser un entero `>= 1`. |
| `--batch-size N` | Borra la auditoría en lotes de `N` filas (transacciones cortas). Por defecto, un único `DELETE`. Debe ser un entero `>= 1`. |

El batching no cambia el límite de retención ni el total borrado: solo reduce
el tamaño de cada transacción. El corte sigue siendo estricto
(`occurred_at < now - retención`), por lo que una fila exactamente en el
instante límite se conserva.

### 4.4 Códigos de salida

| Código | Significado |
|---|---|
| `0` | Ejecución correcta (simulación o purga). |
| `1` | Error semántico o de validación del script (por ejemplo, retención `0` o lote `0`) o error de base de datos; no se debe asumir que se borró algo. |
| `2` | Falta `--confirm-backup` en una purga real **o** error de sintaxis/tipo detectado por `argparse` (por ejemplo, un valor no numérico en `--retention-days` o `--batch-size`). |

En los dos supuestos del código `2` —falta de copia confirmada y argumento
sintáctica o tipológicamente inválido— el script **no abre la base de datos ni
borra nada**: la comprobación de copia se hace antes de construir/abrir la
conexión y `argparse` rechaza los argumentos antes de ejecutar el
mantenimiento.

Los mensajes de error no incluyen el DSN ni datos de las filas.

### 4.5 Periodicidad

La operación se ejecuta **una vez al mes** mediante el mecanismo operativo
habitual (tarea programada externa o ejecución manual documentada). La
aplicación no incorpora un planificador ni un cron interno: el plan §17
descarta esa opción para no añadir infraestructura al proceso web.

## 5. Consulta técnica: `scripts.audit_query`

La consulta es **de solo lectura**: no inserta, actualiza ni elimina filas, y
no necesita un rol adicional. Devuelve las filas de `audit_log` ordenadas de
más reciente a más antigua.

### 5.1 Filtros

| Opción | Descripción |
|---|---|
| `--from ISO-8601` | Instante inicial UTC, inclusive. Debe incluir zona horaria. |
| `--to ISO-8601` | Instante final UTC, inclusive. Debe incluir zona horaria. |
| `--actor USUARIO` | Usuario exacto (se normaliza igual que en el almacenamiento). |
| `--action ACCIÓN` | Acción del catálogo de auditoría. |
| `--result RESULTADO` | Resultado del catálogo de auditoría. |
| `--limit N` | Máximo de filas. Por defecto `200`; máximo `1000`. |

Un instante sin zona horaria (`2026-11-18T10:00:00`) se rechaza para no mezclar
zonas (RNF-9). Un `--limit` fuera del rango `1..1000`, una acción o un
resultado desconocidos se rechazan antes de consultar la base.

### 5.2 Ejemplos

```powershell
# Últimos accesos fallidos de un usuario en un rango UTC
py -3.14 -m scripts.audit_query --from 2026-11-01T00:00:00Z --to 2026-11-30T23:59:59Z --actor admin --action login --result failure --limit 200

# Consultas de agenda denegadas en los últimos días
py -3.14 -m scripts.audit_query --action access_denied --result denied

# Inspección de un rango amplio, con el tope por defecto
py -3.14 -m scripts.audit_query --from 2026-01-01T00:00:00Z --to 2026-12-31T23:59:59Z
```

Salida esperada (una línea por fila, separada por tabuladores):

```text
Auditoría: 2 fila(s).
2026-11-18T10:00:00+00:00	operator	access_denied	denied	agenda	sin_permiso
2026-11-17T10:00:00+00:00	operator	agenda_view	denied	agenda	sin_permiso
```

Columnas: instante UTC, actor, acción, resultado, recurso y motivo. No se
imprimen contraseñas, hashes, tokens ni el DSN.

## 6. Prohibiciones y alcance

- **No hay ruta web ni plantilla de auditoría**: la consulta es un comando.
- **No se borra de forma selectiva** por actor o resultado; la única purga
  automática es por antigüedad.
- **No se añaden dependencias** para estos scripts: usan la configuración,
  la capa de persistencia y los servicios existentes.
- **No se documentan valores reales** de contraseñas, hashes, tokens ni DSN.

## 7. Verificación

Las pruebas que respaldan este documento son:

- `tests/test_hu_020_retention.py` (TC-020-034 y retención de 30 días).
- `tests/test_hu_020_maintenance_scripts.py` (copia obligatoria, `--dry-run`,
  batching, códigos de salida y orden de los tres pasos).
- `tests/test_hu_020_audit_query.py` (filtros, tope, solo lectura y ausencia de
  datos sensibles en la salida).
- `tests/test_hu_020_operations_docs.py` (este documento describe los comandos
  y no contiene secretos).

Para ejecutarlas con PostgreSQL real:

```powershell
py -3.14 -m pytest -q tests\test_hu_020_retention.py tests\test_hu_020_maintenance_scripts.py tests\test_hu_020_audit_query.py tests\test_hu_020_operations_docs.py
```
