export class PhylaxClient {
  constructor(config = {}) {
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
        create: (payload) => this._post("/v1/chat/completions", payload),
      },
    };
    this.embeddings = {
      create: (payload) => this._post("/v1/embeddings", payload),
    };
  }

  async listModels() {
    const res = await fetch(`${this.baseUrl}/v1/models`, { headers: this.headers });
    if (!res.ok) throw new Error(`Phylax models request failed: HTTP ${res.status}`);
    return await res.json();
  }

  async reportOutcome(requestId, outcome, bearerToken) {
    const headers = bearerToken ? { ...this.headers, Authorization: `Bearer ${bearerToken}` } : this.headers;
    const res = await fetch(`${this.baseUrl}/api/requests/${encodeURIComponent(requestId)}/outcome`, {
      method: "POST",
      headers,
      body: JSON.stringify({ outcome }),
    });
    if (!res.ok) throw new Error(`Phylax outcome update failed: HTTP ${res.status}`);
    return await res.json();
  }

  async _post(path, body) {
    const res = await fetch(`${this.baseUrl}${path}`, {
      method: "POST",
      headers: this.headers,
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(`Phylax HTTP ${res.status}: ${JSON.stringify(data)}`);
    }
    return data;
  }
}
