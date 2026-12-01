"""Local Apache CouchDB adapter with the Cloudant SDK-compatible interface."""

from __future__ import annotations

from functools import lru_cache
import re
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from app.core.config import get_setting


class CouchDBConfigurationError(ValueError):
    """Raised when local CouchDB connection settings are invalid."""


class CouchDBHTTPError(RuntimeError):
    """HTTP error compatible with the status checks used by database services."""

    def __init__(self, status_code: int, error: str | None = None) -> None:
        self.code = status_code
        self.status_code = status_code
        self.error = error or "database_error"
        super().__init__(f"CouchDB request failed with HTTP {status_code} ({self.error}).")


class CouchDBResponse:
    """Small response wrapper matching the Cloudant SDK's get_result interface."""

    def __init__(self, result: Any) -> None:
        self._result = result

    def get_result(self) -> Any:
        return self._result


class CouchDBClient:
    """Synchronous CouchDB HTTP client exposing the operations used by this app."""

    def __init__(
        self,
        url: str,
        username: str,
        password: str,
        *,
        timeout: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        parsed = urlsplit(url.strip())
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise CouchDBConfigurationError("COUCHDB_URL must be a valid HTTP(S) endpoint.")
        if parsed.scheme == "http" and parsed.hostname not in {
            "localhost",
            "127.0.0.1",
            "::1",
        }:
            raise CouchDBConfigurationError(
                "COUCHDB_URL must use HTTPS unless it points to localhost."
            )
        if not username.strip() or not password:
            raise CouchDBConfigurationError(
                "COUCHDB_USERNAME and COUCHDB_PASSWORD must be configured."
            )
        self._http = httpx.Client(
            base_url=url.strip().rstrip("/"),
            auth=(username.strip(), password),
            timeout=timeout,
            transport=transport,
            headers={"Accept": "application/json"},
        )

    def close(self) -> None:
        self._http.close()

    @staticmethod
    def _database_path(database: str) -> str:
        if not isinstance(database, str) or not re.fullmatch(
            r"[a-z][a-z0-9_$()+/-]*", database
        ):
            raise ValueError("Invalid CouchDB database name.")
        return f"/{quote(database, safe='')}"

    @staticmethod
    def _document_path(database: str, document_id: str) -> str:
        return (
            f"{CouchDBClient._database_path(database)}/"
            f"{quote(document_id, safe='')}"
        )

    def _request(self, method: str, path: str, **kwargs: Any) -> CouchDBResponse:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise RuntimeError("CouchDB request timed out.") from exc
        except httpx.RequestError as exc:
            raise RuntimeError("CouchDB connection failed.") from exc

        if response.is_error:
            try:
                payload = response.json()
            except ValueError:
                payload = {}
            error = payload.get("error") if isinstance(payload, dict) else None
            raise CouchDBHTTPError(response.status_code, error)

        if response.status_code == 204 or not response.content:
            return CouchDBResponse({})
        try:
            return CouchDBResponse(response.json())
        except ValueError as exc:
            raise RuntimeError("CouchDB returned an invalid JSON response.") from exc

    def get_database_information(self, *, db: str) -> CouchDBResponse:
        return self._request("GET", self._database_path(db))

    def post_document(self, *, db: str, document: dict) -> CouchDBResponse:
        return self._request("POST", self._database_path(db), json=document)

    def get_document(self, *, db: str, doc_id: str) -> CouchDBResponse:
        return self._request("GET", self._document_path(db, doc_id))

    def put_document(
        self, *, db: str, doc_id: str, document: dict
    ) -> CouchDBResponse:
        return self._request(
            "PUT", self._document_path(db, doc_id), json=document
        )

    def delete_document(
        self, *, db: str, doc_id: str, rev: str
    ) -> CouchDBResponse:
        return self._request(
            "DELETE",
            self._document_path(db, doc_id),
            params={"rev": rev},
        )

    def post_all_docs(self, *, db: str, **parameters: Any) -> CouchDBResponse:
        path = f"{self._database_path(db)}/_all_docs"
        include_docs = parameters.pop("include_docs", False)
        query: dict[str, Any] = {"include_docs": str(bool(include_docs)).lower()}
        keys = parameters.pop("keys", None)

        if keys is not None:
            return self._request("POST", path, params=query, json={"keys": keys})

        parameter_names = {
            "start_key": "startkey",
            "end_key": "endkey",
            "inclusive_end": "inclusive_end",
            "limit": "limit",
            "skip": "skip",
            "descending": "descending",
        }
        for source, target in parameter_names.items():
            if source not in parameters:
                continue
            value = parameters[source]
            if source in {"start_key", "end_key"}:
                import json

                value = json.dumps(value, ensure_ascii=False)
            elif isinstance(value, bool):
                value = str(value).lower()
            query[target] = value
        return self._request("GET", path, params=query)

    def post_bulk_docs(self, *, db: str, bulk_docs: dict) -> CouchDBResponse:
        return self._request(
            "POST", f"{self._database_path(db)}/_bulk_docs", json=bulk_docs
        )

    def post_find(self, *, db: str, selector: dict, **parameters: Any) -> CouchDBResponse:
        payload = {"selector": selector, **parameters}
        return self._request(
            "POST", f"{self._database_path(db)}/_find", json=payload
        )


@lru_cache(maxsize=1)
def get_couchdb_client() -> CouchDBClient:
    """Create and cache the configured local CouchDB client."""
    url = get_setting("COUCHDB_URL", "http://127.0.0.1:5984")
    username = get_setting("COUCHDB_USERNAME", "admin")
    password = get_setting("COUCHDB_PASSWORD")
    timeout_value = get_setting("COUCHDB_TIMEOUT_SECONDS", "15")
    try:
        timeout = float(timeout_value or "15")
    except ValueError as exc:
        raise CouchDBConfigurationError(
            "COUCHDB_TIMEOUT_SECONDS must be a number."
        ) from exc
    if timeout <= 0:
        raise CouchDBConfigurationError("COUCHDB_TIMEOUT_SECONDS must be positive.")
    return CouchDBClient(url or "", username or "", password or "", timeout=timeout)
