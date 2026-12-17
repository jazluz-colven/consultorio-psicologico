# Tareas 020 — Acceso interno con usuarios, sesión y roles

> Trazabilidad: **Spec 020 → `plan.md` (aprobado 2026-11-18) → estas tareas**.
> **Estado: autorizadas — A1 completada; A2 completada; A3 completada. T1–T16 completadas (T13–T16 aceptadas); T17 ACEPTADA FUNCIONALMENTE; T18 ACEPTADA FUNCIONALMENTE; T19, T20 y T21 ACEPTADAS FUNCIONALMENTE (2026-12-07); T22 ACEPTADA FUNCIONALMENTE (2026-12-17); commits de cierre en `main`, sin push. A3 (T20-T22) completada.**
> El plan 020 fue aprobado por la usuaria el **2026-11-18**: **D6 aprobada**
> (el éxito reinicia el conteo de fallos) y **D8 no adoptada** (fail-closed solo
> en acciones mutables; lecturas con auditoría best-effort). Ninguna casilla se
> marca hasta ejecutar y registrar evidencia (PASS/FAIL).
> Estimación orientativa: 20–30 min por tarea; no es un compromiso.

## Convenciones

- `Cubre` = RF/RNF/CL de `spec.md`; `Pruebas` = IDs de `plan.md §14.3`.
- Toda tarea termina con `python -m pytest -q` en verde **y** su prueba propia.
- `TEST_DATABASE_URL` es obligatoria; no se admite `skip`.
- Las tareas de la **Fase B están bloqueadas** hasta que 011/012 existan.

---

## Fase A — Acceso y protección de 018 (T1–T22)

La Fase A se organiza en tres subfases para que ninguna entrega supere 10
tareas. **El alcance y la numeración T1–T22 no cambian.**

- **A1 — Fundamentos de acceso (T1–T10).**
- **A2 — Enforcement de acceso y protección de 018 (T11–T19).**
- **A3 — Retirada del token y operación (T20–T22).**

**Criterio de salida de la fase A completa:** acceso con dos cuentas y roles
funcionando; 018 protegido por sesión/rol/CSRF; auditoría fail-closed con
excepción de logout; token sin ninguna vía; documentación operativa y runbook de
corte listos; suite completa sin regresiones. **RF-7/RF-11 quedan en
`PENDIENTE E2E`.**

### Subfase A1 — Fundamentos de acceso (T1–T10)

**Objetivo:** fijar baseline, literales contractuales, hash y política de
contraseñas, configuración/reloj, esquema, repositorio de cuentas,
aprovisionamiento/restablecimiento y sesiones (alta, validación, rotación y
limpieza).

**Criterio de salida verificable:** esquema idempotente con sus restricciones
comprobadas; dos cuentas con exactamente un rol cada una; sesiones creadas,
validadas, expiradas por inactividad y duración total, rotadas y limpiadas;
TC-020-001..012 y TC-020-035 en verde.

### T1 — Verificar baseline y estado de Git

- **Objetivo:** fijar el punto de partida real antes de tocar nada.
- **Cubre:** RNF-10, RNF-13.
- **Alcance:** `git status`, `git branch -vv`, `git log --oneline -5`;
  `python -m pytest -q` con `TEST_DATABASE_URL`; registrar recuento exacto
  PASS/FAIL/skip y compararlo con 392/0/0 (019 T18).
- **Depende:** nada. **Restricción:** si el recuento difiere, detenerse e
  informar; no continuar con la fase.
- **Pruebas:** TC-020-001.
- **Hecho cuando:** existe la salida de la suite y la comparación escrita en el
  informe de tarea, con rama y commit anotados.
- **Estado:** COMPLETADA — PASS (2026-11-18; 392/0/0). Evidencia:
  `docs/evidencias/hu-020/t1-baseline.md`.

### T2 — Contenido contractual de acceso

- **Objetivo:** centralizar los literales aprobados de la 020.
- **Cubre:** RF-3, RF-5, RF-6, RF-19, RF-20, RNF-12, D17.
- **Alcance:** crear `consultorio/content/access_content.py` con los textos de
  §7.3 (credenciales, bloqueo, sesión expirada, acceso denegado, error de
  operación, política de contraseña, etiquetas de formulario y nav) y reflejarlos
  en `tests/expected_content.py`. Sin lógica.
- **Depende:** T1. **Restricción:** los literales deben coincidir **textualmente**
  con la spec; cualquier cambio exige PR de spec.
- **Pruebas:** TC-020-002.
- **Hecho cuando:** el test de contenido compara módulo y espejo y pasa sin
  diferencias.
- **Estado:** COMPLETADA — PASS (2026-11-19; 394/0/0). Evidencia:
  `docs/evidencias/hu-020/t2-content.md`.

### T3 — Servicio de contraseñas

- **Objetivo:** hash y política verificables en aislamiento.
- **Cubre:** RF-20, RNF-1, RNF-11, RNF-15, CL-13.
- **Alcance:** `services/password_service.py` con `hash_password`,
  `verify_password` (scrypt n=2**14, r=8, p=1, dklen=32, formato versionado) y
  `validate_password` (≥12, ≠ usuario, ≠ temporal, no vacía). Sin HTTP.
- **Depende:** T2. **Restricción:** solo stdlib; no añadir dependencias.
- **Pruebas:** TC-020-006, TC-020-007.
- **Hecho cuando:** hashes distintos para la misma contraseña, verificación
  correcta/incorrecta y los tres rechazos de política pasan.
- **Estado:** COMPLETADA — PASS (2026-11-19; 426/0/0). Evidencia:
  `docs/evidencias/hu-020/t3-password.md`.

### T4 — Configuración de sesión, bloqueo y reloj

- **Objetivo:** parámetros validados y reloj inyectable.
- **Cubre:** RF-5, RF-6, RNF-2, RNF-5, RNF-6, RNF-9, CL-1.
- **Alcance:** añadir a `config.py` `SESSION_IDLE_SECONDS`,
  `SESSION_ABSOLUTE_SECONDS`, `LOGIN_MAX_ATTEMPTS`, `LOGIN_WINDOW_SECONDS`,
  `SESSION_COOKIE_SECURE`, `CSRF_SECRET`, `AUDIT_RETENTION_DAYS` con validación
  (reutilizar helpers); crear `services/access_time.py` con `now_utc()` y
  `freeze()` para tests; fallar en producción si `Secure=False`.
- **Depende:** T1. **Restricción:** no eliminar aún `CONSULTORIO_ADMIN_TOKEN`
  (se hace en T20 para mantener el corte seco en un solo commit lógico).
- **Pruebas:** tests de config (inválidos, absoluto ≤ idle, producción
  insegura), TC-020-009, TC-020-010.
- **Hecho cuando:** valores por defecto correctos, configuraciones inválidas
  rechazadas y el reloj congelado devuelve el instante fijado.
- **Estado:** COMPLETADA — PASS (2026-11-19; 483/0/0). Evidencia:
  `docs/evidencias/hu-020/t4-config-time.md`. TC-020-009/010 completos se
  verifican en T9.

### T5 — Esquema: cuentas y sesiones

- **Objetivo:** crear `users` y `sessions` de forma idempotente.
- **Cubre:** RF-4, RF-5, RF-21, RNF-2, CL-3, CL-6.
- **Alcance:** pasos 5 y 6 de `PG_SCHEMA_STEPS` en `database.py` con el DDL de
  `plan.md §2.2`, `CHECK` de rol, único `lower(username)`, único `token_hash`,
  FK a `users`, índices de cuenta y expiración.
- **Depende:** T1. **Restricción:** no modificar pasos 1..4 ni
  `appointments`/`automation_events`.
- **Pruebas:** TC-020-003, TC-020-004, TC-020-005.
- **Hecho cuando:** ejecutar los pasos dos veces no falla, el rol inválido se
  rechaza y los duplicados de usuario/hash también.
- **Estado:** COMPLETADA — PASS (2026-11-20; 489/0/0). Evidencia:
  `docs/evidencias/hu-020/t5-schema-access.md`.

### T6 — Esquema: intentos y auditoría

- **Objetivo:** crear `login_attempts` y `audit_log` con sus catálogos.
- **Cubre:** RF-6, RF-14, RF-15, RF-16, RNF-8.
- **Alcance:** pasos 7, 8 y 9 de `PG_SCHEMA_STEPS`; `CHECK` de `action` y
  `result`; índices por ventana, ocurrencia, actor y recurso; FK opcional de
  actor.
- **Depende:** T5. **Restricción:** el catálogo debe ser exactamente el de
  `plan.md §2.2`; no añadir acciones «por si acaso».
- **Pruebas:** TC-020-003, TC-020-004.
- **Hecho cuando:** la doble ejecución es idempotente y acción/resultado fuera
  del catálogo son rechazados por PostgreSQL.
- **Estado:** COMPLETADA — PASS (2026-11-20; 494/0/0). Evidencia:
  `docs/evidencias/hu-020/t6-audit-schema.md`.

### T7 — Repositorio de cuentas

- **Objetivo:** acceso a datos de cuentas sin lógica de negocio.
- **Cubre:** RF-2, RF-20, RF-21, CL-6.
- **Alcance:** `persistence/access_repository.py` con `get_by_username`
  (normalizado), `get_by_id`, `insert_account`, `update_password`,
  `mark_password_changed`; SQL parametrizado.
- **Depende:** T5. **Restricción:** sin mensajes, sin códigos HTTP; no exponer
  `password_hash` fuera del repositorio/servicio.
- **Pruebas:** test de repositorio (alta, búsqueda por mayúsculas, no
  encontrado), TC-020-005.
- **Hecho cuando:** buscar `"  Admin "` encuentra la cuenta `admin` y el hash
  nunca aparece en la representación pública.
- **Estado:** COMPLETADA — PASS (2026-11-20; 507/0/0). Evidencia:
  `docs/evidencias/hu-020/t7-account-repository.md`.

### T8 — Aprovisionamiento y restablecimiento

- **Objetivo:** crear las dos cuentas y resetear sin interfaz web.
- **Cubre:** RF-2, RF-20, RF-21, RNF-7, D13.
- **Alcance:** `services/access_service.py` con `provision_account` y
  `reset_password`: valida rol y política, hashea, marca
  `must_change_password`, revoca sesiones en reset, audita
  `account_provisioned`/`password_reset`; idempotencia controlada.
- **Depende:** T3, T6, T7. **Restricción:** no crear cuentas al arrancar; no
  registrar contraseñas ni hashes en logs.
- **Pruebas:** alta de `administrator` y `psychologist`, duplicado rechazado,
  reset revoca sesiones y prohíbe repetir la temporal, TC-020-004.
- **Hecho cuando:** dos cuentas quedan con un rol cada una y el reset deja
  `must_change_password=TRUE` sin sesiones activas.
- **Estado:** COMPLETADA — PASS (2026-11-20; 521/0/0). Evidencia:
  `docs/evidencias/hu-020/t8-provisioning-reset.md`.

### T9 — Sesiones: alta y validación

- **Objetivo:** resolver una cookie a una cuenta válida.
- **Cubre:** RF-2, RF-4, RF-5, RNF-2, RNF-4, RNF-5, CL-1, CL-3, CL-10.
- **Alcance:** `access_repository` para sesiones (`insert_session`,
  `find_by_token_hash`, `touch`) y `session_service.create/validate` con
  SHA-256, inactividad y duración absoluta usando `access_time`.
- **Depende:** T4, T5, T7. **Restricción:** la cookie nunca se guarda en claro
  en la BD; una escritura de `last_seen_at` por petición.
- **Pruebas:** TC-020-008, TC-020-009, TC-020-010, TC-020-011.
- **Hecho cuando:** a los 30 min sin actividad y a las 8 h con actividad la
  sesión deja de validar, y el `token_hash` ≠ token de la cookie.
- **Estado:** COMPLETADA — PASS (2026-11-21; 542/0/0). Evidencia:
  `docs/evidencias/hu-020/t9-session-service.md`. Revisión `@revisor` APROBADA
  tras corregir H-2 (`validate` sin `absolute_seconds`) y H-3 (`touch` rechaza
  sesiones expiradas en absoluto).

### T10 — Sesiones: rotación, revocación y limpieza

- **Objetivo:** cerrar sesiones de verdad y no acumular basura.
- **Cubre:** RF-4, RF-20, RNF-4, RNF-5, CL-3, CL-12.
- **Alcance:** `rotate`, `revoke`, `revoke_all_for_account`,
  `delete_expired` (expiradas/revocadas > 1 día) en `session_service`; borrado
  de cookie en el borde web cuando corresponda.
- **Depende:** T9. **Restricción:** rotar invalida el token anterior en la misma
  transacción.
- **Pruebas:** TC-020-011, TC-020-012, TC-020-035.
- **Hecho cuando:** tras rotar, el token viejo devuelve 401 y la limpieza borra
  solo las caducadas.
- **Estado:** COMPLETADA — PASS (2026-11-22; 554/0/0). Evidencia:
  `docs/evidencias/hu-020/t10-session-lifecycle.md`. Revisión `@revisor`
  APROBADA tras H-4/H-8/H-9. TC-020-035 cubierto a nivel servicio; la
  invocación tras login y la rotación desde cambio obligatorio son T14/T16.

### Subfase A2 — Enforcement de acceso y protección de 018 (T11–T19)

**Objetivo:** activar CSRF, auditoría fail-closed, guard/roles/cabeceras, login
y bloqueo, `/acceso`, cambio obligatorio, logout/landing y la protección y
auditoría de las rutas 018.

**Criterio de salida verificable:** 018 accesible solo con sesión, rol y CSRF;
fail-closed de auditoría en mutaciones comprobado con la excepción de logout;
auditoría de lectura best-effort verificada (no bloquea); el token ya no autoriza
en `web/admin.py`; TC-020-013..033, TC-020-036 y TC-020-043 en verde.

### T11 — Servicio CSRF

- **Objetivo:** token por sesión y doble envío firmado para login.
- **Cubre:** RF-13, RNF-3, CL-1, CL-2, D4.
- **Alcance:** `services/csrf_service.py` con `new_session_token`,
  `validate_session_token`, `new_login_token` (nonce + HMAC-SHA256),
  `validate_login_token`; comparación con `hmac.compare_digest`; secreto
  obligatorio.
- **Depende:** T4, T9. **Restricción:** sin `localStorage`; sin secreto por
  defecto embebido.
- **Pruebas:** TC-020-019, TC-020-020, TC-020-021 (parte de servicio).
- **Hecho cuando:** token de otra sesión, firma manipulada y nonce repetido sin
  cookie son rechazados.
- **Estado:** COMPLETADA — PASS (2026-11-23; 602/0/0). Evidencia:
  `docs/evidencias/hu-020/t11-csrf-service.md`. Revisión `@revisor` APROBADA.
  TC-020-019/020/021 cubiertos a nivel de servicio; el enforcement HTTP,
  la asociación a la sesión cargada, el 403 y la auditoría son T13/T15/T18.

### T12 — Servicio de auditoría y fail-closed

- **Objetivo:** contrato único de auditoría con escritura segura.
- **Cubre:** RF-14, RF-15, RF-16, RF-22, RNF-7, RNF-8, RNF-9, CL-11, D7.
- **Alcance:** `services/audit_service.py` con `AuditEntry` (dataclass,
  `occurred_at` UTC, `reason` de catálogo), `write`, `write_in_transaction`,
  `write_best_effort`, `query` (límites) y `purge_older_than`; validación de
  campos obligatorios y rechazo de PII conocida. `write_best_effort` cubre
  logout **y lecturas internas**: captura el fallo, emite `WARNING` y no propaga
  (D8 no adoptada).
- **Depende:** T6. **Restricción:** en acciones mutables `write` propaga el error;
  nunca «éxito con auditoría perdida». En lecturas, el fallo de auditoría no
  bloquea la consulta.
- **Pruebas:** TC-020-029, TC-020-030, TC-020-034, TC-020-043.
- **Hecho cuando:** un `INSERT` forzado a fallar aborta una mutación, mientras
  que en una lectura `write_best_effort` deja `WARNING` y devuelve control; la
  purga solo borra lo anterior a 365 días.
- **Estado:** COMPLETADA — PASS (2026-11-23; 657/0/0). Evidencia:
  `docs/evidencias/hu-020/t12-audit-service.md`. Revisión `@revisor` APROBADA.
  Servicio puro; la integración con login/logout/018 es T13/T15/T19, y el
  script operativo con `--dry-run`, copia previa y batching es T21.

### T13 — Guard interno, roles y cabeceras

- **Estado:** COMPLETADA — ACEPTADA FUNCIONALMENTE (2026-11-26).
- **Objetivo:** una única puerta para toda ruta interna.
- **Cubre:** RF-1, RF-7, RF-10, RF-11, **RF-12 (parcial: autorización por rol;
  la visualización de acciones por rol es T17/T18)**, RF-19, RNF-3, RNF-14,
  CL-1, CL-5, CL-10, D16.
- **Alcance:** `web/access.py` con `INTERNAL_ROLES`, `current_session`,
  `require_session`, `login_required`, `protect_internal_blueprint`, `deny`;
  `after_request` con `no-store` y `no-referrer`; auditoría de denegaciones;
  política de `next` local.
- **Depende:** T10, T11, T12. **Restricción:** el guard no consulta la BD
  directamente; usa `session_service`.
- **Pruebas:** TC-020-022, TC-020-023, TC-020-024, TC-020-036, TC-020-040.
- **Nota RF-19 (parcial):** T13 cubre el cuerpo del `403` (`ACCESS_DENIED`,
  plan §7.3), pero la «vía para iniciar sesión o volver a una pantalla segura»
  queda **parcial** en T13; se resuelve y verifica en T15/T17/T18 y en el cierre
  (T26–T28). No se cambia el copy.
- **Nota RF-12 (parcial):** T13 verifica la **autorización por rol** (rechazo de
  roles no internos), pero **no** la visualización de acciones por rol; esa parte
  corresponde a T17/T18. RF-12 queda parcial en T13.
- **Hecho cuando:** 401/403/303 salen con las cabeceras y el blueprint de test
  demuestra que el guard protege rutas tipo agenda sin restringir fechas.

### T14 — Servicio de login y bloqueo

- **Estado:** COMPLETADA — ACEPTADA FUNCIONALMENTE (2026-11-28). Re-revisión
  `@revisor` **APROBADO**; B1 resuelto (login atómico con su auditoría). 16 tests
  T14 y suite **709 PASS**.
- **Objetivo:** credenciales, ventana de intentos y sesión.
- **Cubre:** RF-2, RF-3, RF-6, **RF-15 (login como excepción)**, **RF-22 (parte
  de login)**, RNF-6, CL-7, **CL-11 (parte de login)**, D5, D6.
- **Alcance:** `services/login_service.py` con `authenticate`: CSRF de login,
  conteo en ventana, bloqueo antes de verificar, hash ficticio para usuario
  inexistente, inserción de intentos, **reinicio del conteo de fallos tras un
  acceso correcto (D6)**, auditoría y creación de sesión. La inserción del
  intento, la creación de sesión (solo en éxito) y la auditoría se ejecutan en
  una **transacción única**; si la auditoría falla, se hace rollback del intento
  (y de la sesión en el éxito) y se propaga el error (RF-22).
- **Depende:** T8, T10, T12. **Restricción:** mensaje único; bloqueado no inserta
  filas; **el éxito reinicia el conteo de fallos** contando solo los fallos
  posteriores al último `success` de la cuenta (D6 aprobada); un intento
  bloqueado no alarga ni reinicia la ventana.
- **Nota H-1 (corrección):** el fallo de auditoría del login se propaga como
  `AuditUnavailable` (`consultorio/errors.py`) para que T15 lo mapee a `503`; no
  cambia la atomicidad ni el rollback.
- **Pruebas:** TC-020-013, TC-020-014, TC-020-015, TC-020-016, TC-020-017,
  TC-020-018, TC-020-021 (parte de servicio), TC-020-030 (login), TC-020-035
  (invocación). **16 tests T14 PASS**.
- **Hecho cuando:** el 6.º intento sigue bloqueado con contraseña correcta, a
  los 15 min vuelve a permitir y, tras un acceso correcto, los fallos anteriores
  dejan de contar (TC-020-018); y un fallo de auditoría forzado en éxito y en
  fallo no deja sesión, intento ni auditoría (TC-020-030).

### T15 — Ruta `/acceso` y formulario

- **Estado:** COMPLETADA - ACEPTADA FUNCIONALMENTE (2026-12-01). Revisión
  `@revisor` **APROBADO** tras H-1/H-2; 18 tests T15 (17 HTTP + 1 estática de
  `auth.js`) y suite **728 PASS**. Validación visual **PASS** (escritorio
  1280×900 y móvil 390×844). Evidencia:
  `docs/evidencias/hu-020/t15-acceso.md`.
- **Objetivo:** entrada real al sistema.
- **Cubre:** RF-2, RF-3, RF-13, RF-19, **RF-22 (parte HTTP de login)**, RNF-2,
  RNF-12, CL-10, **CL-11 (parte HTTP de login)**, D3, D15.
- **Alcance:** `web/auth.py` GET/POST `/acceso`; `templates/auth/login.html`
  (etiquetas, `csrf_field`, mensajes, estados); `static/js/auth.js` (evitar
  doble envío); `Set-Cookie` con `HttpOnly`/`SameSite`/`Secure`.
- **Depende:** T13, T14. **Restricción:** si ya hay sesión válida → `303
  /interno`; credenciales malas → 401; bloqueo → 429.
- **Nota RF-19 (vía segura):** esta tarea aporta el destino `/acceso` de la
  «vía para iniciar sesión» que T13 deja parcial; debe ofrecerse desde las
  páginas de denegación.
- **Nota H2/H4 (`login_required` en rutas sueltas):** si se usa `login_required`
  fuera de un blueprint protegido, el default solo exime `GET` y el `503` de
  `PersistenceUnavailable` puede salir sin `no-store`/`no-referrer`; usar el
  blueprint protegido o pasar `methods=("GET","HEAD","OPTIONS")` y validar las
  cabeceras. No se cambia el default ni la API.
- **Pruebas:** TC-020-013, TC-020-014, TC-020-021 (parte HTTP de login),
  TC-020-030 (parte HTTP de login), TC-020-036 (cabeceras de `/acceso`).
  TC-020-030 ya está cubierto en su parte de servicio por T14; T15 verifica el
  mapeo HTTP.
- **Nota H-2 (trazabilidad):** TC-020-019 corresponde al POST interno de T18;
  T15 cubre el caso de login TC-020-021 (parte HTTP).
- **Hecho cuando:** login correcto deja cookie y lleva a `/interno`; incorrecto
  muestra el literal y no crea sesión; el botón no se puede enviar dos veces.

### T16 — Cambio obligatorio de contraseña

- **Autorización:** usuaria, 2026-12-01.
- **Objetivo:** bloquear el uso normal hasta cambiar la temporal.
- **Cubre:** RF-13, RF-20, RNF-4, RNF-15, CL-13, D13.
- **Alcance:** GET/POST `/cambio-obligatorio`; plantilla con política visible;
  validación, actualización, rotación de sesión y auditoría; guard que redirige
  GET y bloquea POST.
- **Depende:** T15. **Restricción:** no permitir ninguna otra ruta interna con
  la marca activa salvo `/salir`.
- **Nota N3 (exención del guard):** el guard de T13 **no** exime
  `/cambio-obligatorio`; esta ruta debe quedar fuera del blueprint protegido o
  contar con una exención explícita **antes** de aplicar el guard (si no, la
  marca activa produce un bucle `303 /cambio-obligatorio`).
- **Nota H2/H4 (`login_required` en rutas sueltas):** si se usa `login_required`
  fuera de un blueprint protegido, el default solo exime `GET` y el `503` de
  `PersistenceUnavailable` puede salir sin `no-store`/`no-referrer`; usar el
  blueprint protegido o pasar `methods=("GET","HEAD","OPTIONS")` y validar las
  cabeceras. No se cambia el default ni la API.
- **Pruebas:** TC-020-007, TC-020-012, TC-020-023.
- **Hecho cuando:** con marca, una ruta interna devuelve 303 (GET); tras un
  cambio válido se accede y el token anterior deja de servir.
- **Estado:** COMPLETADA — ACEPTADA FUNCIONALMENTE (2026-12-02). 19 tests
  T16 y suite **747/0/0**; revisor **APROBADO**. Aceptada con rotación de la
  sesión actual; `plan.md §4.3` (revocar todas las sesiones) queda como
  decisión documental posterior. Evidencia:
  `docs/evidencias/hu-020/t16-cambio-obligatorio.md`. Validación visual
  diferida a T27.

### T17 — Cierre de sesión y landing interna

- **Autorización:** usuaria, 2026-12-02.
- **Objetivo:** salir de forma segura y tener un destino sin panel.
- **Cubre:** RF-1, RF-4, RF-12, RF-14, RF-22, CL-12, D15, D18.
- **Alcance:** POST `/salir` (revocar → cookie `Max-Age=0` → auditoría
  best-effort) y GET `/interno` (landing mínima con enlaces a 018 y salir);
  plantillas y navegación.
- **Depende:** T15. **Restricción:** sin listar pacientes/citas; logout no se
  bloquea si falla la auditoría.
- **Nota N3 (exención del guard):** el guard de T13 **no** exime `/salir`; esta
  ruta debe quedar fuera del blueprint protegido o contar con una exención
  explícita **antes** de aplicar el guard, para que el cierre de sesión siga
  disponible.
- **Nota RF-19 (vía segura):** `/interno` es la «pantalla segura» de RF-19;
  verificar que las respuestas de denegación enlazan a `/acceso` o `/interno`
  (conexión con T15/T18).
- **Nota H3 (propiedad de la vía segura del `403`):** al crear `/interno`, T17
  debe **añadir** la vía segura (`/interno` o `/acceso`) al `403` genérico de
  `deny()` **o coordinarlo explícitamente con T18**, y **probarlo**. No basta
  con «verificar» que ya existe.
- **Nota H2/H4 (`login_required` en rutas sueltas):** si `/salir` o `/interno`
  se protegen con `login_required` fuera de un blueprint protegido, el default
  solo exime `GET` y el `503` de `PersistenceUnavailable` puede salir sin
  `no-store`/`no-referrer`; usar el blueprint protegido o pasar
  `methods=("GET","HEAD","OPTIONS")` y validar las cabeceras. No se cambia el
  default ni la API.
- **Pruebas:** TC-020-033, TC-020-036.
- **Hecho cuando:** tras `/salir` la cookie ya no valida y `/interno` exige
  sesión.
- **Estado:** ACEPTADA FUNCIONALMENTE (2026-12-03) — COMMIT `8074547`; sin
  push. Revisor **APROBADO**; 15 tests T17, regresión T15/T16/guard **73 PASS**
  y suite **762/0/0**. Incluye H3/RF-19 (vía segura `/acceso` en el `403`) y D18
  completo (fallo de resolución de sesión o de revocación: cookie borrada y
  aviso existente). Evidencia:
  `docs/evidencias/hu-020/t17-logout-interno.md`. La validación visual queda
  para T27; el enlace operativo a 018 queda para T18/011.

### T18 — Proteger el blueprint 018

- **Objetivo:** sustituir el token por sesión/rol/CSRF en las rutas existentes.
- **Cubre:** RF-1, RF-8, RF-9, RF-10, RF-13, RF-18, RF-19, RNF-3, CL-2,
  CL-5.
- **Alcance:** `web/admin.py` aplica `protect_internal_blueprint`; elimina la
  lectura de token en esta tarea (la variable se retira en T20); añade
  `csrf_token` a los formularios de detalle/cancelar/reprogramar; `admin.js`
  envía CSRF y maneja 401/403.
- **Depende:** T13, T17. **Restricción:** conservar literales y reglas de
  010/018; sin cambios de negocio.
- **Pruebas:** TC-020-025, TC-020-026, TC-020-027, TC-020-028.
- **Nota RF-19 (vía segura):** incluir en las páginas de 018 el enlace de
  vuelta a una pantalla segura (`/interno`) o a `/acceso`; el cuerpo del `403`
  sigue siendo el literal contractual `ACCESS_DENIED` (plan §7.3).
- **Hecho cuando:** anónimo → 401, `must_change` → 303/403, ambos roles → 200, y
  los tres flujos de 018 funcionan igual que antes.
- **Estado:** ACEPTADA FUNCIONALMENTE (2026-12-04). 13 tests T18 (TC-020-025..028 y
  cobertura 018 adaptada), regresión 020/018 **128 PASS** y suite **766/0/0**.
  `web/admin.py` aplica el guard una sola vez; sin token; CSRF en ambos
  formularios; enlaces a `/interno`. Corrección de alcance 2026-12-04: se añadió
  `test_tc_020_025_matriz_csrf_y_reprogramar_018` para cubrir reprogramar con
  ambos roles, `must_change` en reprogramar, POST con y sin CSRF (incluido
  token ajeno) y referencia inexistente anónima/`must_change`; sin cambios de
  producción ni defectos encontrados. Evidencia:
  `docs/evidencias/hu-020/t18-proteger-blueprint-018.md`. T19 (auditoría de
  acciones) y T20 (retirada del token) no se tocaron. Revisor **APROBADO**;
  commit de cierre en `main`; sin push.

### T19 — Auditoría de las acciones 018

- **Objetivo:** atribuir detalle, cancelación y reprogramación.
- **Cubre:** RF-14, RF-16, RF-18, RF-22, CL-8, CL-11, D9.
- **Alcance:** `audit_entry` opcional en `update_appointment_status_with_pending_event`;
  auditoría `appointment_detail` con `write_best_effort` (lectura: si falla el
  insert → `WARNING` y la página continúa; D8 no adoptada), `appointment_cancel`
  (misma transacción) y `appointment_reschedule` (`pending` → `success`/`partial`);
  mapeo de errores a `reason`.
- **Depende:** T18, T12. **Restricción:** fail-closed **solo** en cancelación y
  reprogramación (acciones mutables); el detalle es lectura y no se bloquea;
  cancelación sin auditoría no ocurre; reprogramación no se rediseña.
- **Pruebas:** TC-020-031, TC-020-032, TC-020-030, TC-020-043.
- **Hecho cuando:** un fallo de auditoría en cancelación deja la cita sin
  cancelar, uno en el detalle no impide abrir la cita y deja `WARNING`, y la
  reprogramación deja rastro `pending` y cierre final.
- **Estado:** ACEPTADA FUNCIONALMENTE (2026-12-07); commit de cierre en `main`, sin push.
  `audit_entry` opcional conserva los llamadores 010/017/018; cancelación y
  reprogramación fail-closed (`503 ACCESS_OPERATION_FAILED`), detalle
  `write_best_effort`; reprogramación con una única fila `pending` cerrada a
  `success` o `partial` (`slot_taken`, `not_found`, `validation_error`,
  `create_failed`, `persistence_unavailable`). Solo el `INSERT` de auditoría se
  traduce a `AuditUnavailable`; los demás fallos conservan su tipo. 7 pruebas
  T19 (TC-020-030/031/032/043, incluida una de fallo no-auditoría y las dos
  ramas parciales de creación), regresión 018/010 **75 PASS** y suite
  **773/0/0** con PostgreSQL real. Evidencia:
  `docs/evidencias/hu-020/t19-auditoria-acciones-018.md`. T20 no se tocó y no
  hubo commit ni push. Revisor **APROBADO (2026-12-05)** y re-revisión
  focalizada **APROBADO (2026-12-07)**, sin defectos bloqueantes; la segunda
  reejecutó 7 T19, 75 de regresión y 773 de suite. Cobertura
  `partial/create_failed` y `partial/persistence_unavailable` cerrada. No
  bloqueantes por diseño: `cancel_appointment` intermedio puede dejar
  `pending`; `update_result` traduce `PersistenceUnavailable` a
  `AuditUnavailable`.

### Subfase A3 — Retirada del token y operación (T20–T22)

**Objetivo:** eliminar el token compartido sin convivencia, definir retención,
consulta técnica y mantenimiento, y entregar la documentación operativa con el
runbook de corte seguro en producción.

**Criterio de salida verificable:** ninguna vía de token activa, incluida la
variable de entorno; retención y consulta técnica documentadas y probadas;
runbook de corte (Neon/Render) entregado con el orden obligatorio y la regla de
no desplegar sin cuentas provisionadas; TC-020-034/035/037/039 en verde.

### T20 — Retirada total del token

- **Objetivo:** eliminar la autenticación anterior sin convivencia.
- **Cubre:** RF-17, CL-4, D10.
- **Alcance:** quitar `CONSULTORIO_ADMIN_TOKEN` de `config.py`; eliminar
  `?token=`, `X-Admin-Token` y `admin_token` de `admin.py`, plantillas, JS y
  `expected_content`; `WARNING` si la variable sigue definida; ajustar
  `tests/test_admin_routes.py`.
- **Depende:** T18. **Restricción:** ninguna rama «modo token» residual; sin
  fallo de arranque por variable obsoleta.
- **Pruebas:** TC-020-037, TC-020-038.
- **Hecho cuando:** buscar `admin_token`/`CONSULTORIO_ADMIN_TOKEN` en el código
  no devuelve usos activos y definir la variable no habilita nada.
- **Estado:** ACEPTADA FUNCIONALMENTE (2026-12-07); commit de cierre en `main`, sin push.
  4 pruebas nuevas en `tests/test_token_retirement.py`
  (TC-020-037), **73 PASS** focalizados, **80 PASS** de regresión y suite
  **777/0/0** con PostgreSQL real. Revisor **APROBADO (2026-12-07)**, sin defectos bloqueantes. Evidencia:
  `docs/evidencias/hu-020/t20-retirada-token.md`. T21/T22
  no tocadas. Pendiente T22: referencia obsoleta en
  `docs/operaciones/postgresql.md`.

### T21 — Retención, consulta y mantenimiento

- **Objetivo:** cumplir 12 meses y permitir investigación sin pantalla.
- **Cubre:** RNF-7, RNF-8, RNF-9, D14.
- **Alcance:** script de purga con `--dry-run` y exigencia de copia previa;
  script/consulta de solo lectura con filtros y límite; limpieza oportunista de
  sesiones e intentos; `docs/operaciones/auditoria-020.md`.
- **Depende:** T12. **Restricción:** sin ruta web ni plantilla de auditoría.
- **Pruebas:** TC-020-034, TC-020-035, TC-020-039.
- **Hecho cuando:** `--dry-run` informa sin borrar y la consulta devuelve solo
  las filas filtradas con tope.
- **Estado:** ACEPTADA FUNCIONALMENTE (2026-12-07). 60 pruebas T21 PASS
  (16 de mantenimiento), regresión focalizada **148 PASS** y suite **837/0/0**
  con PostgreSQL real. Revisor **APROBADO (2026-12-07)**, sin defectos
  bloqueantes; D-21-1 corregido con dos regresiones y NB-1 documentado. Evidencia:
  `docs/evidencias/hu-020/t21-retencion-consulta-mantenimiento.md`. T22 pendiente;
  commit de cierre en `main`, sin push.

### T22 — Documentación operativa, runbook de corte y verificación de secretos

- **Objetivo:** dejar operable el aprovisionamiento y el corte en producción sin
  filtrar datos.
- **Cubre:** RF-20, RNF-7, RNF-11, D10, D17.
- **Alcance:** `docs/operaciones/acceso-020.md` con creación de las dos cuentas,
  reset, entrega de temporales por canal seguro, marcadores sin valores reales,
  **runbook de corte seguro en producción (Neon/Render)** con el orden
  obligatorio —migraciones → aprovisionar cuentas → desplegar acceso por sesión
  → verificar login de ambos roles y que el token ya no autoriza → retirar
  `CONSULTORIO_ADMIN_TOKEN` del entorno— y la regla bloqueante de no desplegar
  sin las cuentas provisionadas; referencia a las tablas nuevas en
  `postgresql.md`; revisión de que no haya secretos en el repo.
- **Depende:** T8, T21. **Restricción:** sin contraseñas reales ni hashes en
  documentación, tests o commits.
- **Pruebas:** TC-020-039, TC-020-042 (parte).
- **Hecho cuando:** una persona puede provisionar/resetear siguiendo el
  documento, el runbook contiene los cinco pasos en orden y la advertencia
  bloqueante, y una búsqueda de secretos no encuentra valores.
- **Estado:** ACEPTADA FUNCIONALMENTE (2026-12-17). 24 pruebas documentales PASS
  (6 de T21 y 18 de T22), regresión T8 **38 PASS** y suite **855/0/0** con
  PostgreSQL real. Revisor **APROBADO**; 5 hallazgos no bloqueantes corregidos
  (referencias, comando `ensure_schema()`, rollback, pruebas y escaneo).
  Evidencia: `docs/evidencias/hu-020/t22-documentacion-operativa-runbook.md`.
  La ejecución real del corte en Neon/Render queda pendiente de la usuaria;
  commit de cierre en `main`, sin push.

---

## Fase B — Integración con la agenda 011/012 (T23–T25) — **BLOQUEADA**

> **No ejecutar hasta que 011/012 estén aprobadas, planificadas, implementadas
> y sus specs reconciliadas con la 020.** Estas tareas no implementan la agenda:
> solo conectan rutas existentes al guard y verifican RF-7/RF-11.

**Criterio de salida de la fase:** las rutas de agenda de 011/012 usan el guard,
auditan `agenda_view`, respetan la matriz de roles y no añaden restricciones de
fecha; RF-7/RF-11 pasan de `PENDIENTE E2E` a verificados.

### T23 — Aplicar el guard a las rutas de agenda

- **Objetivo:** que toda consulta de agenda exija sesión y rol interno.
- **Cubre:** RF-1, RF-7, RNF-14, D12.
- **Alcance:** registrar `protect_internal_blueprint(bp, audit_action='agenda_view')`
  en el/los blueprint(s) de 011/012; ajustar navegación; retirar cualquier
  acceso sin sesión.
- **Depende:** 011/012 implementadas; T13. **Restricción:** no modificar la
  lógica de agenda ni sus plantillas de datos.
- **Pruebas:** matriz rol × ruta de agenda (anónimo 401, sin marca 200,
  `must_change` 303, ambos roles 200).
- **Hecho cuando:** ninguna ruta de agenda responde 200 sin sesión y ambas
  cuentas acceden.

### T24 — Auditar `agenda_view` y verificar RF-11

- **Objetivo:** dejar rastro de consulta y demostrar que no hay restricción
  nueva por fecha.
- **Cubre:** RF-11, RF-14, RNF-9, CL-9.
- **Alcance:** auditoría de apertura de agenda con `resource_type=None`;
  pruebas con fecha pasada, hoy y futura lejana; verificación de que no se
  añaden filtros de fecha no aprobados. La auditoría de `agenda_view` es
  **best-effort** (D8 no adoptada): un fallo del insert registra `WARNING` y no
  bloquea la consulta.
- **Depende:** T23. **Restricción:** no inventar reglas de fecha; si 011/012 no
  las definen, no se añaden; las lecturas no son fail-closed.
- **Pruebas:** TC-020-040 ampliado a E2E, TC-020-029, TC-020-043.
- **Hecho cuando:** las tres fechas se consultan igual, cada apertura deja una
  fila de auditoría sin PII y un fallo de auditoría no impide abrir la agenda
  (queda `WARNING`).

### T25 — Matriz completa rol × ruta con agenda

- **Objetivo:** cierre de autorización end-to-end.
- **Cubre:** RF-7, RF-8, RF-9, RF-10, RF-11, RF-12, RNF-10, RNF-13, CL-5.
- **Alcance:** extender `test_authorization_matrix.py` a agenda + 018; incluir
  CSRF y sesión expirada; actualizar §15 del plan con resultados reales.
- **Depende:** T24. **Restricción:** sin huecos ni `skip`.
- **Pruebas:** TC-020-025 completo, TC-020-038.
- **Hecho cuando:** la matriz completa pasa y la trazabilidad RF-7/RF-11 queda
  marcada como verificada.

---

## Fase C — Cierre (T26–T28)

**Criterio de salida:** informe QA con PASS/FAIL, evidencias y solicitud de
aceptación. Si B sigue bloqueada, la aceptación es **parcial** y así se declara.

### T26 — QA funcional y regresión completa

- **Objetivo:** validar todo lo construido sin autoaprobarse.
- **Cubre:** RF-18, RNF-10, RNF-13, RNF-14.
- **Alcance:** ejecutar suite completa y tests de la HU; probar manualmente
  login, bloqueo, cambio obligatorio, 018 y logout; revisar regresiones de
  004/005/006/010/017/018/019; registrar PASS/FAIL y pendientes.
- **Depende:** Fase A (y B si está disponible). **Restricción:** no declarar
  PASS por inspección de código.
- **Nota H2 (503 sin cabeceras en ruta suelta):** el caso de
  `PersistenceUnavailable` en una denegación de ruta protegida solo con
  `login_required` (sin blueprint) devuelve `503` **sin** `Cache-Control:
  no-store` ni `Referrer-Policy: no-referrer`; debe verificarse y corregirse
  antes del cierre. La prueba B1 de T13 documenta el comportamiento actual; no
  lo oculta.
- **Pruebas:** TC-020-041, TC-020-042.
- **Hecho cuando:** existe el informe con recuento real, casos ejecutados y
  lista de pendientes.

### T27 — Demo y evidencias visuales

- **Objetivo:** dejar prueba visible del comportamiento.
- **Cubre:** RNF-12, RNF-13.
- **Alcance:** servidor en marcha; capturas de login, error, bloqueo, cambio,
  `/interno`, detalle 018, 403 por rol y 401; guardar en
  `docs/evidencias/hu-020/` con checkbox.
- **Depende:** T26. **Restricción:** capturas con datos ficticios; sin PII real;
  DevTools para anchos < 500 px.
- **Hecho cuando:** las capturas existen y coinciden con los estados reales del
  backend.

### T28 — Trazabilidad final y solicitud de aceptación

- **Objetivo:** cerrar el ciclo documental sin marcar nada que no esté probado.
- **Cubre:** RNF-13 (trazabilidad de todos los RF/RNF/CL).
- **Alcance:** revisar cadena RF → plan → tarea → test → evidencia → commit;
  actualizar estado de RF-7/RF-11; redactar solicitud de aceptación indicando
  si es parcial (sin 011/012) o completa.
- **Depende:** T26, T27. **Restricción:** no aprobar en nombre de la usuaria.
- **Pruebas:** revisión documental.
- **Hecho cuando:** cada RF tiene evidencia o estado `PENDIENTE`, y la solicitud
  de aceptación está emitida con su alcance explícito.

---

## Resumen

| Fase | Tareas | Estado |
|---|---|---|
| A1 — Fundamentos de acceso | T1–T10 | Completada — T1–T10 PASS |
| A2 - Enforcement de acceso y protección 018 | T11-T19 | Completada - T11-T12 PASS; T13-T17 ACEPTADAS; T18 ACEPTADA FUNCIONALMENTE; T19 ACEPTADA FUNCIONALMENTE (2026-12-07) |
| A3 — Retirada del token y operación | T20–T22 | Completada — T20 y T21 ACEPTADAS FUNCIONALMENTE (2026-12-07); T22 ACEPTADA FUNCIONALMENTE (2026-12-17) |
| B — Agenda 011/012 | T23–T25 | **Bloqueada** |
| C — Cierre | T26–T28 | Pendiente de A (y B para cierre completo) |

- **Plan 020 aprobado el 2026-11-18.** Tareas **autorizadas**; **T1–T12 completadas**
  (PASS; T1 392/0/0, T2 394/0/0, T3 426/0/0, T4 483/0/0, T5 489/0/0,
  T6 494/0/0, T7 507/0/0, T8 521/0/0, T9 542/0/0, T10 554/0/0,
  T11 602/0/0, T12 657/0/0), **T13 ACEPTADA FUNCIONALMENTE (2026-11-26)** y
  **T14 ACEPTADA FUNCIONALMENTE (2026-11-28)**: B1 corregido, 16 tests T14 y
  suite **709/0/0**, revisor **APROBADO**. **T15 ACEPTADA FUNCIONALMENTE
  (2026-12-01)**: H-1/H-2 corregidos, 18 tests T15 y suite **728/0/0**, revisor
  **APROBADO**. **T16 ACEPTADA FUNCIONALMENTE (2026-12-02)**: 19 tests T16 y
  suite **747/0/0**, revisor **APROBADO**; aceptada con rotación de la sesión
  actual. **T17 ACEPTADA FUNCIONALMENTE (2026-12-03)**: 15 tests T17, regresión
  T15/T16/guard **73 PASS**, suite **762/0/0**, revisor **APROBADO**. Commit
  `8074547`; sin push. **T18 ACEPTADA FUNCIONALMENTE (2026-12-04)**: 13 tests T18,
  regresión **128 PASS**, suite **766/0/0**, revisor **APROBADO**; commit de
  cierre; sin push. Corrección de alcance 2026-12-04: matriz §14.2 completada con
  `test_tc_020_025_matriz_csrf_y_reprogramar_018` (sin defectos de producción).
  **T19 ACEPTADA FUNCIONALMENTE (2026-12-07)**: 7 pruebas T19, regresión
  018/010 **75 PASS** y suite **773/0/0** con PostgreSQL real; commit de
  cierre en main, sin push.
  **APROBADO**, sin defectos bloqueantes.
  **T21 ACEPTADA FUNCIONALMENTE (2026-12-07)**: 60 pruebas T21, regresión
  focalizada **148 PASS**, suite **837/0/0**, revisor **APROBADO**; D-21-1
  corregido y NB-1 documentado. Commit de cierre en main, sin push.
  **T22 ACEPTADA FUNCIONALMENTE (2026-12-17)**: 24 pruebas documentales,
  regresión T8 **38 PASS**, suite **855/0/0**, revisor **APROBADO**; runbook de
  corte, regla bloqueante y retirada del token documentados. Commit de cierre en
  main, sin push; ejecución real del corte pendiente de la usuaria.
- Total: **28 tareas** en **3 fases** (Fase A dividida en A1/A2/A3, cada una con
  ≤10 tareas).
- **RF-7 y RF-11:** cubiertos por diseño y prueba del guard (T13); verificación
  E2E pendiente (T23–T25).
- **Runbook de corte:** entregado en `docs/operaciones/acceso-020.md` (T22); no
  se despliega 020 sin las cuentas provisionadas en la base real.
- **Decisiones:** **D6 aprobada** (el éxito reinicia el conteo de fallos) y
  **D8 no adoptada** (se mantiene el alcance de la spec: fail-closed solo en
  acciones mutables, RF-22; lecturas con auditoría best-effort y `WARNING`,
  TC-020-043). Ninguna decisión queda pendiente ni bloquea T12/T13/T14/T15.

