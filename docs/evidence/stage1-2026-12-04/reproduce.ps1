param(
    [Parameter(Mandatory = $true)][ValidateRange(1, 65535)][int]$MySQLPort,
    [Parameter(Mandatory = $true)][ValidateRange(1, 65535)][int]$PostgresPort,
    [Parameter(Mandatory = $true)][ValidateRange(1, 65535)][int]$RedisPort,
    [string]$OutputDirectory = (Join-Path ([IO.Path]::GetTempPath()) ("stage1-reproduction-" + [guid]::NewGuid().ToString('N')))
)

# Requires disposable, migrated stage1_test databases on the explicit localhost ports.
# Does not create, migrate, clear or delete databases/services. No paid model calls.
$ErrorActionPreference = 'Stop'
$stageRoot = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
$stagePython = Join-Path $stageRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $stagePython)) { throw 'Install the project .venv first.' }
New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
$OutputDirectory = (Resolve-Path -LiteralPath $OutputDirectory).Path
$stageEnvironment = @{
    MYSQL_HOST = '127.0.0.1'; MYSQL_PORT = "$MySQLPort"; MYSQL_USER = 'root'
    MYSQL_PASSWORD = 'stage1-test-only'; MYSQL_DATABASE = 'stage1_test'
    POSTGRES_HOST = '127.0.0.1'; POSTGRES_PORT = "$PostgresPort"; POSTGRES_USER = 'postgres'
    POSTGRES_PASSWORD = 'stage1-test-only'; POSTGRES_DATABASE = 'stage1_test'
    REDIS_HOST = '127.0.0.1'; REDIS_PORT = "$RedisPort"; REDIS_PASSWORD = ''; REDIS_DB = '0'
    LLM_API_KEY = 'ci-dummy-key-not-used'; EMBEDDING_API_KEY = 'ci-dummy-key-not-used'
    LLM_API_BASE = 'http://127.0.0.1:1/v1'; EMBEDDING_API_BASE = 'http://127.0.0.1:1/v1'
    LLM_MODEL_NAME = 'deepseek-chat'; EMBEDDING_DIMENSION = '1024'
    RERANK_ENABLED = 'false'; RATE_LIMIT_ENABLED = 'false'; DEBUG = 'false'
    AGENT_TASK_WORKER_ENABLED = 'true'; AGENT_CHECKPOINT_ENCRYPTION_KEY = ''
    DOCUMENT_TASK_WORKER_ENABLED = 'false'
    DOCUMENT_TASK_LEASE_SECONDS = '300'; DOCUMENT_TASK_LEASE_RENEW_SECONDS = '30'
    JWT_SECRET_KEY = 'stage1-only-secret-0123456789abcdef0123456789abcdef'
    PYTHONIOENCODING = 'utf-8'; RUN_AGENT_EVAL = '0'
    LOG_DIR = (Join-Path $OutputDirectory 'logs'); UPLOAD_DIR = (Join-Path $OutputDirectory 'uploads')
}
$stagePrevious = @{}
function Invoke-StageCheck([string]$Name, [string]$Executable, [string[]]$Arguments) {
    & $Executable @Arguments 2>&1 | Tee-Object -FilePath (Join-Path $OutputDirectory ($Name + '.txt'))
    if ($LASTEXITCODE -ne 0) { throw "$Name failed (exit $LASTEXITCODE). Logs: $OutputDirectory" }
}
try {
    foreach ($key in $stageEnvironment.Keys) {
        $stagePrevious[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
        [Environment]::SetEnvironmentVariable($key, $stageEnvironment[$key], 'Process')
    }
    Push-Location (Join-Path $stageRoot 'backend')
    try {
        Invoke-StageCheck 'ruff' $stagePython @('-m', 'ruff', 'check', '.')
        Invoke-StageCheck 'mypy' $stagePython @('-m', 'mypy', 'app')
        Invoke-StageCheck 'config' $stagePython @('scripts/dev/check_env_example.py')
        Invoke-StageCheck 'backend' $stagePython @('-m', 'pytest', '-m', 'not eval', '--cov=app', '-q', '--tb=short')
        Invoke-StageCheck 'agent-eval' $stagePython @('scripts/evaluate_agent.py', '--output', (Join-Path $OutputDirectory 'agent-eval.json'), '--baseline', 'data/eval/agent_baseline_v1.json')
    } finally { Pop-Location }
    Push-Location (Join-Path $stageRoot 'frontend')
    try {
        Invoke-StageCheck 'frontend-tests' 'npm.cmd' @('test', '--', '--run')
        Invoke-StageCheck 'frontend-lint' 'npm.cmd' @('run', 'lint')
        Invoke-StageCheck 'frontend-build' 'npm.cmd' @('run', 'build')
    } finally { Pop-Location }
    Write-Output "Checks passed. Evidence: $OutputDirectory"
} finally {
    foreach ($key in $stagePrevious.Keys) {
        [Environment]::SetEnvironmentVariable($key, $stagePrevious[$key], 'Process')
    }
}
