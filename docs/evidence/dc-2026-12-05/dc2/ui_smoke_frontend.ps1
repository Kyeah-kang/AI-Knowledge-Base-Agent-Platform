$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..\..')).Path
$env:VITE_API_BASE_URL = 'http://127.0.0.1:8000/api/v1'
Set-Location (Join-Path $repo 'frontend')
& node.exe node_modules/vite/bin/vite.js --host 127.0.0.1 --port 3000 --strictPort
