# Clipper AI Multicampaña — Implementation Checklist

**Documento operativo.** El Blueprint maestro está en SPEC/BLUEPRINT_V2.md.  
**Regla:** no marcar una tarea DONE sin evidencia verificable.  
**Estados:** NOT_STARTED / IN_PROGRESS / BLOCKED / DONE.

## Gate 0 — Auditoría de la aplicación existente

- [ ] Confirmar repositorio, rama y commit inspeccionado.
- [ ] Inventariar archivos, módulos, dependencias y recursos.
- [ ] Inspeccionar pipeline audiovisual y render FFmpeg.
- [ ] Inspeccionar IA, transcripción, selección de momentos y revisión.
- [ ] Inspeccionar servidor, UI, configuración y persistencia.
- [ ] Inspeccionar ingresos, procesos, cancelación y recuperación.
- [ ] Revisar licencias, riesgos, seguridad y funciones obsoletas.
- [ ] Crear matriz de reutilización por archivo/componente.
- [ ] Identificar código no recibido o no verificable en auditoría previa.
- [ ] Entregar diagnóstico antes de modificar o reemplazar código.

**Criterio de cierre:** informe con rutas reales, commit, evidencias, riesgos y decisión de reutilización. No se acepta inventario basado solo en una descripción anterior.

## Gate 1 — Diseño técnico y base de proyecto

- [ ] Reconciliar código actual con Blueprint V2.0.
- [ ] Definir módulos y contratos.
- [ ] Definir autenticación, roles y permisos.
- [ ] Definir configuración y gestión segura de secretos.
- [ ] Definir versiones de runtime y dependencias.
- [ ] Definir estructura de datos y migraciones.
- [ ] Configurar FastAPI y validación Pydantic.
- [ ] Configurar SQLAlchemy y DB local.
- [ ] Preparar PostgreSQL de producción.
- [ ] Preparar Docker y entorno reproducible.
- [ ] Crear pruebas mínimas y CI.
- [ ] Crear health checks.

**Criterio de cierre:** aplicación inicia en entorno documentado, migraciones funcionan y pruebas base pasan.

## Gate 2 — Campaign Hub y Brief Analyzer

- [ ] Registrar campaña por URL/datos manualmente asistidos.
- [ ] Guardar brief original y versión.
- [ ] Registrar plataforma, categoría, modelo de pago, presupuesto y vigencia cuando estén disponibles.
- [ ] Extraer condiciones y prohibiciones con citas/evidencia del brief.
- [ ] Diferenciar reglas explícitas de inferencias.
- [ ] Revisión humana de reglas críticas.
- [ ] Guardar cambios y auditoría.
- [ ] Probar briefs incompletos o contradictorios.

**Criterio de cierre:** cada regla tiene fuente, estado de revisión y versión.

## Gate 3 — Rights Registry y Watch Folder

- [ ] Detectar archivo estable en Watch Folder.
- [ ] Validar extensión, MIME, tamaño, duración y hash.
- [ ] Generar nombre/ruta interna segura.
- [ ] Registrar procedencia y campaña.
- [ ] Capturar evidencia, alcance y responsable del permiso.
- [ ] Mantener material bloqueado en UNKNOWN/PENDING_REVIEW.
- [ ] Bloquear procesamiento si rights_status no es APPROVED.
- [ ] Manejar rechazo y revocación.
- [ ] Evitar path traversal y archivos arbitrarios.
- [ ] Probar archivo inválido, duplicado y permiso revocado.

**Criterio de cierre:** prueba negativa demuestra que material no aprobado no entra al pipeline.

## Gate 4 — Compliance inicial

- [ ] Motor de reglas con identificador, severidad y evidencia.
- [ ] Comprobación de disclosure cuando la campaña lo exige.
- [ ] Validación de duración, formato, marca, texto y prohibiciones configuradas.
- [ ] Estados PENDING/PASS/PASS_WITH_REVIEW/FAIL.
- [ ] Casos ambiguos requieren revisión humana.
- [ ] Bloqueo de clips FAIL.
- [ ] Registro de versión del brief y resultado.
- [ ] Pruebas positivas, negativas y de falsos positivos.

**Criterio de cierre:** reglas configuradas producen resultados trazables; no se afirma verificación legal total.

## Gate 5 — Motor económico, Ledger y Cost Tracker

- [ ] Soportar CPM, per-post, retainer y pool.
- [ ] Documentar supuestos, fuentes y límites.
- [ ] Calcular gross, fees, costs y expected net.
- [ ] Calcular net expected income per hour.
- [ ] Estimar estabilidad de flujo de caja.
- [ ] Mostrar P10/P50/P90 y nivel de incertidumbre.
- [ ] Separar ESTIMATED/PENDING_VALIDATION/VALIDATED/LIQUIDATED/WITHDRAWN/REJECTED/REVERSED.
- [ ] Evitar duplicados por reintentos.
- [ ] Registrar evidencia y vínculo a campaña/clip.
- [ ] Medir IA, storage, compute, transferencia y VPS.
- [ ] Aplicar alertas y bloqueo de gasto al alcanzar presupuesto.
- [ ] Probar reversión y conciliación.

**Criterio de cierre:** pruebas de fórmulas y transiciones financieras pasan; estimaciones no se muestran como efectivo.

## Gate 6 — Media Analysis y selección temática

- [ ] Integrar FFprobe y validación de media.
- [ ] Analizar audio, transcripción y escenas.
- [ ] Integrar OCR/detección solo cuando aporte al caso.
- [ ] Seleccionar momentos según tema y campaña.
- [ ] Registrar explicación y puntuación del candidato.
- [ ] Evitar segmentos duplicados.
- [ ] Respetar derechos y límites de fuente.
- [ ] Reutilizar componentes existentes tras pruebas de caracterización.
- [ ] Probar vídeos variados, errores y contenido sin señal suficiente.

**Criterio de cierre:** análisis reproducible sobre muestra de vídeos autorizados y resultados revisables.

## Gate 7 — Clip Factory y render

- [ ] Crear perfiles de render configurables.
- [ ] Generar 2–3 variantes por momento.
- [ ] Render vertical y subtítulos.
- [ ] Añadir hook, disclosure y branding cuando las reglas lo exijan.
- [ ] Validar audio, duración, resolución y archivo final.
- [ ] Render atómico y limpieza de temporales.
- [ ] Registrar configuración, versión de FFmpeg y job.
- [ ] Probar cancelación, error y rerender.

**Criterio de cierre:** outputs cumplen perfil técnico y son reproducibles desde datos registrados.

## Gate 8 — Revisión y publicación manual

- [ ] UI de revisión por clip y variante.
- [ ] Mostrar cumplimiento, evidencia y derechos.
- [ ] Aprobar, corregir o rechazar con motivo.
- [ ] Preparar vídeo, copy y hashtags.
- [ ] Publicación manual por usuario.
- [ ] Registrar URL y published_at.
- [ ] Calcular deadline desde published_at.
- [ ] Recordatorios y alertas de plazo.
- [ ] Registrar submission y estado cuando se conozca.
- [ ] Evitar asignar el mismo clip final a campañas incompatibles.

**Criterio de cierre:** publicación no se automatiza; deadline se calcula con la hora real registrada.

## Gate 9 — Jobs y resiliencia

- [ ] Persistir job antes de encolar.
- [ ] Definir estados y transiciones.
- [ ] Idempotencia y deduplicación.
- [ ] Reintentos con backoff y límite.
- [ ] Cancelación cooperativa.
- [ ] Recuperación tras caída de worker.
- [ ] Manejar FAILED_RETRYABLE y FAILED_FINAL.
- [ ] Logs y progreso por job.
- [ ] No duplicar outputs ni movimientos financieros.
- [ ] Probar caída y recuperación.

**Criterio de cierre:** pruebas de recuperación y reintentos no crean duplicados y conservan trazabilidad.

## Gate 10 — Seguridad, operación y producción

- [ ] Autenticación/autorización.
- [ ] Protección de secretos y redacción de logs.
- [ ] Validación de rutas, archivos y subprocess.
- [ ] Límites de recursos y concurrencia.
- [ ] Revisión de dependencias y licencias.
- [ ] Backups programados.
- [ ] Restauración ensayada.
- [ ] Health checks y alertas.
- [ ] Logs y métricas operativas.
- [ ] Docker y despliegue VPS documentados.
- [ ] Rollback documentado.
- [ ] Pruebas de integración, end-to-end y regresión.
- [ ] Demo con campaña y material autorizados.

**Criterio de cierre:** despliegue reproducible, pruebas pasan, restauración verificada y demo sin riesgos conocidos críticos.

## Definition of Done por tarea

- Requisito identificado.
- Código y archivos referenciados.
- Implementación revisada.
- Pruebas ejecutadas.
- Resultado registrado.
- Errores y limitaciones conocidos.
- Seguridad y derechos comprobados cuando aplican.
- Documentación actualizada solo si cambia un contrato o decisión.
- Evidencia añadida a EVIDENCE_LOG.md.

## Bloqueos

Si falta una decisión, permiso, credencial, evidencia o prueba esencial:
- Marcar BLOCKED.
- Explicar qué falta y por qué.
- Presentar la decisión mínima necesaria.
- No ocultar el bloqueo ni simular finalización.
