# T1 — Verificar baseline y estado de Git (Spec 020)

- **Fecha:** 2026-11-18
- **Rama:** `main`
- **Commit de referencia:** `3989544` — `docs(020): aprueba el plan y las tareas de acceso por roles`
- **Tarea:** T1 de `specs/020_acceso-por-roles/tasks.md`
- **Cubre:** RNF-10, RNF-13
- **Prueba asociada:** TC-020-001

## 1. Estado de Git

Comandos ejecutados:

```powershell
git status
git branch -vv
git log --oneline -5
```

Salida resumida:

```text
On branch main
Your branch is ahead of 'origin/main' by 4 commits.
nothing to commit, working tree clean

* main  3989544 [origin/main: ahead 4] docs(020): aprueba el plan y las tareas de acceso por roles
```

```text
3989544 docs(020): aprueba el plan y las tareas de acceso por roles
ac53bf4 docs(020): aprueba la spec de acceso por roles
bd5313a chore(opencode): versionar agentes y comandos SDD del proyecto
6eec6af chore(skills): versionar la skill sdd
a8effd4 docs(memory): registra integracion de Spec 019 en main
```

- Árbol de trabajo **limpio**.
- Rama de trabajo `main`, **4 commits por delante** de `origin/main`.
- El commit actual coincide con el de referencia indicado para la ejecución de T1.

## 2. Contenedor PostgreSQL de pruebas

```powershell
docker ps
docker ps -a --filter "name=consultorio-pg-019"
```

- Al inicio, el contenedor `consultorio-pg-019` estaba **detenido** (`Exited (255)`).
- Se arrancó con `docker start consultorio-pg-019` (sin cambiar configuración ni credenciales).
- Estado final: **`Up`**, publicando `127.0.0.1:55432->5432/tcp`.

## 3. Ejecución de la suite completa

`TEST_DATABASE_URL` se definió únicamente en la sesión de shell apuntando al
PostgreSQL local de pruebas. **No se registra el DSN ni credenciales en esta
evidencia.**

Comando ejecutado:

```powershell
$env:TEST_DATABASE_URL = '<DSN local de pruebas; valor no registrado>'
py -3.14 -m pytest -q
```

Intérprete: Python 3.14 (ver incidencia en §6), pytest 9.1.1.

Salida resumida:

```text
........................................................................ [ 18%]
........................................................................ [ 36%]
........................................................................ [ 55%]
........................................................................ [ 73%]
........................................................................ [ 91%]
................................                                         [100%]
392 passed in 182.95s (0:03:02)
EXIT=0
```

## 4. Recuento exacto

| Métrica | Valor |
|---|---|
| PASS | **392** |
| FAIL | **0** |
| skip | **0** |
| Código de salida | **0** |
| Duración reportada por pytest | **182.95 s** (≈ 3 min 03 s) |
| Duración de pared (incluye arranque) | ≈ 193.5 s |

## 5. Comparación con el baseline declarado

| Fuente | PASS | FAIL | skip |
|---|---|---|---|
| Baseline declarado (Spec 019, T18) | 392 | 0 | 0 |
| Resultado real T1 (2026-11-18) | **392** | **0** | **0** |

**Coincide exactamente con 392/0/0.**

## 6. Incidencias / observaciones de entorno

- El `python` del PATH resolvió a Python 3.15, que **no tiene pytest instalado**
  (`No module named pytest`). Se usó el intérprete 3.14 del sistema mediante
  `py -3.14`, con pytest 9.1.1 disponible.
- El intérprete reportado es **Python 3.14.6**, mientras `AGENTS.md` menciona
  Python 3.14.8. Diferencia de revisión menor; no afectó a la ejecución ni al
  recuento. Se deja constancia para el coordinador.
- No se modificaron código, tests, specs, `plan.md`, `tasks.md` ni `MEMORY.md`.

## 7. Conclusión

**PASS** — El baseline real de la suite completa contra PostgreSQL es
**392 PASS / 0 FAIL / 0 skip**, idéntico al baseline declarado para la Spec 020.
El árbol de Git está limpio y el commit actual es `3989544`. No hay regresiones
que impidan continuar con la Fase A1.

> Estado de T1: **PASS registrado en evidencia**. No se marca la casilla en
> `tasks.md`; la revisión y el marcado corresponden al coordinador.
