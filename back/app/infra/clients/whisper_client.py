import logging
from typing import Optional

logger = logging.getLogger(__name__)

try:
    from faster_whisper import WhisperModel
    HAS_FASTER_WHISPER = True
except ImportError:
    HAS_FASTER_WHISPER = False
    logger.warning("faster-whisper no está instalado. Se utilizará Vosk como fallback.")


class WhisperModelManager:
    """Administrador singleton del modelo local faster-whisper."""
    _instance: Optional["WhisperModel"] = None

    @classmethod
    def is_available(cls) -> bool:
        return HAS_FASTER_WHISPER

    @classmethod
    def get_model(cls, model_size: str = "small") -> Optional["WhisperModel"]:
        """Devuelve la instancia singleton de WhisperModel (CPU int8 para velocidad óptima)."""
        if not HAS_FASTER_WHISPER:
            return None

        if cls._instance is None:
            logger.info(f"Cargando modelo faster-whisper '{model_size}' en memoria (CPU int8)...")
            cls._instance = WhisperModel(
                model_size,
                device="cpu",
                compute_type="int8",
                cpu_threads=4,
            )
            logger.info("✓ Modelo faster-whisper cargado exitosamente en memoria.")
        return cls._instance
