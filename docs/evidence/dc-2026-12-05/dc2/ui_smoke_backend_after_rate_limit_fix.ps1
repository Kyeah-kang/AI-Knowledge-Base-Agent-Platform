$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..\..')).Path
$env:DEBUG = 'true'
$env:RATE_LIMIT_ENABLED = 'true'
$env:CORS_ORIGINS = '["http://127.0.0.1:3000","http://localhost:3000"]'
$env:MYSQL_HOST = '127.0.0.1'; $env:MYSQL_PORT = '54891'; $env:MYSQL_USER = 'root'
$env:MYSQL_PASSWORD = 'stage1-test-only'; $env:MYSQL_DATABASE = 'stage1_test'
$env:POSTGRES_HOST = '127.0.0.1'; $env:POSTGRES_PORT = '54892'; $env:POSTGRES_USER = 'postgres'
$env:POSTGRES_PASSWORD = 'stage1-test-only'; $env:POSTGRES_DATABASE = 'stage1_test'
$env:REDIS_HOST = '127.0.0.1'; $env:REDIS_PORT = '54893'; $env:REDIS_DB = '0'; $env:REDIS_PASSWORD = ''
$env:JWT_SECRET_KEY = 'dc2-isolated-ui-smoke-secret-2026-12-05-0123456789abcdef'
$env:AGENT_CHECKPOINT_ENCRYPTION_KEY = 'MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA='
$env:LLM_API_KEY = 'dc2-local-only'; $env:LLM_API_BASE = 'http://127.0.0.1:8766/v1'
$env:LLM_MODEL_NAME = 'deepseek-chat'; $env:LLM_MAX_RETRIES = '0'; $env:LLM_FALLBACK_MODELS = '[]'
$env:EMBEDDING_API_KEY = 'dc2-local-only'; $env:EMBEDDING_API_BASE = 'http://127.0.0.1:1/v1'; $env:EMBEDDING_DIMENSION = '1024'
$env:SEARCH_API_URL = ''; $env:AGENT_TASK_WORKER_ENABLED = 'false'; $env:DOCUMENT_TASK_WORKER_ENABLED = 'false'
$env:LOG_DIR = Join-Path $PSScriptRoot 'ui-logs\after-rate-limit-fix'
Set-Location (Join-Path $repo 'backend')
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level info
