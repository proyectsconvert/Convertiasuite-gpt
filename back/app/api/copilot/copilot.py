import logging
import time
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
import json
from app.api.copilot.copilot_ws import copilot_ws_manager
from app.domain.services.engine import calculate_risk_delta
from app.domain.services.suggestion_engine import SuggestionEngine
from app.infra.clients.ollama_client import OllamaClient
from app.services.audio.calls.speech_analytics_service import SpeechAnalyticsService

logger = logging.getLogger("olivia.api.copilot")

router = APIRouter(
    prefix="/v1/copilot",
    tags=["copilot"],
)

# Instancia singleton del motor de sugerencias con cliente LLM
_engine: Optional[SuggestionEngine] = None


def _get_engine() -> SuggestionEngine:
    global _engine
    if _engine is None:
        try:
            ollama_client = OllamaClient()
        except Exception as e:
            logger.warning("No se pudo inicializar OllamaClient para copiloto, usando modo determinístico: %s", e)
            ollama_client = None
        _engine = SuggestionEngine(ollama_client=ollama_client)
    return _engine


class CopilotTurnRequest(BaseModel):
    text: str = Field(..., description="Texto reconocido de la frase dicha por el cliente o agente.")
    call_id: str = Field(..., description="Identificador único de la llamada en curso (inConcert interactionId).")
    campaign_id: str = Field("default", description="ID de la campaña activa para cargar protocolos y skills.")
    text_window: Optional[List[str]] = Field(None, description="Últimas frases de contexto de la llamada.")
    speaker: str = Field("client", description="Emisor de la frase ('client' o 'agent').")
    accumulated_risk: int = Field(0, description="Puntaje de riesgo acumulado en la llamada.")
    accumulated_interest: int = Field(0, description="Puntaje de interés acumulado en la llamada.")


class CopilotSuggestionData(BaseModel):
    call_id: str
    campaign_id: str
    trigger_type: str
    primary_signal: str
    protocol_applied: str
    recommended_action: str
    suggested_phrase: str
    confidence: float
    model_used: str
    latency_ms: float
    evidence: str


class CopilotTurnResponse(BaseModel):
    has_suggestion: bool
    suggestion: Optional[CopilotSuggestionData] = None
    accumulated_risk: int = 0
    accumulated_interest: int = 0
    status: str = "ok"


@router.get("/health")
async def copilot_health():
    engine = _get_engine()
    return {
        "status": "healthy",
        "module": "copilot_suggestion_engine",
        "deterministic_engine": True,
        "llm_enrichment_enabled": engine.ollama_client is not None,
    }


@router.post("/suggest", response_model=CopilotTurnResponse)
async def evaluate_copilot_turn(req: CopilotTurnRequest):
    """Evalúa un turno de llamada en tiempo real y devuelve sugerencia si se dispara alguna señal."""
    t0 = time.perf_counter()
    window = req.text_window or [req.text]

    # Registrar el turno en el buffer de la llamada activa para exportación
    SpeechAnalyticsService.record_live_turn(
        call_id=req.call_id,
        speaker=req.speaker,
        text=req.text,
    )

    try:
        risk_delta, interest_delta = calculate_risk_delta([req.text])
        updated_risk = req.accumulated_risk + risk_delta
        updated_interest = req.accumulated_interest + interest_delta

        engine = _get_engine()
        event = await engine.evaluate_turn(
            text=req.text,
            text_window=window,
            call_id=req.call_id,
            campaign_id=req.campaign_id,
            accumulated_risk=updated_risk,
            accumulated_interest=updated_interest,
        )

        latency_ms = (time.perf_counter() - t0) * 1000.0

        if not event or not event.get("payload"):
            return CopilotTurnResponse(
                has_suggestion=False,
                suggestion=None,
                accumulated_risk=updated_risk,
                accumulated_interest=updated_interest,
            )

        payload = event["payload"]
        suggestion_data = CopilotSuggestionData(
            call_id=payload.get("call_id", req.call_id),
            campaign_id=payload.get("campaign_id", req.campaign_id),
            trigger_type=payload.get("trigger_type", "rule"),
            primary_signal=payload.get("primary_signal", "unknown"),
            protocol_applied=payload.get("protocol_applied", "Protocolo Estándar"),
            recommended_action=payload.get("recommended_action", ""),
            suggested_phrase=payload.get("suggested_phrase", ""),
            confidence=float(payload.get("confidence", 0.9)),
            model_used=payload.get("model_used", "deterministic"),
            latency_ms=round(payload.get("latency_ms", latency_ms), 2),
            evidence=payload.get("evidence", req.text),
        )

        return CopilotTurnResponse(
            has_suggestion=True,
            suggestion=suggestion_data,
            accumulated_risk=updated_risk,
            accumulated_interest=updated_interest,
        )

    except Exception as e:
        logger.error(f"Error evaluando turno de copiloto: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error en motor de sugerencias: {str(e)}")



@router.websocket("/ws")
async def copilot_websocket_endpoint(websocket: WebSocket):
    await copilot_ws_manager.connect(websocket)
    try:
        while True:
            raw_text = await websocket.receive_text()
            try:
                msg = json.loads(raw_text)
                if msg.get("type") == "ping":
                    await websocket.send_json({"type": "pong"})
            except Exception:
                pass
    except WebSocketDisconnect:
        copilot_ws_manager.disconnect(websocket)
    except Exception as e:
        logger.warning(f"[WebSocket Copilot] Desconexión o error: {e}")
        copilot_ws_manager.disconnect(websocket)


@router.post("/calls/{call_id}/end")
async def end_copilot_call(call_id: str):
    result = await SpeechAnalyticsService.finalize_live_call(call_id)
    return {
        "status": "call_ended",
        "call_id": call_id,
        "pushed_to_speech_analytics": result is not None,
        "turns_count": len(result.turns) if result else 0,
    }


