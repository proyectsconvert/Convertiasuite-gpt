import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

BACK_DIR = Path(__file__).resolve().parent.parent
if str(BACK_DIR) not in sys.path:
    sys.path.insert(0, str(BACK_DIR))

from app.domain.entities.diarization import (
    DiarizationMetrics,
    DiarizationResult,
    DiarizedTurn,
)
from app.domain.enums.speaker import SpeakerRole
from app.services.audio.calls.speech_analytics_service import SpeechAnalyticsService


class TestSpeechAnalyticsService(unittest.IsolatedAsyncioTestCase):
    def test_speaker_role_is_json_serializable(self):
        serialized = json.dumps({"speaker": SpeakerRole.AGENT})
        self.assertEqual(serialized, '{"speaker": "agent"}')

    async def test_push_to_speech_analytics_serializes_turns_and_sends_headers(self):
        result = DiarizationResult(
            call_id="CALL-100",
            channel_mode="stereo_split",
            turns=[
                DiarizedTurn(
                    speaker=SpeakerRole.AGENT,
                    start_time=0.0,
                    end_time=2.5,
                    text="Buenos días",
                    words=[],
                ),
                DiarizedTurn(
                    speaker=SpeakerRole.CUSTOMER,
                    start_time=3.0,
                    end_time=5.0,
                    text="Hola",
                    words=[],
                ),
            ],
            metrics=DiarizationMetrics(
                total_duration_sec=5.0,
                agent_talk_time_sec=2.5,
                customer_talk_time_sec=2.0,
                agent_talk_ratio=50.0,
                customer_talk_ratio=40.0,
                silence_time_sec=0.5,
            ),
            raw_transcript="[AGENT]: Buenos días\n[CUSTOMER]: Hola",
        )

        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        fake_settings = types.SimpleNamespace(
            speech_analytics_webhook_url="https://example.supabase.co/functions/v1/olivia-webhook",
            speech_analytics_ws_url="",
            speech_analytics_account_id="acc-123",
            speech_analytics_api_key="secret-key",
        )

        with patch(
            "app.services.audio.calls.speech_analytics_service.get_settings",
            return_value=fake_settings,
        ), patch(
            "app.services.audio.calls.speech_analytics_service.httpx.AsyncClient",
            return_value=mock_client,
        ):
            ok = await SpeechAnalyticsService.push_to_speech_analytics(result, "CALL-100", "/tmp/CALL-100.txt")

        self.assertTrue(ok)
        mock_client.post.assert_awaited_once()
        _, kwargs = mock_client.post.call_args
        # Debe poder serializarse estrictamente con json.dumps sin errores de Enum
        encoded = json.dumps(kwargs["json"])
        decoded = json.loads(encoded)
        self.assertEqual(decoded["turns"][0]["speaker"], "agent")
        self.assertEqual(decoded["turns"][1]["speaker"], "customer")
        self.assertEqual(decoded["account_id"], "acc-123")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer secret-key")
        self.assertEqual(kwargs["headers"]["X-API-Key"], "secret-key")

    async def test_push_returns_false_when_ws_fails(self):
        result = DiarizationResult(
            call_id="CALL-WS",
            channel_mode="mono",
            turns=[],
            metrics=DiarizationMetrics(
                total_duration_sec=1.0,
                agent_talk_time_sec=0.0,
                customer_talk_time_sec=0.0,
                agent_talk_ratio=0.0,
                customer_talk_ratio=0.0,
                silence_time_sec=1.0,
            ),
            raw_transcript="",
        )
        fake_settings = types.SimpleNamespace(
            speech_analytics_webhook_url="",
            speech_analytics_ws_url="ws://localhost:9999/ws",
            speech_analytics_account_id="",
            speech_analytics_api_key="",
        )
        with patch(
            "app.services.audio.calls.speech_analytics_service.get_settings",
            return_value=fake_settings,
        ), patch.object(
            SpeechAnalyticsService,
            "_push_websocket",
            new=AsyncMock(return_value=False),
        ):
            ok = await SpeechAnalyticsService.push_to_speech_analytics(result, "CALL-WS")

        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
