# Clipper AI Multicampaña — Implementation Checklist

**Documento operativo.** La guía de construcción está en `SPEC/GUIA_MAESTRA_CONSTRUCCION_V2.md`; el alcance aprobado se conserva en `SPEC/BLUEPRINT_V2.md`. La arquitectura objetivo está en `docs/architecture/ARCHITECTURE.md`.
**Regla:** no marcar una tarea DONE/PASS sin evidencia verificable.
**Estados:** PENDING / IN_PROGRESS / BLOCKED / NOT_VERIFIED / PASS / FAIL.

## Gate 0 — Auditoría de la aplicación existente (PRÓXIMO PASO)

- [ ] Confirmar repositorio, rama y commit inspeccionado.
- [ ] Inventariar archivos, módulos, dependencias y recursos.
- [ ] Inspeccionar pipeline audiovisual y render FFmpeg.
- [ ] Inspeccionar IA, transcripción, selección de momentos y revisión.
- [ ] Inspeccionar servidor, UI, configuración y persistencia.
- [ ] Inspeccionar ingresos, procesos, cancelación y recuperación.
- [ ] Revisar licencias, riesgos, seguridad y funciones obsoletas.
- [ ] Reconciliar hallazgos de auditoría previa con código real del commit actual.
- [ ] Crear matriz de reutilización por archivo/componente: REUSE / REFACTOR / REPLACE / REMOVE / PENDING.
- [ ] Identificar código, recursos o dependencias no recibidos/no verificables.
- [ ] Definir pruebas de caracterización para componentes candidatos a reutilización.
- [ ] Registrar hechos, inferencias, limitaciones y evidencia en EVIDENCE_LOG.md.
- [ ] Entregar diagnóstico y recomendación antes de modificar o reemplazar código.

**Criterio de cierre:** inventario y matriz contrastados con el commit, riesgos identificados, pruebas ejecutadas o limitaciones explícitas, ADR pendientes registrados y evidencia enlazada. No se acepta inventario basado solo en descripción previa ni compilación estática como prueba funcional.

## Gate 1 — Fundaciones, seguridad y Jobs mínimos

- [ ] Reconciliar código actual con Blueprint V2.0 y Guía Maestra.
- [ ] Definir módulos y contratos.
- [ ] Definir autenticación, roles, permisos y límites de tenant.
- [ ] Definir configuración y gestión segura de secretos.
- [ ] Definir runtime y dependencias con versiones.
- [ ] Definir esquema y migraciones.
- [ ] Configurar FastAPI, Pydantic, SQLAlchemy y DB.
- [ ] Confirmar SQLite desarrollo y PostgreSQL producción.
- [ ] Preparar Docker y entorno reproducible.
- [ ] Implementar Jobs persistentes mínimos y estados.
- [ ] Configurar Celery/Redis y worker mínimo.
- [ ] Crear pruebas base, CI y health checks.

**Criterio de cierre:** aplicación inicia en entorno documentado, migraciones y pruebas base pasan, y un job mínimo persiste, se encola, ejecuta y registra resultado.

## Gate 2 — Campaign Hub

- [ ] Registrar campañas por URL/datos asistidos.
- [ ] Guardar brief original y versiones.
- [ ] Registrar plataforma, marca, modelo de pago, presupuesto, vigencia y condiciones cuando estén disponibles.
- [ ] Mantener campos desconocidos como desconocidos; no inventar datos.
- [ ] Registrar cambios y auditoría.

**Criterio de cierre:** campañas y versiones se guardan, editan y consultan con trazabilidad.

## Gate 3 — Brief Analyzer y Rules Engine

- [ ] Extraer condiciones y prohibiciones con evidencia del brief.
- [ ] Diferenciar reglas explícitas, inferencias y datos ausentes.
- [ ] Registrar duración, tags, menciones, disclosure, plataformas y reglas de contenido.
- [ ] Revisar humanamente condiciones críticas/ambiguas.
- [ ] Versionar reglas y brief.
- [ ] Probar briefs incompletos y contradictorios.

**Criterio de cierre:** cada regla tiene origen, versión, estado de revisión y método verificable.

## Gate 4 — Rights Registry, ingesta y almacenamiento

- [ ] Aprobar ADR de almacenamiento y transferencia local/VPS antes de fijar solución.
- [ ] Validar archivo estable, MIME, extensión, tamaño, duración y hash.
- [ ] Generar nombre/ruta interna segura.
- [ ] Registrar procedencia, permiso, alcance, campaña y evidencia.
- [ ] Mantener UNKNOWN/PENDING_REVIEW bloqueado.
- [ ] Bloquear pipeline si rights_status no es APPROVED.
- [ ] Manejar rechazo y revocación.
- [ ] Prevenir path traversal y acceso arbitrario.
- [ ] Probar archivo inválido, duplicado y permiso revocado.

**Criterio de cierre:** prueba negativa demuestra que material no aprobado o revocado no entra al pipeline.

## Gate 5 — Compliance y revisión humana inicial

- [ ] Motor de reglas con ID, severidad, resultado y evidencia.
- [ ] Comprobar disclosure, duración, formato, marca, texto y prohibiciones configuradas.
- [ ] Estados PENDING/PASS/PASS_WITH_REVIEW/FAIL.
- [ ] Casos ambiguos requieren revisión humana.
- [ ] Bloquear clips FAIL.
- [ ] Registrar versión del brief.
- [ ] Probar casos positivos, negativos y ambiguos.

**Criterio de cierre:** reglas trazables producen resultados verificables; no se afirma garantía legal total.

## Gate 6 — Economía, Ledger y Cost Tracker

- [ ] Soportar CPM, per-post, retainer y pool.
- [ ] Documentar supuestos, fuentes, caps y límites.
- [ ] Calcular gross, fees, costs, expected net y net/hour.
- [ ] Estimar estabilidad de cash flow.
- [ ] Mostrar P10/P50/P90 con incertidumbre.
- [ ] Separar estados ESTIMATED/PENDING_VALIDATION/VALIDATED/LIQUIDATED/WITHDRAWN/REJECTED/REVERSED.
- [ ] Evitar duplicados por reintentos.
- [ ] Registrar evidencia y vínculos campaña/clip.
- [ ] Medir IA, storage, compute, transferencia y VPS.
- [ ] Aplicar alertas 50/75/90/100% y restricciones de gasto.
- [ ] Probar reversión y conciliación.

**Criterio de cierre:** fórmulas y transiciones pasan; estimaciones no se muestran como efectivo.

## Gate 7 — Media Analysis y selección temática

- [ ] Integrar FFprobe y validación de media.
- [ ] Analizar audio, transcripción y escenas.
- [ ] Integrar OCR u otras señales solo si aportan.
- [ ] Seleccionar momentos por tema/campaña.
- [ ] Registrar explicación, puntuación y rango temporal.
- [ ] Deduplicar candidatos.
- [ ] Respetar derechos y límites de fuente.
- [ ] Reutilizar componentes existentes tras pruebas de caracterización.
- [ ] Crear muestra de referencia etiquetada por humanos.
- [ ] Medir precisión, cobertura, falsos positivos/negativos y error temporal.

**Criterio de cierre:** análisis reproducible sobre material autorizado y evaluado contra referencia humana.

## Gate 8 — Clip Factory y render

- [ ] Aprobar perfil de render: resolución, codec/container, FPS, calidad, duración, sincronía, safe margins, captions, encuadre y audio.
- [ ] Generar 2–3 variantes por momento.
- [ ] Render vertical y subtítulos.
- [ ] Añadir hook, disclosure y branding según reglas.
- [ ] Validar audio, duración, resolución y archivo.
- [ ] Render atómico y limpieza de temporales.
- [ ] Registrar configuración, FFmpeg y job.
- [ ] Probar cancelación, error y rerender.
- [ ] Revisión visual humana.

**Criterio de cierre:** outputs cumplen perfil técnico y son reproducibles; render no equivale a compliance.

## Gate 9 — Revisión y publicación manual

- [ ] Mostrar clip, derechos, reglas y evidencia.
- [ ] Aprobar, corregir o rechazar con motivo.
- [ ] Preparar vídeo, copy, hashtags y disclosure.
- [ ] Mantener publicación manual V1.0.
- [ ] Registrar URL y published_at.
- [ ] Calcular deadline desde published_at solo cuando aplique.
- [ ] Registrar submission y estado.
- [ ] Evitar atribución cruzada incompatible.

**Criterio de cierre:** publicación manual trazable y deadline verificado desde hora real.

## Gate 10 — Resiliencia avanzada

- [ ] Reintentos con backoff y límite.
- [ ] Cancelación cooperativa y checkpoints útiles.
- [ ] Control de concurrencia y recursos.
- [ ] Recuperación de workers y reconciliación DB/cola.
- [ ] Idempotencia y deduplicación.
- [ ] Limpieza y recuperación parcial.
- [ ] Estados FAILED_RETRYABLE/FAILED_FINAL.
- [ ] Evitar duplicar outputs, publicaciones e ingresos.
- [ ] Probar fallos y recuperación.

**Criterio de cierre:** recuperación y reintentos pasan sin duplicados y conservan trazabilidad.

## Gate 11 — Seguridad, tracking y operación

- [ ] Autenticación/autorización y aislamiento de tenant.
- [ ] Secretos protegidos y logs redactados.
- [ ] Validación de rutas, archivos y subprocess.
- [ ] Límites de tamaño, duración, concurrencia y recursos.
- [ ] Revisar dependencias, licencias y vulnerabilidades.
- [ ] Retención, borrado y revocación.
- [ ] Métodos permitidos de métricas; fallback manual.
- [ ] Backups y restauración ensayada.
- [ ] Health checks, logs, métricas y alertas.
- [ ] Docker/VPS y rollback documentados.
- [ ] Pruebas de integración, E2E y regresión.

**Criterio de cierre:** controles críticos probados, operación reproducible y restauración verificada.

## Gate 12 — Aceptación end-to-end y demo

- [ ] Ejecutar flujo campaña → brief → reglas → derechos → análisis → selección → render → compliance → revisión → publicación manual → métricas → ledger/costes.
- [ ] Usar campaña y material autorizados.
- [ ] Ejecutar pruebas E2E y regresión.
- [ ] Registrar commit, entorno, pasos, esperado, observado y evidencia.
- [ ] Preparar demo sin secretos ni material no autorizado.
- [ ] Declarar limitaciones y riesgos residuales.

**Criterio de cierre:** flujo reproducible, evidencia accesible y criterios globales de aceptación satisfechos.

## Definition of Done

- Requisito identificado.
- Archivos/componentes y commit referenciados.
- Implementación revisada.
- Pruebas ejecutadas y resultados registrados.
- Errores, limitaciones y riesgos declarados.
- Derechos y seguridad verificados cuando corresponda.
- Evidence Log actualizado.
- Ningún estado DONE/PASS se basa solo en explicación, compilación o prueba no ejecutada.

## Bloqueos

Si falta decisión, permiso, credencial, dato, prueba o evidencia esencial:
- Marcar BLOCKED o NOT_VERIFIED según corresponda.
- Explicar qué falta y por qué.
- Proponer la decisión mínima necesaria.
- No ocultar el bloqueo ni simular finalización.
- No crear recursos ni incurrir en gasto sin autorización.
