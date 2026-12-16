import json
import logging
import re
from typing import List

from app.domain.entities.diarization import DiarizedTurn
from app.domain.enums.speaker import SpeakerRole
from app.infra.clients.ollama_client import OllamaClient
from app.services.prompts.operations.diarization_prompt import build_diarization_refiner_messages

logger = logging.getLogger(__name__)


class DiarizationRefinerService:
    """Refina la asignación de interlocutores usando el modelo local de OlivIA.

    Soporta split de turnos: OlivIA puede devolver más items que los enviados
    usando índices tipo "1a", "1b" cuando detecta diálogo de dos hablantes en
    un mismo segmento de audio.
    """

    def __init__(self, ollama_client: OllamaClient | None = None, model: str = "qwen2.5:7b"):
        self.ollama = ollama_client or OllamaClient()
        self.model = model

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_index(raw_index) -> tuple[int, str]:
        """Convierte un index como 1, "1", "1a", "1b" en (int_base, suffix).

        Retorna (base_int, suffix) donde suffix es "" para índices simples.
        Ejemplos:
            1    → (1, "")
            "1"  → (1, "")
            "1a" → (1, "a")
            "1b" → (1, "b")
        """
        s = str(raw_index).strip()
        m = re.match(r"^(\d+)([a-z]*)$", s)
        if not m:
            return (-1, "")
        return int(m.group(1)), m.group(2)

    @staticmethod
    def _make_split_turn(
        original: DiarizedTurn,
        speaker: SpeakerRole,
        text: str,
        fragment_index: int,
        total_fragments: int,
    ) -> DiarizedTurn:
        """Crea un subturno derivado del original con timestamps aproximados.

        Si el original tiene words, los timestamps se calculan por word count proporcional.
        Si no hay words (audio mono sin word-level timestamps), se divide el rango
        linealmente entre los fragmentos.
        """
        if original.words and len(original.words) > 0:
            # Intentar asignar words por conteo de tokens
            orig_words_text = [w.word for w in original.words]
            fragment_words_text = text.lower().split()

            # Encontrar el primer y último match del fragmento en las words originales
            # como aproximación (simple, no perfecta)
            start_time = original.start_time
            end_time = original.end_time

            # Dividir linealmente proporcional al tamaño del texto
            total_chars = sum(len(t) for t in text.split())
            orig_chars = sum(len(w.word) for w in original.words)
            if orig_chars > 0:
                span = original.end_time - original.start_time
                step = span / total_fragments
                start_time = round(original.start_time + step * fragment_index, 2)
                end_time = round(original.start_time + step * (fragment_index + 1), 2)
        else:
            # Sin words: dividir el rango temporal linealmente
            span = original.end_time - original.start_time
            step = span / total_fragments
            start_time = round(original.start_time + step * fragment_index, 2)
            end_time = round(original.start_time + step * (fragment_index + 1), 2)

        return DiarizedTurn(
            speaker=speaker,
            start_time=start_time,
            end_time=end_time,
            text=text,
            words=[],
        )

    # ------------------------------------------------------------------
    # Main method
    # ------------------------------------------------------------------

    async def refine_turns(self, turns: List[DiarizedTurn]) -> List[DiarizedTurn]:
        """Envía los turnos a OlivIA para corregir speaker, texto y hacer splits si aplica."""
        if not turns:
            return turns

        payload = [
            {"index": i, "speaker": t.speaker.value, "text": t.text}
            for i, t in enumerate(turns)
        ]
        payload_str = json.dumps(payload, ensure_ascii=False)

        messages = build_diarization_refiner_messages(payload_str)

        try:
            logger.info(
                f"[DiarizationRefiner] Enviando {len(turns)} turnos a OlivIA ({self.model})..."
            )
            response = await self.ollama.generate_chat(
                messages=messages,
                model=self.model,
                temperature=0.1,
            )

            clean_text = response.strip()
            if "[" in clean_text and "]" in clean_text:
                start_idx = clean_text.find("[")
                end_idx = clean_text.rfind("]") + 1
                clean_text = clean_text[start_idx:end_idx]

            refined_data = json.loads(clean_text)

            # --- Separar items simples (index int) de splits (index "Xa", "Xb"…) ---
            # Agrupamos por base_index para detectar splits
            from collections import defaultdict
            groups: dict[int, list[dict]] = defaultdict(list)
            for item in refined_data:
                base, suffix = self._parse_index(item.get("index", -1))
                if base < 0 or base >= len(turns):
                    continue
                groups[base].append((suffix, item))

            result: List[DiarizedTurn] = []

            for base_idx in range(len(turns)):
                original = turns[base_idx]
                items = groups.get(base_idx)

                if not items:
                    # OlivIA no devolvió nada para este turno → conservar original
                    result.append(original)
                    continue

                # Ordenar: primero "" (sin sufijo), luego "a", "b", "c"…
                items.sort(key=lambda x: (x[0] != "", x[0]))

                if len(items) == 1:
                    # Sin split — aplicar correcciones simples al turno original
                    _, item = items[0]
                    new_speaker_str = item.get("speaker", "").lower()
                    if new_speaker_str in ("agent", "customer"):
                        original.speaker = (
                            SpeakerRole.AGENT
                            if new_speaker_str == "agent"
                            else SpeakerRole.CUSTOMER
                        )
                    if item.get("text"):
                        original.text = item["text"]
                    result.append(original)
                else:
                    # Split detectado — generar subturnos con timestamps proporcionales
                    logger.info(
                        f"[DiarizationRefiner] Turno {base_idx} dividido en "
                        f"{len(items)} subturnos por OlivIA."
                    )
                    total_frags = len(items)
                    for frag_idx, (suffix, item) in enumerate(items):
                        new_speaker_str = item.get("speaker", "").lower()
                        role = (
                            SpeakerRole.AGENT
                            if new_speaker_str == "agent"
                            else SpeakerRole.CUSTOMER
                        )
                        text = item.get("text") or original.text
                        result.append(
                            self._make_split_turn(original, role, text, frag_idx, total_frags)
                        )

            logger.info(
                f"[DiarizationRefiner] Refinamiento completado: "
                f"{len(turns)} turnos entrada → {len(result)} turnos salida."
            )
            return result

        except Exception as e:
            logger.warning(
                f"[DiarizationRefiner] Falló el refinamiento con LLM ({type(e).__name__}: {e}). "
                "Se conservan los turnos originales.",
                exc_info=True,
            )
            return turns
