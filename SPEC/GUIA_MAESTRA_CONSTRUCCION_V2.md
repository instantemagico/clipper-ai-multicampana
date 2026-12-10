# Guía maestra de construcción — Clipper AI Multicampaña

**Estado:** Documento rector de construcción; complementa el Blueprint de alcance  
**Versión:** 2.0  
**Fecha:** 2026-12-10  
**Repositorio:** instantemagico/clipper-ai-multicampana  
**Rama objetivo:** main  
**Ámbito:** V1.0 del producto  
**Fuente de alcance aprobado:** `SPEC/BLUEPRINT_V2.md`

> Esta guía define la secuencia de trabajo, los controles de calidad, los criterios de cierre y la gobernanza de construcción. No declara que el software esté implementado ni que las pruebas hayan pasado. Las decisiones aprobadas en el Blueprint se conservan; las decisiones técnicas aún abiertas deben registrarse en ADR y no se inventan silenciosamente.

## 1. Objetivo del producto

Construir un sistema profesional de clipping multicampaña que permita gestionar campañas, interpretar briefs, verificar derechos del material fuente, analizar vídeos autorizados, seleccionar momentos, producir clips y variantes, comprobar requisitos, someterlos a revisión humana, preparar publicaciones manuales y medir resultados, costes e ingresos por campaña.

El objetivo de negocio es optimizar el **ingreso neto esperado por hora de trabajo**, manteniendo control sobre derechos, cumplimiento, calidad, costes, incertidumbre y estabilidad del flujo de caja.

## 2. Alcance y límites V1.0

### Incluido
- Campañas abiertas y campañas aceptadas.
- Descubrimiento asistido mediante URL de campaña introducida por el usuario.
- Brief original versionado, extracción de reglas y revisión de condiciones.
- Registro de procedencia y autorización del material fuente.
- Watch Folder como vía de ingesta controlada.
- Análisis audiovisual y selección temática.
- Producción de 2–3 variantes configurables por momento.
- Render vertical, subtítulos y elementos de campaña cuando correspondan.
- Verificación automática de reglas y revisión humana.
- Preparación de publicación manual y registro de URL y hora real.
- Seguimiento de deadlines, métricas, submissions e ingresos.
- Economic Engine, Income Ledger y Cost Tracker.
- Jobs persistentes, reintentos, cancelación, recuperación, logs y pruebas.
- Operación prevista en VPS con Docker.

### Fuera de alcance
- UGC y formatos distintos del clipping.
- Scraping de redes sociales.
- Descarga de vídeos de YouTube, Instagram u otras redes de terceros sin autorización.
- Extracción o uso de cookies, sesiones privadas o controles de navegador para evadir restricciones.
- Ingesta automática desde cuentas sociales.
- Publicación automática en redes.
- Automatizaciones que eludan controles, autenticación o políticas de plataformas.
- SaaS billing completo en V1.0; el diseño debe ser ampliable a multi-tenant sin habilitar aún facturación a clientes externos.

## 3. Decisiones aprobadas que se conservan

- Categoría inicial: Gaming/Streamers.
- Gestionar campañas abiertas y campañas aceptadas.
- Descubrimiento asistido: el usuario aporta la URL de campaña.
- Ingesta mediante Watch Folder de material propio, autorizado o permitido por campaña.
- El material no se procesa ni habilita producción si sus derechos no están APPROVED para el uso correspondiente.
- Publicación manual en V1.0.
- Generar 2–3 variantes por momento, configurable.
- FastAPI, Pydantic, SQLAlchemy, Celery, Redis, FFmpeg y Docker.
- PostgreSQL en producción; SQLite en desarrollo y pruebas ligeras.
- Operación continua en VPS.
- Tarifa interna de trabajo para ROI: 15 USD/hora.
- Presupuesto inicial de operación: 100 USD/mes.
- Deadline CR de 30 minutos, cuando aplique, calculado desde `published_at`, no desde descarga ni render.
- Un clip final se atribuye a una campaña; no se reutiliza en otra sin permiso explícito.
- Un clip rechazado no se redirige automáticamente a otra campaña.
- No reabrir decisiones aprobadas salvo evidencia concreta de problema técnico, legal, de seguridad o económico.

## 4. Arquitectura objetivo

Construir inicialmente un **monolito modular** con API y procesamiento pesado en workers.

- **Web UI:** campañas, briefs, reglas, derechos, vídeos, jobs, revisión, publicación, resultados, ledger y costes.
- **FastAPI/API:** contratos, validación, autenticación/autorización, casos de uso, reglas de negocio y coordinación.
- **Persistencia:** PostgreSQL producción; SQLite desarrollo.
- **SQLAlchemy + migraciones:** persistencia y evolución controlada del esquema.
- **Pydantic:** contratos, configuración y validación de entrada.
- **Celery + Redis:** cola y ejecución asíncrona.
- **Workers:** análisis, IA/transcripción, selección, render FFmpeg y verificaciones.
- **FFmpeg/FFprobe:** análisis y transformación audiovisual.
- **Watch Folder e ingreso controlado:** validación, hash, procedencia y registro.
- **Almacenamiento:** destino y estrategia final sujetos a ADR.
- **Adaptadores IA:** desacoplados, con consentimiento, registro de uso y coste.
- **Docker/VPS:** entorno reproducible y despliegue.
- **Observabilidad:** logs estructurados, estado de jobs, métricas, alertas y evidencia.

La UI no accede directamente a DB ni ejecuta FFmpeg. FastAPI coordina; los workers ejecutan tareas largas. Redis no es la única fuente de verdad de los jobs. Los workers vuelven a verificar derechos y condiciones antes de ejecutar.

### Organización lógica objetivo

`core`, `auth`, `tenants`, `campaigns`, `briefs`, `rules`, `rights`, `ingestion`, `media`, `analysis`, `selection`, `rendering`, `compliance`, `review`, `publication`, `tracking`, `economics`, `ledger`, `costs`, `jobs`, `ai`, `storage`, `audit`, `api`, `tests`.

Esta es una organización lógica propuesta, no una instrucción para crear carpetas vacías. La estructura física se decide tras Gate 0 y se implementa cuando cada módulo tenga responsabilidad y contrato definidos.

## 5. Secuencia de construcción y Gates

### Gate 0 — Auditoría y decisión de reutilización (PRÓXIMO PASO)

**No iniciar todavía la fábrica de clips nueva ni el motor de IA.**

1. Confirmar repositorio, rama y commit exactos inspeccionados.
2. Inventariar estructura real, archivos, módulos, dependencias, recursos y licencias.
3. Inspeccionar UI, servidor, configuración, persistencia, pipeline audiovisual, FFmpeg, IA, transcripción, selección de momentos, revisión, ingresos, jobs, cancelación y recuperación.
4. Identificar secretos, datos sensibles, rutas inseguras, sesiones/cookies, funciones de scraping/descarga, capacidades fuera de alcance y riesgos.
5. Comparar el código actual con Blueprint V2.0 y esta guía.
6. Crear una matriz por archivo/componente: **REUSE / REFACTOR / REPLACE / REMOVE / PENDING**. Cada fila debe indicar ruta o símbolo real, propósito, dependencias, riesgo, motivo y pruebas necesarias.
7. Separar hechos verificados, inferencias y elementos que no pudieron inspeccionarse.
8. Definir pruebas de caracterización para componentes candidatos a reutilización.
9. Registrar hallazgos, limitaciones, riesgos y evidencias en `docs/EVIDENCE_LOG.md`.
10. Presentar diagnóstico y recomendación antes de reescribir, borrar o migrar código.

**Criterio de salida:** inventario contrastado con el commit, matriz de reutilización completa, riesgos de seguridad/licencias identificados, pruebas ejecutadas o limitaciones declaradas, ADR pendientes enumerados y recomendación técnica documentada. Gate 0 no se cierra con compilación estática ni con un informe basado solo en descripciones previas.

### Gate 1 — Fundaciones, seguridad y Jobs mínimos

- Establecer estructura modular según auditoría.
- Definir runtime, dependencias, configuración y secretos.
- Configurar FastAPI, contratos Pydantic, SQLAlchemy y migraciones.
- Confirmar SQLite para desarrollo y PostgreSQL para producción.
- Preparar Docker y entorno reproducible.
- Definir autenticación, roles y autorización.
- Implementar persistencia mínima de Jobs, estados y relación con entidad de negocio.
- Integrar Celery/Redis y worker mínimo.
- Crear pruebas unitarias e integración, CI y health checks.
- Documentar errores, logs y límites de ejecución.

**Criterio de salida:** aplicación inicia en entorno definido, migraciones y pruebas base pasan, autenticación/configuración están probadas y un job mínimo persiste, se encola, ejecuta y registra resultado.

> Jobs mínimos y estados persistentes se resuelven en Gate 1 por dependencia de módulos posteriores. La resiliencia avanzada, checkpoints y recuperación compleja se completan en Gate 10.

### Gate 2 — Campaign Hub

- Registrar campañas por URL y datos asistidos manualmente.
- Guardar plataforma, marca, categoría, modelo de remuneración, presupuesto, fechas, estado y fuente cuando existan.
- Conservar brief original y sus versiones.
- Registrar cambios e historial.
- Tratar campos ausentes como desconocidos, no inventarlos.

**Criterio de salida:** campañas y versiones se guardan, editan y consultan con trazabilidad y pruebas.

### Gate 3 — Brief Analyzer y Rules Engine

- Extraer requisitos, prohibiciones, duración, tags, menciones, disclosure, plataformas y criterios de contenido.
- Vincular cada regla a texto/origen exacto del brief y su versión.
- Diferenciar regla explícita, interpretación sugerida y dato desconocido.
- La IA puede proponer extracción; reglas estructuradas y verificables gobiernan el sistema.
- Exigir revisión humana de condiciones críticas o ambiguas.
- Probar briefs incompletos, contradictorios y actualizados.

**Criterio de salida:** cada regla tiene identificador, origen, versión, severidad, estado de revisión y método de validación.

### Gate 4 — Rights Registry, ingesta y almacenamiento

Antes de implementar almacenamiento definitivo, crear ADR que compare volumen VPS, almacenamiento de objetos y enfoque híbrido, incluyendo coste, capacidad, transferencia, seguridad, backup, retención y recuperación.

- Watch Folder local y Watch Folder/ingesta VPS son entornos distintos; definir transferencia autenticada y segura.
- Validar formato, MIME, tamaño, duración, hash y estabilidad del archivo.
- Registrar procedencia, responsable/titular declarado, evidencia, permiso, alcance, campaña, plataformas, propósito, fecha y aprobador.
- Estados: UNKNOWN, PENDING_REVIEW, APPROVED, REJECTED, REVOKED.
- Bloquear análisis, render y publicación si el permiso no está APPROVED para el uso concreto.
- Revocación bloquea jobs futuros, afecta jobs en curso y marca derivados/publicaciones para revisión.
- Prevenir path traversal, acceso arbitrario, nombres inseguros y abuso de recursos.

**Criterio de salida:** pruebas negativas demuestran que material sin autorización o con permiso revocado no entra al pipeline.

### Gate 5 — Compliance Engine y revisión humana inicial

- Evaluar reglas por clip/variante.
- Estados: PENDING, PASS, PASS_WITH_REVIEW, FAIL.
- Registrar regla, severidad, resultado, evidencia y versión del brief.
- Validar disclosure, duración, formato, marca, texto y prohibiciones configuradas.
- Casos ambiguos requieren revisión humana.
- No presentar comprobación automática como garantía de cumplimiento legal total.

**Criterio de salida:** casos positivos, negativos y ambiguos producen resultados trazables; FAIL bloquea aprobación/publicación.

### Gate 6 — Economía, Income Ledger y Cost Tracker

- Soportar CPM, per-post, retainer y pool.
- Calcular gross, fees, costes, expected net, net expected income/hour y estabilidad de cash flow.
- Mostrar P10/P50/P90 para vistas, ingresos, neto y neto/hora cuando existan supuestos suficientes.
- Identificar supuestos, incertidumbre, caps, elegibilidad, retraso de pago y probabilidades.
- Las probabilidades iniciales son supuestos o referencias, no predicciones calibradas.
- Ledger: ESTIMATED, PENDING_VALIDATION, VALIDATED, LIQUIDATED, WITHDRAWN, REJECTED, REVERSED.
- No contar ESTIMATED ni PENDING_VALIDATION como efectivo disponible.
- Evitar duplicados y permitir reversión auditable.
- Medir IA, almacenamiento, transferencia, cómputo, render y VPS por job/clip/campaña.
- Presupuesto: 100 USD/mes; alertas 50%, 75%, 90% y 100%. Al 90%, limitar IA no esencial; al 100%, bloquear nuevas tareas costosas salvo autorización explícita.
- No comprar recursos ni ampliar gasto sin autorización.

**Criterio de salida:** pruebas de fórmulas y transiciones financieras pasan; estimaciones y dinero validado/liquidado se muestran separados; límites de gasto se aplican.

### Gate 7 — Media Analysis y selección temática

- Integrar FFprobe y validación de medios.
- Analizar audio, transcripción, escenas, OCR y otras señales cuando aporten valor.
- Detectar y puntuar candidatos a momentos con contexto y trazabilidad.
- Selección temática: ejemplos como mejores momentos de un jugador, faltas contra un equipo o reacciones de streamer.
- Registrar criterio, puntuación, rango temporal y explicación del candidato.
- Deduplicar y respetar derechos, campaña y límites de fuente.
- Reutilizar componentes existentes solo tras pruebas de caracterización.
- Crear dataset de referencia con momentos y límites temporales etiquetados por humanos.
- Medir precisión, recall/cobertura, falsos positivos/negativos, error temporal y aceptación humana.

**Criterio de salida:** análisis reproducible en una muestra de material autorizado y resultados evaluados contra referencia humana; no basta con demostrar que el modelo devuelve texto.

### Gate 8 — Clip Factory y render

- Aprobar previamente perfil de render mediante ADR o decisión documentada: resolución, codec/container, FPS, calidad/bitrate, duración, sincronía, márgenes seguros, subtítulos, encuadre y audio.
- Producir 2–3 variantes por momento.
- Formato vertical, captions, hooks, disclosure y branding cuando campaña lo requiera.
- Registrar inputs, perfil, versiones, job y outputs.
- Render en temporal; validar y promover output final atómicamente.
- Limpiar temporales y manejar errores/cancelación.
- Validar técnicamente y realizar revisión visual humana.

**Criterio de salida:** archivos reproducibles cumplen perfil técnico, pasan validación audiovisual y se pueden revisar; render exitoso no equivale a cumplimiento de campaña.

### Gate 9 — Human Review y publicación manual

- Presentar clip, variante, derechos, reglas y evidencia de compliance.
- Permitir aprobar, pedir cambios o rechazar con motivo.
- Preparar vídeo, copy, hashtags y disclosure.
- El usuario publica manualmente en V1.0.
- Registrar URL y hora real `published_at`.
- Calcular deadline de 30 minutos desde `published_at` solo si la campaña aplicable lo requiere.
- Registrar submission y estado cuando estén disponibles.
- Un clip final pertenece a una campaña; no reutilizar en campañas incompatibles.
- Un clip rechazado no se reasigna automáticamente.

**Criterio de salida:** flujo manual completo y pruebas verifican deadline desde hora real de publicación, atribución y trazabilidad.

### Gate 10 — Resiliencia avanzada

- Reintentos con backoff y límites.
- Cancelación cooperativa.
- Checkpoints donde aporten valor.
- Control de concurrencia y límites de recursos.
- Recuperación de workers interrumpidos.
- Reconciliación DB/cola.
- Idempotencia y deduplicación.
- Limpieza de temporales y recuperación parcial.
- Manejo de FAILED_RETRYABLE y FAILED_FINAL.
- DB como fuente de estado; Redis no es el único registro.
- Evitar outputs, publicaciones o movimientos financieros duplicados.

**Criterio de salida:** pruebas de fallo, reintento, cancelación y recuperación pasan sin duplicados y conservan evidencia.

### Gate 11 — Seguridad, tracking y operación

- Autenticación, autorización, aislamiento de organizaciones/tenants y mínimos privilegios.
- Métodos permitidos para métricas; no scraping ni evasión de controles.
- Métricas manuales como fallback cuando integración permitida no exista.
- Snapshots de métricas con fuente y timestamp.
- Validación de rutas, archivos y subprocess; argumentos estructurados, no shell concatenado.
- Revisión de dependencias, licencias y vulnerabilidades.
- Retención, borrado, revocación y tratamiento de datos.
- Logs, métricas, alertas, backups y restauración ensayada.
- Límites de capacidad, duración, tamaño y concurrencia.
- Docker/VPS, despliegue y rollback documentados.
- No enviar contenido a proveedor IA sin política de consentimiento y configuración.

**Criterio de salida:** controles críticos probados, backups/restauración verificados, operación y rollback documentados, tracking basado en métodos permitidos.

### Gate 12 — Aceptación end-to-end y demo

Demostrar con campaña y material autorizados el flujo completo:

Campaña → brief/versionado → reglas → asset autorizado → análisis → selección temática → render de variantes → compliance → revisión humana → publicación manual → métricas → ledger y costes.

- Ejecutar pruebas E2E y regresión.
- Registrar commit, entorno, datos de prueba, pasos, esperado, observado, logs y limitaciones.
- Preparar demo que no exponga secretos ni contenido sin permiso.
- Confirmar criterios de aceptación globales del Blueprint.

**Criterio de salida:** flujo demostrable y reproducible, evidencia disponible, riesgos residuales declarados y sin declarar ingresos estimados como cobrados.

## 6. Estrategia de pruebas y evidencia

Tipos de prueba requeridos según módulo:
- Unitarias.
- Integración.
- Contratos/API.
- Caracterización del código legado.
- Audiovisuales y calidad de render.
- Derechos y cumplimiento, incluidos casos negativos.
- Seguridad.
- Resiliencia, idempotencia y recuperación.
- Económicas y conciliación de ledger.
- End-to-end y aceptación.

Una prueba solo puede marcarse **PASS** si se ejecutó sobre un entorno/commit identificado, con resultado esperado y observado, y evidencia accesible.

Distinciones obligatorias:
- Inspección estática no es prueba funcional.
- Compilación no demuestra comportamiento correcto.
- Render exitoso no demuestra cumplimiento.
- Salida de IA no es ground truth.
- Pronóstico no es ingreso real.
- Documento creado no significa software implementado.

Cada tarea debe registrar: ID, requisito, módulo, rama/commit, archivos, entorno, prueba, esperado, observado, logs/evidencia, limitaciones, riesgos y estado.

Estados permitidos: PENDING, IN_PROGRESS, BLOCKED, NOT_VERIFIED, PASS, FAIL. No convertir NOT_VERIFIED en PASS por ausencia de errores conocidos.

## 7. Seguridad, derechos y cumplimiento: controles no negociables

- No procesar material sin derechos aprobados para el uso/campaña.
- No descargar, scrapear ni acceder a redes sociales de forma no autorizada.
- No usar cookies, sesiones privadas ni mecanismos para eludir controles.
- No permitir path traversal, rutas arbitrarias o shell concatenado.
- No permitir acceso entre tenants.
- No guardar secretos en Git ni logs.
- No transferir contenido a proveedores IA sin política de consentimiento.
- IA no puede aprobar derechos ni resolver cumplimiento legal definitivo.
- Publicación automática no forma parte de V1.0.
- Ingreso estimado o pendiente no es efectivo.
- No gastar ni crear recursos externos sin autorización explícita.
- Revocación de derechos debe detener nuevos trabajos y generar revisión de activos derivados.

## 8. ADR pendientes

Registrar y resolver mediante Architecture Decision Records:
- ADR-001: autenticación, roles y organizaciones.
- ADR-002: almacenamiento audiovisual y transferencia Watch Folder local/VPS.
- ADR-003: límites de archivo, duración, concurrencia y recursos.
- ADR-004: retención, borrado y revocación.
- ADR-005: proveedores IA, consentimiento, fallback y costes.
- ADR-006: versiones de runtime y dependencias.
- ADR-007: CI/CD, despliegue y rollback.
- ADR-008: métodos permitidos para métricas por plataforma.
- ADR-009: umbrales de calidad y revisión humana.
- ADR-010: esquema, relaciones e índices.
- ADR-011: aislamiento multi-tenant y límites de SaaS.
- ADR-012: perfil de render.

Cada ADR incluye contexto, problema, opciones, pros/contras, impacto técnico/económico, riesgos, recomendación, estado, aprobación, fecha y responsable. Una decisión pendiente no se implementa como si estuviera aprobada.

## 9. Control de progreso

- **PENDING:** no iniciado.
- **IN_PROGRESS:** trabajo activo con alcance identificado.
- **BLOCKED:** falta decisión, permiso, acceso, dato o prueba esencial.
- **NOT_VERIFIED:** realizado o inspeccionado, pero sin evidencia suficiente para confirmar.
- **PASS:** criterio cumplido y prueba/evidencia registrada.
- **FAIL:** prueba o criterio no cumplido; registrar causa y corrección.

La evidencia se mantiene en `docs/EVIDENCE_LOG.md`; el checklist operativo en `docs/IMPLEMENTATION_CHECKLIST.md`. Actualizar documentos solo cuando cambie una decisión, contrato, estado o evidencia útil. Evitar documentación duplicada y reportes sin respaldo.

## 10. Gobernanza de construcción

Claude y cualquier agente técnico deben:
- Usar esta guía como secuencia de construcción y `SPEC/BLUEPRINT_V2.md` como fuente del alcance aprobado.
- Verificar el repositorio, rama, commit y archivos reales antes de actuar.
- No inventar requisitos, resultados de pruebas, decisiones, módulos existentes ni capacidades.
- No reabrir decisiones aprobadas sin razón técnica, legal, de seguridad o económica concreta.
- No resolver ADR pendientes silenciosamente.
- No marcar tareas DONE/PASS sin ejecución y evidencia.
- No sustituir pruebas por explicación o compilación.
- No reescribir el proyecto entero sin auditoría y matriz de reutilización.
- No crear carpetas vacías ni código de apariencia funcional sin contratos y tests.
- No crear recursos, incurrir en gasto o realizar acciones externas sin autorización.
- Informar cada avance con requisito, archivos/componentes modificados, dependencias, pruebas/resultados, evidencia y trabajo restante.
- Detenerse y reportar bloqueo cuando falte información o autorización crítica.

## 11. Próxima acción autorizada

**Cerrar Gate 0.** Reconciliar el diagnóstico de auditoría anterior con el contenido real de `main` y el commit actual; registrar qué hallazgos siguen confirmados, cuáles no se pudieron verificar y qué evidencia falta. Completar matriz de reutilización, revisar dependencias/licencias/seguridad y proponer pruebas de caracterización. Actualizar Evidence Log y Checklist con resultados reales.

No iniciar Gate 1 ni módulos de IA/render hasta que Gate 0 tenga criterio de salida satisfecho y el usuario acepte el diagnóstico y plan de implementación.

## 12. Criterios globales de éxito

- Derechos aprobados bloquean/desbloquean correctamente el pipeline.
- Cada regla de campaña tiene origen, versión y evidencia.
- Compliance distingue PASS, PASS_WITH_REVIEW y FAIL.
- Cada clip final tiene atribución controlada a campaña.
- Deadline aplicable se calcula desde `published_at`.
- V1.0 mantiene publicación manual.
- No hay scraping ni descargas sociales no autorizadas.
- Ledger separa estimación, validación, liquidación, retiro y reversión.
- Economía muestra supuestos, costes e incertidumbre.
- Jobs se recuperan sin duplicar outputs ni movimientos financieros.
- Presupuesto se controla y no se excede sin autorización.
- Pruebas reproducibles y evidencia respaldan los estados.
- Backups y restauración se verifican antes de producción.
- Demo end-to-end usa material autorizado y no expone secretos.

**Definición de éxito:** sistema funcional, seguro y verificable que aprovecha componentes existentes cuando conviene, produce clips autorizados para campañas, comprueba condiciones, permite publicación manual y mide rentabilidad real sin confundir previsiones con ingresos confirmados.
