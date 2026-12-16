import asyncio
import datetime
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
import httpx
import websockets

from app.core.config import get_settings
from app.domain.entities.diarization import (
    DiarizationMetrics,
    DiarizationResult,
    DiarizedTurn,
    SpeakerRole,
)

logger = logging.getLogger(__name__)

# Buffer en memoria para llamadas en vivo (call_id -> lista de turnos)
_live_call_sessions: Dict[str, Dict[str, Any]] = {}


class SpeechAnalyticsService:
    """
    Servicio para:
    1. Generar reportes estructurados .txt en disco (/app/transcripts/).
    2. Realizar push automático por HTTP POST (Webhook) y/o WebSocket a la app externa de Speech Analytics.
    3. Acumular y finalizar transcripciones de llamadas en vivo (inConcert / Copilot).
    """

    @classmethod
    def get_transcripts_dir(cls) -> Path:
        settings = get_settings()
        dir_path = getattr(settings, "transcripts_dir", "/app/transcripts")
        path = Path(dir_path)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @classmethod
    def record_live_turn(
        cls,
        call_id: str,
        speaker: str,
        text: str,
        start_time: float = 0.0,
        end_time: float = 0.0,
    ) -> None:
        """Registra un turno en tiempo real durante una llamada activa."""
        if not call_id or not text.strip():
            return

        normalized_role = (
            SpeakerRole.AGENT
            if speaker.lower() in ("agent", "agente", "asesor")
            else SpeakerRole.CUSTOMER
        )

        now = datetime.datetime.now(datetime.timezone.utc)
        if call_id not in _live_call_sessions:
            _live_call_sessions[call_id] = {
                "started_at": now,
                "turns": [],
            }

        _live_call_sessions[call_id]["turns"].append(
            DiarizedTurn(
                speaker=normalized_role,
                start_time=start_time,
                end_time=end_time,
                text=text.strip(),
            )
        )
        logger.debug(f"[SpeechAnalytics] Turno registrado para live call {call_id}: [{normalized_role.value}] {text[:40]}...")

    @classmethod
    def format_transcript_content(
        cls, result: DiarizationResult, call_id: str
    ) -> str:
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        m = result.metrics
        header = (
            "========================================================================\n"
            "REPORTE DE DIARIZACIÓN Y TRANSCRIPCIÓN - OLIVIA SPEECH ANALYTICS\n"
            f"Call ID:        {call_id}\n"
            f"Fecha Análisis: {now_str}\n"
            f"Modo Canal:     {result.channel_mode}\n"
            f"Duración Total: {m.total_duration_sec}s\n"
            f"Habla Agente:   {m.agent_talk_time_sec}s ({m.agent_talk_ratio}%)\n"
            f"Habla Cliente:  {m.customer_talk_time_sec}s ({m.customer_talk_ratio}%)\n"
            f"Silencio:       {m.silence_time_sec}s\n"
            "========================================================================\n\n"
            "--- DIÁLOGO DE LA CONVERSACIÓN ---\n\n"
        )

        turns_text = (
            result.raw_transcript
            if result.raw_transcript
            else "\n".join(
                f"[{t.speaker.value.upper()}] ({t.start_time}s - {t.end_time}s): {t.text}"
                for t in result.turns
            )
        )

        return header + turns_text + "\n"

    @classmethod
    def save_transcript_file(
        cls, result: DiarizationResult, call_id: str
    ) -> str:
        """Guarda la transcripción estructurada en formato .txt en disco."""
        try:
            folder = cls.get_transcripts_dir()
            safe_call_id = "".join(c for c in call_id if c.isalnum() or c in ("-", "_")).strip()
            if not safe_call_id:
                safe_call_id = f"CALL-{int(datetime.datetime.now().timestamp())}"

            file_path = folder / f"{safe_call_id}.txt"
            content = cls.format_transcript_content(result, safe_call_id)

            file_path.write_text(content, encoding="utf-8")
            logger.info(f"✓ Transcripción guardada exitosamente en disco: {file_path}")
            return str(file_path)
        except Exception as e:
            logger.error(f"Error guardando archivo de transcripción en disco: {e}", exc_info=True)
            return ""

    @classmethod
    async def push_to_speech_analytics(
        cls, result: DiarizationResult, call_id: str, file_path: str = ""
    ) -> bool:
        """
        Envía automáticamente el resultado a Speech Analytics mediante:
        1. HTTP POST (Webhook)
        2. WebSocket (si está configurado speech_analytics_ws_url)
        """
        settings = get_settings()
        webhook_url = getattr(settings, "speech_analytics_webhook_url", "") or os.getenv(
            "SPEECH_ANALYTICS_WEBHOOK_URL", ""
        )
        ws_url = getattr(settings, "speech_analytics_ws_url", "") or os.getenv(
            "SPEECH_ANALYTICS_WS_URL", ""
        )

        if not webhook_url and not ws_url:
            logger.debug("[SpeechAnalytics] No hay SPEECH_ANALYTICS_WEBHOOK_URL ni WS configurada; push omitido.")
            return False

        account_id = getattr(settings, "speech_analytics_account_id", "") or os.getenv("SPEECH_ANALYTICS_ACCOUNT_ID", "")
        api_key = getattr(settings, "speech_analytics_api_key", "") or os.getenv("SPEECH_ANALYTICS_API_KEY", "")

        payload = {
            "type": "CALL_TRANSCRIPTION_COMPLETED",
            "call_id": call_id,
            "filename": call_id if call_id.endswith((".wav", ".mp3")) else f"{call_id}.wav",
            "account_id": account_id or None,
            "channel_mode": result.channel_mode,
            "metrics": result.metrics.model_dump(mode="json"),
            "turns": [t.model_dump(mode="json") for t in result.turns],
            "raw_transcript": result.raw_transcript,
            "txt_file_path": file_path,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }

        success = True

        # 1. Push vía HTTP POST
        if webhook_url:
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
                headers["X-API-Key"] = api_key

            try:
                logger.info(f"[SpeechAnalytics] Enviando transcripción de {call_id} a {webhook_url}...")
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.post(webhook_url, json=payload, headers=headers)
                    if resp.status_code in (200, 201, 202, 204):
                        logger.info(f"✓ Push HTTP exitoso a Speech Analytics para call_id={call_id}")
                    else:
                        logger.warning(
                            f"[SpeechAnalytics] Webhook respondió con código {resp.status_code}: {resp.text[:200]}"
                        )
                        success = False
            except Exception as e:
                logger.warning(f"[SpeechAnalytics] Falló push HTTP a Speech Analytics ({e})")
                success = False

        # 2. Push vía WebSocket
        if ws_url:
            try:
                ws_ok = await cls._push_websocket(ws_url, payload)
                if not ws_ok:
                    success = False
            except Exception as e:
                logger.warning(f"[SpeechAnalytics] Falló push WebSocket a Speech Analytics ({e})")
                success = False

        return success

    @classmethod
    async def _push_websocket(cls, ws_url: str, payload: dict) -> bool:
        """Emite el payload por WebSocket hacia la app externa de Speech Analytics."""
        try:
            logger.info(f"[SpeechAnalytics] Conectando a WS Speech Analytics: {ws_url}...")
            async with websockets.connect(ws_url, close_timeout=5.0) as ws:
                await ws.send(json.dumps(payload))
                logger.info(f"✓ Push WebSocket transmitido con éxito para call_id={payload.get('call_id')}")
                return True
        except Exception as e:
            logger.warning(f"[SpeechAnalytics] Error enviando por WebSocket ({ws_url}): {e}")
            return False

    @classmethod
    async def finalize_live_call(cls, call_id: str) -> Optional[DiarizationResult]:
        """
        Finaliza una llamada en vivo de inConcert:
        1. Compila los turnos acumulados.
        2. Calcula métricas de duración y ratio agente/cliente.
        3. Guarda el archivo .txt en disco.
        4. Realiza el push a Speech Analytics.
        """
        session = _live_call_sessions.pop(call_id, None)
        if not session or not session.get("turns"):
            logger.info(f"[SpeechAnalytics] Finalize live call {call_id}: sin turnos registrados.")
            return None

        turns: List[DiarizedTurn] = session["turns"]
        started_at: datetime.datetime = session["started_at"]
        ended_at = datetime.datetime.now(datetime.timezone.utc)
        total_duration = max(1.0, (ended_at - started_at).total_seconds())

        agent_words = sum(len(t.text.split()) for t in turns if t.speaker == SpeakerRole.AGENT)
        customer_words = sum(len(t.text.split()) for t in turns if t.speaker == SpeakerRole.CUSTOMER)
        total_words = max(1, agent_words + customer_words)

        agent_ratio = round((agent_words / total_words) * 100, 1)
        customer_ratio = round((customer_words / total_words) * 100, 1)

        metrics = DiarizationMetrics(
            total_duration_sec=round(total_duration, 2),
            agent_talk_time_sec=round(total_duration * (agent_ratio / 100), 2),
            customer_talk_time_sec=round(total_duration * (customer_ratio / 100), 2),
            agent_talk_ratio=agent_ratio,
            customer_talk_ratio=customer_ratio,
            silence_time_sec=0.0,
        )

        raw_transcript = "\n".join(
            f"[{t.speaker.value.upper()}]: {t.text}" for t in turns
        )

        result = DiarizationResult(
            channel_mode="live_inconcert",
            turns=turns,
            metrics=metrics,
            raw_transcript=raw_transcript,
            call_id=call_id,
        )

        # Generar .txt en disco
        txt_path = cls.save_transcript_file(result, call_id)

        # Push a Speech Analytics
        await cls.push_to_speech_analytics(result, call_id, txt_path)

        logger.info(f"✓ Live call {call_id} finalizada, exportada a {txt_path} y enviada a Speech Analytics.")
        return result
