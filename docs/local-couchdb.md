# Local CouchDB development

The application supports two database backends:

- `cloudant`: IBM Cloud deployment. This remains the default.
- `couchdb`: local Apache CouchDB development.

The CouchDB adapter implements the same database operations and `.get_result()` response interface used by the existing application services. Financial document IDs, user ownership checks and the existing document model are unchanged.

## 1. Start and verify CouchDB

Use the existing local container and volume. Do not remove or recreate the container if it already contains data.

```powershell
docker ps --filter "name=financial-advisor-couchdb"
Invoke-RestMethod -Uri "http://127.0.0.1:5984/_up"
```

The database used by the application is `finance-advisor-db`. It must already exist.

## 2. Configure the local application

Edit the local `.env` file. Do not commit this file.

```dotenv
DATABASE_BACKEND=couchdb
COUCHDB_URL=http://127.0.0.1:5984
COUCHDB_USERNAME=admin
COUCHDB_PASSWORD=YOUR_EXISTING_LOCAL_COUCHDB_PASSWORD
COUCHDB_DATABASE=finance-advisor-db
COUCHDB_TIMEOUT_SECONDS=15
```

Keep the existing IBM Cloudant settings in `.env.example` and Code Engine. For IBM Cloud deployment, use `DATABASE_BACKEND=cloudant` or leave the setting unset.

The local CouchDB adapter permits plain HTTP only for loopback addresses. Use HTTPS for any non-local CouchDB endpoint.

## 3. Verify the application connection

Run from the repository root with the project's virtual environment active:

```powershell
python -c "from app.main import app; from app.database.cloudant import get_cloudant_client, get_database_name, verify_document_round_trip; db=get_database_name(); client=get_cloudant_client(); print('Database:', db); print('Round trip:', verify_document_round_trip(client, db))"
```

Expected round-trip result:

```text
{'create': True, 'read': True, 'delete': True}
```

The test creates a temporary diagnostic document containing a random nonce and timestamp, reads it back, verifies it, and deletes it. It does not create financial records.

## 4. Run the application

```powershell
uvicorn main:app --reload --host 127.0.0.1 --port 8080
```

Open `http://127.0.0.1:8080/app` for the workspace and `http://127.0.0.1:8080/docs` for the API.

Keep `FINANCIAL_DATA_ENABLED=false` and `FINANCIAL_AI_ENABLED=false` until the database connection, authentication, ownership isolation and the remaining personal-use data safeguards have been reviewed.

## 5. Run database tests

```powershell
pytest tests/test_couchdb.py tests/test_cloudant.py tests/test_scoped.py tests/test_scoped_documents.py
ruff check app/database/couchdb.py app/database/cloudant.py tests/test_couchdb.py
```

The tests use mocked HTTP responses and in-memory fixtures. They do not connect to or modify the local financial database.
