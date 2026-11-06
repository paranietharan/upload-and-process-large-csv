# Local CSV imports through S3

The API and PostgreSQL run locally. A browser requests a temporary S3 upload URL,
uploads the CSV directly to S3, then tells the API to process the job. A worker
inside the API streams the CSV into PostgreSQL in batches and deletes the CSV
only after the database transaction commits. No Lambda or cloud worker is needed.

## Setup

Requires Python 3.12+, uv, Docker, and an existing private S3 bucket.

```bash
docker compose up -d postgres
cd uploader-api
cp .env.example .env
uv sync
uv run fastapi dev app/main.py
```

Set the real bucket name and region in `.env`. Configure AWS credentials using
an AWS profile, environment variables, or the standard AWS credential chain.
The example database URL matches Docker Compose; update existing `.env` files too.
API docs: http://127.0.0.1:8000/docs.

Fresh Docker volumes initialize both SQL files automatically. For an existing
database, apply the additive migration from the repository root before starting:

```bash
docker compose exec -T postgres psql -U admin -d student_db < database/002_local_imports.sql
```

## Upload flow

From the repository root, upload the included test CSV and queue processing:

```bash
bash scripts/upload-csv.sh
# Or provide your own file:
bash scripts/upload-csv.sh /absolute/path/to/students.csv
```

The helper requests a fresh URL and requires an HTTP 200 upload response before
starting processing. Generated URLs use the bucket's regional hostname, following
[Boto3 presigning guidance](https://docs.aws.amazon.com/boto3/latest/guide/s3-presigned-urls.html).
Keep `AWS_REGION` set to the bucket's actual region and restart the API after changes.

1. `POST /api/v1/student-imports/upload-url` creates a PENDING job and returns
   `job_id`, `object_key`, `upload_url`, `headers`, and `expires_in` (300 seconds).
2. PUT the file to `upload_url` using the exact returned headers. The URL is a
   temporary credential: keep it private. Its expiry does not delete the file.
3. After the PUT succeeds, call `POST /api/v1/student-imports/{job_id}/process`.
   The API checks S3, records the object version/ETag, and returns HTTP 202.
4. Poll `GET /api/v1/student-imports/{job_id}`. The local worker picks up queued
   jobs every five seconds. `status=COMPLETED` means the data was committed;
   `s3_deleted_at` confirms S3 cleanup. `cleanup_error` explains pending cleanup.

Example commands (replace placeholders with the response values):

```bash
curl -X POST http://127.0.0.1:8000/api/v1/student-imports/upload-url
curl --fail-with-body -X PUT 'UPLOAD_URL' \
  -H 'Content-Type: text/csv' -H 'If-None-Match: *' --upload-file students.csv
curl -X POST http://127.0.0.1:8000/api/v1/student-imports/JOB_ID/process
curl http://127.0.0.1:8000/api/v1/student-imports/JOB_ID
```

Browser example:

```javascript
const api = 'http://127.0.0.1:8000/api/v1/student-imports';
const ticketResponse = await fetch(`${api}/upload-url`, { method: 'POST' });
if (!ticketResponse.ok) throw new Error('Could not create upload');
const ticket = await ticketResponse.json();
const uploaded = await fetch(ticket.upload_url, {
  method: 'PUT', headers: ticket.headers, body: file // a browser File
});
if (!uploaded.ok) throw new Error('S3 upload failed');
const queued = await fetch(`${api}/${ticket.job_id}/process`, { method: 'POST' });
if (!queued.ok) throw new Error('Could not queue import');
// Poll GET `${api}/${ticket.job_id}` until COMPLETED or FAILED.
```

The bucket must allow your browser origin in its CORS configuration:

```json
[{"AllowedOrigins":["http://localhost:3000","http://localhost:5173"],
  "AllowedMethods":["PUT"],"AllowedHeaders":["content-type","if-none-match"],
  "ExposeHeaders":["ETag"],"MaxAgeSeconds":300}]
```

Set API `CORS_ORIGINS` to your frontend origins too. The API's AWS identity needs
`s3:PutObject`, `s3:GetObject`, and `s3:DeleteObject` for the bucket's `imports/*`
prefix. For versioned buckets also grant `s3:GetObjectVersion` and
`s3:DeleteObjectVersion`; cleanup removes the imported version. Configure these
permissions in AWS; no cloud resources are created by this project.

## CSV and failure behavior

```csv
student_id,first_name,last_name,email
ST001,Ada,Lovelace,ada@example.com
ST002,Alan,Turing,alan@example.com
```

Exactly these headers are required (any order). UTF-8, UTF-8 BOM, quoted commas,
quoted newlines, and CRLF are supported. Fields are trimmed and required; maximum
lengths are 50, 100, 100, and 255 characters respectively. NULs, malformed rows,
invalid UTF-8, and empty/header-only files fail validation. Blank lines are ignored.

Rows are upserted by `student_id`; the last occurrence in a file wins. Batches
(default 1,000 rows) share one transaction: any failure rolls back the entire
import. Memory holds only a batch and the current CSV record. The worker limits
file size to 1 GiB by default; this does not limit bytes uploaded to S3. The
presigned PUT flow does not implement multipart uploads.

Queued and interrupted imports resume when the API restarts. Failed imports keep
the CSV: fix infrastructure issues and call `/process` again, or request a new
job to upload a corrected file. A completed job is never reimported. Cleanup
failures are retried automatically without changing the committed student data.
Session locks prevent simultaneous processing of the same job.

`total_rows`/`successful_rows` on success count source rows, including duplicate
IDs. On failure `total_rows` counts valid rows read before the error,
`successful_rows` is zero, and `failed_rows` is one for a validation failure
(including a header/file error), otherwise zero. Live row-by-row progress is not
published while the transaction runs.

Keep the API running for background work. The API is intended for local use and
has no authentication. Remote users need a reachable API address and authentication
before it is exposed publicly. Unused upload tickets remain PENDING; files whose
clients never call `/process` remain in S3. Configure a bucket lifecycle policy
if you want eventual cleanup of abandoned uploads.

## Tests

```bash
cd uploader-api
uv run pytest -q
TEST_DATABASE_URL=postgresql://admin:password@127.0.0.1:5432/student_db uv run pytest -q
```

PostgreSQL integration tests use isolated temporary schemas. S3 is simulated; no
AWS uploads/deletions occur during tests. Without `TEST_DATABASE_URL`, integration
tests are skipped.
