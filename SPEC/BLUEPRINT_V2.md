# Clipper AI Multicampaña — Blueprint Definitivo V2.0

**Estado:** Documento maestro de alcance y arquitectura  
**Versión:** 2.0  
**Fecha:** 2026-12-09  
**Repositorio:** instantemagico/clipper-ai-multicampana  
**Ámbito:** V1.0 del producto

## 1. Propósito

Transformar la fábrica de clips existente en un sistema profesional para descubrir y gestionar campañas, analizar briefs y requisitos, producir clips a partir de material autorizado, comprobar cumplimiento, preparar publicaciones manuales y registrar resultados e ingresos por campaña.

El objetivo de negocio es optimizar el ingreso neto esperado por hora de trabajo, sin confundir estimaciones con dinero validado o recibido.

Este documento establece el alcance aprobado, las restricciones, la arquitectura objetivo, los módulos y la secuencia de implementación. Los detalles técnicos que todavía no estén definidos deben registrarse como decisiones pendientes; no se deben inventar silenciosamente.

## 2. Alcance V1.0

Incluye:
- Clipping de vídeos y producción de variantes.
- Campañas abiertas y campañas aceptadas.
- Importación asistida de campañas mediante URL proporcionada por el usuario.
- Análisis de brief y extracción de reglas verificables.
- Registro y aprobación de derechos sobre material fuente.
- Watch Folder como vía general de ingesta audiovisual.
- Análisis audiovisual, selección temática y renderizado vertical.
- 2–3 variantes configurables por momento seleccionado.
- Verificación de cumplimiento y revisión humana.
- Preparación de publicación manual y registro de URL publicada.
- Seguimiento de plazo de entrega, métricas e ingresos.
- Motor económico, Income Ledger y Cost Tracker.
- Cola persistente, recuperación, logs, pruebas y operación en VPS.

Fuera de V1.0:
- UGC y otros formatos distintos de clipping.
- Scraping de redes sociales.
- Descarga de vídeos de YouTube o Instagram de terceros.
- Publicación automática en redes sociales.
- Ingesta automática de contenido de cuentas sociales.
- Automatizaciones que eludan controles, autenticación o políticas de plataformas.

## 3. Decisiones aprobadas

- Categoría inicial: Gaming/Streamers.
- Campañas: analizar campañas abiertas y gestionar campañas aceptadas.
- Descubrimiento: asistido; el usuario pega la URL de campaña.
- Ingesta: Watch Folder local para material propio, autorizado o de campaña.
- Derechos: no procesar ni habilitar producción si rights_status no es APPROVED.
- Publicación: manual en V1.0; el sistema prepara vídeo, copy y hashtags y el usuario publica y registra URL.
- Variantes: 2–3 por momento, configurables.
- Arquitectura: FastAPI, Celery, Redis, Docker, FFmpeg, Pydantic y SQLAlchemy.
- Persistencia: PostgreSQL en producción y SQLite en desarrollo local.
- Operación: VPS con ejecución continua.
- Tarifa interna de trabajo para ROI: 15 USD/hora.
- Presupuesto inicial de operación: 100 USD/mes, con Cost Tracker y límites de gasto.
- Economía: equilibrar Net Expected Income per Hour y Cash Flow Stability.
- El plazo de 30 minutos de Content Rewards comienza en published_at.
- Un clip final se atribuye a una campaña; no se reutiliza en otra sin permiso explícito.
- Un clip rechazado no se redirige automáticamente a otra campaña.
- Las decisiones aprobadas no se reabren salvo evidencia de un problema técnico, legal, de seguridad o económico concreto.

## 4. Arquitectura objetivo

Sistema modular, inicialmente como monolito modular con servicios de trabajo en segundo plano.

- Web UI: panel de campañas, vídeos, revisión, publicación, resultados y configuración.
- FastAPI: API, validación, reglas de negocio y coordinación de módulos.
- PostgreSQL: datos persistentes de producción.
- SQLite: desarrollo local y pruebas ligeras.
- SQLAlchemy: persistencia y acceso a datos.
- Pydantic: contratos, validación de entrada y configuración.
- Celery + Redis: ejecución asíncrona de análisis, IA y render.
- FFmpeg: procesamiento y renderizado audiovisual.
- Watch Folder: entrada controlada de archivos.
- Proveedores IA: adaptadores desacoplados, con registro de uso y costes.
- Docker: entorno reproducible y despliegue.
- VPS: operación productiva.
- Observabilidad: logs estructurados, estado de jobs, métricas, alertas y evidencia de pruebas.

La interfaz no debe acceder directamente a la base de datos ni ejecutar procesamiento pesado. El API coordina los módulos; los workers ejecutan trabajos largos.

## 5. Módulos de dominio

- Campaign Hub: campañas, estado, URLs, brief y modelos de remuneración.
- Brief Analyzer: extracción de requisitos y prohibiciones con referencia al texto fuente.
- Rules Engine: reglas estructuradas y verificables por campaña.
- Rights Registry: procedencia, permiso, evidencia, estado, alcance y revocación de derechos.
- Watch Folder/Ingestion: detección estable, validación de formato, tamaño, hash y registro del archivo.
- Media Analysis: FFprobe, audio, transcripción, escenas, OCR y señales relevantes.
- Moment Selection: selección temática, puntuación, contexto y anti-duplicación.
- Clip Factory: variantes, subtítulos, hooks, formato vertical y render FFmpeg.
- Compliance Engine: validación automática de reglas y evidencia.
- Human Review: aprobar, corregir, rechazar y registrar motivos.
- Jobs/Queue: trabajos persistentes, reintentos, cancelación y recuperación.
- Publication Desk: preparación de contenido, registro manual de publicación y deadline.
- Metrics & Tracking: vistas y resultados introducidos o recuperados mediante medios permitidos.
- Economic Engine: modelos de pago, escenarios, probabilidades y rentabilidad.
- Income Ledger: estados financieros separados y eventos trazables.
- Cost Tracker: costes de IA, almacenamiento, transferencia, cómputo y VPS.
- Audit & Security: autenticación, permisos, registro de acciones y protección de secretos.

## 6. Flujo de producción

1. Usuario registra o importa una campaña.
2. Sistema conserva brief y versión de campaña.
3. Brief Analyzer extrae condiciones; el usuario confirma reglas críticas.
4. Usuario incorpora material mediante Watch Folder.
5. Sistema valida archivo, hash, formato y procedencia.
6. Rights Registry mantiene el material bloqueado hasta aprobación.
7. Media Analysis produce metadatos y señales de análisis.
8. Moment Selection identifica momentos de acuerdo con el tema y las reglas.
9. Clip Factory genera variantes.
10. Compliance Engine verifica cada variante y registra evidencia.
11. Human Review aprueba o devuelve correcciones.
12. Publication Desk prepara exportación y textos.
13. Usuario publica manualmente y registra URL y hora real.
14. Sistema calcula deadline desde published_at y recuerda el envío.
15. Usuario registra o sincroniza datos de campaña por métodos permitidos.
16. Ledger registra cambios de estado de ingreso con evidencia.

## 7. Derechos, cumplimiento y bloqueos

Estados iniciales de derechos:
- UNKNOWN
- PENDING_REVIEW
- APPROVED
- REJECTED
- REVOKED

Regla de bloqueo: producción y publicación no pueden habilitarse si el material no tiene estado APPROVED para el uso y campaña correspondientes.

El registro debe guardar, como mínimo, fuente/procedencia, titular o responsable declarado, alcance del permiso, campaña, evidencia, aprobador, fecha y estado. La estructura exacta de campos se cerrará en el diseño de base de datos.

Estados de cumplimiento por clip:
- PENDING
- PASS
- PASS_WITH_REVIEW
- FAIL

Cada regla debe tener identificador, severidad, resultado, evidencia y versión del brief que la originó. El sistema no debe afirmar que una comprobación automática demuestra cumplimiento legal completo. Los casos ambiguos pasan a revisión humana.

## 8. Modelos económicos

El motor debe soportar modelos de campaña:
- CPM
- Per-post
- Retainer
- Pool

Debe calcular escenarios y mostrar supuestos, incertidumbre, coste de producción y gestión, costes de herramientas, comisiones, límites, umbrales, probabilidad de aprobación y retraso de cobro.

CPM: ingreso bruto estimado basado en vistas elegibles y CPM efectivo, limitado por cap y sujeto a reglas y validación de campaña.

Per-post: recompensa fija condicionada por aprobación y, cuando corresponda, mínimo de vistas o ventana de observación.

Retainer: ingreso según ciclo y entregables, con riesgo de cumplimiento de cuota y modalidad pro-rata o all-or-nothing.

Pool: estimación basada en participación relativa de vistas elegibles y presupuesto disponible; no se debe presentar como ingreso garantizado.

Métricas:
- Gross Expected Income.
- Expected Fees.
- Expected Costs.
- Expected Net Income.
- Net Expected Income per Hour.
- Cash Flow Stability.
- P10/P50/P90 para vistas, ingreso, neto y neto por hora.

Las probabilidades iniciales deben declararse como supuestos o datos de referencia, no como predicciones calibradas. Deben revisarse a medida que se acumulan resultados reales.

## 9. Income Ledger

Estados separados:
- ESTIMATED
- PENDING_VALIDATION
- VALIDATED
- LIQUIDATED
- WITHDRAWN
- REJECTED
- REVERSED

Cada movimiento debe estar asociado a campaña, clip, publicación o submission cuando aplique, modelo de pago, importe, moneda, comisión, neto, período, fuente, evidencia, fecha y vínculo con reversión.

No contabilizar ESTIMATED ni PENDING_VALIDATION como efectivo disponible. Los cambios deben ser auditables y evitar duplicación por reintentos o sincronizaciones.

## 10. Jobs y resiliencia

Los trabajos deben persistirse y usar estados definidos, por ejemplo:
CREATED, QUEUED, RUNNING, COMPLETED, FAILED_RETRYABLE, FAILED_FINAL, CANCEL_REQUESTED, CANCELLED.

Requisitos:
- Idempotencia por operación.
- Reintentos con backoff y límite.
- Error final claramente visible.
- Cancelación cooperativa.
- Recuperación de trabajos interrumpidos.
- Checkpoints cuando sean útiles.
- FFmpeg no se ejecuta dentro de una petición HTTP síncrona.
- Archivos finales escritos de forma atómica y validados.
- No crear ingresos ni publicaciones duplicadas al reintentar.
- Logs vinculados a job, campaña, vídeo y clip.

## 11. Cost Tracker

Controlar:
- API/IA.
- Almacenamiento.
- Transferencia.
- Cómputo y render.
- VPS.
- Coste por vídeo, clip, publicación y dólar confirmado.

Presupuesto inicial: 100 USD/mes. Umbrales configurables de alerta en 50%, 75%, 90% y 100%. A 90% limitar tareas de IA no esenciales; a 100% bloquear nuevas tareas costosas salvo autorización explícita. No realizar compras ni aumentar recursos sin autorización.

## 12. Seguridad y privacidad

- Autenticación y autorización en endpoints de administración.
- Secretos fuera del repositorio y logs.
- Validación estricta de rutas y archivos.
- Watch Folder no debe permitir path traversal ni acceso arbitrario al sistema.
- Límites de tamaño, duración, formatos y consumo de recursos.
- Aislamiento de tareas y manejo seguro de subprocess.
- Retención y eliminación de archivos configurables.
- Auditoría de decisiones, derechos, publicaciones e ingresos.
- No almacenar cookies de redes sociales ni extraer sesiones de navegador.
- No enviar material a un proveedor IA sin informar/configurar el uso y sus condiciones.
- Dependencias versionadas y con licencias revisadas.
- Backups y restauración probada.

## 13. Fases sugeridas

0. Auditoría de código, dependencias, licencias, riesgos y matriz de reutilización.
1. Estructura modular, configuración, Docker, FastAPI, DB, autenticación y migraciones.
2. Campaign Hub, brief versionado y reglas.
3. Rights Registry, Watch Folder y bloqueos de derechos.
4. Compliance inicial, disclosure y trazabilidad.
5. Economic Engine, Income Ledger y Cost Tracker.
6. Media Analysis y selección temática.
7. Clip Factory, variantes y render.
8. Human Review, Publication Desk y deadline.
9. Jobs, recuperación, resiliencia y observabilidad.
10. Métricas, conciliación, seguridad, backups y pruebas.
11. Despliegue VPS, demo y validación operativa.

Las fases se pueden ajustar por dependencias verificadas, pero no se omiten controles de derechos, cumplimiento, seguridad o pruebas.

## 14. Criterios globales de aceptación

- Material sin derechos APPROVED bloquea producción.
- Cada regla de campaña tiene origen, versión y evidencia.
- El cumplimiento registra PASS, PASS_WITH_REVIEW o FAIL y no oculta casos inciertos.
- Un clip final tiene una atribución de campaña controlada.
- El deadline de 30 minutos se calcula desde published_at.
- Publicación V1.0 es manual.
- No existe scraping o descarga no autorizada de redes sociales.
- El Ledger separa estimación, validación, liquidación y retiro.
- Los cálculos económicos muestran supuestos y costes.
- Los jobs se recuperan sin duplicar operaciones financieras.
- Los costes se controlan y no exceden el presupuesto sin autorización.
- La aplicación tiene pruebas automatizadas y evidencia reproducible.
- Backups y restauración se prueban antes de producción.

## 15. Control de cambios

Este Blueprint es la fuente maestra del alcance V1.0. Las discrepancias se registran y se presentan para aprobación. No se cambian decisiones aprobadas de forma unilateral.

Los detalles no especificados se documentan como decisiones pendientes y se resuelven con una propuesta técnica, impacto y recomendación antes de implementarse.

**Definición de éxito:** sistema funcional y verificable que aprovecha la fábrica audiovisual existente cuando sea conveniente, produce clips autorizados para campañas, comprueba reglas, permite publicación manual y mide rentabilidad real sin confundir previsiones con ingresos confirmados.
