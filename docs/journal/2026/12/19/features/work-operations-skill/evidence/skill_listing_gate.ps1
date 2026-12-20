param([string]$ModRoot, [string]$Out)
# Real claude.exe load with a stub upstream: does the request the model receives
# list the bundled ciel-work:work-operations skill with its new description?
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:TEMP ("skill-gate-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force (Join-Path $root 'cfg'), (Join-Path $root 'work') | Out-Null
$log = Join-Path $root 'requests.jsonl'
$port = 18767
$stub = Start-Process -PassThru -WindowStyle Hidden python -ArgumentList @('-I', "$PSScriptRoot\skill_listing_stub.py", "$port", $log)
Start-Sleep -Seconds 1
foreach ($name in (Get-ChildItem env: | Where-Object { $_.Name -like 'CIEL_RUNTIME_*' -or $_.Name -like 'ANTHROPIC_*' -or $_.Name -like 'CLAUDE_*' -or $_.Name -like 'CLAUDECODE*' }).Name) {
    Remove-Item "env:$name"
}
$env:CLAUDE_CONFIG_DIR = Join-Path $root 'cfg'
$env:ANTHROPIC_BASE_URL = "http://127.0.0.1:$port"
$env:ANTHROPIC_API_KEY = 'sk-ant-stub-0000000000'
$env:CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC = '1'
Push-Location (Join-Path $root 'work')
try {
    $null = & "$env:USERPROFILE\.local\bin\claude.exe" -p '/ciel-work:work-operations' --model claude-sonnet-4-5 --dangerously-skip-permissions --output-format json --plugin-dir (Join-Path $ModRoot 'ciel-work') --plugin-dir (Join-Path $ModRoot 'ciel-work-gate') 2>&1
} finally {
    Pop-Location
    Stop-Process -Id $stub.Id -Force -ErrorAction SilentlyContinue
}
$lines = if (Test-Path $log) { Get-Content $log } else { @('NO REQUESTS') }
$lines | Set-Content -Encoding utf8 $Out
$lines
