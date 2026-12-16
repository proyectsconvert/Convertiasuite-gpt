import io
import json
import logging
import os
import subprocess
import tempfile
import wave
from typing import List
from vosk import KaldiRecognizer

from app.domain.entities.diarization import WordTimestamp
from app.infra.clients.vosk_client import VoskModelManager
from app.infra.clients.whisper_client import WhisperModelManager

logger = logging.getLogger(__name__)


def _transcribe_words_with_whisper(wav_path: str) -> List[WordTimestamp]:
    whisper_model = WhisperModelManager.get_model()
    if whisper_model is None:
        return []

    logger.info(f"[Whisper] Transcribiendo '{wav_path}' con faster-whisper en español...")
    segments, _ = whisper_model.transcribe(
        wav_path,
        language="es",
        word_timestamps=True,
        beam_size=5,
        vad_filter=True,
        vad_parameters=dict(min_silence_duration_ms=400),
    )

    words: List[WordTimestamp] = []
    for segment in segments:
        if segment.words:
            for w in segment.words:
                cleaned = w.word.strip()
                if cleaned:
                    words.append(
                        WordTimestamp(
                            word=cleaned,
                            start=round(w.start, 2),
                            end=round(w.end, 2),
                            confidence=round(w.probability, 2),
                        )
                    )

    logger.info(f"[Whisper] Transcripción completada: {len(words)} palabras detectadas.")
    return words


def transcribe_words_from_wav(wav_path: str) -> List[WordTimestamp]:
    """Transcribe un WAV extrayendo palabras con timestamps.

    Prioriza faster-whisper por su precisión y fiabilidad en español.
    Si faster-whisper no está disponible o falla, utiliza Vosk como fallback.
    """
    if WhisperModelManager.is_available():
        try:
            words = _transcribe_words_with_whisper(wav_path)
            if words:
                return words
        except Exception as e:
            logger.warning(f"[Whisper] Falló transcripción con Whisper ({e}). Intentando con Vosk...", exc_info=True)

    # Fallback a Vosk
    logger.info(f"[Vosk] Transcribiendo '{wav_path}' con Vosk...")
    model = VoskModelManager.get_model()
    words: List[WordTimestamp] = []

    with wave.open(wav_path, "rb") as wf:
        rec = KaldiRecognizer(model, wf.getframerate())
        rec.SetWords(True)

        while True:
            data = wf.readframes(4000)
            if len(data) == 0:
                break
            if rec.AcceptWaveform(data):
                res = json.loads(rec.Result())
                for w in res.get("result", []):
                    words.append(
                        WordTimestamp(
                            word=w["word"],
                            start=w["start"],
                            end=w["end"],
                            confidence=w.get("conf", 1.0),
                        )
                    )

        final_res = json.loads(rec.FinalResult())
        for w in final_res.get("result", []):
            words.append(
                WordTimestamp(
                    word=w["word"],
                    start=w["start"],
                    end=w["end"],
                    confidence=w.get("conf", 1.0),
                )
            )

    return words


def transcribe_audio(audio_bytes: bytes) -> str:
    with tempfile.NamedTemporaryFile(delete=False, suffix=".webm") as temp_in:
        temp_in.write(audio_bytes)
        temp_in_path = temp_in.name

    temp_out_path = temp_in_path + ".wav"

    try:
        cmd = [
            "ffmpeg", "-y",
            "-i", temp_in_path,
            "-ac", "1",
            "-ar", "16000",
            temp_out_path,
        ]
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=15)

        words = transcribe_words_from_wav(temp_out_path)
        return " ".join(w.word for w in words)

    except subprocess.CalledProcessError as e:
        stderr_msg = e.stderr.decode("utf-8", errors="ignore")
        raise RuntimeError(f"Error en conversión de audio FFmpeg: {stderr_msg}") from e
    finally:
        for p in (temp_in_path, temp_out_path):
            if os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass

def transcribe_utterances_with_spk(wav_path: str):
    model = VoskModelManager.get_model()
    spk = VoskModelManager.get_spk_model()
    out = []
    def _push(res):
        words = [WordTimestamp(word=w["word"], start=w["start"], end=w["end"],
                               confidence=w.get("conf", 1.0)) for w in res.get("result", [])]
        if words:
            out.append((words, res.get("spk")))
    with wave.open(wav_path, "rb") as wf:
        rec = KaldiRecognizer(model, wf.getframerate())
        rec.SetWords(True)
        if spk is not None:
            rec.SetSpkModel(spk)
        while data := wf.readframes(4000):
            if rec.AcceptWaveform(data):
                _push(json.loads(rec.Result()))
        _push(json.loads(rec.FinalResult()))
        return out


def spk_vectors_for_segments(wav_path: str, segments: list[tuple[float, float]]) -> list:
    model = VoskModelManager.get_model()
    spk = VoskModelManager.get_spk_model()
    if spk is None or not segments:
        return [None] * len(segments)

    vecs = []
    try:
        with wave.open(wav_path, "rb") as wf:
            sr = wf.getframerate()
            total_frames = wf.getnframes()
            for start, end in segments:
                start_frame = max(0, min(int(start * sr), total_frames - 1))
                num_frames = max(1, min(int((end - start) * sr), total_frames - start_frame))
                wf.setpos(start_frame)
                data = wf.readframes(num_frames)
                rec = KaldiRecognizer(model, sr)
                rec.SetSpkModel(spk)
                rec.AcceptWaveform(data)
                vecs.append(json.loads(rec.FinalResult()).get("spk"))
    except Exception as e:
        logger.warning(f"Error extrayendo spk_vectors: {e}")
        return [None] * len(segments)

    return vecs