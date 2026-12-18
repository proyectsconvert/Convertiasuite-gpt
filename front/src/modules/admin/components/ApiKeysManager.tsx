import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  Copy,
  Key,
  LayoutDashboard,
  Plus,
  RefreshCw,
  Trash2,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { apiFetch } from "../../shared/services/api";

interface ApiKey {
  id: string;
  client_name: string;
  is_active: boolean;
  created_at: string;
  tenant_id: string;
  allowed_campaign_ids: string[];
}

interface CampaignOption {
  campaign_id: string;
  campaign_name: string;
  is_active: boolean;
}

interface ApiKeysResponse {
  status: string;
  api_keys: ApiKey[];
}

interface CreateApiKeyResponse {
  status: string;
  api_key_data: {
    api_key: string;
    tenant_id: string;
  };
}

interface ApiKeyActionResponse {
  status: string;
  message?: string;
}

interface ApiKeyLogStats {
  total_requests: number;
  errors: number;
  success_rate: number;
  avg_duration_ms: number;
}

interface ApiKeyRequestLog {
  id?: string;
  endpoint: string;
  method: string;
  status_code: number;
  end_user_id?: string | null;
  duration_ms?: number | null;
  created_at?: string;
  error_detail?: string | null;
}

interface ApiKeyLogsResponse {
  status: string;
  api_key: { id: string; client_name: string };
  stats: ApiKeyLogStats;
  logs: ApiKeyRequestLog[];
}

const RAW_API_URL = import.meta.env.VITE_API_URL || "";
const API_URL =
  typeof window !== "undefined" && RAW_API_URL.includes("backend")
    ? ""
    : RAW_API_URL;
const ADMIN_BASE = `${API_URL}/admin`;
const API_KEYS_BASE = `${ADMIN_BASE}/api-keys`;

export const ApiKeysManager: React.FC = () => {
  const [apiKeys, setApiKeys] = useState<ApiKey[]>([]);
  const [loading, setLoading] = useState(true);
  const [isCreating, setIsCreating] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [newClientName, setNewClientName] = useState("");
  const [newTenantId, setNewTenantId] = useState("");
  const [campaigns, setCampaigns] = useState<CampaignOption[]>([]);
  const [newAllowedCampaignIds, setNewAllowedCampaignIds] = useState<string[]>([]);
  const [newlyCreatedKey, setNewlyCreatedKey] = useState<string | null>(null);
  const [newlyCreatedTenantId, setNewlyCreatedTenantId] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedLogsKey, setSelectedLogsKey] = useState<ApiKey | null>(null);
  const [logsLoading, setLogsLoading] = useState(false);
  const [logsStats, setLogsStats] = useState<ApiKeyLogStats | null>(null);
  const [keyLogs, setKeyLogs] = useState<ApiKeyRequestLog[]>([]);
  const navigate = useNavigate();

  const fetchApiKeys = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);

      const response = await apiFetch<ApiKeysResponse>(API_KEYS_BASE);
      setApiKeys(response.api_keys ?? []);
    } catch (err: unknown) {
      console.error("Error al cargar las API Keys:", err);
      setError(
        err instanceof Error
          ? err.message
          : "Error al cargar las API Keys",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  const fetchCampaigns = useCallback(async () => {
    try {
      const response = await apiFetch<{ campaigns: CampaignOption[] }>(
        `${ADMIN_BASE}/campaigns`,
      );
      setCampaigns((response.campaigns ?? []).filter((campaign) => campaign.is_active));
    } catch (err: unknown) {
      console.error("Error al cargar campañas para permisos de API Key:", err);
      setError(
        err instanceof Error
          ? err.message
          : "Error al cargar las campañas",
      );
    }
  }, []);

  useEffect(() => {
    void fetchApiKeys();
    void fetchCampaigns();
  }, [fetchApiKeys, fetchCampaigns]);

  const handleCreate = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();

    const clientName = newClientName.trim();
    if (!clientName || isCreating) return;

    try {
      setIsCreating(true);
      setError(null);
      setCopied(false);

      const response = await apiFetch<CreateApiKeyResponse>(API_KEYS_BASE, {
        method: "POST",
        body: JSON.stringify({
          client_name: clientName,
          tenant_id: newTenantId.trim() || null,
          allowed_campaign_ids: newAllowedCampaignIds,
        }),
      });

      setNewlyCreatedKey(response.api_key_data.api_key);
      setNewlyCreatedTenantId(response.api_key_data.tenant_id);
      setNewClientName("");
      setNewTenantId("");
      setNewAllowedCampaignIds([]);
      await fetchApiKeys();
    } catch (err: unknown) {
      console.error("Error al crear la API Key:", err);
      setError(
        err instanceof Error ? err.message : "Error al crear la API Key",
      );
    } finally {
      setIsCreating(false);
    }
  };

  const handleRevoke = async (id: string) => {
    if (revokingId) return;

    const confirmed = window.confirm(
      "¿Seguro que deseas revocar esta API Key? Los sistemas que la usen dejarán de tener acceso de inmediato.",
    );
    if (!confirmed) return;

    try {
      setRevokingId(id);
      setError(null);

      await apiFetch<ApiKeyActionResponse>(`${API_KEYS_BASE}/${id}`, {
        method: "DELETE",
      });

      await fetchApiKeys();
      if (selectedLogsKey?.id === id) {
        setSelectedLogsKey(null);
        setLogsStats(null);
        setKeyLogs([]);
      }
    } catch (err: unknown) {
      console.error("Error al revocar la API Key:", err);
      setError(
        err instanceof Error ? err.message : "Error al revocar la API Key",
      );
    } finally {
      setRevokingId(null);
    }
  };

  const fetchKeyLogs = async (apiKey: ApiKey) => {
    try {
      setSelectedLogsKey(apiKey);
      setLogsLoading(true);
      setError(null);
      const response = await apiFetch<ApiKeyLogsResponse>(
        `${API_KEYS_BASE}/${apiKey.id}/logs?limit=25`,
      );
      setLogsStats(response.stats);
      setKeyLogs(response.logs ?? []);
    } catch (err: unknown) {
      console.error("Error al cargar métricas de API Key:", err);
      setError(
        err instanceof Error
          ? err.message
          : "Error al cargar métricas de latencia",
      );
    } finally {
      setLogsLoading(false);
    }
  };

  const copyToClipboard = async () => {
    if (!newlyCreatedKey) return;

    try {
      await navigator.clipboard.writeText(newlyCreatedKey);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 3000);
    } catch (err: unknown) {
      console.error("Error al copiar la API Key:", err);
      setError("No se pudo copiar la llave. Cópiala manualmente.");
    }
  };

  if (loading) {
    return (
      <div className="p-8 text-center text-muted-foreground">
        Cargando llaves...
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-5xl p-4 text-foreground sm:p-6">
      <div className="mb-6 flex flex-wrap justify-end gap-3">
        <button
          type="button"
          onClick={() => navigate("/app/admin")}
          className="flex items-center gap-2 rounded-xl border border-border px-4 py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
        >
          <LayoutDashboard className="h-4 w-4" />
          Dashboard admin
        </button>

        <button
          type="button"
          onClick={() => navigate("/app/chat")}
          className="flex items-center gap-2 rounded-xl border border-border px-4 py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
        >
          <ArrowLeft className="h-4 w-4" />
          Volver al chat
        </button>
      </div>

      <header className="mb-8">
        <h2 className="mb-2 flex items-center gap-2 text-2xl font-bold text-foreground">
          <Key className="h-6 w-6 text-primary" />
          API Keys
        </h2>
        <p className="text-muted-foreground">
          Gestiona las llaves de acceso para que sistemas externos (CRMs, bots,
          etc.) puedan conectarse a OlivIA.
        </p>
      </header>

      {error && (
        <div
          role="alert"
          className="mb-6 flex items-start gap-2 rounded-xl border border-red-300 bg-red-50 p-4 text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200"
        >
          <AlertCircle className="mt-0.5 h-5 w-5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {newlyCreatedKey && (
        <section className="mb-8 rounded-xl border border-green-300 bg-green-50 p-4 shadow-sm dark:border-green-900 dark:bg-green-950/30 sm:p-6">
          <h3 className="mb-2 flex items-center gap-2 font-semibold text-green-900 dark:text-green-200">
            <CheckCircle2 className="h-5 w-5" />
            API Key generada con éxito
          </h3>
          <p className="mb-4 text-sm text-green-800 dark:text-green-300">
            Por seguridad, esta es la única vez que verás la llave completa.
            Cópiala y guárdala en un lugar seguro.
          </p>

          <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
            <code className="min-w-0 flex-1 break-all rounded border border-green-300 bg-white px-4 py-3 text-sm text-gray-800 dark:border-green-800 dark:bg-gray-950 dark:text-gray-100">
              {newlyCreatedKey}
            </code>
            <button
              type="button"
              onClick={() => void copyToClipboard()}
              className="inline-flex shrink-0 items-center justify-center gap-2 rounded-lg bg-green-700 px-4 py-3 text-white transition-colors hover:bg-green-800"
            >
              {copied ? (
                <CheckCircle2 className="h-4 w-4" />
              ) : (
                <Copy className="h-4 w-4" />
              )}
              {copied ? "Copiado" : "Copiar"}
            </button>
          </div>

          {newlyCreatedTenantId && (
            <p className="mt-3 break-all text-sm text-green-900 dark:text-green-200">
              Tenant ID (guárdalo para reutilizar este tenant):{" "}
              <code>{newlyCreatedTenantId}</code>
            </p>
          )}

          <button
            type="button"
            onClick={() => {
              setNewlyCreatedKey(null);
              setCopied(false);
            }}
            className="mt-4 text-sm text-green-800 underline hover:text-green-950 dark:text-green-300 dark:hover:text-green-100"
          >
            Ya la he guardado, cerrar
          </button>
        </section>
      )}

      <section className="mb-8 overflow-hidden rounded-xl border border-border bg-card text-card-foreground shadow-sm">
        <div className="border-b border-border bg-muted/50 p-5">
          <h3 className="font-semibold text-foreground">Generar nueva llave</h3>
        </div>

        <div className="p-5">
          <form
            onSubmit={handleCreate}
            className="flex flex-col items-stretch gap-4"
          >
            <div>
              <label
                htmlFor="client-name"
                className="mb-1 block text-sm font-medium text-foreground"
              >
                Nombre del cliente o integración
              </label>
              <input
                id="client-name"
                type="text"
                placeholder="Ej. CRM Salesforce, Bot de WhatsApp..."
                value={newClientName}
                onChange={(event) => setNewClientName(event.target.value)}
                className="w-full rounded-lg border border-border bg-background px-4 py-2 text-foreground outline-none transition-all placeholder:text-muted-foreground focus:ring-2 focus:ring-ring"
                maxLength={120}
                required
              />
            </div>

            <div>
              <label
                htmlFor="tenant-id"
                className="mb-1 block text-sm font-medium text-foreground"
              >
                Tenant ID existente (opcional)
              </label>
              <input
                id="tenant-id"
                type="text"
                placeholder="Vacío para crear un tenant nuevo"
                value={newTenantId}
                onChange={(event) => setNewTenantId(event.target.value)}
                className="w-full rounded-lg border border-border bg-background px-4 py-2 font-mono text-sm text-foreground outline-none transition-all placeholder:text-muted-foreground focus:ring-2 focus:ring-ring"
              />
            </div>

            <div>
              <label
                htmlFor="allowed-campaigns"
                className="mb-1 block text-sm font-medium text-foreground"
              >
                Campañas autorizadas
              </label>
              <select
                id="allowed-campaigns"
                multiple
                value={newAllowedCampaignIds}
                onChange={(event) =>
                  setNewAllowedCampaignIds(
                    Array.from(event.currentTarget.selectedOptions, (option) => option.value),
                  )
                }
                className="min-h-28 w-full rounded-lg border border-border bg-background px-3 py-2 text-foreground outline-none focus:ring-2 focus:ring-ring"
              >
                {campaigns.map((campaign) => (
                  <option key={campaign.campaign_id} value={campaign.campaign_id}>
                    {campaign.campaign_name}
                  </option>
                ))}
              </select>
              <p className="mt-1 text-xs text-muted-foreground">
                Mantén Ctrl (Windows) o Cmd (Mac) para elegir varias. Sin selección, no tendrá acceso a campañas.
              </p>
            </div>

            <button
              type="submit"
              disabled={!newClientName.trim() || isCreating}
              className="flex h-[42px] items-center justify-center gap-2 self-start rounded-lg bg-primary px-6 py-2 font-medium text-primary-foreground transition-colors hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Plus className="h-4 w-4" />
              {isCreating ? "Generando..." : "Generar llave"}
            </button>
          </form>
        </div>
      </section>

      <section className="overflow-hidden rounded-xl border border-border bg-card text-card-foreground shadow-sm">
        <div className="border-b border-border bg-muted/50 p-5">
          <h3 className="font-semibold text-foreground">Llaves</h3>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-border bg-muted/50 text-sm text-muted-foreground">
                <th scope="col" className="p-4 font-medium">
                  Cliente / Integración
                </th>
                <th scope="col" className="p-4 font-medium">
                  Estado
                </th>
                <th scope="col" className="p-4 font-medium">
                  Fecha de creación
                </th>
                <th scope="col" className="p-4 text-right font-medium">
                  Acciones
                </th>
              </tr>
            </thead>

            <tbody>
              {apiKeys.length === 0 ? (
                <tr>
                  <td
                    colSpan={4}
                    className="p-8 text-center text-muted-foreground"
                  >
                    No hay API Keys generadas.
                  </td>
                </tr>
              ) : (
                apiKeys.map((apiKey) => (
                  <tr
                    key={apiKey.id}
                    className="border-b border-border transition-colors last:border-b-0 hover:bg-muted/30"
                  >
                    <td className="p-4">
                      <div className="break-words font-medium text-foreground">
                        {apiKey.client_name}
                      </div>
                      <div className="mt-1 font-mono text-xs text-muted-foreground">
                        ID: {apiKey.id.split("-")[0]}...
                      </div>
                      <div className="mt-1 break-all font-mono text-xs text-muted-foreground">
                        Tenant: {apiKey.tenant_id}
                      </div>
                      <div className="mt-1 text-xs text-muted-foreground">
                        Campañas autorizadas: {apiKey.allowed_campaign_ids?.length ?? 0}
                      </div>
                    </td>

                    <td className="p-4">
                      {apiKey.is_active ? (
                        <span className="inline-flex items-center rounded-full bg-green-100 px-2.5 py-0.5 text-xs font-medium text-green-800 dark:bg-green-900/40 dark:text-green-200">
                          Activa
                        </span>
                      ) : (
                        <span className="inline-flex items-center rounded-full bg-red-100 px-2.5 py-0.5 text-xs font-medium text-red-800 dark:bg-red-900/40 dark:text-red-200">
                          Revocada
                        </span>
                      )}
                    </td>

                    <td className="whitespace-nowrap p-4 text-sm text-muted-foreground">
                      {apiKey.created_at
                        ? new Date(apiKey.created_at).toLocaleDateString()
                        : "—"}
                    </td>

                    <td className="p-4 text-right">
                      <div className="inline-flex items-center justify-end gap-2">
                        <button
                          type="button"
                          onClick={() => void fetchKeyLogs(apiKey)}
                          title="Ver métricas y latencia"
                          className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-muted"
                        >
                          <Activity className="h-3.5 w-3.5 text-primary" />
                          <span>Métricas</span>
                        </button>
                        {apiKey.is_active && (
                          <button
                            type="button"
                            onClick={() => void handleRevoke(apiKey.id)}
                            disabled={revokingId !== null}
                            title="Revocar acceso"
                            className="inline-flex items-center gap-1 rounded-lg p-2 text-sm text-red-600 transition-colors hover:bg-red-50 hover:text-red-700 disabled:cursor-not-allowed disabled:opacity-50 dark:text-red-400 dark:hover:bg-red-950/40 dark:hover:text-red-300"
                          >
                            <Trash2 className="h-4 w-4" />
                            <span>
                              {revokingId === apiKey.id
                                ? "Revocando..."
                                : "Revocar"}
                            </span>
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {selectedLogsKey && (
        <section className="mt-8 overflow-hidden rounded-xl border border-border bg-card text-card-foreground shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-muted/50 p-5">
            <div>
              <h3 className="flex items-center gap-2 font-semibold text-foreground">
                <Clock className="h-4 w-4 text-primary" />
                Métricas y Tardanza — {selectedLogsKey.client_name}
              </h3>
              <p className="mt-0.5 text-xs text-muted-foreground">
                Latencia y estado de las últimas peticiones recibidas por la API externa.
              </p>
            </div>
            <button
              type="button"
              onClick={() => void fetchKeyLogs(selectedLogsKey)}
              disabled={logsLoading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-muted disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${logsLoading ? "animate-spin" : ""}`} />
              Actualizar
            </button>
          </div>

          {logsLoading && !logsStats ? (
            <div className="p-8 text-center text-sm text-muted-foreground">
              Cargando métricas...
            </div>
          ) : (
            <div className="space-y-5 p-5">
              {logsStats && (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <div className="rounded-lg border border-border bg-background p-3">
                    <p className="text-xs text-muted-foreground">Total Peticiones</p>
                    <p className="mt-1 text-xl font-bold">{logsStats.total_requests}</p>
                  </div>
                  <div className="rounded-lg border border-border bg-background p-3">
                    <p className="text-xs text-muted-foreground">Tardanza Promedio</p>
                    <p className="mt-1 text-xl font-bold text-primary">
                      {logsStats.avg_duration_ms} ms
                    </p>
                  </div>
                  <div className="rounded-lg border border-border bg-background p-3">
                    <p className="text-xs text-muted-foreground">Tasa de Éxito</p>
                    <p className="mt-1 text-xl font-bold text-emerald-600 dark:text-emerald-400">
                      {logsStats.success_rate}%
                    </p>
                  </div>
                  <div className="rounded-lg border border-border bg-background p-3">
                    <p className="text-xs text-muted-foreground">Errores</p>
                    <p className="mt-1 text-xl font-bold text-red-600 dark:text-red-400">
                      {logsStats.errors}
                    </p>
                  </div>
                </div>
              )}

              <div className="overflow-x-auto rounded-lg border border-border">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-border bg-muted/50 text-muted-foreground">
                      <th className="p-3 font-medium">Fecha</th>
                      <th className="p-3 font-medium">Endpoint</th>
                      <th className="p-3 font-medium">Usuario Final</th>
                      <th className="p-3 font-medium">Estado</th>
                      <th className="p-3 text-right font-medium">Tardanza</th>
                    </tr>
                  </thead>
                  <tbody>
                    {keyLogs.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="p-6 text-center text-muted-foreground">
                          Esta API Key aún no tiene peticiones registradas.
                        </td>
                      </tr>
                    ) : (
                      keyLogs.map((log, idx) => (
                        <tr
                          key={log.id ?? `${log.created_at}-${idx}`}
                          className="border-b border-border last:border-b-0 hover:bg-muted/30"
                        >
                          <td className="whitespace-nowrap p-3 text-muted-foreground">
                            {log.created_at
                              ? new Date(log.created_at).toLocaleString()
                              : "—"}
                          </td>
                          <td className="p-3 font-mono">
                            {log.method} {log.endpoint}
                          </td>
                          <td className="p-3 text-muted-foreground">
                            {log.end_user_id || "—"}
                          </td>
                          <td className="p-3">
                            <span
                              className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                                log.status_code < 400
                                  ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                                  : "bg-red-500/10 text-red-600 dark:text-red-400"
                              }`}
                            >
                              {log.status_code}
                            </span>
                          </td>
                          <td className="p-3 text-right font-mono font-semibold">
                            {log.duration_ms != null ? `${log.duration_ms} ms` : "—"}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  );
};
