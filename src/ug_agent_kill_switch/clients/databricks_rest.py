"""Thin REST client over the Databricks SDK's authenticated API client.

Knows how to call Databricks REST endpoints and page through lists; knows nothing about agents.
Unity Gateway service APIs (model, model provider, MCP, agent services) and service policies are
newer than most SDK releases, so every call goes through ``api_client.do`` rather than typed SDK
methods.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from urllib.parse import quote

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import NotFound as SdkNotFound


class DatabricksRest:
    def __init__(self, client: WorkspaceClient) -> None:
        self._w = client

    @property
    def workspace(self) -> WorkspaceClient:
        return self._w

    def get(self, path: str, query: dict | None = None) -> dict:
        return self._w.api_client.do("GET", path, query=query) or {}

    def get_or_none(self, path: str, query: dict | None = None) -> dict | None:
        try:
            return self.get(path, query)
        except SdkNotFound:
            return None

    def post(self, path: str, body: dict | None = None, query: dict | None = None) -> dict:
        return self._w.api_client.do("POST", path, query=query, body=body or {}) or {}

    def patch(self, path: str, body: dict, query: dict | None = None) -> dict:
        return self._w.api_client.do("PATCH", path, query=query, body=body) or {}

    def put(self, path: str, body: dict) -> dict:
        return self._w.api_client.do("PUT", path, body=body) or {}

    def delete(self, path: str) -> dict:
        return self._w.api_client.do("DELETE", path) or {}

    def paged(self, path: str, items_key: str, query: dict | None = None, page_size: int = 200) -> Iterator[dict]:
        q: dict[str, Any] = {"max_results": page_size, **(query or {})}
        while True:
            page = self.get(path, q)
            yield from page.get(items_key, [])
            token = page.get("next_page_token")
            if not token:
                return
            q["page_token"] = token

    @staticmethod
    def q(name: str) -> str:
        """URL-encode one path segment (UC names can hold hyphens and other punctuation)."""
        return quote(name, safe=".")
