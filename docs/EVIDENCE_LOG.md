# Clipper AI Multicampaña — Evidence Log

Este registro demuestra qué se inspeccionó, implementó y probó. No sustituye los informes ni los tests; enlaza la evidencia disponible.

## Reglas

- No registrar una prueba como PASS si no se ejecutó.
- Distinguir inspección estática, prueba automatizada, prueba manual y validación en producción.
- Registrar commit o versión exacta.
- Anotar limitaciones, entorno y datos de prueba.
- No incluir secretos, cookies, tokens ni datos privados.
- Una implementación sin evidencia queda como NOT_VERIFIED.

## Estado inicial de documentación

| Fecha | Artefacto | Acción | Resultado | Evidencia |
|---|---|---|---|---|
| 2026-12-09 | SPEC/BLUEPRINT_V2.md | Crear documento maestro de alcance V2.0 | Documento creado; implementación no verificada | Commit GitHub de creación |
| 2026-12-09 | docs/architecture/ARCHITECTURE.md | Crear arquitectura objetivo | Documento creado; código aún debe reconciliarse | Commit GitHub de creación |
| 2026-12-09 | docs/IMPLEMENTATION_CHECKLIST.md | Crear checklist y gates | Documento creado; tareas de software no se declaran completadas | Commit GitHub de creación |
| 2026-12-09 | docs/EVIDENCE_LOG.md | Crear registro de evidencia | Plantilla inicial; no contiene resultados de pruebas de producto | Commit GitHub de creación |
| 2026-12-10 | SPEC/GUIA_MAESTRA_CONSTRUCCION_V2.md | Integrar Guía Maestra de construcción V2.0 | Documento rector de secuencia, gates, evidencia y gobernanza creado; no implica implementación de software ni tests PASS | Commit GitHub de integración; confirmar SHA/URL tras commit |

## Auditoría del repositorio

| Fecha | Rama/commit | Alcance inspeccionado | Método | Resultado | Limitaciones | Referencia |
|---|---|---|---|---|---|---|
| PENDIENTE | PENDIENTE | Código y estructura completa | Inspección GitHub/Claude | NOT_VERIFIED | Registrar commit y archivos revisados | PENDIENTE |

## Pruebas

| ID | Requisito | Tipo | Entorno/commit | Pasos o suite | Resultado | Evidencia | Fecha |
|---|---|---|---|---|---|---|---|
| T-000 | Documentación y estructura | Revisión de repositorio | PENDIENTE | Confirmar rutas y contenido en GitHub | NOT_VERIFIED | PENDIENTE | PENDIENTE |
| T-001 | Rights Registry bloquea material no aprobado | Integración | PENDIENTE | Iniciar pipeline con rights_status distinto de APPROVED | NOT_VERIFIED | PENDIENTE | PENDIENTE |
| T-002 | Deadline CR desde published_at | Unit/integration | PENDIENTE | Comparar deadline con timestamp de publicación registrada | NOT_VERIFIED | PENDIENTE | PENDIENTE |
| T-003 | Ledger separa estimado y efectivo | Unit/integration | PENDIENTE | Verificar transiciones y totales por estado | NOT_VERIFIED | PENDIENTE | PENDIENTE |
| T-004 | Idempotencia de jobs e ingresos | Integration | PENDIENTE | Repetir job/evento y verificar ausencia de duplicados | NOT_VERIFIED | PENDIENTE | PENDIENTE |
| T-005 | Cumplimiento de reglas de campaña | Unit/integration | PENDIENTE | Casos PASS, REVIEW y FAIL con evidencia | NOT_VERIFIED | PENDIENTE | PENDIENTE |

## Incidentes y riesgos

| ID | Fecha | Descripción | Severidad | Mitigación | Estado | Evidencia |
|---|---|---|---|---|---|---|
| R-001 | 2026-12-09 | La matriz de reutilización de la aplicación anterior aún no está contrastada con el código actual del repositorio | Alta | Inspección de repo, rutas reales y commit antes de migrar | ABIERTO | Auditoría pendiente |
| R-002 | 2026-12-09 | No se deben declarar capacidades de scraping/descarga o publicación social automatizada en V1.0 | Alta | Mantener alcance y validar dependencias/código legado | CONTROLADO POR ALCANCE | Blueprint V2.0 |

## Plantilla para nuevas entradas

### Implementación
- Fecha:
- Requisito:
- Módulo:
- Rama/commit:
- Archivos:
- Resumen:
- Reutilización aplicada:
- Decisiones:
- Pruebas ejecutadas:
- Resultado:
- Limitaciones:
- Riesgos:
- Evidencia/links:
- Estado: PASS / FAIL / NOT_VERIFIED

### Prueba
- ID:
- Requisito:
- Tipo:
- Entorno y commit:
- Datos de prueba:
- Pasos/suite:
- Resultado esperado:
- Resultado observado:
- Log o evidencia:
- Incidencias:
- Estado: PASS / FAIL / BLOCKED

### Decisión técnica
- ADR:
- Contexto:
- Opciones:
- Decisión aprobada:
- Justificación:
- Impacto:
- Responsable/aprobación:
- Fecha:
