import { describe, expect, it } from "vitest";
import { parseSavedTranscriptTxt } from "./CallDiarizationViewer";

describe("parseSavedTranscriptTxt", () => {
  it("parses header metrics and timed dialogue turns from server .txt report", () => {
    const sample = [
      "========================================================================",
      "REPORTE DE DIARIZACIÓN Y TRANSCRIPCIÓN - OLIVIA SPEECH ANALYTICS",
      "Call ID:        CALL-OLIVIA_TEST001",
      "Fecha Análisis: 2026-12-07 17:17:12",
      "Modo Canal:     mono_clustering",
      "Duración Total: 46.23s",
      "Habla Agente:   28.76s (62.21%)",
      "Habla Cliente:  9.28s (20.07%)",
      "Silencio:       8.19s",
      "========================================================================",
      "",
      "--- DIÁLOGO DE LA CONVERSACIÓN ---",
      "",
      "[CUSTOMER] (0.37s - 0.97s): Hola,",
      "[AGENT] (1.79s - 5.37s): Hola, muy buenas tardes.",
      "[UNKNOWN] (6.0s - 7.5s): Confirmado.",
    ].join("\n");

    const parsed = parseSavedTranscriptTxt(sample, "CALL-OLIVIA_TEST001.txt");

    expect(parsed.call_id).toBe("CALL-OLIVIA_TEST001");
    expect(parsed.channel_mode).toBe("mono_clustering");
    expect(parsed.metrics.total_duration_sec).toBe(46.23);
    expect(parsed.metrics.agent_talk_time_sec).toBe(28.76);
    expect(parsed.metrics.agent_talk_ratio).toBe(62.21);
    expect(parsed.metrics.customer_talk_time_sec).toBe(9.28);
    expect(parsed.metrics.customer_talk_ratio).toBe(20.07);
    expect(parsed.metrics.silence_time_sec).toBe(8.19);
    expect(parsed.turns).toHaveLength(3);
    expect(parsed.turns[0]).toEqual({
      speaker: "customer",
      start_time: 0.37,
      end_time: 0.97,
      text: "Hola,",
    });
    expect(parsed.turns[1].speaker).toBe("agent");
    expect(parsed.turns[2].speaker).toBe("unknown");
  });

  it("parses live_inconcert untimed turns", () => {
    const sample = [
      "--- DIÁLOGO DE LA CONVERSACIÓN ---",
      "[AGENT]: Buenos días",
      "[CUSTOMER]: Gracias",
    ].join("\n");

    const parsed = parseSavedTranscriptTxt(sample, "LIVE-123.txt");
    expect(parsed.call_id).toBe("LIVE-123");
    expect(parsed.turns).toEqual([
      { speaker: "agent", start_time: 0, end_time: 0, text: "Buenos días" },
      { speaker: "customer", start_time: 0, end_time: 0, text: "Gracias" },
    ]);
  });
});
