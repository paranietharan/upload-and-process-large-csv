import io
import os
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

os.environ['AWS_REGION'] = 'ap-south-1'
os.environ['S3_BUCKET_NAME'] = 'test-bucket'
os.environ['DATABASE_URL'] = 'postgresql://unused/unused'
os.environ['IMPORT_BATCH_SIZE'] = '2'
os.environ['AWS_ACCESS_KEY_ID'] = 'testing'
os.environ['AWS_SECRET_ACCESS_KEY'] = 'testing'

import psycopg
import pytest
from psycopg.rows import dict_row
from botocore.response import StreamingBody
from fastapi.testclient import TestClient
from app.main import app
from app.services import import_worker, s3_service
from app.api.routes import student_imports

HEADER = 'student_id,first_name,last_name,email\n'

@pytest.mark.parametrize('content', ['', 'wrong,headers\n', HEADER+'1,A,B\n', HEADER+'1,,B,a@b\n'])
def test_invalid_csv(content):
    with pytest.raises(ValueError):
        list(import_worker.rows(io.StringIO(content)))


def test_quoted_rows():
    assert list(import_worker.rows(io.StringIO(HEADER+'1,"A,B",C,a@b\n')))[0][1] == 'A,B'


@pytest.fixture
def db(monkeypatch):
    dsn = os.environ.get('TEST_DATABASE_URL')
    if not dsn:
        pytest.skip('Set TEST_DATABASE_URL for PostgreSQL integration tests')
    schema = 'test_import_' + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute(f'CREATE SCHEMA "{schema}"')
    def connect():
        return psycopg.connect(dsn, autocommit=True, row_factory=dict_row, options=f'-c search_path={schema}')
    try:
        with connect() as c:
            for name in ('001_init.sql','002_local_imports.sql'):
                c.execute((Path(__file__).parents[2] / 'database' / name).read_text())
        for module in (import_worker, s3_service, student_imports):
            monkeypatch.setattr(module, 'connect', connect)
        yield connect
    finally:
        with psycopg.connect(dsn, autocommit=True) as c:
            c.execute(f'DROP SCHEMA "{schema}" CASCADE')


def setup_upload(db, monkeypatch, content):
    raw = content.encode()
    s3 = MagicMock()
    s3.generate_presigned_url.return_value = 'https://example.com/upload'
    s3.head_object.return_value = {'ContentLength': len(raw), 'ETag': 'etag', 'VersionId': 'v1'}
    s3.get_object.side_effect = lambda **kw: {'Body': StreamingBody(io.BytesIO(raw), len(raw)), 'ContentLength': len(raw)}
    monkeypatch.setattr(s3_service.boto3, 'client', lambda *a, **kw: s3)
    api = TestClient(app)
    result = api.post('/api/v1/student-imports/upload-url')
    assert result.status_code == 200
    job = result.json()['job_id']
    assert result.json()['headers']['If-None-Match'] == '*'
    return api, job, s3


def test_upload_process_delete_and_idempotency(db, monkeypatch):
    api, job, s3 = setup_upload(db, monkeypatch, HEADER+'1,A,B,a@b\n2,C,D,c@d\n1,Updated,B,a@b\n')
    import_worker.run_once()
    s3.get_object.assert_not_called()
    assert api.post(f'/api/v1/student-imports/{job}/process').status_code == 202
    def delete(**params):
        with db() as c:
            assert c.execute('SELECT status FROM import_jobs WHERE id=%s',(job,)).fetchone()['status'] == 'COMPLETED'
            assert c.execute("SELECT first_name FROM students WHERE student_id='1'").fetchone()['first_name'] == 'Updated'
        assert params['VersionId'] == 'v1'
    s3.delete_object.side_effect = delete
    import_worker.run_once()
    import_worker.run_once()
    state = api.get(f'/api/v1/student-imports/{job}').json()
    assert state['successful_rows'] == 3 and state['s3_deleted_at']
    assert s3.get_object.call_count == 1 and s3.delete_object.call_count == 1
    assert api.post(f'/api/v1/student-imports/{job}/process').json()['status'] == 'COMPLETED'


def test_failed_import_retains_csv_and_rolls_back(db, monkeypatch):
    api, job, s3 = setup_upload(db, monkeypatch, HEADER+'1,A,B,a@b\n2,C,D,c@d\n3,,D,c@d\n')
    api.post(f'/api/v1/student-imports/{job}/process')
    import_worker.run_once()
    assert api.get(f'/api/v1/student-imports/{job}').json()['status'] == 'FAILED'
    s3.delete_object.assert_not_called()
    with db() as c:
        assert c.execute('SELECT count(*) AS n FROM students').fetchone()['n'] == 0


def test_cleanup_retry_does_not_reimport(db, monkeypatch):
    api, job, s3 = setup_upload(db, monkeypatch, HEADER+'1,A,B,a@b\n')
    api.post(f'/api/v1/student-imports/{job}/process')
    s3.delete_object.side_effect = OSError('temporary')
    import_worker.run_once()
    state = api.get(f'/api/v1/student-imports/{job}').json()
    assert state['status'] == 'COMPLETED' and state['cleanup_error'] and not state['s3_deleted_at']
    s3.delete_object.side_effect = None
    import_worker.run_once()
    assert api.get(f'/api/v1/student-imports/{job}').json()['s3_deleted_at']
    assert s3.get_object.call_count == 1


def test_restart_recovers_processing_and_explicit_retry(db, monkeypatch):
    api, job, s3 = setup_upload(db, monkeypatch, HEADER+'1,A,B,a@b\n')
    api.post(f'/api/v1/student-imports/{job}/process')
    with db() as c:
        c.execute("UPDATE import_jobs SET status='PROCESSING' WHERE id=%s", (job,))
    original = s3.get_object.side_effect
    s3.get_object.side_effect = OSError('temporary')
    import_worker.run_once()
    assert api.get(f'/api/v1/student-imports/{job}').json()['status'] == 'FAILED'
    s3.get_object.side_effect = original
    api.post(f'/api/v1/student-imports/{job}/process')
    import_worker.run_once()
    assert api.get(f'/api/v1/student-imports/{job}').json()['status'] == 'COMPLETED'


def test_large_csv(db, monkeypatch):
    api, job, s3 = setup_upload(db, monkeypatch, HEADER+''.join(f'{i},Student,ExampleSurname,student{i}@example.com\n' for i in range(25000)))
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), 'import_batch_size', 1000)
    api.post(f'/api/v1/student-imports/{job}/process')
    import_worker.run_once()
    assert api.get(f'/api/v1/student-imports/{job}').json()['successful_rows'] == 25000


@pytest.mark.parametrize('region', ['ap-south-1', 'us-east-1'])
def test_presigned_upload_uses_regional_hostname(monkeypatch, region):
    from urllib.parse import urlparse, parse_qs
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), 'aws_region', region)
    monkeypatch.setattr(get_settings(), 's3_bucket_name', 'parani-student-bulk-import-dev')
    conn = MagicMock()
    conn.__enter__.return_value = conn
    monkeypatch.setattr(s3_service, 'connect', lambda: conn)
    result = s3_service.S3Service().generate_upload_url()
    parsed = urlparse(result['upload_url'])
    query = parse_qs(parsed.query)
    assert parsed.hostname == f'parani-student-bulk-import-dev.s3.{region}.amazonaws.com'
    assert f'/{region}/s3/aws4_request' in query['X-Amz-Credential'][0]
    assert query['X-Amz-SignedHeaders'] == ['content-type;host;if-none-match']
