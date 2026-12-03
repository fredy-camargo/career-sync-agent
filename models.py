from pydantic import BaseModel, Field, EmailStr
from typing import List, Optional

class Contacto(BaseModel):
    email: EmailStr = Field(..., description="Correo electrónico de contacto")
    telefono: str = Field(..., description="Teléfono con prefijo internacional")
    ubicacion: str = Field(..., description="Ciudad y país de residencia (ej: Bogotá, Colombia)")
    linkedin: str = Field(..., description="Enlace o nombre de usuario del perfil de LinkedIn")
    github: Optional[str] = Field(None, description="URL o usuario del perfil de GitHub")

class ExperienciaLaboral(BaseModel):
    cargo: str = Field(..., description="Título del cargo desempeñado")
    empresa: str = Field(..., description="Nombre de la empresa u organización")
    ubicacion: str = Field(..., description="Ciudad y país del empleo")
    fecha_inicio: str = Field(..., description="Fecha de inicio en formato AAAA-MM")
    fecha_fin: str = Field(..., description="Fecha de finalización en formato AAAA-MM o 'presente'")
    logros: List[str] = Field(..., description="Lista de responsabilidades e hitos redactados usando STAR/ACE")

class Educacion(BaseModel):
    titulo: str = Field(..., description="Título académico obtenido")
    institucion: str = Field(..., description="Nombre de la universidad o institución educativa")
    ubicacion: str = Field(..., description="Ciudad y país de la institución")
    fecha_inicio: str = Field(..., description="Fecha de inicio en formato AAAA-MM")
    fecha_fin: str = Field(..., description="Fecha de finalización en formato AAAA-MM o 'presente'")
    detalles: Optional[List[str]] = Field(default=[], description="Detalles adicionales o áreas de enfoque")

class Skill(BaseModel):
    categoria: str = Field(..., description="Categoría de las habilidades (ej: Lenguajes, Herramientas, Blandas)")
    habilidades: List[str] = Field(..., description="Lista de habilidades bajo esta categoría")

class Idioma(BaseModel):
    nombre: str = Field(..., description="Nombre del idioma")
    nivel: str = Field(..., description="Nivel según escala MCER (A1, A2, B1, B2, C1, C2) o 'Nativo'")

class Certificacion(BaseModel):
    nombre: str = Field(..., description="Nombre del curso o certificación")
    emisor: str = Field(..., description="Institución emisora")
    fecha: str = Field(..., description="Fecha de expedición (ej: AAAA-MM)")

class CVMaster(BaseModel):
    nombre: str = Field(..., description="Nombre completo del profesional")
    titulo_profesional: str = Field(..., description="Título o rol profesional principal")
    resumen: str = Field(..., description="Resumen profesional optimizado")
    contacto: Contacto = Field(..., description="Información de contacto")
    experiencia: List[ExperienciaLaboral] = Field(..., description="Historial de experiencia laboral cronológica inversa")
    educacion: List[Educacion] = Field(..., description="Historial académico cronológica inversa")
    skills: List[Skill] = Field(..., description="Habilidades y aptitudes técnicas y blandas categorizadas")
    idiomas: List[Idioma] = Field(..., description="Idiomas manejados y sus niveles correspondientes")
    certificaciones: List[Certificacion] = Field(default=[], description="Certificaciones y cursos complementarios")

class AgentContext(BaseModel):
    objectives: str = Field(..., description="Objetivos actuales del agente")
    current_focus: str = Field(..., description="Foco actual de optimización o trabajo")
    optimizations_made: List[str] = Field(default=[], description="Optimizaciones y mejoras realizadas")
    pending_improvements: List[str] = Field(default=[], description="Mejoras o tareas pendientes detectadas")
    known_issues: List[str] = Field(default=[], description="Problemas conocidos o errores a mitigar")

class AgentMemory(BaseModel):
    agent_name: str = Field(..., description="Nombre del agente (ej: translator, linkedin_sync, etc.)")
    last_execution: Optional[str] = Field(None, description="Timestamp de la última ejecución en formato ISO")
    status: str = Field("pending", description="Último estado de ejecución (success, error, pending)")
    context: AgentContext = Field(..., description="Detalle del contexto y foco de trabajo")
    metadata: dict = Field(default={}, description="Metadatos adicionales de configuración o versión")

class OrchestratorMemory(BaseModel):
    project_name: str = Field("CV_Fredy", description="Nombre del proyecto de hoja de vida")
    last_sync_date: Optional[str] = Field(None, description="Fecha de la última sincronización general")
    overall_status: str = Field("pending", description="Estado global del proyecto")
    project_context: dict = Field(default={}, description="Resumen consolidado del proyecto y estados individuales")
    execution_history: List[dict] = Field(default=[], description="Historial de eventos de ejecución relevantes")


class SyncRequest(BaseModel):
    dry_run: bool = Field(True, description="Si es True, genera vista previa/diff sin modificar el portal")
    confirm: bool = Field(False, description="Confirmación explícita para aplicar cambios físicos en el portal")
    lang: str = Field("es", description="Idioma del CV a sincronizar ('es' o 'en')")


class GitHubSyncRequest(BaseModel):
    github_url: str = Field("https://github.com/fredy-camargo", description="URL del perfil de GitHub a vincular")
    dry_run: bool = Field(True, description="Si es True, simula sin modificar LinkedIn")
    confirm: bool = Field(False, description="Confirmación explícita para aplicar en LinkedIn")
    interactive: bool = Field(False, description="Modo interactivo por consola")


class AuditResult(BaseModel):
    lang: str = Field(..., description="Idioma auditado ('es' o 'en')")
    ats_score: int = Field(..., ge=0, le=100, description="Puntaje ATS heurístico de 0 a 100")
    metrics_count: int = Field(0, description="Cantidad de logros con métricas cuantificables")
    action_verbs_ratio: float = Field(0.0, description="Proporción de logros que inician con verbos de acción")
    has_github: bool = Field(False, description="Indica si el perfil incluye enlace de GitHub")
    has_linkedin: bool = Field(False, description="Indica si el perfil incluye enlace de LinkedIn")
    es_en_consistency: dict = Field(default_factory=dict, description="Comparación de consistencia estructural ES/EN")
    findings: List[str] = Field(default_factory=list, description="Hallazgos detectados en la auditoría")
    proposals: List[str] = Field(default_factory=list, description="Propuestas accionables de mejora")
    source: str = Field("local_heuristic", description="Fuente de la auditoría (local_heuristic o local_heuristic+gemini)")


class PortalSyncResult(BaseModel):
    portal: str = Field(..., description="Nombre del portal sincronizado")
    status: str = Field(..., description="Estado resultante (preview, synchronized, pending, captcha_required, error)")
    message: str = Field("", description="Detalle legible del resultado")
    dry_run: bool = Field(True, description="Indica si fue una ejecución en modo preview")
    diff: Optional[dict] = Field(None, description="Diferencias propuestas")
    changes_count: int = Field(0, description="Cantidad de cambios detectados")


