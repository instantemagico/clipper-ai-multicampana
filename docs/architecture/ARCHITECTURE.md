# Clipper AI Multicampaña — Arquitectura

**Estado:** Diseño técnico objetivo, sujeto a reconciliación con código existente  
**Versión:** 1.0  
**Fuente maestra:** SPEC/BLUEPRINT_V2.md

## 1. Principios

- Modularidad por dominio y responsabilidades claras.
- Reutilizar código existente cuando sea seguro y mantenible.
- No reescribir componentes sin auditoría y justificación.
- API desacoplada de procesamiento pesado.
- Persistencia de jobs, estados y evidencia.
- Derechos y cumplimiento como controles de flujo.
- Trazabilidad de campaña a clip, publicación e ingreso.
- Seguridad por defecto, validación de entrada y mínimos privilegios.
- Pruebas reproducibles antes de declarar terminado un módulo.

## 2. Vista lógica

    Web UI
      |
      v
    FastAPI / API Layer
      |-- Campaign Hub
      |-- Brief Analyzer + Rules Engine
      |-- Rights Registry + Ingestion
      |-- Compliance + Human Review
      |-- Publication Desk + Tracking
      |-- Economic Engine + Income Ledger
      |-- Cost Tracker + Audit
      |
      v
    PostgreSQL (production) / SQLite (local)
      |
    FastAPI encola jobs
      |
      v
    Redis broker --> Celery Workers
                         |-- Media Analysis
                         |-- Moment Selection
                         |-- AI adapters
                         |-- FFmpeg Clip Factory
                         |-- Compliance checks
                         |
                         v
                    Files / Media Storage

La UI no accede directamente a la base de datos ni ejecuta FFmpeg. Los workers no deben decidir permisos de negocio por su cuenta: verifican las condiciones de ejecución y consultan estados persistidos.

## 3. Capas

### UI
- Panel de campañas.
- Brief y reglas.
- Ingesta y derechos.
- Cola y progreso.
- Momentos y variantes.
- Revisión y cumplimiento.
- Preparación de publicación.
- Métricas, Ledger y costes.

### API/Application
- Endpoints versionados.
- Validación Pydantic.
- Autorización.
- Casos de uso y transacciones.
- Encolado de jobs.
- Respuestas de estado y errores consistentes.

### Domain
- Campaña y brief versionado.
- Regla de campaña.
- Activo audiovisual y derechos.
- Momento y clip.
- Compliance y revisión.
- Publicación y submission.
- Job.
- Ingreso y movimiento de Ledger.
- Coste y estimación económica.

### Infrastructure
- SQLAlchemy y migraciones.
- PostgreSQL/SQLite.
- Celery/Redis.
- FFmpeg/FFprobe.
- Almacenamiento de archivos.
- Proveedores de IA.
- Logs, métricas y backups.

## 4. Módulos y contratos

| Módulo | Responsabilidad | Entrada | Salida |
|---|---|---|---|
| Campaign Hub | Registro y estado de campañas | URL/datos/brief | Campaign + versión |
| Brief Analyzer | Extraer requisitos | Brief versionado | Reglas propuestas con evidencia textual |
| Rules Engine | Evaluar reglas deterministas | Clip + reglas | Resultado por regla |
| Rights Registry | Autorizar uso del material | Procedencia y evidencia | Estado y alcance de permiso |
| Ingestion | Registrar archivo seguro | Watch Folder file | Asset validado o cuarentena |
| Media Analysis | Analizar medios | Asset aprobado | Metadatos, transcripción y señales |
| Moment Selection | Seleccionar segmentos | Análisis + tema | Moment candidates puntuados |
| Clip Factory | Renderizar variantes | Momento + perfil | Clip files y metadata |
| Compliance | Verificar clip | Clip + reglas | Resultado y evidencia |
| Human Review | Decisión humana | Clip + resultados | Aprobación, corrección o rechazo |
| Jobs | Ejecutar procesos largos | Job request | Estado, progreso, logs y resultado |
| Publication Desk | Preparar y registrar publicación | Clip aprobado + URL | published_at, deadline, submission |
| Tracking | Registrar resultados | Métricas/evidencia | Snapshots de rendimiento |
| Economic Engine | Estimar resultados | Campaña + supuestos + histórico | Escenarios y métricas |
| Income Ledger | Registrar estados de ingreso | Evento de ingreso | Movimiento auditable |
| Cost Tracker | Medir gasto | Uso/servicio | Costes, límites y alertas |

Los contratos exactos de API y modelos de datos deben definirse en la fase de diseño y versionarse.

## 5. Modelo de flujo y estados

### Derechos
UNKNOWN → PENDING_REVIEW → APPROVED / REJECTED  
APPROVED puede pasar a REVOKED. Revocación debe bloquear trabajos futuros y activar revisión de usos existentes.

### Asset
DETECTED → VALIDATING → INGESTED_PENDING_RIGHTS → RIGHTS_REVIEW → APPROVED_FOR_CAMPAIGN → ANALYZING → ANALYZED  
Ramas de error: QUARANTINED, REJECTED, REVOKED.

### Clip
CREATED → RENDERING → RENDERED → COMPLIANCE_PENDING → PASS / PASS_WITH_REVIEW / FAIL → HUMAN_REVIEW → APPROVED / NEEDS_CHANGES / REJECTED.

### Publication
PREPARED → PUBLISHED_MANUALLY → SUBMISSION_PENDING → SUBMITTED → UNDER_REVIEW → APPROVED / REJECTED / EXPIRED.

Los estados finales y transiciones deben reflejar las reglas reales de cada plataforma/campaña. No asumir aprobación automática.

### Job
CREATED → QUEUED → RUNNING → COMPLETED  
Errores: FAILED_RETRYABLE → QUEUED o FAILED_FINAL.  
Cancelación: CANCEL_REQUESTED → CANCELLED.

## 6. Integridad y relaciones

Cada clip debe poder rastrearse hasta:
- Asset fuente.
- Evidencia de derechos.
- Campaña.
- Versión del brief y reglas.
- Job de análisis/render.
- Variante y perfil de render.
- Resultado de compliance.
- Decisión humana.
- Publicación/submission.
- Métricas.
- Movimiento de ingreso y costes.

Las relaciones, restricciones, índices y estrategia de migraciones se especificarán en el diseño de base de datos. Evitar borrados en cascada que destruyan evidencia financiera o de cumplimiento.

## 7. Jobs y almacenamiento

- FastAPI valida y crea un job persistido antes de encolarlo.
- Celery ejecuta análisis y render.
- Redis funciona como broker/cache operativo, no como única fuente del estado del job.
- Workers validan que asset y derechos siguen aprobados antes de comenzar.
- Los outputs se escriben en temporal y se promueven atómicamente tras validar.
- Reintentos son idempotentes.
- Logs incluyen job_id, asset_id, campaign_id y clip_id cuando corresponda.
- Archivos grandes no se envían dentro de payloads de Celery; se referencia su ubicación controlada.

## 8. Seguridad

- Validar MIME, extensión, tamaño, duración y rutas.
- Generar nombres internos; no confiar en nombres aportados.
- Prevenir path traversal y ejecución de archivos arbitrarios.
- Ejecutar FFmpeg con argumentos estructurados, no shell concatenado.
- Limitar CPU, memoria, tiempo y concurrencia.
- Autenticar y autorizar endpoints.
- Mantener secretos en variables de entorno/secret manager, nunca en Git.
- Redactar tokens y datos sensibles en logs.
- Registrar acciones administrativas y cambios de derechos/ingresos.
- Revisar licencias de dependencias y modelos.
- No mantener scraping de Instagram ni extracción de cookies/sesiones.

## 9. Observabilidad y operación

- Logs estructurados.
- Estado y duración de jobs.
- Errores por módulo y proveedor IA.
- Uso/coste por job y clip.
- Métricas de cola y worker.
- Health checks de API, DB, Redis y workers.
- Backups programados y restauración ensayada.
- Alertas por presupuesto, fallos repetidos y almacenamiento.
- Despliegue Docker reproducible en VPS.

## 10. Estrategia de migración

Antes de migrar:
1. Inventariar código y datos existentes.
2. Crear matriz de reutilización.
3. Añadir pruebas de caracterización a funciones valiosas.
4. Definir contratos y esquema nuevo.
5. Migrar en pasos pequeños.
6. Mantener la app anterior funcional durante la transición cuando sea posible.
7. Comparar outputs en casos de prueba.
8. Retirar código antiguo solo con evidencia y aprobación.

No se considera aprobada ninguna migración solo por compilar o generar archivos.

## 11. Decisiones pendientes que requieren ADR

- Esquema exacto de autenticación y roles.
- Estrategia y destino de almacenamiento audiovisual en VPS.
- Límites de archivos, duración y concurrencia.
- Retención y borrado.
- Proveedores IA iniciales y política de fallback.
- Versiones exactas de Python, FFmpeg, PostgreSQL, Redis y dependencias.
- CI/CD y estrategia de rollback.
- Método permitido para obtener métricas de cada plataforma.
- Política de revisión humana y umbrales de bloqueo.
- Esquema final de tablas e índices.

Cada ADR debe incluir contexto, opciones, decisión, justificación, consecuencias, estado y fecha.
