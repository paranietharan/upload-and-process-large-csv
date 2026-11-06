# Test CSV imports with Postman

Use the Postman desktop app and send the requests below in order. The CSV goes
to S3 first; the local API then processes it into local PostgreSQL and deletes
the S3 file after a successful import.

## 1. Prepare the local API

From the project root, start PostgreSQL:

```bash
docker compose up -d postgres
```

For an existing database, apply the migration (notices saying a column already
exists are normal):

```bash
docker compose exec -T postgres psql -U admin -d student_db < database/002_local_imports.sql
```

Check these values in `uploader-api/.env` for the bucket used in this project:

```env
AWS_REGION=ap-south-1
S3_BUCKET_NAME=parani-student-bulk-import-dev
DATABASE_URL=postgresql://admin:password@localhost:5432/student_db
IMPORT_BATCH_SIZE=1000
WORKER_POLL_SECONDS=5
```

Start the API and leave it running:

```bash
cd uploader-api
uv sync
uv run fastapi dev app/main.py
```

Restart the API whenever you change `.env`. Boto3 uses the AWS credentials
configured for the account/profile running the API. Signing into the AWS website
alone does not configure local credentials. No AWS secret key goes into Postman.
The AWS identity needs S3 upload, read, and delete permissions on `imports/*`;
versioned buckets also need object-version read/delete permissions.

## 2. Create a Postman collection

Create a collection named **Local Student Imports**. Save all the requests below
inside it. Set each request's **Authorization** to **No Auth**.

In the collection's **Variables** tab, add and save:

| Variable | Value |
|---|---|
| `base_url` | `http://localhost:8000` |
| `job_id` | Leave empty initially |
| `upload_url` | Leave empty initially |

Avoid creating environment variables with these same names, as they can override
the collection values. The local API currently has no authentication. The S3
request is authorized by its signed URL, even though Postman says No Auth.

## 3. Check the API

Create a request named **01 Health**:

| Setting | Value |
|---|---|
| Method | GET |
| URL | `{{base_url}}/health` |
| Body | none |

Click **Send**. Expect **200 OK**:

```json
{"status":"healthy"}
```

This checks that the API is running, not that AWS or PostgreSQL is available.

## 4. Request a temporary upload URL

Create a request named **02 Create upload**:

| Setting | Value |
|---|---|
| Method | POST |
| URL | `{{base_url}}/api/v1/student-imports/upload-url` |
| Body | none |
| Additional headers | None required |

Under **Scripts → Post-response** (called **Tests** in older versions), paste:

```javascript
pm.test('Upload ticket created', function () {
  pm.response.to.have.status(200);
});
if (pm.response.code === 200) {
  const data = pm.response.json();
  pm.collectionVariables.set('job_id', data.job_id);
  pm.collectionVariables.set('upload_url', data.upload_url);
} else {
  pm.collectionVariables.unset('job_id');
  pm.collectionVariables.unset('upload_url');
}
```

Save, then click **Send**. Expect **200 OK** with `job_id`, `upload_url`,
`object_key`, `expires_in: 300`, and these headers:

```json
{"Content-Type":"text/csv","If-None-Match":"*"}
```

The script stores the returned values for the following requests. You can also
copy them manually into the collection variables. Use the complete URL without
editing its query string or removing the credential value. For this bucket, its
hostname should be `parani-student-bulk-import-dev.s3.ap-south-1.amazonaws.com`.
Upload within five minutes. Creating another ticket replaces the saved job ID;
complete the following steps for the current job before creating another one.

## 5. Upload the CSV to S3

Create a request named **03 Upload CSV**:

| Setting | Value |
|---|---|
| Method | PUT |
| URL | `{{upload_url}}` |
| Authorization | No Auth |
| Body | binary |

In the **Headers tab**, add these two enabled rows:

| Key | Value |
|---|---|
| `Content-Type` | `text/csv` |
| `If-None-Match` | `*` |

Remove or disable duplicate Content-Type headers, especially `text/plain`.
**These two values belong in Headers, not Params.** Do not add them to the end
of the URL. Keep the existing `X-Amz-*` query parameters unchanged.

In **Body → binary → Select File**, select:

```text
/Users/paranietharan/Documents/Codes/upload-and-process-large-csv/test-data/students-15000.csv
```

Confirm that Postman displays the selected filename. Do not choose raw,
form-data, or x-www-form-urlencoded. Postman's
[binary body instructions](https://learning.postman.com/docs/use/send-requests/create-requests/parameters/)
show this file-selection flow.

Click **Send**. Expect **200 OK**, usually with an empty response body. An empty
body is normal. Only continue after this request succeeds. A redirect or error
does not confirm that S3 received the file.

Optional **Scripts → Post-response** assertion:

```javascript
pm.test('CSV uploaded to S3', function () {
  pm.response.to.have.status(200);
});
```

## 6. Queue local processing

Create a request named **04 Process import**:

| Setting | Value |
|---|---|
| Method | POST |
| URL | `{{base_url}}/api/v1/student-imports/{{job_id}}/process` |
| Body | none |
| Additional headers | None required |

Click **Send**. Expect **202 Accepted**:

```json
{"job_id":"YOUR_CURRENT_JOB_ID","status":"PENDING"}
```

The local worker picks up the job on its next poll (five seconds by default).
PENDING means queued, not completed. Keep the API running.

## 7. Check import and deletion status

Create a request named **05 Import status**:

| Setting | Value |
|---|---|
| Method | GET |
| URL | `{{base_url}}/api/v1/student-imports/{{job_id}}` |
| Body | none |

Click **Send** and repeat every few seconds. Expect **200 OK**. The response
includes the following fields:

| Field | Meaning |
|---|---|
| `status` | PENDING, PROCESSING, COMPLETED, or FAILED |
| `total_rows` | Source rows counted by the import |
| `successful_rows` | Source rows committed successfully |
| `failed_rows` | Validation failures encountered |
| `error_message` | Import failure explanation, otherwise null |
| `s3_deleted_at` | Timestamp confirming S3 cleanup, otherwise null |
| `cleanup_error` | Cleanup failure explanation, otherwise null |

For the supplied file, successful completion should show `status: COMPLETED`,
`total_rows: 15000`, `successful_rows: 15000`, and `failed_rows: 0`.
Wait for a non-null `s3_deleted_at` to confirm deletion. A COMPLETED import with
`cleanup_error` has already saved the students; the worker retries deletion
without importing them again. Counts are finalized when processing finishes;
they are not live progress counters.

If the import fails, all its student changes are rolled back and the CSV stays
in S3. Fix a temporary connectivity/permission issue and resend **04 Process
import** to retry. For invalid CSV content, correct the file and start with a new
upload ticket. Repeated student IDs are updated, so reimporting the same test
file does not add another 15,000 unique students.

## Troubleshooting

| Symptom | What to do |
|---|---|
| `SignatureDoesNotMatch` | Request a fresh URL. Preserve it exactly. Put `Content-Type: text/csv` and `If-None-Match: *` in Headers, not Params. Remove duplicate headers and use No Auth. |
| `AuthorizationQueryParametersError` | Verify the bucket region, set `AWS_REGION`, restart the API, and request a fresh URL. Never edit the region or credential inside an already signed URL. |
| `TemporaryRedirect` | A fresh URL for this bucket must use the regional hostname shown above. Restart the API with the current S3 service implementation and create a new ticket; do not manually replace the host in the old URL. |
| Expired URL / `Request has expired` | Repeat **02 Create upload**, then use its new URL and job ID. |
| S3 HTTP 412 | An object already exists at that key. If the earlier upload succeeded, proceed to processing. To upload another file, create a new ticket. |
| `CSV unavailable; finish uploading before processing` | Confirm the PUT returned 200 and that the current job ID matches that upload. Also check S3 read permissions; the API uses this message for inaccessible objects too. |
| `Import is currently running` / HTTP 409 | Poll the status request instead of starting the same import again. |
| HTTP 413 | The file exceeds `MAX_CSV_BYTES` (default 1 GiB). |
| HTTP 404 | Verify you are using the job ID returned by this API/database. |
| `job_id` validation error / HTTP 422 | Check that `{{job_id}}` resolved to a UUID and is not empty. |
| PENDING indefinitely | Ensure you sent **04 Process import**, the API is still running, and the migration has been applied. Check the API terminal for queue errors. |
| FAILED | Read `error_message`; check the CSV headers, required values, encoding, and field lengths. |
| COMPLETED but not deleted | Check `cleanup_error` and AWS delete permissions; leave the API running so cleanup can retry. |
| Postman exported `--data-binary '@'` | Reselect the local file under Body → binary and verify its filename is visible. |
| Connection refused | Start the API and verify the `base_url` port. |

## Optional database verification

From the project root, verify the synthetic records without changing them:

```bash
docker compose exec postgres psql -U admin -d student_db \
  -c "SELECT count(*) FROM students WHERE student_id BETWEEN 'TEST000001' AND 'TEST015000';"
```

Expect 15,000 after a successful import of the provided file. This query counts
the test IDs in the database, not rows unique to a particular import job.
