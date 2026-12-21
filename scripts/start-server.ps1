# Starts the Sirius AI DJ demo server. Keys are loaded from the saved encrypted files.
# ASCII only: Windows PowerShell 5 misreads UTF-8 files without BOM.
#   start-search-only.cmd        - songs are found and delivered, no model
#   start-with-model.cmd         - the model understands requests (needs an OpenRouter or Gemini key)
#   add-key.cmd                  - saves a key once, encrypted for this Windows account
param(
    [string]$Port = '8010',
    [switch]$WithModel,
    # By default the site is open to other devices on the same Wi-Fi. -LocalOnly keeps it on this computer.
    [switch]$LocalOnly
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $root
$keys = Join-Path $PSScriptRoot 'api-keys.ps1'

function Fail([string]$message) {
    Write-Host $message -ForegroundColor Red
    cmd /c pause | Out-Null
    exit 1
}

# --- Python environment: the project venv on this machine or a fresh clone ---
$python = $null
foreach ($candidate in @('.venv\Scripts\python.exe', '.local\yandex-music\.venv\Scripts\python.exe')) {
    if (Test-Path (Join-Path $root $candidate)) { $python = Join-Path $root $candidate; break }
}
if (-not $python) {
    Fail "Python environment not found. Create it once in this folder:`n  py -3.12 -m venv .venv`n  .\.venv\Scripts\python.exe -m pip install -r requirements-agent.txt -r requirements-yandex-music.txt"
}
& $python -c "import fastapi, uvicorn, multipart, pydantic_ai, yandex_music" 2>$null
if ($LASTEXITCODE -ne 0) {
    Fail "Dependencies are missing. Run once:`n  $python -m pip install -r requirements-agent.txt -r requirements-yandex-music.txt"
}

# --- Keys: saved encrypted files in .local\yandex-music (never in the repository) ---
$loaded = @()
foreach ($provider in @('Yandex', 'OpenRouter', 'Gemini')) {
    try {
        & $keys -Action Load -Provider $provider | Out-Null
        $loaded += $provider
    } catch {
        if ($provider -eq 'Yandex') {
            Write-Host "No saved Yandex Music token. Paste it once; it is stored encrypted for this Windows account." -ForegroundColor Yellow
            try {
                & $keys -Action Save -Provider Yandex -Prompt | Out-Null
                & $keys -Action Load -Provider Yandex | Out-Null
                $loaded += 'Yandex'
            } catch {
                Write-Host "Yandex Music token was not saved: song search will not work until you run add-key.cmd" -ForegroundColor Red
            }
        }
    }
}
Write-Host ("Keys loaded: " + ($loaded -join ', ')) -ForegroundColor Green

if ($WithModel) { $env:AI_DJ_AGENT = 'llm' } else { $env:AI_DJ_AGENT = '' }
$mode = if ($WithModel) { 'WITH MODEL' } else { 'search only, no model' }
Write-Host ("Mode: " + $mode) -ForegroundColor Green
if ($WithModel -and -not (($loaded -contains 'OpenRouter') -or ($loaded -contains 'Gemini'))) {
    Write-Host "No saved OpenRouter or Gemini key: answers will come from search only. Add a key with add-key.cmd" -ForegroundColor Yellow
}

# --- Addresses ---
$hostName = if ($LocalOnly) { '127.0.0.1' } else { '0.0.0.0' }
Write-Host "This computer:  http://127.0.0.1:$Port" -ForegroundColor Cyan
if (-not $LocalOnly) {
    $addresses = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' -and $_.InterfaceAlias -notmatch 'VPN' }
    foreach ($item in $addresses) {
        foreach ($address in $item.IPv4Address) {
            Write-Host ("On your Wi-Fi:  http://" + $address.IPAddress + ":$Port") -ForegroundColor Cyan
        }
    }
    Write-Host "If phones cannot open it, allow the port once (PowerShell as administrator):" -ForegroundColor DarkGray
    Write-Host ("  New-NetFirewallRule -DisplayName 'Sirius AI DJ' -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow") -ForegroundColor DarkGray
}
Write-Host "Stop the server with Ctrl+C." -ForegroundColor DarkGray

& $python -B -m uvicorn server.app:app --host $hostName --port $Port
