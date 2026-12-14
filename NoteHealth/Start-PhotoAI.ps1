param(
    [string]$Python,
    [switch]$Check
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$runtime = Join-Path $PSScriptRoot '.vision-runtime'
Write-Host 'Checking the local photo models...'
foreach ($entry in Get-Content -LiteralPath 'photo-models.sha256') {
    $expected, $relative = $entry -split '  ', 2
    $path = Join-Path $runtime $relative
    if (-not (Test-Path -LiteralPath $path -PathType Leaf) -or
            (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $expected) {
        throw "Missing or invalid model file: $relative. Run git lfs pull in the repository."
    }
}
$llama = Join-Path $runtime 'llama'
if (-not (Test-Path -LiteralPath "$llama\llama-server.exe" -PathType Leaf)) {
    Expand-Archive -LiteralPath "$runtime\llama.zip" -DestinationPath $llama -Force
}
if (-not $Python) {
    $Python = Join-Path $PSScriptRoot '.venv-photo\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $Python)) {
        if (Get-Command py.exe -ErrorAction SilentlyContinue) {
            & py.exe -3.12 -m venv .venv-photo
        } else {
            & python.exe -m venv .venv-photo
        }
        if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.12 x64 with venv and pip.' }
    }
    $marker = Join-Path $PSScriptRoot '.venv-photo\photo-requirements.sha256'
    $signature = (Get-FileHash -LiteralPath @('requirements-photo.txt','requirements-view.txt','requirements.txt','wifi.txt')).Hash -join ','
    if (-not (Test-Path -LiteralPath $marker) -or (Get-Content -LiteralPath $marker -Raw).Trim() -ne $signature) {
        & $Python -m pip install -r requirements-photo.txt
        if ($LASTEXITCODE -ne 0) { throw 'Could not install photo analysis dependencies.' }
        Set-Content -LiteralPath $marker -Value $signature -Encoding ascii
    }
}
$env:OMP_NUM_THREADS = '3'
if ($Check) {
    & $Python -c "import app, uvicorn, key_verifier, view_guard, photo_vision; view_guard.load_guard(photo_vision.VIEW_MODEL); key_verifier._load('.vision-runtime/key-v7')"
    if ($LASTEXITCODE -ne 0) { throw 'Model loading failed.' }
    & "$llama\llama-server.exe" --version
    if ($LASTEXITCODE -ne 0) { throw 'Cannot run llama-server.' }
    Write-Host 'Photo model files and Python dependencies verified.'
    exit 0
}
Write-Host 'Open http://127.0.0.1:8000/valuation#exterior when the server is ready.'
& "$PSScriptRoot\Start-VisionDemo.ps1" -RuntimeDir $runtime -Python $Python -KeyVerifier -PhotoOnly
