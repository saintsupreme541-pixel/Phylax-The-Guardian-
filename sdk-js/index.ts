export interface PhylaxConfig {
  baseUrl?: string;
  apiKey?: string;
  project?: string;
  agentId?: string;
  traceId?: string;
  userId?: string;
  orgId?: string;
  deploySha?: string;
  autoRoute?: boolean;
}

export interface ChatMessage {
  role: "system" | "user" | "assistant" | "tool";
  content: string;
}

export interface ChatCompletionRequest {
  model: string;
  messages: ChatMessage[];
  stream?: boolean;
  max_tokens?: number;
  outcome?: "success" | "failure";
  auto_route?: boolean;
  [key: string]: unknown;
}

export class PhylaxClient {
  private readonly baseUrl: string;
  private readonly headers: Record<string, string>;

  public readonly chat: {
    completions: {
      create: (payload: ChatCompletionRequest) => Promise<Record<string, unknown>>;
    };
  };

  public readonly embeddings: {
    create: (payload: { model?: string; input: string | string[] }) => Promise<Record<string, unknown>>;
  };

  constructor(config: PhylaxConfig = {}) {
    this.baseUrl = (config.baseUrl ?? "http://localhost:8000").replace(/\/+$/, "");
    this.headers = {
      "Content-Type": "application/json",
      "x-guardian-project": config.project ?? "Support-Bot",
      "x-guardian-agent-id": config.agentId ?? "default-agent",
      "x-guardian-trace-id": config.traceId ?? `js-${Date.now()}`,
      "x-guardian-user-id": config.userId ?? "unknown",
      "x-phylax-org-id": config.orgId ?? "default-org",
    };
    if (config.deploySha) this.headers["x-guardian-deploy-sha"] = config.deploySha;
    if (config.apiKey) this.headers["x-api-key"] = config.apiKey;
    if (config.autoRoute) this.headers["x-phylax-auto-route"] = "true";

    this.chat = {
      completions: {
        create: (payload) => this.post("/v1/chat/completions", payload),
      },
    };
    this.embeddings = {
      create: (payload) => this.post("/v1/embeddings", payload),
    };
  }

  async listModels(): Promise<Record<string, unknown>> {
    const res = await fetch(`${this.baseUrl}/v1/models`, { headers: this.headers });
    if (!res.ok) throw new Error(`Phylax models request failed: HTTP ${res.status}`);
    return (await res.json()) as Record<string, unknown>;
  }

  async reportOutcome(requestId: string, outcome: "success" | "failure", bearerToken?: string): Promise<Record<string, unknown>> {
    const headers = bearerToken ? { ...this.headers, Authorization: `Bearer ${bearerToken}` } : this.headers;
    const res = await fetch(`${this.baseUrl}/api/requests/${encodeURIComponent(requestId)}/outcome`, {
      method: "POST",
      headers,
      body: JSON.stringify({ outcome }),
    });
    if (!res.ok) throw new Error(`Phylax outcome update failed: HTTP ${res.status}`);
    return (await res.json()) as Record<string, unknown>;
  }

  private async post(path: string, body: Record<string, unknown>): Promise<Record<string, unknown>> {
    const res = await fetch(`${this.baseUrl}${path}`, {
      method: "POST",
      headers: this.headers,
      body: JSON.stringify(body),
    });
    const data = (await res.json()) as Record<string, unknown>;
    if (!res.ok) {
      throw new Error(`Phylax HTTP ${res.status}: ${JSON.stringify(data)}`);
    }
    return data;
  }
}
