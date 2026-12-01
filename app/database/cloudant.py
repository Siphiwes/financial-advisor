"""Database backend selection and safe connectivity diagnostics.

The historical get_cloudant_client name is retained for compatibility with
existing application services. It returns the configured Cloudant or CouchDB
client according to DATABASE_BACKEND.
"""

from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import uuid4

from ibm_cloud_sdk_core.authenticators import IAMAuthenticator
from ibmcloudant.cloudant_v1 import CloudantV1

from app.core.config import get_setting
from app.database.couchdb import CouchDBClient, CouchDBConfigurationError, get_couchdb_client

DEFAULT_DATABASE = "finance-advisor-db"
SUPPORTED_DATABASE_BACKENDS = {"cloudant", "couchdb"}


class CloudantConfigurationError(ValueError):
    """Raised when required database configuration is missing or invalid."""


class CloudantDiagnosticError(RuntimeError):
    """Raised when a database diagnostic cannot be verified."""


def get_database_backend() -> str:
    """Return the selected database backend."""
    backend = (get_setting("DATABASE_BACKEND", "cloudant") or "cloudant").strip().lower()
    if backend not in SUPPORTED_DATABASE_BACKENDS:
        raise CloudantConfigurationError(
            "DATABASE_BACKEND must be either 'cloudant' or 'couchdb'."
        )
    return backend


def get_database_name() -> str:
    """Return the database name for the selected backend."""
    backend = get_database_backend()
    setting = "COUCHDB_DATABASE" if backend == "couchdb" else "CLOUDANT_DATABASE"
    database = get_setting(setting, DEFAULT_DATABASE)
    if not database or not database.strip():
        raise CloudantConfigurationError(f"{setting} is not configured.")
    return database.strip()


def get_cloudant_client() -> CloudantV1 | CouchDBClient:
    """Return the configured database client, preserving the existing call interface."""
    if get_database_backend() == "couchdb":
        try:
            return get_couchdb_client()
        except CouchDBConfigurationError as exc:
            raise CloudantConfigurationError(str(exc)) from exc

    api_key = get_setting("CLOUDANT_API_KEY")
    service_url = get_setting("CLOUDANT_URL")

    if not api_key or not api_key.strip():
        raise CloudantConfigurationError("CLOUDANT_API_KEY is not configured.")
    if not service_url or not service_url.strip():
        raise CloudantConfigurationError("CLOUDANT_URL is not configured.")

    parsed_url = urlsplit(service_url.strip())
    if (
        parsed_url.scheme != "https"
        or not parsed_url.hostname
        or parsed_url.username
        or parsed_url.password
        or parsed_url.query
        or parsed_url.fragment
    ):
        raise CloudantConfigurationError("CLOUDANT_URL must be a valid HTTPS service URL.")

    client = CloudantV1(IAMAuthenticator(api_key.strip()))
    client.set_service_url(service_url.strip().rstrip("/"))
    return client


def verify_document_round_trip(
    client: CloudantV1 | CouchDBClient,
    database: str,
) -> dict[str, bool]:
    """Create, read, verify and delete a temporary non-financial diagnostic document."""
    nonce = uuid4().hex
    probe_document = {
        "type": "connection_diagnostic",
        "probe_nonce": nonce,
        "created_at": datetime.now(UTC).isoformat(),
    }

    document_id: str | None = None
    try:
        created = client.post_document(db=database, document=probe_document).get_result()
        document_id = created.get("id")
        if not document_id or not created.get("rev"):
            raise CloudantDiagnosticError("The database did not confirm document creation.")

        retrieved = client.get_document(db=database, doc_id=document_id).get_result()
        if retrieved.get("probe_nonce") != nonce:
            raise CloudantDiagnosticError("The diagnostic document could not be verified.")

        revision = retrieved.get("_rev")
        if not revision:
            raise CloudantDiagnosticError("The database did not return the document revision.")

        deleted = client.delete_document(
            db=database,
            doc_id=document_id,
            rev=revision,
        ).get_result()
        if deleted.get("ok") is not True:
            raise CloudantDiagnosticError("The database did not confirm document deletion.")

        return {"create": True, "read": True, "delete": True}
    except Exception:
        if document_id:
            try:
                current = client.get_document(db=database, doc_id=document_id).get_result()
                current_revision = current.get("_rev")
                if current_revision:
                    client.delete_document(
                        db=database,
                        doc_id=document_id,
                        rev=current_revision,
                    ).get_result()
            except Exception:
                pass
        raise
