# Local CSV imports through S3

![CSV upload to S3, local batch processing into PostgreSQL, and deletion after a successful commit](diagram.png)

## Run the Application

Set `AWS_REGION`, `S3_BUCKET_NAME`, and `DATABASE_URL` in `uploader-api/.env` (and configure local AWS credentials with S3 upload, read, and delete permissions on `imports/*`).

```bash
docker compose up -d postgres
cd uploader-api
cp .env.example .env
uv sync
uv run fastapi dev app/main.py
```

## API Endpoints

```bash
# Health check
curl http://127.0.0.1:8000/health

# 1. Create presigned upload URL
curl -X POST http://127.0.0.1:8000/api/v1/student-imports/upload-url

# 2. Upload CSV directly to S3
curl --fail-with-body -X PUT '<UPLOAD_URL>' \
  -H 'Content-Type: text/csv' \
  -H 'If-None-Match: *' \
  --upload-file test-data/students-15000.csv

# 3. Queue import processing
curl -X POST http://127.0.0.1:8000/api/v1/student-imports/<JOB_ID>/process

# 4. Check job status
curl http://127.0.0.1:8000/api/v1/student-imports/<JOB_ID>
```
