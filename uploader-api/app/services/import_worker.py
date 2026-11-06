"""Durable local queue; imports commit atomically before S3 cleanup."""
import csv
import io
import logging
from app.core.database import connect
from app.core.config import get_settings
from app.services.s3_service import S3Service

log = logging.getLogger(__name__)
COLUMNS = ('student_id', 'first_name', 'last_name', 'email')
UPSERT = '''INSERT INTO students (student_id, first_name, last_name, email)
VALUES (%s,%s,%s,%s) ON CONFLICT (student_id) DO UPDATE SET
first_name=EXCLUDED.first_name, last_name=EXCLUDED.last_name, email=EXCLUDED.email'''


class InvalidCSV(ValueError):
    pass


def rows(stream):
    reader = csv.DictReader(stream, strict=True)
    if not reader.fieldnames or len(reader.fieldnames) != 4 or set(reader.fieldnames) != set(COLUMNS):
        raise InvalidCSV('Required headers: ' + ','.join(COLUMNS))
    for row in reader:
        if None in row or any(row.get(c) is None for c in COLUMNS):
            raise InvalidCSV(f'Incorrect column count at line {reader.line_num}')
        values = tuple(row[c].strip() for c in COLUMNS)
        if any(not v or len(v) > limit or '\x00' in v for v, limit in zip(values, (50,100,100,255))):
            raise InvalidCSV(f'Empty or oversized field at line {reader.line_num}')
        yield values


def process(job_id):
    service = S3Service()
    with connect() as conn:
        if not conn.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS locked', (str(job_id),)).fetchone()['locked']:
            return
        try:
            job = conn.execute('SELECT * FROM import_jobs WHERE id=%s', (job_id,)).fetchone()
            if not job or not job['uploaded_at'] or job['status'] == 'FAILED':
                return
            params = {'Bucket': service.bucket, 'Key': job['s3_key']}
            if job['s3_version_id']:
                params['VersionId'] = job['s3_version_id']
            if job['status'] != 'COMPLETED':
                conn.execute("UPDATE import_jobs SET status='PROCESSING', error_message=NULL WHERE id=%s", (job_id,))
                count = 0
                try:
                    response = service.client.get_object(**params, IfMatch=job['s3_etag'])
                    with io.TextIOWrapper(response['Body'], encoding='utf-8-sig', newline='') as stream:
                        if response['ContentLength'] > get_settings().max_csv_bytes:
                            raise InvalidCSV('CSV exceeds size limit')
                        with conn.transaction():
                            batch = []
                            for row in rows(stream):
                                count += 1
                                batch.append(row)
                                if len(batch) >= get_settings().import_batch_size:
                                    with conn.cursor() as cur:
                                        cur.executemany(UPSERT, batch)
                                    batch.clear()
                            if not count:
                                raise InvalidCSV('CSV contains no records')
                            if batch:
                                with conn.cursor() as cur:
                                    cur.executemany(UPSERT, batch)
                            conn.execute("""UPDATE import_jobs SET status='COMPLETED', total_rows=%s,
                                successful_rows=%s, failed_rows=0, completed_at=NOW() WHERE id=%s""", (count,count,job_id))
                except Exception as exc:
                    invalid = isinstance(exc, (InvalidCSV, csv.Error, UnicodeError))
                    message = str(exc) if isinstance(exc, InvalidCSV) else ('Invalid CSV encoding or syntax' if invalid else 'Import failed; retry after checking S3/database connectivity')
                    conn.execute("""UPDATE import_jobs SET status='FAILED', total_rows=%s,
                        successful_rows=0, failed_rows=%s, error_message=%s, completed_at=NOW() WHERE id=%s""", (count, int(invalid), message, job_id))
                    log.error('Import %s failed (%s)', job_id, type(exc).__name__)
                    return
            if job['s3_deleted_at'] is None:
                try:
                    service.client.delete_object(**params, IfMatch=job['s3_etag'])
                except Exception as exc:
                    conn.execute('UPDATE import_jobs SET cleanup_error=%s WHERE id=%s', ('S3 deletion failed; will retry', job_id))
                    log.error('Cleanup %s failed (%s)', job_id, type(exc).__name__)
                else:
                    conn.execute('UPDATE import_jobs SET s3_deleted_at=NOW(), cleanup_error=NULL WHERE id=%s', (job_id,))
        finally:
            conn.execute('SELECT pg_advisory_unlock(hashtextextended(%s,0))', (str(job_id),))


def run_once():
    with connect() as conn:
        jobs = conn.execute("""SELECT id FROM import_jobs WHERE uploaded_at IS NOT NULL AND
            (status IN ('PENDING','PROCESSING') OR (status='COMPLETED' AND s3_deleted_at IS NULL))
            ORDER BY created_at""").fetchall()
    for job in jobs:
        try:
            process(job['id'])
        except Exception as exc:
            log.error('Worker failed (%s)', type(exc).__name__)


def run(stop):
    while not stop.is_set():
        try:
            run_once()
        except Exception as exc:
            log.error('Queue unavailable; check database migrations (%s)', type(exc).__name__)
        stop.wait(get_settings().worker_poll_seconds)
