import React, { useState, useEffect, useRef } from "react";
import { toast } from "sonner";
import {
  Upload,
  FileAudio,
  Play,
  Download,
  Copy,
  Check,
  RefreshCw,
  Clock,
  User,
  Headphones,
  Sparkles,
  AlertCircle,
  CheckCircle2,
  ListOrdered,
  History,
  Trash2,
  Pause,
  Search,
  Calendar,
  Server,
} from "lucide-react";
import { callsApi, DiarizationResult, DiarizedTurn } from "@/modules/shared/services/api";

const STORAGE_KEY = "olivia_call_diarization_history";

export interface HistoryCallItem {
  id: string;
  fileName: string;
  processedAt: string;
  result?: DiarizationResult;
  source?: "local" | "server";
  serverFilename?: string;
}

function normalizeCallKey(value: string): string {
  return value
    .replace(/\.txt$/i, "")
    .replace(/[^a-zA-Z0-9_-]/g, "")
    .toLowerCase();
}

export function parseSavedTranscriptTxt(content: string, filename: string): DiarizationResult {
  const fallbackCallId = filename.replace(/\.txt$/i, "");
  const callIdMatch = content.match(/^Call ID:\s*(.+)$/m);
  const channelModeMatch = content.match(/^Modo Canal:\s*(.+)$/m);
  const totalDurMatch = content.match(/^Duración Total:\s*([\d.]+)s/m);
  const agentMatch = content.match(/^Habla Agente:\s*([\d.]+)s\s*\(([\d.]+)%\)/m);
  const customerMatch = content.match(/^Habla Cliente:\s*([\d.]+)s\s*\(([\d.]+)%\)/m);
  const silenceMatch = content.match(/^Silencio:\s*([\d.]+)s/m);

  const marker = "--- DIÁLOGO DE LA CONVERSACIÓN ---";
  const markerIdx = content.indexOf(marker);
  const dialogSection = (markerIdx >= 0 ? content.slice(markerIdx + marker.length) : content).trim();

  const turns: DiarizedTurn[] = [];
  const timedRegex = /^\[(AGENT|CUSTOMER|UNKNOWN)\]\s*\(([\d.]+)s\s*-\s*([\d.]+)s\):\s*(.*)$/i;
  const liveRegex = /^\[(AGENT|CUSTOMER|UNKNOWN)\]:\s*(.*)$/i;

  for (const rawLine of dialogSection.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line) continue;

    const timedMatch = line.match(timedRegex);
    if (timedMatch) {
      turns.push({
        speaker: timedMatch[1].toLowerCase() as DiarizedTurn["speaker"],
        start_time: Number(timedMatch[2]) || 0,
        end_time: Number(timedMatch[3]) || 0,
        text: timedMatch[4].trim(),
      });
      continue;
    }

    const liveMatch = line.match(liveRegex);
    if (liveMatch) {
      turns.push({
        speaker: liveMatch[1].toLowerCase() as DiarizedTurn["speaker"],
        start_time: 0,
        end_time: 0,
        text: liveMatch[2].trim(),
      });
      continue;
    }

    if (turns.length > 0) {
      turns[turns.length - 1].text = `${turns[turns.length - 1].text} ${line}`.trim();
    }
  }

  return {
    call_id: callIdMatch?.[1]?.trim() || fallbackCallId,
    channel_mode: channelModeMatch?.[1]?.trim() || "saved_transcript",
    turns,
    metrics: {
      total_duration_sec: Number(totalDurMatch?.[1]) || 0,
      agent_talk_time_sec: Number(agentMatch?.[1]) || 0,
      agent_talk_ratio: Number(agentMatch?.[2]) || 0,
      customer_talk_time_sec: Number(customerMatch?.[1]) || 0,
      customer_talk_ratio: Number(customerMatch?.[2]) || 0,
      silence_time_sec: Number(silenceMatch?.[1]) || 0,
    },
    raw_transcript: dialogSection || content,
  };
}

export interface QueueItem {
  id: string;
  file: File;
  callId: string;
  status: "pending" | "processing" | "completed" | "error";
  result?: DiarizationResult;
  processingTimeSec?: number;
  error?: string;
  audioUrl?: string;
}

export default function CallDiarizationViewer() {
  const [activeSubTab, setActiveSubTab] = useState<"queue" | "history">("queue");
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [history, setHistory] = useState<HistoryCallItem[]>([]);
  const [historySearch, setHistorySearch] = useState("");

  // Selección actual para el visor de detalle
  const [selectedQueueId, setSelectedQueueId] = useState<string | null>(null);
  const [selectedHistoryId, setSelectedHistoryId] = useState<string | null>(null);

  const [isProcessingQueue, setIsProcessingQueue] = useState(false);
  const [loadingServerHistory, setLoadingServerHistory] = useState(false);
  const [loadingHistoryDetailId, setLoadingHistoryDetailId] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const shouldStopRef = useRef(false);

  const loadLocalHistory = (): HistoryCallItem[] => {
    try {
      const stored = localStorage.getItem(STORAGE_KEY);
      if (!stored) return [];
      const parsed = JSON.parse(stored);
      return Array.isArray(parsed)
        ? parsed.map((item) => ({ ...item, source: item.source || "local" }))
        : [];
    } catch (e) {
      console.warn("No se pudo cargar el historial de llamadas:", e);
      return [];
    }
  };

  // Guardar en localStorage solo las entradas locales con resultado completo
  const saveToStorage = (updatedHistory: HistoryCallItem[]) => {
    try {
      const localOnly = updatedHistory.filter((item) => item.source !== "server" && item.result);
      localStorage.setItem(STORAGE_KEY, JSON.stringify(localOnly));
    } catch (e) {
      console.warn("Error guardando historial en localStorage:", e);
    }
  };

  const syncServerHistory = async (baseLocal?: HistoryCallItem[]) => {
    try {
      setLoadingServerHistory(true);
      const res = await callsApi.getSavedTranscripts();
      const serverFiles = res.transcripts || [];

      setHistory((prev) => {
        const current = baseLocal ?? prev;
        const localByKey = new Map<string, HistoryCallItem>();
        const existingServerByKey = new Map<string, HistoryCallItem>();

        for (const item of current) {
          const key = normalizeCallKey(item.result?.call_id || item.id);
          if (item.source === "server") {
            existingServerByKey.set(key, item);
          } else {
            localByKey.set(key, item);
          }
        }

        const merged: HistoryCallItem[] = [...localByKey.values()];

        for (const sf of serverFiles) {
          const key = normalizeCallKey(sf.filename);
          if (localByKey.has(key)) continue;

          const cached = existingServerByKey.get(key);
          const cleanId = sf.filename.replace(/\.txt$/i, "");
          merged.push({
            id: cached?.id || cleanId,
            fileName: sf.filename,
            serverFilename: sf.filename,
            processedAt: sf.modified_at
              ? new Date(sf.modified_at * 1000).toISOString()
              : cached?.processedAt || new Date().toISOString(),
            result: cached?.result,
            source: "server",
          });
        }

        merged.sort(
          (a, b) => new Date(b.processedAt).getTime() - new Date(a.processedAt).getTime()
        );
        return merged;
      });
    } catch (e) {
      console.warn("No se pudo sincronizar el historial del servidor:", e);
    } finally {
      setLoadingServerHistory(false);
    }
  };

  // Cargar historial local y del servidor al iniciar
  useEffect(() => {
    const localItems = loadLocalHistory();
    setHistory(localItems);
    void syncServerHistory(localItems);
  }, []);

  const selectHistoryItem = async (item: HistoryCallItem) => {
    setSelectedHistoryId(item.id);
    if (item.result || !item.serverFilename) return;

    try {
      setLoadingHistoryDetailId(item.id);
      const txt = await callsApi.getSavedTranscriptText(item.serverFilename);
      const parsed = parseSavedTranscriptTxt(txt, item.serverFilename);
      setHistory((prev) =>
        prev.map((h) => (h.id === item.id ? { ...h, result: parsed } : h))
      );
    } catch (e) {
      console.error("Error cargando transcripción guardada:", e);
      toast.error("No se pudo cargar la transcripción desde el servidor.");
    } finally {
      setLoadingHistoryDetailId((curr) => (curr === item.id ? null : curr));
    }
  };

  // Agregar archivos a la cola
  const addFilesToQueue = (files: FileList | File[]) => {
    const newItems: QueueItem[] = Array.from(files).map((f, idx) => {
      const cleanName = f.name.replace(/\.[^/.]+$/, "").replace(/\s+/g, "-");
      const generatedId = `CALL-${cleanName.toUpperCase()}-${Date.now() + idx}`;
      return {
        id: generatedId,
        file: f,
        callId: `CALL-${cleanName.toUpperCase()}`,
        status: "pending",
        audioUrl: URL.createObjectURL(f),
      };
    });

    setQueue((prev) => [...prev, ...newItems]);
    if (!selectedQueueId && newItems.length > 0) {
      setSelectedQueueId(newItems[0].id);
    }
    setActiveSubTab("queue");
    toast.info(`${newItems.length} llamada(s) en cola de espera.`);
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      addFilesToQueue(e.target.files);
    }
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      addFilesToQueue(e.dataTransfer.files);
    }
  };

  // Procesador secuencial de la cola
  const startProcessingQueue = async () => {
    if (isProcessingQueue) return;
    shouldStopRef.current = false;
    setIsProcessingQueue(true);

    const currentQueue = [...queue];

    for (let i = 0; i < currentQueue.length; i++) {
      if (shouldStopRef.current) {
        toast.info("Cola pausada por el usuario.");
        break;
      }

      const item = currentQueue[i];
      if (item.status === "completed") continue;

      setQueue((prev) =>
        prev.map((q) => (q.id === item.id ? { ...q, status: "processing" } : q))
      );
      setSelectedQueueId(item.id);

      try {
        const t0 = performance.now();
        const res = await callsApi.diarizeAudio(item.file, item.callId);
        const roundTripSec = Number(((performance.now() - t0) / 1000).toFixed(2));
        const processingTimeSec = res.processing_timings?.total_processing_sec ?? roundTripSec;

        // 1. Actualizar cola
        setQueue((prev) =>
          prev.map((q) =>
            q.id === item.id ? { ...q, status: "completed", result: res, processingTimeSec } : q
          )
        );
        currentQueue[i] = { ...item, status: "completed", result: res, processingTimeSec };

        // 2. Guardar automáticamente en el Historial permanente (localStorage)
        const historyItem: HistoryCallItem = {
          id: item.callId,
          fileName: item.file.name,
          processedAt: new Date().toISOString(),
          result: res,
          source: "local",
        };

        setHistory((prev) => {
          const key = normalizeCallKey(item.callId);
          const updated = [
            historyItem,
            ...prev.filter((h) => normalizeCallKey(h.result?.call_id || h.id) !== key),
          ];
          saveToStorage(updated);
          return updated;
        });

      } catch (err: unknown) {
        console.error(`Error procesando ${item.callId}:`, err);
        const errMsg =
          err instanceof Error ? err.message : "Error al procesar audio";
        setQueue((prev) =>
          prev.map((q) =>
            q.id === item.id ? { ...q, status: "error", error: errMsg } : q
          )
        );
        currentQueue[i] = { ...item, status: "error", error: errMsg };
      }
    }

    setIsProcessingQueue(false);
    toast.success("Lote de llamadas finalizado.");
  };

  const stopProcessingQueue = () => {
    shouldStopRef.current = true;
    setIsProcessingQueue(false);
  };

  const clearQueue = () => {
    if (isProcessingQueue) {
      toast.error("Detén el procesamiento antes de limpiar la cola.");
      return;
    }
    queue.forEach((q) => {
      if (q.audioUrl) URL.revokeObjectURL(q.audioUrl);
    });
    setQueue([]);
    setSelectedQueueId(null);
  };

  const deleteHistoryItem = (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    const updated = history.filter((h) => h.id !== id);
    setHistory(updated);
    saveToStorage(updated);
    if (selectedHistoryId === id) setSelectedHistoryId(null);
    toast.success("Llamada eliminada del historial.");
  };

  const clearAllHistory = () => {
    if (!window.confirm("¿Seguro que deseas borrar el historial guardado en este navegador?")) return;
    const serverOnly = history.filter((h) => h.source === "server");
    setHistory(serverOnly);
    saveToStorage([]);
    setSelectedHistoryId(serverOnly[0]?.id ?? null);
    toast.success("Historial local vaciado.");
  };

  // Descarga en formato TXT
  const handleDownloadTxt = (res: DiarizationResult, fileName?: string) => {
    const content =
      `========================================================================\n` +
      `REPORTE DE DIARIZACIÓN Y TRANSCRIPCIÓN - OLIVIA\n` +
      `Call ID: ${res.call_id || "N/A"}\n` +
      `Modo de canal: ${res.channel_mode}\n` +
      `Duración total: ${res.metrics.total_duration_sec}s\n` +
      `Habla Agente: ${res.metrics.agent_talk_time_sec}s (${res.metrics.agent_talk_ratio}%)\n` +
      `Habla Cliente: ${res.metrics.customer_talk_time_sec}s (${res.metrics.customer_talk_ratio}%)\n` +
      `Silencio: ${res.metrics.silence_time_sec}s\n` +
      `========================================================================\n\n` +
      `--- TRANSCRIPCIÓN DE LA CONVERSACIÓN ---\n\n` +
      (res.raw_transcript ||
        res.turns
          .map((t) => `[${t.speaker.toUpperCase()}] (${t.start_time}s - ${t.end_time}s): ${t.text}`)
          .join("\n"));

    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `transcripcion-${fileName || res.call_id || "llamada"}.txt`;
    a.click();
    URL.revokeObjectURL(url);
    toast.success("Archivo .txt descargado");
  };

  // Resultado activo a mostrar según la pestaña
  const currentActiveResult: {
    result?: DiarizationResult;
    title: string;
    audioUrl?: string;
    processingTimeSec?: number;
  } | null = (() => {
    if (activeSubTab === "queue") {
      const q = queue.find((item) => item.id === selectedQueueId);
      if (!q) return null;
      return {
        result: q.result,
        title: q.file.name,
        audioUrl: q.audioUrl,
        processingTimeSec: q.processingTimeSec,
      };
    } else {
      const h = history.find((item) => item.id === selectedHistoryId);
      if (!h) return null;
      return {
        result: h.result,
        title: h.fileName,
        processingTimeSec: h.result?.processing_timings?.total_processing_sec,
      };
    }
  })();

  const selectedHistoryEntry = activeSubTab === "history"
    ? history.find((item) => item.id === selectedHistoryId) || null
    : null;

  const completedQueueCount = queue.filter((q) => q.status === "completed").length;
  const filteredHistory = history.filter((h) =>
    h.fileName.toLowerCase().includes(historySearch.toLowerCase()) ||
    h.id.toLowerCase().includes(historySearch.toLowerCase())
  );

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      {/* Header del módulo */}
      <div className="flex flex-wrap items-center justify-between gap-4 bg-card p-5 rounded-2xl border border-border/60 shadow-sm">
        <div>
          <div className="flex items-center gap-2.5">
            <div className="p-2 bg-primary/10 rounded-xl text-primary">
              <Headphones className="w-5 h-5" />
            </div>
            <h2 className="text-xl font-bold tracking-tight">
              Analizador de Llamadas & Historial
            </h2>
            <span className="text-xs bg-primary/10 text-primary border border-primary/20 font-semibold px-2.5 py-0.5 rounded-full flex items-center gap-1">
              <Sparkles className="w-3 h-3" />
            </span>
          </div>
          <p className="text-xs sm:text-sm text-muted-foreground mt-1">
            Procesa llamadas en lote y consulta el historial persistente de transcripciones guardadas en tu navegador.
          </p>
        </div>

        {/* Pestañas de Navegación del Módulo */}
        <div className="flex gap-1.5 bg-secondary/50 p-1 rounded-xl text-xs">
          <button
            onClick={() => setActiveSubTab("queue")}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-semibold transition-all ${activeSubTab === "queue"
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
              }`}
          >
            <ListOrdered className="w-4 h-4" />
            Cola de Carga {queue.length > 0 && `(${queue.length})`}
          </button>
          <button
            onClick={() => {
              setActiveSubTab("history");
              if (!selectedHistoryId && history.length > 0) {
                void selectHistoryItem(history[0]);
              }
            }}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-semibold transition-all ${activeSubTab === "history"
                ? "bg-card text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
              }`}
          >
            <History className="w-4 h-4" />
            Historial Guardado ({history.length})
          </button>
        </div>
      </div>

      {/* VISTA 1: COLA DE CARGA */}
      {activeSubTab === "queue" && (
        <div className="space-y-6">
          {/* Dropzone para múltiples archivos */}
          <div
            onDragOver={(e) => e.preventDefault()}
            onDrop={handleDrop}
            onClick={() => fileInputRef.current?.click()}
            className="bg-card border-2 border-dashed border-border/80 hover:border-primary/50 hover:bg-secondary/20 rounded-2xl p-6 text-center cursor-pointer transition-all shadow-sm"
          >
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept="audio/*,.wav,.mp3,.ogg,.m4a"
              onChange={handleFileChange}
              className="hidden"
            />
            <div className="flex flex-col items-center justify-center gap-2">
              <div className="w-12 h-12 rounded-2xl bg-primary/10 flex items-center justify-center text-primary shadow-sm">
                <Upload className="w-6 h-6" />
              </div>
              <p className="font-semibold text-sm text-foreground">
                Arrastra varias llamadas aquí o haz clic para seleccionar archivos (WAV/MP3)
              </p>
              <p className="text-xs text-muted-foreground">
                Soporta 1, 10 o 50 llamadas a la vez. Se procesarán secuencialmente y se guardarán en el Historial.
              </p>
            </div>
          </div>

          {/* Barra de control de la cola */}
          {queue.length > 0 && (
            <div className="bg-card p-4 rounded-2xl border border-border/60 shadow-sm space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span className="text-sm font-bold text-foreground">
                  Procesando: {completedQueueCount} de {queue.length} llamadas
                </span>

                <div className="flex items-center gap-2">
                  <button
                    onClick={clearQueue}
                    disabled={isProcessingQueue}
                    className="flex items-center gap-1.5 px-3 py-1.5 border border-border rounded-xl text-xs font-medium hover:bg-destructive/10 hover:text-destructive transition-colors disabled:opacity-40"
                  >
                    <Trash2 className="w-3.5 h-3.5" /> Limpiar cola
                  </button>

                  {isProcessingQueue ? (
                    <button
                      onClick={stopProcessingQueue}
                      className="flex items-center gap-1.5 bg-amber-500 text-white px-4 py-2 rounded-xl text-xs font-semibold hover:opacity-90 transition-opacity"
                    >
                      <Pause className="w-3.5 h-3.5" /> Pausar
                    </button>
                  ) : (
                    <button
                      onClick={startProcessingQueue}
                      disabled={completedQueueCount === queue.length}
                      className="flex items-center gap-2 bg-primary text-primary-foreground px-4 py-2 rounded-xl text-xs font-semibold hover:opacity-90 disabled:opacity-50 transition-opacity"
                    >
                      <Play className="w-3.5 h-3.5" />
                      {completedQueueCount === queue.length ? "Lote Completado" : "Iniciar Procesamiento"}
                    </button>
                  )}
                </div>
              </div>

              {/* Barra de progreso */}
              <div className="h-2 w-full bg-secondary rounded-full overflow-hidden">
                <div
                  style={{
                    width: `${queue.length > 0 ? (completedQueueCount / queue.length) * 100 : 0}%`,
                  }}
                  className="h-full bg-primary transition-all duration-300"
                />
              </div>
            </div>
          )}
        </div>
      )}

      {/* VISTA 2: HISTORIAL GUARDADO */}
      {activeSubTab === "history" && (
        <div className="bg-card p-4 rounded-2xl border border-border/60 shadow-sm space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="relative flex-1 max-w-md">
              <Search className="w-4 h-4 absolute left-3 top-2.5 text-muted-foreground" />
              <input
                type="text"
                value={historySearch}
                onChange={(e) => setHistorySearch(e.target.value)}
                placeholder="Buscar por nombre de archivo o Call ID..."
                className="w-full bg-background border border-border rounded-xl pl-9 pr-3 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-primary/50"
              />
            </div>

            <div className="flex items-center gap-2">
              <button
                onClick={() => void syncServerHistory()}
                disabled={loadingServerHistory}
                className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground px-3 py-1.5 border border-border rounded-xl hover:bg-secondary/50 transition-colors disabled:opacity-50"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${loadingServerHistory ? "animate-spin" : ""}`} />
                Sincronizar
              </button>

              {history.some((h) => h.source !== "server") && (
                <button
                  onClick={clearAllHistory}
                  className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-destructive px-3 py-1.5 border border-border rounded-xl hover:bg-destructive/10 transition-colors"
                >
                  <Trash2 className="w-3.5 h-3.5" /> Vaciar Historial Local
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* LISTADO Y DETALLE A DOS COLUMNAS */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* PANEL IZQUIERDO: Lista (Cola o Historial) */}
        <div className="lg:col-span-5 bg-card p-4 rounded-2xl border border-border/60 shadow-sm space-y-3">
          <h3 className="text-xs font-bold uppercase tracking-wider text-muted-foreground border-b border-border/40 pb-2 flex items-center justify-between">
            <span>
              {activeSubTab === "queue"
                ? `Llamadas en Cola (${queue.length})`
                : `Llamadas Guardadas (${filteredHistory.length})`}
            </span>
            <span className="text-[10px] text-muted-foreground font-normal">Clic para ver diálogo</span>
          </h3>

          <div className="space-y-2 max-h-[550px] overflow-y-auto pr-1">
            {activeSubTab === "queue" ? (
              queue.length === 0 ? (
                <p className="text-xs text-muted-foreground text-center py-8">
                  No hay llamadas en cola. Arrastra archivos arriba para comenzar.
                </p>
              ) : (
                queue.map((item, idx) => {
                  const isSelected = selectedQueueId === item.id;
                  return (
                    <div
                      key={item.id}
                      onClick={() => setSelectedQueueId(item.id)}
                      className={`p-3 rounded-xl border transition-all cursor-pointer flex items-center justify-between gap-3 ${isSelected
                          ? "border-primary bg-primary/10 shadow-sm ring-1 ring-primary/40"
                          : "border-border/60 hover:bg-secondary/40 bg-background/50"
                        }`}
                    >
                      <div className="min-w-0 flex-1">
                        <p className="text-xs font-semibold text-foreground truncate">{item.file.name}</p>
                        <div className="flex items-center gap-2 mt-1">
                          {item.status === "pending" && (
                            <span className="text-[10px] bg-secondary text-muted-foreground px-2 py-0.5 rounded-md flex items-center gap-1">
                              <Clock className="w-3 h-3" /> En espera
                            </span>
                          )}
                          {item.status === "processing" && (
                            <span className="text-[10px] bg-primary/20 text-primary font-medium px-2 py-0.5 rounded-md flex items-center gap-1 animate-pulse">
                              <RefreshCw className="w-3 h-3 animate-spin" /> Procesando...
                            </span>
                          )}
                          {item.status === "completed" && item.result && (
                            <span className="text-[10px] bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-medium px-2 py-0.5 rounded-md flex items-center gap-1">
                              <CheckCircle2 className="w-3 h-3" /> {item.result.metrics.total_duration_sec}s audio
                              {(item.processingTimeSec ?? item.result.processing_timings?.total_processing_sec) != null &&
                                ` · Tardó ${item.processingTimeSec ?? item.result.processing_timings?.total_processing_sec}s`}
                            </span>
                          )}
                          {item.status === "error" && (
                            <span className="text-[10px] bg-destructive/10 text-destructive font-medium px-2 py-0.5 rounded-md flex items-center gap-1">
                              <AlertCircle className="w-3 h-3" /> Error
                            </span>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })
              )
            ) : (
              filteredHistory.length === 0 ? (
                <p className="text-xs text-muted-foreground text-center py-8">
                  {history.length === 0 ? "Aún no tienes llamadas guardadas en el historial." : "No se encontraron llamadas."}
                </p>
              ) : (
                filteredHistory.map((item) => {
                  const isSelected = selectedHistoryId === item.id;
                  const isServerItem = item.source === "server";
                  return (
                    <div
                      key={item.id}
                      onClick={() => void selectHistoryItem(item)}
                      className={`p-3 rounded-xl border transition-all cursor-pointer flex items-center justify-between gap-3 ${isSelected
                          ? "border-primary bg-primary/10 shadow-sm ring-1 ring-primary/40"
                          : "border-border/60 hover:bg-secondary/40 bg-background/50"
                        }`}
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <p className="text-xs font-semibold text-foreground truncate">{item.fileName}</p>
                          {isServerItem && (
                            <span className="text-[9px] px-1.5 py-0.5 rounded bg-secondary text-muted-foreground border border-border/60 flex items-center gap-0.5 shrink-0">
                              <Server className="w-2.5 h-2.5" /> Servidor
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-2 mt-1 text-[10px] text-muted-foreground">
                          <span className="flex items-center gap-1">
                            <Calendar className="w-3 h-3" /> {new Date(item.processedAt).toLocaleDateString()} {new Date(item.processedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                          </span>
                          {item.result && (
                            <>
                              <span>•</span>
                              <span>{item.result.metrics.total_duration_sec}s</span>
                              <span>•</span>
                              <span className="text-primary font-medium">{item.result.metrics.agent_talk_ratio}% Agente</span>
                            </>
                          )}
                        </div>
                      </div>

                      {!isServerItem && (
                        <button
                          onClick={(e) => deleteHistoryItem(item.id, e)}
                          className="p-1.5 text-muted-foreground hover:text-destructive rounded-lg hover:bg-secondary transition-colors"
                          title="Eliminar de historial"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  );
                })
              )
            )}
          </div>
        </div>

        {/* PANEL DERECHO: Detalle de la llamada seleccionada */}
        <div className="lg:col-span-7">
          {currentActiveResult && currentActiveResult.result ? (
            <div className="bg-card p-5 rounded-2xl border border-border/60 shadow-sm space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/40 pb-3">
                <div className="min-w-0 flex-1">
                  <span className="text-[11px] font-semibold uppercase text-muted-foreground tracking-wider">
                    Llamada Activa
                  </span>
                  <h3 className="text-base font-bold text-foreground truncate" title={currentActiveResult.title}>
                    {currentActiveResult.title}
                  </h3>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    onClick={() => {
                      const text = currentActiveResult.result?.raw_transcript || "";
                      navigator.clipboard.writeText(text);
                      setCopied(true);
                      toast.success("Copiado al portapapeles");
                      setTimeout(() => setCopied(false), 2000);
                    }}
                    className="flex items-center gap-1 px-2.5 py-1.5 border border-border rounded-xl text-xs font-medium hover:bg-secondary transition-colors"
                  >
                    {copied ? <Check className="w-3.5 h-3.5 text-green-500" /> : <Copy className="w-3.5 h-3.5 text-muted-foreground" />}
                    {copied ? "Copiado" : "Copiar"}
                  </button>
                  <button
                    onClick={() => handleDownloadTxt(currentActiveResult.result!, currentActiveResult.title)}
                    className="flex items-center gap-1.5 bg-primary text-primary-foreground px-3 py-1.5 rounded-xl text-xs font-semibold hover:opacity-90 shadow-sm transition-opacity"
                  >
                    <Download className="w-3.5 h-3.5" /> Descargar .TXT
                  </button>
                </div>
              </div>

              {/* Tiempos de procesamiento (tardanza) */}
              {(currentActiveResult.result.processing_timings || currentActiveResult.processingTimeSec != null) && (
                <div className="flex flex-wrap items-center gap-3 px-3 py-2 rounded-xl bg-secondary/40 border border-border/50 text-[11px] text-muted-foreground">
                  <span className="flex items-center gap-1 font-semibold text-foreground">
                    <Clock className="w-3.5 h-3.5 text-primary" />
                    Tardó:{" "}
                    {currentActiveResult.result.processing_timings?.total_processing_sec ??
                      currentActiveResult.processingTimeSec}
                    s
                  </span>
                  {currentActiveResult.result.processing_timings && (
                    <>
                      <span>•</span>
                      <span>
                        Transcripción + Diarización:{" "}
                        <strong className="text-foreground">
                          {currentActiveResult.result.processing_timings.transcription_diarization_sec}s
                        </strong>
                      </span>
                      <span>•</span>
                      <span>
                        Refinamiento OlivIA:{" "}
                        <strong className="text-foreground">
                          {currentActiveResult.result.processing_timings.llm_refinement_sec}s
                        </strong>
                      </span>
                    </>
                  )}
                </div>
              )}

              {/* Reproductor de audio si está en la cola activa */}
              {currentActiveResult.audioUrl && (
                <div className="p-3 bg-secondary/30 rounded-xl border border-border/40">
                  <p className="text-[11px] font-semibold text-muted-foreground uppercase mb-1">
                    Audio de la llamada
                  </p>
                  <audio controls src={currentActiveResult.audioUrl} className="w-full h-9 rounded-lg" />
                </div>
              )}

              {/* Barra de distribución de habla */}
              <div className="space-y-1.5">
                <div className="flex justify-between text-xs font-medium">
                  <span className="text-primary font-semibold flex items-center gap-1">
                    🔵 Agente: {currentActiveResult.result.metrics.agent_talk_time_sec}s ({currentActiveResult.result.metrics.agent_talk_ratio}%)
                  </span>
                  <span className="text-emerald-500 font-semibold flex items-center gap-1">
                    🟢 Cliente: {currentActiveResult.result.metrics.customer_talk_time_sec}s ({currentActiveResult.result.metrics.customer_talk_ratio}%)
                  </span>
                  <span className="text-muted-foreground">
                    ⚪ Silencio: {currentActiveResult.result.metrics.silence_time_sec}s
                  </span>
                </div>
                <div className="h-2.5 w-full bg-secondary rounded-full overflow-hidden flex">
                  <div
                    style={{ width: `${Math.min(100, currentActiveResult.result.metrics.agent_talk_ratio)}%` }}
                    className="bg-primary transition-all duration-300"
                  />
                  <div
                    style={{ width: `${Math.min(100, currentActiveResult.result.metrics.customer_talk_ratio)}%` }}
                    className="bg-emerald-500 transition-all duration-300"
                  />
                </div>
              </div>

              {/* Diálogo por turnos */}
              <div className="space-y-2.5 max-h-[420px] overflow-y-auto pr-1">
                {currentActiveResult.result.turns.map((turn, idx) => {
                  const role = turn.speaker.toLowerCase();
                  const isAgent = role === "agent";
                  const isUnknown = role === "unknown";
                  return (
                    <div
                      key={idx}
                      className={`p-3 rounded-xl border transition-all ${isAgent
                          ? "bg-primary/5 border-primary/20 ml-2 sm:ml-6"
                          : isUnknown
                            ? "bg-secondary/40 border-border/60 mx-2 sm:mx-4"
                            : "bg-emerald-500/5 border-emerald-500/20 mr-2 sm:mr-6"
                        }`}
                    >
                      <div className="flex items-center justify-between gap-2 mb-1">
                        <span
                          className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-md ${isAgent
                              ? "bg-primary text-primary-foreground"
                              : isUnknown
                                ? "bg-muted text-muted-foreground"
                                : "bg-emerald-600 text-white"
                            }`}
                        >
                          {isAgent ? "Agente" : isUnknown ? "Desconocido" : "Cliente"}
                        </span>
                        <span className="text-[11px] text-muted-foreground font-mono">
                          {turn.start_time}s - {turn.end_time}s
                        </span>
                      </div>
                      <p className="text-xs sm:text-sm text-foreground leading-relaxed">
                        {turn.text}
                      </p>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : selectedHistoryEntry && loadingHistoryDetailId === selectedHistoryEntry.id ? (
            <div className="bg-card p-12 text-center text-muted-foreground border border-border/60 rounded-2xl space-y-2">
              <RefreshCw className="w-8 h-8 mx-auto text-primary animate-spin" />
              <p className="text-xs font-semibold">Cargando transcripción desde el servidor...</p>
            </div>
          ) : (
            <div className="bg-card p-12 text-center text-muted-foreground border border-border/60 rounded-2xl">
              <FileAudio className="w-10 h-10 mx-auto text-muted-foreground/40 mb-2" />
              <p className="text-xs font-semibold">Selecciona una llamada de la lista para ver su conversación</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}