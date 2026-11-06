# Student Import API

See the [setup and usage guide](usage.md) for setup, temporary upload links,
local batch processing, S3 permissions/CORS, migrations, and tests.

Run from the repository root:

```bash
cd uploader-api
cp .env.example .env
uv sync
uv run fastapi dev app/main.py
```

Configure `.env` and initialize PostgreSQL before starting. The local worker
starts automatically with the API.
