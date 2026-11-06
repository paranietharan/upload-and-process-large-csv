
from uuid import UUID
from fastapi import APIRouter, HTTPException
from botocore.exceptions import ClientError, BotoCoreError
from app.core.database import connect
from app.core.config import get_settings

from app.services.s3_service import S3Service

router = APIRouter(
    prefix="/student-imports",
    tags=["Student Imports"],
)


@router.post("/upload-url")
def generate_upload_url():
    service = S3Service()
    return service.generate_upload_url()


@router.post('/{job_id}/process', status_code=202)
def queue_import(job_id: UUID):
    with connect() as conn, conn.transaction():
        if not conn.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) AS locked', (str(job_id),)).fetchone()['locked']:
            raise HTTPException(409, 'Import is currently running')
        job = conn.execute('SELECT * FROM import_jobs WHERE id=%s', (job_id,)).fetchone()
        if not job:
            raise HTTPException(404, 'Import job not found')
        if job['status'] == 'COMPLETED':
            return {'job_id': str(job_id), 'status': 'COMPLETED'}
        service = S3Service()
        params = {'Bucket': service.bucket, 'Key': job['s3_key']}
        if job['s3_version_id']:
            params['VersionId'] = job['s3_version_id']
        try:
            obj = service.client.head_object(**params)
        except (ClientError, BotoCoreError) as exc:
            raise HTTPException(409, 'CSV unavailable; finish uploading before processing') from exc
        if obj['ContentLength'] > get_settings().max_csv_bytes:
            raise HTTPException(413, 'CSV exceeds size limit')
        conn.execute("""UPDATE import_jobs SET uploaded_at=NOW(), s3_version_id=%s, s3_etag=%s,
            status='PENDING', total_rows=0, successful_rows=0, failed_rows=0,
            error_message=NULL, completed_at=NULL WHERE id=%s""", (obj.get('VersionId'),obj['ETag'],job_id))
    return {'job_id': str(job_id), 'status': 'PENDING'}


@router.get('/{job_id}')
def get_job(job_id: UUID):
    with connect() as conn:
        job = conn.execute('SELECT * FROM import_jobs WHERE id=%s', (job_id,)).fetchone()
    if not job:
        raise HTTPException(404, 'Import job not found')
    return job
