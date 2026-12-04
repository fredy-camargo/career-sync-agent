# Career Sync Agent

Plataforma local y segura para gestionar, traducir, auditar y sincronizar tu **Hoja de Vida maestra** (español e inglés), generar documentos Word optimizados para filtros **ATS**, visualizar tu perfil y auditorías desde una interfaz web **FastAPI** y operar flujos de trabajo por **Telegram** (texto y notas de voz).

---

## Arquitectura del proyecto

```text
CV_Fredy/
├── app.py                     # Servidor web FastAPI (solo 127.0.0.1:8010) + middleware de seguridad
├── telegram_bot.py            # Bot de Telegram Zero-Trust con autodescubrimiento y voz es-CO-SalomeNeural
├── orchestrator.py            # Orquestador principal de estado, traducción, DOCX y portales
├── harness.py                 # Utilidades seguras: BASE_DIR, load_env, SHA-256, sanitización Gemini y guardrails
├── models.py                  # Esquemas Pydantic (CVMaster, Contacto con GitHub, SyncRequest, etc.)
├── subagent_translator.py     # Traducción ES -> EN con Gemini + auditoría heurística/IA de perfil ATS
├── subagent_doc_generator.py  # Generación de CV .docx (ES/EN) con hipervínculos clicables
├── subagent_sync_linkedin.py  # Sincronización Playwright con LinkedIn (dry-run, diff y detección de CAPTCHA)
├── subagent_sync_portales.py  # Sincronización Playwright con Indeed y portales externos
├── security_scan.py           # Escáner automatizado de cumplimiento OWASP 2025
├── static/                    # Interfaz web Zero-Trust (HTML + CSS + JS sin innerHTML/eval)
├── config/                    # Plantillas de prompt, mapeo de portales y perfiles locales Playwright
├── data/                      # Plantillas de ejemplo (.example.json) y archivos maestros locales (ignorados en Git)
├── docs/                      # Salida local de documentos .docx (ignorados en Git)
└── tests/                     # Suite pytest con aislamiento total de cuota de API
```

---

## Instalación y configuración inicial

### 1. Requisitos previos
- **Python 3.11+** (recomendado 3.12).
- **Google Chrome / Chromium** para Playwright (si usarás sincronización con LinkedIn o Indeed).
- Clave de API de **Google Gemini** (opcional para traducción/auditoría con IA; las pruebas y la auditoría heurística funcionan sin clave).

### 2. Crear entorno virtual e instalar dependencias

En Windows PowerShell (desde la carpeta del proyecto):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
```

### 3. Configurar variables de entorno

Copia la plantilla `.env.example` a `.env` y completa únicamente los valores que necesites:

```powershell
Copy-Item .env.example .env
```

Variables principales en `.env`:

| Variable | Descripción |
| :--- | :--- |
| `GEMINI_API_KEY` | Clave de Google AI Studio para traducción y asistente IA. |
| `LINKEDIN_USERNAME` / `LINKEDIN_PASSWORD` | Credenciales opcionales de LinkedIn si no hay sesión persistente. |
| `INDEED_USERNAME` / `INDEED_PASSWORD` | Credenciales opcionales de Indeed. |
| `TELEGRAM_BOT_TOKEN` | Token emitido por `@BotFather` para el bot de Telegram. |
| `TELEGRAM_ALLOWED_USER_ID` | ID numérico único autorizado en Telegram (vacío en el primer arranque para autodescubrimiento). |
| `PLAYWRIGHT_HEADLESS` | `true` para ejecutar navegador en segundo plano, `false` para verlo en pantalla. |
| `PLAYWRIGHT_SLOW_MO` | Retardo en milisegundos entre acciones de Playwright (ej. `200`). |
| `AUTO_APPROVE` | Mantener en `false` para exigir confirmación humana antes de publicar cambios reales. |

> **Nota:** Si clonas el repositorio desde cero, copia `data/cv_master_es.example.json` hacia `data/cv_master_es.json` y personaliza tus datos antes de generar documentos.

---

## Interfaz Web Local (FastAPI)

### Iniciar el servidor manualmente

```powershell
.\.venv\Scripts\python.exe app.py
```

El servidor escucha **exclusivamente** en `http://127.0.0.1:8010` (nunca expuesto a `0.0.0.0`).

### Acceso directo en Windows

También puedes usar el lanzador de doble clic:
- **`iniciar_agente.bat`**: activa `.venv`, inicia FastAPI en `127.0.0.1:8010`, abre el navegador automáticamente y lanza `telegram_bot.py` si `TELEGRAM_BOT_TOKEN` está configurado.
- **`crear_acceso_directo.ps1`**: crea el acceso directo **`Career Sync Agent.lnk`** en el Escritorio de Windows.

### Secciones del Panel Web
1. **Panel General**: estado del proyecto, hashes SHA-256 de los CVs y acciones rápidas.
2. **Editor de CV (ES / EN)**: edición y validación estricta con esquema Pydantic `CVMaster`.
3. **Documentos Word**: vista de contacto (Email, LinkedIn, GitHub) y descarga segura de `.docx`.
4. **Portales (LinkedIn / Indeed)**: vista previa (`dry_run=true`) del *diff* propuesto antes de confirmar cambios reales (*Human-in-the-Loop*).
5. **Auditoría Profesional & Seguridad**: puntaje ATS, hallazgos de mejora y ejecución en vivo de `security_scan.py`.
6. **Telegram & Logs**: estado de configuración del bot, guía rápida y visor en vivo de logs enmascarados.

---

## Configuración de Telegram (BotFather + Autodescubrimiento Zero-Trust)

1. Abre Telegram y busca a **`@BotFather`** (verificado con insignia azul).
2. Envía el comando `/newbot` y sigue los pasos:
   - Elige un nombre visible (ej. `Career Sync Fredy`).
   - Elige un usuario terminado en `bot` (ej. `fredy_career_sync_bot`).
3. Copia el **HTTP API Token** generado por `@BotFather` y guárdalo en `.env` como:
   ```env
   TELEGRAM_BOT_TOKEN=tu_token_aqui
   TELEGRAM_ALLOWED_USER_ID=
   ```
4. Inicia el bot con `iniciar_telegram.bat` (o `.\.venv\Scripts\python.exe telegram_bot.py`).
5. **Modo Autodescubrimiento (primer mensaje):**
   - Escribe `/start` o cualquier mensaje a tu bot desde tu cuenta personal de Telegram.
   - Al no estar definido `TELEGRAM_ALLOWED_USER_ID`, el bot **no ejecutará ninguna acción**: responderá únicamente con tu ID numérico (ej. `123456789`).
6. Agrega ese ID en `.env`:
   ```env
   TELEGRAM_ALLOWED_USER_ID=123456789
   ```
7. Reinicia el bot. A partir de ese momento, cualquier otro usuario recibirá `Acceso denegado.` y el intento quedará registrado en `logs/execution.log`.

### Comandos disponibles en Telegram
- `/start`, `/help`: bienvenida y lista de comandos.
- `/status`: estado actual de los CVs y portales.
- `/translate`: ejecuta la traducción y optimización ATS (`ES -> EN`).
- `/generate`: regenera los documentos `.docx` en español e inglés.
- `/cv`: envía ambos archivos Word directamente al chat.
- `/audit`: muestra el puntaje ATS y recomendaciones clave.
- `/sync_linkedin`: ejecuta un *dry-run* de LinkedIn y solicita confirmación con botones inline (`Confirmar` / `Cancelar`).
- `/voz`: genera y envía una nota de voz neuronal (`edge-tts`, voz `es-CO-SalomeNeural`) con el resumen del estado del perfil.
- **Texto libre o nota de voz**: responde usando Gemini (si `GEMINI_API_KEY` está configurada), sanitizando la salida y eliminando archivos temporales de audio en `finally`.

---

## Controles de Seguridad OWASP 2025

El proyecto aplica defensa en profundidad por defecto:

- **Aislamiento de secretos y datos personales:** `.gitignore` y `.dockerignore` bloquean `.env`, credenciales, llaves (`*.pem`, `*.key`), bases de datos locales, audios temporales, sesiones Playwright (`config/user_data_*/`), `logs/`, `docs/*.docx`, `data/cv_master_*.json`, `data/memory/` y scripts temporales.
- **Superficie de red mínima:** FastAPI escucha únicamente en `127.0.0.1` con CORS restringido a origen local y cabeceras `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` y `Content-Security-Policy`.
- **Prevención de XSS en frontend:** la UI en `static/app.js` construye el DOM exclusivamente con `document.createElement`, `textContent` y `setAttribute` seguros (cero `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write` o `eval`).
- **Sanitización y Guardrails:**
  - `sanitize_gemini_text()` extrae únicamente texto legible y descarta metadatos internos (`extras`, `signature`, `thought_signature`).
  - `check_destructive_guardrail()` bloquea consultas comodín masivas (`*`, `all`, `in:anywhere`, `in:inbox`, `drop `, `delete *`).
  - Uso de `hashlib.sha256()` en lugar de `md5`, escrituras atómicas con `os.replace()` y manejo de archivos de voz con `tempfile` + `os.unlink()` garantizado en bloques `finally`.
- **Escáner de cumplimiento automatizado:**

```powershell
.\.venv\Scripts\python.exe security_scan.py
```

Retorna código de salida `0` si todos los controles pasan, o `1` si existe algún hallazgo.

---

## Pruebas automatizadas (`pytest`)

Todas las pruebas están diseñadas con **protección estricta de cuota**: `tests/conftest.py` incluye un *fixture* `autouse` que sobrescribe con `monkeypatch` `GOOGLE_API_KEY=""`, `GEMINI_API_KEY=""`, `TELEGRAM_BOT_TOKEN=""`, `LINKEDIN_USERNAME=""` y `LINKEDIN_PASSWORD=""`, y redirige archivos/rutas temporales hacia `tmp_path`.

Ejecutar la suite completa:

```powershell
.\.venv\Scripts\pytest.exe -v
```
