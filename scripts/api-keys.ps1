# Loads and saves API keys encrypted with Windows DPAPI.
# Key files live in the ignored folder .local\yandex-music, never in the repository.
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('Save', 'Load')]
    [string]$Action,

    [Parameter(Mandatory)]
    [ValidateSet('ZAI', 'OrcaRouter', 'OpenRouter', 'Gemini', 'Groq', 'Yandex', 'All')]
    [string]$Provider,

    [switch]$Prompt
)

$ErrorActionPreference = 'Stop'
$KeyDir = Join-Path (Resolve-Path (Join-Path $PSScriptRoot '..')).Path '.local\yandex-music'
New-Item -ItemType Directory -Force -Path $KeyDir | Out-Null
if ($env:OS -ne 'Windows_NT') {
    throw 'This script requires Windows DPAPI.'
}

$stores = @{
    ZAI = @{ File = 'zai-profile.dpapi'; Variable = 'ZAI_API_KEY' }
    OrcaRouter = @{ File = 'orcarouter-profile.dpapi'; Variable = 'ORCAROUTER_API_KEY' }
    OpenRouter = @{ File = 'openrouter-key.dpapi'; Variable = 'OPENROUTER_API_KEY' }
    Gemini = @{ File = 'gemini-key.dpapi'; Variable = 'GEMINI_API_KEY' }
    Groq = @{ File = 'groq-key.dpapi'; Variable = 'GROQ_API_KEY' }
    Yandex = @{ File = 'token.dpapi'; Variable = 'YANDEX_MUSIC_TOKEN' }
}

function Read-Key([string]$Name, [bool]$ForcePrompt) {
    if (-not $ForcePrompt) {
        $currentValue = [Environment]::GetEnvironmentVariable($Name, 'Process')
        if (-not [string]::IsNullOrWhiteSpace($currentValue)) {
            return (ConvertTo-SecureString -String $currentValue -AsPlainText -Force)
        }
    }
    return (Read-Host "Enter $Name (hidden input)" -AsSecureString)
}

function Unprotect-Value([string]$EncryptedValue) {
    $secret = ConvertTo-SecureString -String $EncryptedValue
    try {
        if ($secret.Length -eq 0) { throw 'The saved value is empty.' }
        return [Net.NetworkCredential]::new('', $secret).Password
    } finally {
        $secret.Dispose()
    }
}

function Write-Ciphertext([string]$Path, [string]$Ciphertext) {
    $temporaryPath = Join-Path (Split-Path -Parent $Path) ('.api-key-' + [Guid]::NewGuid().ToString('N'))
    try {
        [IO.File]::WriteAllText($temporaryPath, $Ciphertext)
        if ([IO.File]::Exists($Path)) {
            [IO.File]::Replace($temporaryPath, $Path, [NullString]::Value)
        } else {
            [IO.File]::Move($temporaryPath, $Path)
        }
    } finally {
        if ([IO.File]::Exists($temporaryPath)) {
            [IO.File]::Delete($temporaryPath)
        }
    }
}

if ($Action -eq 'Save') {
    if ($Provider -eq 'All') { throw 'Choose one provider when saving a key.' }
    $store = $stores[$Provider]
    $secret = Read-Key $store.Variable $Prompt.IsPresent
    try {
        if ($null -eq $secret -or $secret.Length -eq 0) { throw 'No key was entered.' }
        $ciphertext = ConvertFrom-SecureString -SecureString $secret
    } finally {
        if ($null -ne $secret) { $secret.Dispose() }
    }

    if ($Provider -eq 'ZAI' -or $Provider -eq 'OrcaRouter') {
        $modelVar = if ($Provider -eq 'ZAI') { 'ZAI_MODEL' } else { 'ORCAROUTER_MODEL' }
        $modelId = [Environment]::GetEnvironmentVariable($modelVar, 'Process')
        if ([string]::IsNullOrWhiteSpace($modelId)) {
            $modelId = Read-Host "Enter the $Provider model ID"
        }
        if ([string]::IsNullOrWhiteSpace($modelId)) { throw 'No model ID was entered.' }
        $modelSecret = ConvertTo-SecureString -String $modelId.Trim() -AsPlainText -Force
        try {
            $ciphertext = @{
                Key = $ciphertext
                Model = (ConvertFrom-SecureString -SecureString $modelSecret)
            } | ConvertTo-Json -Compress
        } finally {
            $modelSecret.Dispose()
        }
    }
    Write-Ciphertext (Join-Path $KeyDir $store.File) $ciphertext
    Write-Output "$Provider credentials saved with Windows DPAPI."
    return
}

$providers = if ($Provider -eq 'All') { 'ZAI', 'OrcaRouter', 'OpenRouter', 'Gemini', 'Groq', 'Yandex' } else { $Provider }
$failed = @()
$loaded = 0
foreach ($providerName in $providers) {
    $store = $stores[$providerName]
    $path = Join-Path $KeyDir $store.File
    if (-not [IO.File]::Exists($path)) {
        if ($Provider -ne 'All') { throw "No saved $providerName credentials. Run Save first." }
        continue
    }
    try {
        $ciphertext = [IO.File]::ReadAllText($path)
        if ($providerName -eq 'ZAI' -or $providerName -eq 'OrcaRouter') {
            $saved = ConvertFrom-Json -InputObject $ciphertext
            $key = Unprotect-Value $saved.Key
            $modelId = Unprotect-Value $saved.Model
            $modelVar = if ($providerName -eq 'ZAI') { 'ZAI_MODEL' } else { 'ORCAROUTER_MODEL' }
            [Environment]::SetEnvironmentVariable($modelVar, $modelId, 'Process')
        } else {
            $key = Unprotect-Value $ciphertext
        }
        [Environment]::SetEnvironmentVariable($store.Variable, $key, 'Process')
        Write-Output "$providerName credentials loaded into this PowerShell session."
        $loaded++
    } catch {
        $failed += $providerName
    } finally {
        $key = $null
    }
}
if ($failed.Count -gt 0) {
    throw "Unable to load credentials for $($failed -join ', '). Use the Windows account that saved them."
}
if ($loaded -eq 0) { throw 'No saved credentials were found.' }





