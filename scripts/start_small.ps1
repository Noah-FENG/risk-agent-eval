# Optional second local endpoint for the release evaluation.
param([string]$ServerPath=(Join-Path $PSScriptRoot '..\.runtime\b13743\llama-server.exe'),
      [string]$ModelFile=(Join-Path $PSScriptRoot '..\.runtime\qwen2.5-0.5b-instruct-q4_k_m.gguf'),
      [switch]$Check)
$ErrorActionPreference='Stop'
if (-not (Test-Path -LiteralPath $ServerPath -PathType Leaf)) {
    throw 'llama-server.exe not found. Pass -ServerPath to select the executable.'
}
if ((Get-FileHash -LiteralPath $ModelFile).Hash -ne '74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db') {
    throw 'Expected Qwen2.5 0.5B Instruct Q4_K_M'
}
if ($Check) {
    Write-Output 'Server found. 0.5B weights match the reference SHA-256.'
    return
}
$serverArgs = @('-m',$ModelFile,'--alias','qwen-small','--host','127.0.0.1','--port','18766',
                '-c','8192','-np','2','-ngl','99','--no-webui')
if ($env:RISK_API_KEY) { $serverArgs += @('--api-key',$env:RISK_API_KEY) }
& $ServerPath @serverArgs

