# AnyBot backend

FastAPI service. See the repository [README](../README.md) for setup.

```bash
uv venv --python 3.12 .venv
uv pip install -e ".[dev]"
.venv/bin/uvicorn app.main:app --reload --port 8000
.venv/bin/ruff check .
.venv/bin/pytest
```
