import json

import httpx
import pytest

from app.database.couchdb import (
    CouchDBClient,
    CouchDBConfigurationError,
    CouchDBHTTPError,
)


def make_client(handler) -> CouchDBClient:
    return CouchDBClient(
        "http://127.0.0.1:5984",
        "admin",
        "local-test-password",
        transport=httpx.MockTransport(handler),
    )


def test_database_information_uses_basic_authentication() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/finance-advisor-db"
        assert request.headers["authorization"].startswith("Basic ")
        return httpx.Response(200, json={"db_name": "finance-advisor-db", "doc_count": 3})

    result = make_client(handler).get_database_information(
        db="finance-advisor-db"
    ).get_result()

    assert result["doc_count"] == 3


def test_document_crud_uses_couchdb_http_methods_and_revision() -> None:
    calls: list[tuple[str, str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        calls.append((request.method, request.url.raw_path.decode(), body))
        if request.method == "POST":
            return httpx.Response(201, json={"ok": True, "id": "doc:1", "rev": "1-a"})
        if request.method == "GET":
            return httpx.Response(
                200, json={"_id": "doc:1", "_rev": "1-a", "value": "saved"}
            )
        if request.method == "PUT":
            return httpx.Response(201, json={"ok": True, "id": "doc:1", "rev": "2-b"})
        return httpx.Response(200, json={"ok": True, "id": "doc:1", "rev": "3-c"})

    client = make_client(handler)
    created = client.post_document(
        db="finance-advisor-db", document={"value": "saved"}
    ).get_result()
    fetched = client.get_document(
        db="finance-advisor-db", doc_id="doc:1"
    ).get_result()
    updated = client.put_document(
        db="finance-advisor-db",
        doc_id="doc:1",
        document={"_id": "doc:1", "_rev": "1-a", "value": "updated"},
    ).get_result()
    deleted = client.delete_document(
        db="finance-advisor-db", doc_id="doc:1", rev="2-b"
    ).get_result()

    assert created["ok"] is True
    assert fetched["value"] == "saved"
    assert updated["rev"] == "2-b"
    assert deleted["ok"] is True
    assert [call[0] for call in calls] == ["POST", "GET", "PUT", "DELETE"]
    assert calls[1][1].endswith("/doc%3A1")
    assert calls[2][2]["value"] == "updated"


def test_all_docs_supports_key_lookup_and_pagination() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"rows": []})

    client = make_client(handler)
    client.post_all_docs(
        db="finance-advisor-db",
        keys=["finance:user:transactions:one"],
        include_docs=True,
    )
    client.post_all_docs(
        db="finance-advisor-db",
        start_key="finance:user:transactions:",
        end_key="finance:user:transactions:\ufff0",
        inclusive_end=False,
        limit=101,
        skip=10,
        include_docs=True,
    )

    assert requests[0].method == "POST"
    assert requests[0].url.path.endswith("/_all_docs")
    assert json.loads(requests[0].content)["keys"] == [
        "finance:user:transactions:one"
    ]
    assert requests[1].method == "GET"
    assert requests[1].url.params.get("limit") == "101"
    assert requests[1].url.params.get("skip") == "10"
    assert json.loads(requests[1].url.params["startkey"]) == (
        "finance:user:transactions:"
    )


def test_bulk_docs_and_mango_find_send_expected_payloads() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=[] if "_bulk_docs" in request.url.path else {"docs": []})

    client = make_client(handler)
    client.post_bulk_docs(
        db="finance-advisor-db", bulk_docs={"docs": [{"_id": "one"}]}
    )
    client.post_find(
        db="finance-advisor-db",
        selector={"type": "transactions", "user_id": "user-1"},
        limit=50,
    )

    assert requests[0].url.path.endswith("/_bulk_docs")
    assert json.loads(requests[0].content) == {"docs": [{"_id": "one"}]}
    assert requests[1].url.path.endswith("/_find")
    assert json.loads(requests[1].content) == {
        "selector": {"type": "transactions", "user_id": "user-1"},
        "limit": 50,
    }


def test_http_errors_expose_cloudant_compatible_status_attributes() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "not_found", "reason": "missing"})

    with pytest.raises(CouchDBHTTPError) as caught:
        make_client(handler).get_document(
            db="finance-advisor-db", doc_id="missing"
        )

    assert caught.value.code == 404
    assert caught.value.status_code == 404


def test_plain_http_is_rejected_for_non_local_hosts() -> None:
    with pytest.raises(CouchDBConfigurationError):
        CouchDBClient("http://db.example.com:5984", "admin", "password")


def test_invalid_database_name_is_rejected() -> None:
    client = make_client(lambda request: httpx.Response(200, json={}))
    with pytest.raises(ValueError, match="database name"):
        client.get_database_information(db="../other-db")

def test_database_backend_selects_local_couchdb(monkeypatch) -> None:
    from app.database.cloudant import get_cloudant_client, get_database_name
    from app.database.couchdb import get_couchdb_client

    monkeypatch.setenv("DATABASE_BACKEND", "couchdb")
    monkeypatch.setenv("COUCHDB_URL", "http://127.0.0.1:5984")
    monkeypatch.setenv("COUCHDB_USERNAME", "admin")
    monkeypatch.setenv("COUCHDB_PASSWORD", "local-test-password")
    monkeypatch.setenv("COUCHDB_DATABASE", "finance-advisor-db")
    get_couchdb_client.cache_clear()

    client = get_cloudant_client()
    try:
        assert isinstance(client, CouchDBClient)
        assert get_database_name() == "finance-advisor-db"
    finally:
        client.close()
        get_couchdb_client.cache_clear()


def test_unknown_database_backend_is_rejected(monkeypatch) -> None:
    from app.database.cloudant import CloudantConfigurationError, get_database_backend

    monkeypatch.setenv("DATABASE_BACKEND", "unsupported")
    with pytest.raises(CloudantConfigurationError, match="DATABASE_BACKEND"):
        get_database_backend()
