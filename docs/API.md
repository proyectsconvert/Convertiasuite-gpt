# Documentación de la API e Integraciones de OlivIA

Esta guía documenta los endpoints públicos, de copiloto en tiempo real, webhooks y transcripción/diarización de llamadas implementados en el backend FastAPI de OlivIA.

La especificación interactiva OpenAPI/Swagger también está disponible en `/docs` (y `/openapi.json`) cuando el backend está en ejecución.

---

## 1. Autenticación

Según el endpoint, OlivIA utiliza uno de tres mecanismos:

1. **API Key B2B (`X-API-Key`):**
   * Requerida para integraciones externas (`/v1/external/*`).
   * Se genera desde el panel Admin (`/app/api-keys`) o `POST /admin/api-keys`.
   * Formato: `sk_live_...` (solo se muestra una vez al crearse).
2. **JWT de usuario (`Authorization: Bearer <access_token>`):**
   * Obtenido al iniciar sesión en `/auth/*`.
3. **JWT o API Key (`get_current_user_or_api_key`):**
   * Aceptado por los endpoints de diarización y reenvío a Speech Analytics (`/sound/calls/*`).
   * Admite JWT de usuario, una API key activa en `api_keys`, o `SUPABASE_SERVICE_KEY` (identificada internamente como `SpeechAnalytics`).

---

## 2. API Externa B2B (`/v1/external`)

Router: `back/app/api/external/external.py` — requiere header `X-API-Key`.

### `POST /v1/external/chat`
Procesa un mensaje de un usuario final externo de forma síncrona (consume el stream completo del LLM y devuelve la respuesta final), manteniendo continuidad de conversación por `(tenant_id, end_user_id)` y registrando métricas de auditoría (`duration_ms`).

**Headers:**
```http
Content-Type: application/json
X-API-Key: sk_live_tu_clave
```

**Request Body (`ExternalChatRequest`):**
| Campo | Tipo | Requerido | Descripción |
|---|---|---|---|
| `end_user_id` | `string` | Sí | Identificador único del usuario final en tu sistema (ej. teléfono o ID). |
| `message` | `string` | Sí | Mensaje de texto enviado por el usuario. |
| `session_id` | `string \| null` | No | UUID de sesión previa para continuar el hilo. Si se omite, crea uno nuevo. |
| `campaign_id` | `string \| null` | No | UUID interno de campaña autorizada en Olivia. |
| `campaign_name` | `string \| null` | No | Nombre exacto de una campaña autorizada tal como aparece en Olivia. Útil cuando otra app usa un ID distinto. No se puede enviar junto con `campaign_id`. |
| `use_external_rag` | `boolean \| null` | No | Permite habilitar o deshabilitar la consulta al RAG externo configurado. |

Las campañas deben estar asignadas explícitamente a la API Key desde el panel
Admin. `campaign_name` compara el nombre de Olivia ignorando mayúsculas y
espacios al inicio/final o repetidos. La búsqueda se limita a las campañas
autorizadas para esa API Key; una coincidencia ambigua devuelve `409` y una
campaña no autorizada no se resuelve. El endpoint no acepta
`department_id`; el alcance departamental no puede ser elegido por el cliente.
Las API Keys existentes quedan sin campañas autorizadas después de aplicar la
migración. Para conceder acceso a una campaña a una key existente, crea una
nueva key seleccionando los permisos y usando el mismo `tenant_id`, y luego
revoca la anterior. El panel muestra el `tenant_id` para poder conservarlo.
La migración asigna un tenant nuevo a cada key existente; por ello, sus
conversaciones previas no se continuarán con los `session_id` antiguos.

Antes de desplegar esta versión, ejecutar
`back/migrations/20261217_api_key_rag_grants.sql` en Supabase.

**Ejemplo Request:**
```bash
curl -X POST "http://localhost:8000/v1/external/chat" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: sk_live_tu_clave" \
  -d '{
    "end_user_id": "cliente_54321",
    "message": "Hola, ¿pueden darme información sobre mis planes?",
    "campaign_name": "Tigo"
  }'
```

**Response `200 OK` (`ExternalChatResponse`):**
```json
{
  "status": "success",
  "session_id": "c7b9f8d2-1234-4a5b-9cde-112233445566",
  "response": "Con gusto te comparto la información de los planes vigentes...",
  "timestamp": "2026-12-07T18:00:00.123456+00:00"
}
```

**Errores comunes:**
* `401 Unauthorized` / `403 Forbidden`: `X-API-Key` ausente, inválida o revocada.
* `500 Internal Server Error`: Error procesando la solicitud (queda registrado en `api_request_logs` con `error_detail` y `duration_ms`).

---

## 3. Copiloto en Tiempo Real (`/v1/copilot`)

Router: `back/app/api/copilot/copilot.py`

### `GET /v1/copilot/health`
Verifica disponibilidad del motor de sugerencias.
```json
{
  "status": "healthy",
  "module": "copilot_suggestion_engine",
  "deterministic_engine": true,
  "llm_enrichment_enabled": true
}
```

### `POST /v1/copilot/suggest`
Evalúa un turno de conversación en vivo (`SuggestionEngine`), registra el turno en memoria para Speech Analytics (`SpeechAnalyticsService.record_live_turn`) y devuelve una tarjeta de recomendación si se activa alguna señal.

**Request Body (`CopilotTurnRequest`):**
| Campo | Tipo | Default | Descripción |
|---|---|---|---|
| `text` | `string` | *(req)* | Frase transcrita. |
| `call_id` | `string` | *(req)* | ID de la llamada en curso. |
| `campaign_id` | `string` | `"default"` | Campaña activa para cargar protocolos/skills. |
| `text_window` | `string[] \| null` | `null` | Ventana con últimas frases de contexto. |
| `speaker` | `string` | `"client"` | Emisor (`"client"` o `"agent"`). |
| `accumulated_risk` | `int` | `0` | Riesgo acumulado. |
| `accumulated_interest` | `int` | `0` | Interés acumulado. |

**Response `200 OK` (`CopilotTurnResponse`):**
```json
{
  "has_suggestion": true,
  "suggestion": {
    "call_id": "inc-12345",
    "campaign_id": "ventas",
    "trigger_type": "objection",
    "primary_signal": "price_objection",
    "protocol_applied": "Protocolo de Valor y Objeción de Precio",
    "recommended_action": "Validar presupuesto y destacar retorno/beneficios",
    "suggested_phrase": "Entiendo su punto sobre el precio...",
    "confidence": 0.92,
    "model_used": "deterministic_rule_engine",
    "latency_ms": 12.45,
    "evidence": "el precio me parece muy caro"
  },
  "accumulated_risk": 0,
  "accumulated_interest": 0,
  "status": "ok"
}
```

### `POST /v1/copilot/calls/{call_id}/end`
Compila los turnos acumulados de una llamada en vivo, guarda el `.txt` en disco (`transcripts_dir`) y ejecuta `push_to_speech_analytics`.

### `WS /v1/copilot/ws`
WebSocket al que se conecta el widget de agente (`useInConcert.ts`) para recibir eventos en tiempo real (`CALL_STARTED`, `CALL_ENDED`, `MESSAGE_RECEIVED`, `INTERACTION_UPDATE`, `AGENT_SESSION`, `SUGGESTION`, `TRANSCRIPT`). Soporta keep-alive `{"type": "ping"}` → `{"type": "pong"}`.

---

## 4. Webhooks de inConcert (`/v1/webhooks`)

Router: `back/app/api/external/webhook.py`

### `POST /v1/webhooks/inconcert` (y `/v1/webhooks/inconcert/{token}`)
Recibe notificaciones de eventos de inConcert, los traduce a eventos del WebSocket de copiloto y alimenta el buffer de transcripción en vivo.

**Autenticación aceptada (cualquiera de estas):**
* `Authorization: Bearer <TOKEN>`
* `X-API-Key: <TOKEN>`
* `X-Webhook-Token: <TOKEN>`
* Parámetro de ruta `{token}` o query `?token=<TOKEN>`

El token se valida contra `INCONCERT_WEBHOOK_TOKEN` o contra la tabla `api_keys` (`is_active = true`).

**Endpoints de inspección:**
* `GET /v1/webhooks/inconcert` — Verifica autenticación y disponibilidad.
* `GET /v1/webhooks/inconcert/latest` — Último payload recibido en memoria.
* `GET /v1/webhooks/inconcert/history` — Últimos 20 payloads recibidos en memoria.

---

## 5. Transcripción, Diarización y Speech Analytics (`/sound/calls`)

Router: `back/app/api/sound/calls/call_transcription.py` — requiere `Authorization: Bearer <JWT>` o `X-API-Key`.

### `POST /sound/calls/audio/diarize` (alias: `POST /sound/calls/calls/diarize`)
Recibe un audio (`multipart/form-data`, máximo **100 MB**), transcribe en español (`Faster-Whisper` con fallback a `Vosk`), separa/refina turnos (`agent` / `customer` / `unknown`), calcula métricas de habla, guarda el reporte `.txt` en disco y dispara el push asíncrono a Speech Analytics (`SPEECH_ANALYTICS_WEBHOOK_URL` / `SPEECH_ANALYTICS_WS_URL`).

**Parámetros:**
* `file` *(form-data, requerido)*: Archivo WAV/MP3/OGG/M4A.
* `call_id` *(query, opcional)*: Identificador de la llamada.
* `agent_channel` *(form-data, default `0`)*: Canal del agente en audios estéreo (`0 = L`, `1 = R`).

**Response `200 OK` (`DiarizationResult`):**
```json
{
  "call_id": "CALL-OLIVIA_TEST001",
  "channel_mode": "mono_clustering",
  "turns": [
    {
      "speaker": "agent",
      "start_time": 1.79,
      "end_time": 5.37,
      "text": "Hola, muy buenas tardes...",
      "words": []
    }
  ],
  "metrics": {
    "total_duration_sec": 46.23,
    "agent_talk_time_sec": 28.76,
    "customer_talk_time_sec": 9.28,
    "agent_talk_ratio": 62.21,
    "customer_talk_ratio": 20.07,
    "silence_time_sec": 8.19
  },
  "raw_transcript": "[AGENT] (1.79s - 5.37s): Hola, muy buenas tardes..."
}
```

### `GET /sound/calls/transcripts`
Lista los archivos `.txt` generados en `transcripts_dir` ordenados del más reciente al más antiguo.

### `GET /sound/calls/transcripts/{filename}`
Descarga el contenido `text/plain` de un archivo `.txt` guardado.

### `POST /sound/calls/calls/{call_id}/push-speech-analytics`
Reenvía manualmente una transcripción `.txt` ya guardada hacia el webhook/WebSocket de Speech Analytics.

---

## 6. Push Saliente a Speech Analytics (`olivia-webhook`)

Cuando finaliza una diarización o una llamada en vivo, `SpeechAnalyticsService.push_to_speech_analytics` envía un `POST` JSON a `SPEECH_ANALYTICS_WEBHOOK_URL`:

**Headers enviados:**
```http
Content-Type: application/json
Authorization: Bearer <SPEECH_ANALYTICS_API_KEY>
X-API-Key: <SPEECH_ANALYTICS_API_KEY>
```

**Payload JSON:**
```json
{
  "type": "CALL_TRANSCRIPTION_COMPLETED",
  "call_id": "CALL-OLIVIA_TEST001",
  "filename": "CALL-OLIVIA_TEST001.wav",
  "account_id": "<SPEECH_ANALYTICS_ACCOUNT_ID>",
  "channel_mode": "mono_clustering",
  "metrics": {
    "total_duration_sec": 46.23,
    "agent_talk_time_sec": 28.76,
    "customer_talk_time_sec": 9.28,
    "agent_talk_ratio": 62.21,
    "customer_talk_ratio": 20.07,
    "silence_time_sec": 8.19
  },
  "turns": [
    {
      "speaker": "agent",
      "start_time": 1.79,
      "end_time": 5.37,
      "text": "Hola, muy buenas tardes...",
      "words": []
    }
  ],
  "raw_transcript": "...",
  "txt_file_path": "/app/transcripts/CALL-OLIVIA_TEST001.txt",
  "timestamp": "2026-12-07T17:17:12+00:00"
}
```

---

## 7. Auditoría y Métricas de Tardanza (Latencia)

* **Middleware HTTP (`back/app/main.py`):** Registra en logs cada petición con formato `METHOD /ruta status=XXX duration=X.XXXs`.
* **Copiloto (`POST /v1/copilot/suggest`):** Retorna `suggestion.latency_ms` (en milisegundos).
* **API Externa (`GET /admin/api-keys/{key_id}/logs`):** Requiere rol Admin. Retorna estadísticas agregadas (`total_requests`, `errors`, `success_rate`, `avg_duration_ms`) y el historial paginado de `api_request_logs` con `duration_ms` por petición.
