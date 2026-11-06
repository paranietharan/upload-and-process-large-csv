## Run the API

### Prerequisites

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)

### Setup

```bash
cp .env.example .env
uv sync
```

Update `.env` with your AWS, S3, and PostgreSQL settings.

### Start the development server

```bash
uv run fastapi dev app/main.py
```

The API will be available at http://127.0.0.1:8000, with interactive documentation at http://127.0.0.1:8000/docs.