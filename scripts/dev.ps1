$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

function Get-ListenerPid([int]$Port) {
    $lines = netstat -ano | Select-String -Pattern ":$Port\s+.*LISTENING"
    foreach ($line in $lines) {
        $parts = ($line.Line -split "\s+") | Where-Object { $_ -ne "" }
        if ($parts.Length -ge 5) {
            return [int]$parts[-1]
        }
    }
    return $null
}

function Test-Health {
    try {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:8000/health" -UseBasicParsing -TimeoutSec 2
        return $response.StatusCode -eq 200
    } catch {
        return $false
    }
}

function Test-Frontend {
    try {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:3000" -UseBasicParsing -TimeoutSec 8
        return $response.StatusCode -lt 500
    } catch {
        return $false
    }
}

function Stop-Port([int]$Port) {
    $pidOnPort = Get-ListenerPid $Port
    if ($pidOnPort) {
        Write-Host "Freeing port $Port (pid $pidOnPort)"
        Stop-Process -Id $pidOnPort -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 1
    }
}

function Get-BackendPython {
    if (Test-Path $VenvPython) {
        return $VenvPython
    }
    Push-Location $BackendDir
    python -c "import uvicorn, fastapi" 2>$null | Out-Null
    $ok = $LASTEXITCODE -eq 0
    Pop-Location
    if ($ok) {
        Write-Host "Using system Python (FastAPI already installed)."
        return "python"
    }
    Write-Host "Creating backend virtualenv..."
    Push-Location $BackendDir
    python -m venv .venv
    & $VenvPython -m pip install -e ".[dev]" -q
    Pop-Location
    return $VenvPython
}

if (Test-Health) {
    Write-Host "Backend already healthy on port 8000 — reusing it."
} else {
    if (Get-ListenerPid 8000) { Stop-Port 8000 }
    $python = Get-BackendPython
    Write-Host "Starting backend on port 8000..."
    Start-Process -FilePath $python -ArgumentList "-m", "uvicorn", "app.main:app", "--reload", "--port", "8000" -WorkingDirectory $BackendDir -WindowStyle Minimized
}

$deadline = (Get-Date).AddSeconds(45)
while (-not (Test-Health)) {
    if ((Get-Date) -gt $deadline) {
        throw "Backend did not become healthy on http://127.0.0.1:8000/health"
    }
    Start-Sleep -Milliseconds 500
}
Write-Host "Backend ready: http://127.0.0.1:8000/health"

if (Test-Frontend) {
    Write-Host "Frontend already running on port 3000 — reusing it."
} else {
    if (Get-ListenerPid 3000) { Stop-Port 3000 }
    if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
        Write-Host "Installing frontend dependencies..."
        Push-Location $FrontendDir
        npm install
        Pop-Location
    }
    Write-Host "Starting frontend on port 3000..."
    $npmCmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if (-not $npmCmd) { $npmCmd = Get-Command npm }
    Start-Process -FilePath $npmCmd.Source -ArgumentList "run", "dev" -WorkingDirectory $FrontendDir -WindowStyle Minimized
}

$deadline = (Get-Date).AddSeconds(60)
while (-not (Test-Frontend)) {
    if ((Get-Date) -gt $deadline) {
        throw "Frontend did not start on http://localhost:3000"
    }
    Start-Sleep -Milliseconds 800
}

Write-Host ""
Write-Host "MUJU Rocket is running. Open http://localhost:3000"
Write-Host "API health: http://127.0.0.1:8000/health"
