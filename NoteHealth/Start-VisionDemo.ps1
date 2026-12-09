param(
    [Parameter(Mandatory = $true)][string]$RuntimeDir,
    [Parameter(Mandatory = $true)][string]$Python
)

$ErrorActionPreference = 'Stop'
$runtimePath = (Resolve-Path -LiteralPath $RuntimeDir).Path
$pythonPath = (Resolve-Path -LiteralPath $Python).Path
$serverPath = Join-Path $runtimePath 'llama\llama-server.exe'
$modelPath = Join-Path $runtimePath 'model.gguf'
$visionPath = Join-Path $runtimePath 'vision.gguf'
foreach ($required in @($serverPath, $modelPath, $visionPath)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Missing demo file: $required"
    }
}

function Test-VisionReady {
    try {
        $health = Invoke-RestMethod 'http://127.0.0.1:18767/health' -TimeoutSec 2
        if ($health.status -ne 'ok') { return $false }
        $catalog = Invoke-RestMethod 'http://127.0.0.1:18767/v1/models' -TimeoutSec 2
        return $catalog.data.id -contains 'notehealth-vision'
    } catch { return $false }
}

$serverProcess = $null
try {
    if (-not (Test-VisionReady)) {
        Write-Host 'Starting the local NoteHealth photo model...'
        $arguments = @('--host', '127.0.0.1', '--port', '18767', '--alias', 'notehealth-vision',
            '-m', ('"{0}"' -f $modelPath), '--mmproj', ('"{0}"' -f $visionPath),
            '-c', '8192', '-np', '1', '--no-webui')
        $serverProcess = Start-Process -FilePath $serverPath -ArgumentList $arguments -PassThru `
            -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runtimePath 'server-out.log') `
            -RedirectStandardError (Join-Path $runtimePath 'server-error.log')
        $deadline = (Get-Date).AddSeconds(90)
        while (-not (Test-VisionReady)) {
            if ($serverProcess.HasExited -or (Get-Date) -ge $deadline) {
                throw "The local model did not start. See $runtimePath\server-error.log"
            }
            Start-Sleep -Seconds 1
        }
    }
    $env:NOTEHEALTH_VISION = '1'
    Push-Location $PSScriptRoot
    try {
        & $pythonPath launch.py
        if ($LASTEXITCODE -ne 0) { throw "NoteHealth exited with code $LASTEXITCODE" }
    } finally { Pop-Location }
} finally {
    if ($serverProcess -and -not $serverProcess.HasExited) { $serverProcess.Kill() }
}
