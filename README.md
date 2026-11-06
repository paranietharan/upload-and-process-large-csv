# Local CSV imports through S3

Upload directly to S3 using a temporary URL. The API and batch worker run locally
with PostgreSQL; the CSV is deleted from S3 only after the import commits.

![CSV upload to S3, local batch processing into PostgreSQL, and deletion after a successful commit](diagram.png)

## Configuration

Requires Python 3.12+, uv, Docker, and a private S3 bucket. Copy
`uploader-api/.env.example` to `uploader-api/.env` and configure:

```env
AWS_REGION=ap-south-1
S3_BUCKET_NAME=your-student-import-bucket
DATABASE_URL=postgresql://admin:password@localhost:5432/student_db
IMPORT_BATCH_SIZE=1000
MAX_CSV_BYTES=1073741824
WORKER_POLL_SECONDS=5
CORS_ORIGINS=["http://localhost:3000","http://localhost:5173"]
```

Use your bucket's actual region. Configure AWS credentials for the local API with
upload, read, and delete permissions on `imports/*` (including version read/delete
for versioned buckets). For browser uploads, allow the frontend origin, PUT, and
the `Content-Type` and `If-None-Match` headers in the bucket's CORS settings.
Restart the API after configuration changes.

[Setup, migrations, and tests](docs/usage.md) · [Postman API guide](docs/API.md)
