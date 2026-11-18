# Spec 020 — Acceso interno con usuarios, sesión y roles

Estado: aprobada — 2026-11-18

## Contexto y objetivo

El área interna del consultorio (agenda de las Specs 011/012 y gestión de citas
de la Spec 018) está protegida hoy por un **token compartido** leído de la
variable de entorno `CONSULTORIO_ADMIN_TOKEN` (Spec 018, RF-1). Ese token es un
**piloto temporal**: no identifica a la persona que lo usa, no permite auditar
quién consulta o modifica una cita, no se puede revocar por usuario y viaja en
la URL (`?token=`) además de la cabecera y del formulario. Cada persona que
conoce el token accede con todos los permisos y cualquier filtración obliga a
cambiarlo para todos.

La usuaria confirmó (2026-11-06) que el **administrador y la psicóloga son
personas distintas** y que el MVP tendrá **dos roles: administrador y
psicólogo**. También confirmó que la agenda debe permitir **fechas pasadas y
futuras** y que la **auditoría por usuario es obligatoria**.

**Objetivo:** sustituir el token compartido por un acceso con **cuenta, sesión
y roles**, con **auditoría atribuida a cada usuario**, preservando el
comportamiento funcional ya aprobado de las Specs 004/005/006/010/011/012/017/018.

Esta spec **no modifica** la Spec 011: su reconciliación documental (las
clarificaciones aprobadas sobre roles y literales están registradas en
`MEMORY.md`, pero su `spec.md` todavía no las recoge) se hará **después** de que
esta spec esté elaborada y aprobada.

## Usuarios / actores

- **Administrador**: persona distinta de la psicóloga; cuenta interna con rol
  administrativo.
- **Psicólogo**: profesional que atiende la agenda y gestiona las citas.
- **Visitante no autenticado**: cualquier persona sin sesión válida.
- **Paciente**: no es usuario del área interna en esta spec (su cancelación
  propia sigue en la Spec 017).

## Definiciones

- **Cuenta**: identidad interna con credenciales y exactamente un rol asignado.
  En el MVP existen dos cuentas (administrador y psicólogo). El aprovisionamiento
  se realiza mediante un procedimiento operativo externo al repositorio, con una
  contraseña inicial definida fuera del código.
- **Credenciales**: par de identificador de acceso y contraseña que la persona
  introduce para iniciar sesión. El identificador de acceso es un **usuario
  interno**, no un correo electrónico. La contraseña nunca se almacena ni se
  registra en claro.
- **Contraseña inicial**: contraseña entregada en el aprovisionamiento y definida
  fuera del código. Obliga a cambio en el primer acceso.
- **Contraseña temporal**: contraseña provisional emitida por el procedimiento
  operativo de restablecimiento manual (Q-3). Obliga al mismo cambio obligatorio
  que la contraseña inicial.
- **Primer acceso**: estado de una cuenta que todavía conserva la contraseña
  inicial o una contraseña temporal. Mientras dure, la sesión solo habilita el
  cambio de contraseña.
- **Fail-closed de auditoría**: comportamiento por el que una acción mutable no
  se ejecuta si no puede registrarse su auditoría, sin dejar efectos parciales.
- **Consulta técnica de auditoría**: acceso a los registros de auditoría mediante
  un medio técnico documentado y protegido, sin pantalla en el MVP.
- **Sesión**: vínculo temporal entre una cuenta y un navegador, creado tras un
  inicio de sesión válido. La sesión es la fuente de la identidad y del rol
  durante las peticiones del área interna.
- **Cookie de sesión**: medio por el que el navegador transporta la referencia
  de la sesión. No contiene la contraseña ni datos de pacientes.
- **Autorización por rol**: decisión del sistema sobre qué acciones internas
  puede ejecutar cada rol.
- **Área interna**: conjunto de rutas de las Specs 011/012 (consulta de agenda)
  y de la Spec 018 (detalle, cancelación y reprogramación de citas).
- **Acción mutable**: operación que crea, cancela, reprograma o cambia estado;
  incluye iniciar sesión y cerrar sesión. A efectos del fail-closed de auditoría
  (RF-22), el cierre de sesión es la única excepción: la sesión debe invalidarse
  siempre y el cierre no puede impedirse por un fallo de auditoría.
- **CSRF**: exigencia de una prueba asociada a la sesión en toda acción mutable
  para impedir que un tercero la ejecute en nombre del usuario.
- **Auditoría**: registro persistente e íntegro de las acciones internas con
  **quién**, **qué**, **cuándo** y **resultado**.
- **PII innecesaria**: datos personales o clínicos que no son necesarios para
  la finalidad del registro (p. ej. el motivo de consulta o el documento del
  paciente en una entrada de auditoría).

## Historias de usuario

- HU-1. Como administrador quiero iniciar sesión con mi cuenta para acceder al
  área interna sin compartir una clave con otras personas.
- HU-2. Como psicólogo quiero iniciar sesión con mi cuenta para consultar la
  agenda y gestionar mis citas.
- HU-3. Como usuario autenticado quiero cerrar sesión para dejar de exponer mi
  acceso en un equipo compartido.
- HU-4. Como psicólogo quiero consultar la agenda de hoy y de cualquier fecha
  (pasada o futura) sin que el control de acceso me lo impida.
- HU-5. Como usuario autorizado quiero ver el detalle de una cita y cancelarla
  o reprogramarla sin perder las reglas y mensajes ya aprobados en la Spec 018.
- HU-6. Como responsable del consultorio quiero saber qué usuario consultó,
  canceló o reprogramó una cita, cuándo y con qué resultado, para poder rendir
  cuentas de las acciones internas.
- HU-7. Como usuario autenticado sin permiso para una acción quiero recibir un
  mensaje claro en español, sin que se ejecute la operación ni se revelen datos
  de terceros.

## Requisitos funcionales (EARS)

### Protección del área interna y sesión

- **RF-1**: MIENTRAS no exista una sesión válida, EL SISTEMA DEBE denegar el
  acceso a toda ruta del área interna y no mostrar datos de citas ni de
  pacientes.
- **RF-2**: CUANDO una persona envíe credenciales válidas, EL SISTEMA DEBE
  iniciar una sesión asociada a su cuenta y permitir el acceso al área interna
  correspondiente a su rol.
- **RF-3**: SI las credenciales no son válidas, ENTONCES EL SISTEMA DEBE
  rechazar el inicio de sesión sin indicar si el identificador de acceso existe
  y sin iniciar sesión.
- **RF-4**: CUANDO una persona cierre sesión, EL SISTEMA DEBE invalidar
  únicamente la sesión actual en el servidor, de modo que su referencia anterior
  no vuelva a autorizar ninguna petición, sin afectar a otras sesiones
  simultáneas de la misma cuenta.
- **RF-5**: CUANDO una sesión supere 30 minutos de inactividad o 8 horas de
  duración total, EL SISTEMA DEBE considerarla no válida y exigir un nuevo inicio
  de sesión; ambos límites DEBEN ser configurables.
- **RF-6**: CUANDO se alcancen 5 intentos fallidos de inicio de sesión en una
  cuenta, EL SISTEMA DEBE impedir nuevos intentos durante 15 minutos e registrar
  el bloqueo en la auditoría, sin revelar si la cuenta existe; el umbral y la
  duración DEBEN ser configurables.
- **RF-20**: CUANDO una cuenta inicie sesión con la contraseña inicial o con una
  contraseña temporal vigente emitida por un restablecimiento manual (Q-3), EL
  SISTEMA DEBE exigir el cambio de contraseña antes de habilitar cualquier
  función del área interna; MIENTRAS conserve la contraseña inicial o temporal,
  EL SISTEMA DEBE denegar el acceso a la agenda, al detalle de citas y a las
  acciones de cancelación y reprogramación, sin efectos parciales.

### Autorización por rol

- **RF-7**: EL SISTEMA DEBE autorizar la consulta de la agenda de las Specs 011
  y 012 únicamente a los roles administrador y psicólogo, y denegarla a
  cualquier otro rol o visitante no autenticado.
- **RF-8**: EL SISTEMA DEBE permitir el detalle de una cita de la Spec 018 a
  cualquier cuenta con rol administrador o psicólogo, y denegarlo a cualquier
  otro rol o visitante no autenticado.
- **RF-9**: EL SISTEMA DEBE permitir cancelar o reprogramar una cita de la
  Spec 018 a cualquier cuenta con rol administrador o psicólogo, y denegarlo a
  cualquier otro rol o visitante no autenticado.
- **RF-10**: SI una persona autenticada intenta una acción no permitida para su
  rol, ENTONCES EL SISTEMA DEBE denegarla sin ejecutar ningún efecto y sin
  revelar la existencia ni los datos del recurso.
- **RF-11**: EL SISTEMA DEBE permitir a los roles autorizados consultar la
  agenda de fechas pasadas y futuras, sin que el control de acceso introduzca
  restricciones adicionales por fecha distintas de las ya aprobadas en la
  Spec 012.
- **RF-12**: CUANDO un usuario autenticado acceda al área interna, EL SISTEMA
  DEBE mostrar únicamente las acciones disponibles para su rol.
- **RF-21**: EL SISTEMA DEBE asignar exactamente un rol a cada cuenta y no debe
  permitir cuentas sin rol ni con más de un rol.

### Protección de acciones mutables

- **RF-13**: CUANDO se reciba una acción mutable del área interna, EL SISTEMA
  DEBE exigir una prueba CSRF válida asociada a la sesión; SI falta o no es
  válida, ENTONCES EL SISTEMA DEBE rechazar la acción sin ejecutar efectos.

### Auditoría

- **RF-14**: CUANDO un usuario ejecute una acción interna relevante (inicio de
  sesión, cierre de sesión, consulta de agenda, detalle, cancelación,
  reprogramación o intento denegado), EL SISTEMA DEBE registrar una entrada de
  auditoría con la cuenta, la acción, el instante y el resultado.
- **RF-15**: SI un inicio de sesión falla o una acción se deniega, ENTONCES EL
  SISTEMA DEBE registrar el intento en la auditoría con el identificador
  introducido y el resultado, sin registrar la contraseña.
- **RF-16**: EL SISTEMA DEBE registrar la auditoría de forma atribuible a una
  cuenta concreta; ninguna entrada de auditoría puede quedar sin actor
  identificable.
- **RF-22**: SI no es posible registrar la auditoría de una acción mutable del
  área interna, ENTONCES EL SISTEMA DEBE no ejecutar la acción, no dejar efectos
  parciales e informar de que la operación no pudo completarse. Cuando la acción
  forme parte de una operación con garantías de atomicidad ya aprobadas, el
  resultado observable será coherente con ellas: ni la operación ni su registro
  quedan confirmados. **Excepción — cierre de sesión**: CUANDO un usuario cierre
  sesión, EL SISTEMA DEBE invalidar siempre su sesión en el servidor, aunque no
  sea posible registrar la auditoría del cierre; SI el registro falla, ENTONCES
  EL SISTEMA DEBE dejar constancia del fallo en el canal de errores disponible,
  sin silenciarlo y sin impedir el cierre de sesión.

### Sustitución del token compartido

- **RF-17**: CUANDO el acceso por cuenta y sesión esté habilitado, EL SISTEMA
  DEBE dejar de autorizar el token compartido vigente de la Spec 018 en todas
  las rutas internas, incluidos los enlaces con `?token=`, la cabecera y el
  campo de formulario, y no debe quedar ninguna vía alternativa de acceso por
  token.
- **RF-18**: CUANDO un usuario acceda al área interna, EL SISTEMA DEBE conservar
  sin cambios las reglas de negocio, los estados, los literales contractuales
  vigentes y los flujos de las Specs 011/012/018; solo cambia el mecanismo de
  acceso y autorización.

### Mensajes de acceso denegado

- **RF-19**: CUANDO se deniegue el acceso o una acción, EL SISTEMA DEBE mostrar
  un mensaje en español que no revele datos de terceros ni la existencia de
  recursos, y ofrecer una vía para iniciar sesión o volver a una pantalla
  segura. Los textos concretos son los contractuales aprobados en la sección
  «Textos contractuales aprobados».

## Requisitos no funcionales

- **RNF-1 — Hash de contraseñas**: las contraseñas DEBEN almacenarse con una
  función de derivación de claves lenta, con sal única por cuenta y parámetros
  de coste revisables; DEBE ser imposible recuperar la contraseña original.
  Verificación: prueba automatizada de que el almacenamiento no contiene la
  contraseña en claro y de que dos cuentas con la misma contraseña producen
  valores distintos.
- **RNF-2 — Cookies de sesión**: la cookie DEBE ser `HttpOnly`, con `SameSite`
  restrictivo y `Secure` en producción, sin datos personales ni credenciales en
  su valor. Verificación: inspección de la respuesta y prueba automatizada de
  atributos.
- **RNF-3 — CSRF**: la prueba CSRF DEBE ser impredecible, estar ligada a la
  sesión y validarse en el servidor en toda acción mutable. Verificación: prueba
  automatizada de rechazo con prueba ausente, vacía, ajena o reutilizada tras
  cerrar sesión.
- **RNF-4 — Identificador de sesión**: DEBE ser impredecible y renovarse al
  iniciar sesión, para impedir la fijación de sesión. Verificación: prueba
  automatizada de cambio de identificador tras el inicio de sesión.
- **RNF-5 — Expiración e invalidación**: los límites de inactividad y duración
  total DEBEN ser configurables y comprobables; la invalidación por cierre de
  sesión o expiración DEBE tener efecto en el servidor, no solo en el
  navegador. Verificación: prueba automatizada de acceso denegado con sesión
  expirada o cerrada.
- **RNF-6 — Bloqueo por intentos**: el umbral (5 intentos) y la duración
  (15 minutos) del bloqueo por cuenta DEBEN ser configurables y auditables; el
  bloqueo no DEBE revelar si la cuenta existe. Verificación: prueba automatizada
  del bloqueo y de su expiración.
- **RNF-7 — Ausencia de secretos en logs**: NI las contraseñas, NI los
  identificadores de sesión, NI las pruebas CSRF, NI el token compartido, NI
  datos clínicos innecesarios DEBEN aparecer en logs, trazas, mensajes de error
  ni respuestas. Verificación: prueba y revisión dirigida de los registros.
- **RNF-8 — Trazabilidad de auditoría**: cada entrada DEBE contener cuenta,
  acción, instante, resultado y referencia del recurso cuando aplique, y DEBE
  conservarse aunque la operación falle o se deniegue. La retención es de
  **12 meses** desde el registro, tras lo cual se purga; la auditoría no DEBE
  contener PII clínica. Verificación: consulta de auditoría sobre los escenarios
  de prueba y prueba de la política de retención y purga.
- **RNF-9 — Instantes coherentes**: los instantes de auditoría DEBEN
  almacenarse en UTC y mostrarse en `America/Bogota` cuando se visualicen, en
  coherencia con la decisión vigente de la Spec 019. Verificación: prueba con
  instante conocido y conversión esperada.
- **RNF-10 — Integridad y regresión**: el cambio NO DEBE alterar las reglas de
  integridad de citas de las Specs 004/005/006/010 ni los flujos de las Specs
  011/012/018. Verificación: suite completa en verde y pruebas específicas de
  autorización.
- **RNF-11 — Sin dependencias injustificadas**: cualquier dependencia nueva
  necesaria para hash o sesiones DEBE justificarse por escrito y aprobarse
  antes de su incorporación (constitución #1).
- **RNF-12 — Interfaz y accesibilidad**: los mensajes van en español, con la
  paleta Serenidad Natural, contraste AA, foco visible y formularios
  etiquetados; los estados de la operación (disponible, validando, procesando,
  éxito, conflicto, error) DEBEN reflejar el resultado real del backend.
  Verificación: revisión visual y pruebas de contenido y contraste.
- **RNF-13 — Pruebas**: toda la funcionalidad DEBE cubrirse con `pytest`,
  incluida la matriz de autorización por rol y por ruta, sesión, CSRF,
  expiración, bloqueo, cambio obligatorio de contraseña (primer acceso y tras
  restablecimiento manual), política de contraseñas (RNF-15), fail-closed de
  auditoría con la excepción del cierre de sesión, cabeceras de seguridad,
  auditoría y regresión de los flujos existentes.
- **RNF-14 — Cabeceras de seguridad en páginas internas**: las respuestas de las
  páginas internas, incluidas las de acceso denegado, DEBEN incluir
  `Cache-Control: no-store` y `Referrer-Policy: no-referrer`. Verificación:
  prueba automatizada de presencia y valor de ambas cabeceras en todas las
  páginas internas.
- **RNF-15 — Política de contraseñas**: la nueva contraseña DEBE tener al menos
  12 caracteres; NO puede ser igual al identificador de usuario ni a la
  contraseña inicial o temporal vigente. NO se exigen reglas de composición
  adicionales (mayúsculas, minúsculas, dígitos o símbolos obligatorios).
  Verificación: pruebas automatizadas de rechazo por longitud insuficiente, por
  igualdad con el identificador de usuario y por igualdad con la contraseña
  inicial o temporal, y de aceptación de una contraseña válida.

## Casos límite

- **CL-1**: Sesión expirada o cerrada mientras se envía una acción mutable: no
  se ejecuta ningún efecto y se pide iniciar sesión de nuevo.
- **CL-2**: Doble clic o doble envío en cancelar o reprogramar: una sola
  operación efectiva.
- **CL-3**: Cookie de sesión manipulada, inventada o reutilizada tras cerrar
  sesión: acceso denegado.
- **CL-4**: Enlace antiguo con `?token=` o petición con la cabecera de token
  compartido: acceso denegado (RF-17).
- **CL-5**: Credenciales válidas de un rol que intenta una acción reservada a
  otro rol: denegación sin efectos y con auditoría.
- **CL-6**: Cuenta sin rol asignado o rol desconocido: acceso denegado y
  auditoría del intento.
- **CL-7**: Bloqueo por intentos alcanzado y, después, credenciales correctas
  dentro del periodo de bloqueo: el acceso sigue denegado hasta que expire.
- **CL-8**: Dos personas operan la misma cita de forma concurrente (p. ej.
  cancelar y reprogramar): se conservan las garantías de las Specs 010/018 y la
  auditoría refleja el resultado real de cada una.
- **CL-9**: Fecha inválida, fecha sin citas o cambio rápido de fecha en la
  agenda: comportamiento vigente de las Specs 011/012, sin cambios por el
  control de acceso.
- **CL-10**: Navegador sin cookies o con cookies bloqueadas: acceso denegado con
  mensaje comprensible.
- **CL-11**: Fallo al registrar la auditoría en una acción mutable o
  indisponibilidad de la base de datos: la acción no se ejecuta, no deja efectos
  parciales y se informa de que la operación no pudo completarse (RF-22); el
  fallo no se silencia. **Excepción — cierre de sesión**: la sesión se invalida
  igualmente, el fallo de auditoría queda registrado en el canal de errores
  disponible y la persona ve su sesión cerrada (RF-22).
- **CL-12**: Cierre de sesión en un navegador mientras existe otra sesión de la
  misma cuenta en otro dispositivo: solo se invalida la sesión cerrada; la otra
  sigue válida hasta su propia expiración por inactividad o duración total
  (RF-4, RF-5).
- **CL-13**: Primer acceso con la contraseña inicial o con una contraseña temporal
  tras un restablecimiento manual: la sesión queda limitada al cambio de contraseña
  y cualquier intento de consultar la agenda o gestionar una cita se deniega sin
  efectos (RF-20).

## Textos contractuales aprobados (2026-11-18)

Los siguientes textos son **contractuales**. La tabla base fue aprobada con las
respuestas Q-1..Q-13 (Q-13) y la tabla complementaria forma parte de la
aprobación de los dos ajustes finales del 2026-11-18 (excepción del cierre de
sesión y política de contraseñas). Su espejo en `tests/expected_content.py` se
incorporará con la implementación. Mientras esta spec no esté implementada, los
literales de la Spec 018 (p. ej. «No tienes acceso a la gestión de citas.»)
siguen rigiendo en sus rutas.

Tabla base (Q-13):

| Uso | Texto |
|---|---|
| Título del acceso | Acceso al consultorio |
| Etiqueta de identificador | Usuario |
| Etiqueta de contraseña | Contraseña |
| Botón de acceso | Iniciar sesión |
| Botón de cierre | Cerrar sesión |
| Credenciales incorrectas | Usuario o contraseña incorrectos. |
| Sesión expirada | Tu sesión expiró. Inicia sesión de nuevo. |
| Bloqueo por intentos | Demasiados intentos. Inténtalo de nuevo más tarde. |
| Acceso denegado | No tienes acceso a esta sección. |

Tabla complementaria (aprobación de los ajustes del 2026-11-18):

| Uso | Texto |
|---|---|
| Título del cambio obligatorio | Cambio obligatorio de contraseña |
| Aviso del cambio obligatorio | Por seguridad, debes cambiar la contraseña inicial antes de continuar. |
| Etiqueta de contraseña actual | Contraseña actual |
| Etiqueta de nueva contraseña | Nueva contraseña |
| Etiqueta de repetición | Repite la nueva contraseña |
| Botón de cambio | Cambiar contraseña |
| Contraseñas no coinciden | Las contraseñas no coinciden. |
| Nueva contraseña igual a la inicial o temporal | La nueva contraseña debe ser distinta de la inicial. |
| Nueva contraseña sin longitud mínima | La nueva contraseña debe tener al menos 12 caracteres. |
| Nueva contraseña igual al usuario | La nueva contraseña no puede ser igual al usuario. |
| Operación no completada | No pudimos completar la operación. Inténtalo de nuevo. |

## Fuera de alcance

- Autoregistro público, recuperación automática de contraseña, inicio de sesión
  con terceros (OAuth/SSO), segundo factor y autenticación biométrica.
- Portal o cuenta del paciente (Spec 017) y cualquier acceso del paciente al
  área interna.
- Gestión de pacientes, historia clínica o datos clínicos nuevos.
- Cambios en las reglas de negocio, estados, validaciones o literales
  contractuales de las Specs 004/005/006/010/011/012/017/018.
- Interfaz de administración de usuarios (altas, bajas, cambio de rol o
  restablecimiento de contraseñas): fuera del MVP; se gestiona por procedimiento
  operativo externo y queda para una spec posterior si se requiere.
- Aprovisionamiento de cuentas y restablecimiento manual de contraseñas desde la
  aplicación: se realizan por procedimiento operativo externo, controlado y
  auditado, fuera del repositorio y del MVP.
- Pantalla de consulta de la auditoría: el MVP ofrece únicamente consulta técnica
  documentada y protegida.
- Restricciones de consulta por antigüedad de la fecha (p. ej. límite de años
  hacia atrás), más allá de lo ya aprobado en la Spec 012.
- Multiconsultorio, permisos granulares por servicio o por paciente y
  delegación de permisos.
- Migración o conservación de trazas de auditoría anteriores a esta
  funcionalidad (no existen).
- Eliminación del token compartido en los entornos donde aún no se haya
  habilitado el nuevo acceso: la sustitución se planifica como corte único
  (RF-17), no como coexistencia permanente.
- **Modificación de la Spec 011**: su reconciliación se hará después de aprobar
  esta spec.

## Relación con otras especificaciones (contexto, no requisitos nuevos)

- **Spec 011** (agenda diaria) y **Spec 012** (agenda por fecha): el nuevo
  control de acceso se aplica sobre sus rutas. La clarificación aprobada sobre
  roles y literales está registrada en `MEMORY.md`; su `spec.md` aún no la
  recoge y **no se modifica aquí**.
- **Spec 018** (detalle, cancelación y reprogramación): el token compartido de
  RF-1 se sustituye por sesión y rol; el resto de requisitos y literales se
  conservan.
- **Spec 010** (servicio centralizado de cancelación): la auditoría se añade sin
  alterar su atomicidad ni sus garantías de notificación; el fail-closed de
  auditoría (RF-22) se expresa como comportamiento observable compatible con sus
  RF-11 y RF-12.
- **Spec 017** (cancelación por el paciente): no se ve afectada; no usa el
  token interno.
- **Spec 019** (PostgreSQL): la auditoría se persiste en el mismo motor y con la
  convención UTC ya aprobada.

## Criterios de finalización

- Todos los RF con prueba automatizada en verde y sin regresiones en la suite
  completa.
- Matriz de autorización verificada para cada rol y cada ruta interna (agenda
  011/012 y detalle, cancelación y reprogramación de la 018), incluidos los
  accesos denegados.
- Pruebas de inicio y cierre de sesión, expiración, bloqueo por intentos, CSRF
  y ausencia de secretos en logs.
- Cambio obligatorio de contraseña verificado tanto en el primer acceso como tras
  un restablecimiento manual: ninguna función del área interna accesible antes de
  completarlo.
- Política de contraseñas verificada (RNF-15): rechazo por longitud inferior a 12
  caracteres, por igualdad con el identificador de usuario y por igualdad con la
  contraseña inicial o temporal, y aceptación de una contraseña válida.
- Fail-closed de auditoría verificado: si no puede registrarse la auditoría, la
  acción mutable no se ejecuta y no deja efectos parciales; el cierre de sesión se
  completa siempre aunque falle la auditoría y el fallo queda registrado en el
  canal de errores sin silenciarse.
- Cabeceras de seguridad verificadas en todas las páginas internas:
  `Cache-Control: no-store` y `Referrer-Policy: no-referrer`.
- Auditoría verificable con cuenta, acción, instante y resultado en los
  escenarios normal, denegado y fallido, con retención de 12 meses y sin PII
  clínica.
- Consulta técnica de auditoría documentada y protegida, sin pantalla en el MVP.
- Token compartido deshabilitado y comprobado en todas sus vías de entrega.
- Demo manual completa: acceso con cada rol, cambio obligatorio en el primer
  acceso y tras un restablecimiento manual, intento con credenciales incorrectas,
  acceso sin sesión, cierre de sesión, agenda con fecha pasada y futura, detalle y
  cancelación/reprogramación con ambos roles, y consulta técnica de auditoría.
- Evidencia QA con PASS/FAIL por caso y aceptación explícita de la usuaria.

## Decisiones aprobadas (2026-11-18)

La usuaria aprobó el 2026-11-18 las respuestas Q-1..Q-13 con las recomendaciones
presentadas y, en la misma fecha, los dos ajustes finales: la excepción del
cierre de sesión al fail-closed de auditoría y la política de contraseñas
(RNF-15). Con ello, este documento queda **aprobado** el 2026-11-18.

| Q | Decisión aprobada |
|---|---|
| Q-1 | Identificador de acceso: **usuario interno**, no correo electrónico. |
| Q-2 | Aprovisionamiento por **procedimiento operativo externo** al repositorio, con contraseña inicial definida fuera del código y **cambio obligatorio en el primer acceso** (RF-20). |
| Q-3 | **Sin autoregistro ni recuperación automática**; restablecimiento manual controlado y auditado por procedimiento operativo, fuera del MVP. |
| Q-4 | Sesión con **30 minutos de inactividad y 8 horas de duración total**, configurables (RF-5). |
| Q-5 | Bloqueo tras **5 intentos fallidos por cuenta durante 15 minutos**, auditable y sin revelar si la cuenta existe (RF-6). |
| Q-6 | Retención de auditoría de **12 meses**, con purga posterior y sin PII clínica (RNF-8). |
| Q-7 | **Sin interfaz de gestión de usuarios** en el MVP. |
| Q-8 | Matriz de la Spec 018: **ambos roles** (administrador y psicólogo) pueden ver el detalle, cancelar y reprogramar (RF-8, RF-9). |
| Q-9 | **Exactamente un rol por cuenta** (RF-21). |
| Q-10 | **Sin pantalla de auditoría**; consulta técnica documentada y protegida. |
| Q-11 | **Fail-closed** en operaciones mutables: si no puede registrarse la auditoría, la acción no se ejecuta y no deja efectos parciales (RF-22). **Excepción aprobada el 2026-11-18: el cierre de sesión siempre se completa**, aunque falle la auditoría; el fallo se registra en el canal de errores disponible sin silenciarse. |
| Q-12 | **Sesiones simultáneas permitidas**; el cierre de sesión invalida solo la sesión actual (RF-4, CL-12). |
| Q-13 | Textos de la tabla base **aprobados y contractuales** desde el 2026-11-18; la tabla complementaria (cambio obligatorio, política de contraseñas y operación no completada) se aprobó con los ajustes finales de la misma fecha. |

## Dudas abiertas

Ninguna.
