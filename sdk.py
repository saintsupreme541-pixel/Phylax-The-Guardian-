"""Sync and async OpenAI-compatible Python SDKs for the Phylax AI Cost Guardian proxy."""

from __future__ import annotations

from typing import Any

import httpx
import requests


def _build_headers(
    *,
    project: str,
    agent_id: str,
    trace_id: str,
    user_id: str,
    deploy_sha: str,
    org_id: str,
    api_key: str,
    auto_route: bool,
) -> dict[str, str]:
    headers = {
        "x-guardian-project": project,
        "x-guardian-agent-id": agent_id,
        "x-guardian-trace-id": trace_id,
        "x-guardian-user-id": user_id,
        "x-guardian-deploy-sha": deploy_sha,
        "x-phylax-org-id": org_id,
    }
    if api_key:
        headers["x-api-key"] = api_key
    if auto_route:
        headers["x-phylax-auto-route"] = "true"
    return headers


class GuardianClient:
    """Synchronous OpenAI-compatible client routing requests through Phylax."""

    def __init__(
        self,
        project: str = "Support-Bot",
        agent_id: str = "default-agent",
        trace_id: str = "sdk-trace",
        user_id: str = "unknown",
        deploy_sha: str = "",
        org_id: str = "default-org",
        api_key: str = "",
        auto_route: bool = False,
        base_url: str = "http://localhost:8000",
        timeout: float = 35.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.headers = _build_headers(
            project=project,
            agent_id=agent_id,
            trace_id=trace_id,
            user_id=user_id,
            deploy_sha=deploy_sha,
            org_id=org_id,
            api_key=api_key,
            auto_route=auto_route,
        )
        self.chat = _Chat(self)
        self.embeddings = _Embeddings(self)
        self.models = _Models(self)

    def create_chat_completion(self, **payload: Any) -> dict[str, Any]:
        headers = dict(self.headers)
        if "outcome" in payload and payload["outcome"]:
            headers["x-phylax-outcome"] = str(payload["outcome"])
        response = requests.post(
            f"{self.base_url}/v1/chat/completions",
            headers=headers,
            json=payload,
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()

    def create_embedding(self, **payload: Any) -> dict[str, Any]:
        response = requests.post(
            f"{self.base_url}/v1/embeddings",
            headers=self.headers,
            json=payload,
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()

    def list_models(self) -> dict[str, Any]:
        response = requests.get(f"{self.base_url}/v1/models", headers=self.headers, timeout=self.timeout)
        response.raise_for_status()
        return response.json()

    def report_outcome(self, request_id: str, outcome: str, *, bearer_token: str = "") -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {bearer_token}"} if bearer_token else dict(self.headers)
        response = requests.post(
            f"{self.base_url}/api/requests/{request_id}/outcome",
            headers=headers,
            json={"outcome": outcome},
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()


class AsyncGuardianClient:
    """Asynchronous OpenAI-compatible client routing requests through Phylax."""

    def __init__(
        self,
        project: str = "Support-Bot",
        agent_id: str = "default-agent",
        trace_id: str = "sdk-trace",
        user_id: str = "unknown",
        deploy_sha: str = "",
        org_id: str = "default-org",
        api_key: str = "",
        auto_route: bool = False,
        base_url: str = "http://localhost:8000",
        timeout: float = 35.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.headers = _build_headers(
            project=project,
            agent_id=agent_id,
            trace_id=trace_id,
            user_id=user_id,
            deploy_sha=deploy_sha,
            org_id=org_id,
            api_key=api_key,
            auto_route=auto_route,
        )
        self.chat = _AsyncChat(self)
        self.embeddings = _AsyncEmbeddings(self)

    async def create_chat_completion(self, **payload: Any) -> dict[str, Any]:
        headers = dict(self.headers)
        if "outcome" in payload and payload["outcome"]:
            headers["x-phylax-outcome"] = str(payload["outcome"])
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/v1/chat/completions",
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
            return response.json()

    async def create_embedding(self, **payload: Any) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/v1/embeddings",
                headers=self.headers,
                json=payload,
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


class _Embeddings:
    def __init__(self, client: GuardianClient) -> None:
        self._client = client

    def create(self, **payload: Any) -> dict[str, Any]:
        return self._client.create_embedding(**payload)


class _Models:
    def __init__(self, client: GuardianClient) -> None:
        self._client = client

    def list(self) -> dict[str, Any]:
        return self._client.list_models()


class _AsyncChat:
    def __init__(self, client: AsyncGuardianClient) -> None:
        self.completions = _AsyncCompletions(client)


class _AsyncCompletions:
    def __init__(self, client: AsyncGuardianClient) -> None:
        self._client = client

    async def create(self, **payload: Any) -> dict[str, Any]:
        return await self._client.create_chat_completion(**payload)


class _AsyncEmbeddings:
    def __init__(self, client: AsyncGuardianClient) -> None:
        self._client = client

    async def create(self, **payload: Any) -> dict[str, Any]:
        return await self._client.create_embedding(**payload)
