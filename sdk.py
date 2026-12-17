"""Small OpenAI-compatible client that sends Guardian attribution headers."""

from __future__ import annotations

from typing import Any

import requests


class GuardianClient:
    """Route chat completions through the local Guardian proxy."""

    def __init__(
        self,
        project: str,
        agent_id: str,
        trace_id: str,
        user_id: str = "unknown",
        deploy_sha: str = "",
        base_url: str = "http://localhost:8000",
        timeout: float = 35.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.headers = {
            "x-guardian-project": project,
            "x-guardian-agent-id": agent_id,
            "x-guardian-trace-id": trace_id,
            "x-guardian-user-id": user_id,
            "x-guardian-deploy-sha": deploy_sha,
        }
        self.chat = _Chat(self)

    def create_chat_completion(self, **payload: Any) -> dict[str, Any]:
        response = requests.post(
            f"{self.base_url}/v1/chat/completions",
            headers=self.headers,
            json=payload,
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()


class _Chat:
    def __init__(self, client: GuardianClient) -> None:
        self.completions = _Completions(client)


class _Completions:
    def __init__(self, client: GuardianClient) -> None:
        self._client = client

    def create(self, **payload: Any) -> dict[str, Any]:
        return self._client.create_chat_completion(**payload)
