# Run in a separate PowerShell window. Press Ctrl+C to stop.
param(
    [string]$ModelFile,
    [string]$ServerPath = (Join-Path $PSScriptRoot '..\.runtime\b13743\llama-server.exe'),
    [switch]$Check
)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $ServerPath -PathType Leaf)) {
    throw 'llama-server.exe not found. Pass -ServerPath with the path of your local llama.cpp server.'
}
if (-not $ModelFile) {
    $root = $env:OLLAMA_MODELS
    if (-not $root) { $root = Join-Path $HOME '.ollama\models' }
    $manifestPath = Join-Path $root 'manifests\registry.ollama.ai\library\qwen2.5-coder\7b'
    if (-not (Test-Path -LiteralPath $manifestPath)) {
        throw 'No local qwen2.5-coder:7b manifest. Supply -ModelFile with a local GGUF file.'
    }
    $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    $layer = $manifest.layers | Where-Object { $_.mediaType -eq 'application/vnd.ollama.image.model' } | Select-Object -First 1
    if ($layer.digest -notmatch '^sha256:[a-f0-9]{64}$') { throw 'Invalid model digest' }
    $ModelFile = Join-Path $root ('blobs\' + $layer.digest.Replace(':','-'))
}
if (-not (Test-Path -LiteralPath $ModelFile -PathType Leaf)) { throw 'Model file missing' }
if ($Check) {
    if ((Get-FileHash -LiteralPath $ModelFile).Hash -ne '60e05f2100071479f596b964f89f510f057ce397ea22f2833a0cfe029bfc2463') {
        throw 'Weights differ from the reference Qwen2.5-Coder 7B Instruct Q4_K_M.'
    }
    Write-Output 'Server found. 7B weights match the reference SHA-256.'
    return
}
$serverArgs = @('-m',$ModelFile,'--alias','qwen-local','--host','127.0.0.1','--port','18765',
                '-c','8192','-np','2','-ngl','99','--no-webui')
if ($env:RISK_API_KEY) { $serverArgs += @('--api-key',$env:RISK_API_KEY) }
& $ServerPath @serverArgs

