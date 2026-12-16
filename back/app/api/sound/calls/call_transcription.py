import asyncio
import logging
import time
from typing import Optional
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse
from app.dependencies.auth import get_current_user, get_current_user_or_api_key
from app.domain.entities.diarization import DiarizationResult, ProcessingTimings
from app.services.audio.calls.audio_cache_service import AudioCacheService
from app.services.audio.calls.diarization_service import DiarizationService
from app.services.audio.calls.diarization_refiner import DiarizationRefinerService
from app.services.audio.calls.speech_analytics_service import SpeechAnalyticsService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/sound/calls", tags=["call-transcription"])

# 100 MB para permitir llamadas completas
MAX_AUDIO_BYTES = 100 * 1024 * 1024


async def _read_audio(file: UploadFile) -> bytes:
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="El archivo de audio está vacío")
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(
            status_code=413,
            detail="El archivo de audio supera el límite permitido (100 MB)",
        )
    return data


@router.post("/audio/diarize", response_model=DiarizationResult)
@router.post("/calls/diarize", response_model=DiarizationResult)
async def diarize_call_enpoint(
    request: Request,
    file: UploadFile = File(..., description="Archivo de audio de la llamada (formato WAV o MP3)"),
    call_id: Optional[str] = Query(None, description="Identificador único de la llamada en inConcert"),
    agent_channel: int = Form(0, description="Canal del agente en audios estéreo (0=L, 1=R)"),
    current_user: dict = Depends(get_current_user_or_api_key),
):
    audio_bytes = await _read_audio(file)

    # Redis desde app.state
    redis_client = None
    cache_repo = getattr(request.app.state, "cache", None)
    if cache_repo and hasattr(cache_repo, "redis"):
        redis_client = cache_repo.redis

    # Instanciamos el servicio de caché
    cache_service = AudioCacheService(redis_client=redis_client)

    # NOTA: Descomentar para producción tras finalizar pruebas con este audio
    # cached_result = await cache_service.get_cached_diarization(audio_bytes)
    # if cached_result:
    #     if call_id and not cached_result.call_id:
    #         cached_result.call_id = call_id
    #     return cached_result

    # Procesar la diarización
    try:
        t_total_start = time.perf_counter()
        diarization_service = DiarizationService(agent_channel=agent_channel)

        t_diarize_start = time.perf_counter()
        result = await asyncio.to_thread(
            diarization_service.diarize_audio_bytes, audio_bytes, call_id
        )
        transcription_diarization_sec = round(time.perf_counter() - t_diarize_start, 2)

        llm_refinement_sec = 0.0
        # Si el audio fue mono, refinamos la atribución de hablantes con OlivIA (LLM)
        if result.turns:
            logger.info(" Llamando a OlivIA (qwen2.5:7b) para refinar interlocutores...")
            t_refine_start = time.perf_counter()
            refiner = DiarizationRefinerService()
            result.turns = await refiner.refine_turns(result.turns)
            llm_refinement_sec = round(time.perf_counter() - t_refine_start, 2)

            # Recalcular métricas de tiempo de habla y transcript con los turnos corregidos
            result.metrics = diarization_service._calculate_metrics(
                result.turns, result.metrics.total_duration_sec
            )
            result.raw_transcript = "\n".join(
                f"[{t.speaker.value.upper()}] ({t.start_time}s - {t.end_time}s): {t.text}"
                for t in result.turns
            )
            logger.info("✅ Refinamiento de turnos completado con éxito por OlivIA.")

        total_processing_sec = round(time.perf_counter() - t_total_start, 2)
        result.processing_timings = ProcessingTimings(
            transcription_diarization_sec=transcription_diarization_sec,
            llm_refinement_sec=llm_refinement_sec,
            total_processing_sec=total_processing_sec,
        )
        logger.info(
            "⏱️ [CallDiarization] call_id=%s | transcripción+diarización=%.2fs | refinamiento_llm=%.2fs | total=%.2fs",
            call_id or result.call_id,
            transcription_diarization_sec,
            llm_refinement_sec,
            total_processing_sec,
        )

        # Guardar en caché el resultado refinado
        await cache_service.save_cached_diarization(audio_bytes, result)

        # Generar automáticamente archivo .txt en disco y notificar a Speech Analytics
        effective_call_id = call_id or result.call_id or "CALL-PROCESSED"
        txt_path = SpeechAnalyticsService.save_transcript_file(result, effective_call_id)
        asyncio.create_task(
            SpeechAnalyticsService.push_to_speech_analytics(result, effective_call_id, txt_path)
        )

        return result

    except Exception as e:
        import traceback
        traceback.print_exc()
        logger.error(f"Error al procesar la diarización: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Error al procesar la diarización: {type(e).__name__}: {str(e)}",
        )


@router.get("/transcripts", summary="Listar archivos .txt de transcripciones guardadas")
async def list_saved_transcripts(current_user: dict = Depends(get_current_user)):
    folder = SpeechAnalyticsService.get_transcripts_dir()
    files = []
    for p in folder.glob("*.txt"):
        stat = p.stat()
        files.append({
            "filename": p.name,
            "size_bytes": stat.st_size,
            "modified_at": stat.st_mtime,
        })
    files.sort(key=lambda x: x["modified_at"], reverse=True)
    return {"count": len(files), "transcripts": files}


@router.get("/transcripts/{filename}", summary="Descargar transcripción .txt específica")
async def get_saved_transcript(filename: str, current_user: dict = Depends(get_current_user)):
    folder = SpeechAnalyticsService.get_transcripts_dir()
    file_path = folder / filename
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Archivo de transcripción no encontrado")
    return FileResponse(path=file_path, filename=filename, media_type="text/plain")


@router.post("/calls/{call_id}/push-speech-analytics", summary="Reenviar transcripción a Speech Analytics")
async def push_saved_transcript(call_id: str, current_user: dict = Depends(get_current_user_or_api_key)):
    folder = SpeechAnalyticsService.get_transcripts_dir()
    clean_id = "".join(c for c in call_id if c.isalnum() or c in ("-", "_")).strip()
    file_path = folder / f"{clean_id}.txt"
    if not file_path.exists():
        file_path = folder / call_id
    if not file_path.exists():
        raise HTTPException(status_code=404, detail=f"No se encontró el archivo .txt para {call_id}")

    from app.domain.entities.diarization import DiarizationMetrics
    content = file_path.read_text(encoding="utf-8")
    result = DiarizationResult(
        channel_mode="saved_transcript",
        turns=[],
        metrics=DiarizationMetrics(
            total_duration_sec=0,
            agent_talk_time_sec=0,
            customer_talk_time_sec=0,
            agent_talk_ratio=0,
            customer_talk_ratio=0,
            silence_time_sec=0,
        ),
        raw_transcript=content,
        call_id=clean_id,
    )
    success = await SpeechAnalyticsService.push_to_speech_analytics(result, clean_id, str(file_path))
    return {"success": success, "call_id": clean_id, "file_path": str(file_path)}

