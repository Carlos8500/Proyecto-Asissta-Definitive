$ErrorActionPreference = "Stop"

$RootDir = $PSScriptRoot
$BotDir = Join-Path $RootDir "asistente-voz"
$PythonExe = Join-Path $BotDir "Scripts\python.exe"
$UvicornExe = Join-Path $BotDir "Scripts\uvicorn.exe"
$EnvFile = Join-Path $RootDir ".env"
$ComposeFile = Join-Path $RootDir "Docker\docker-compose.yml"

Write-Host "==================================================" -ForegroundColor Cyan
Write-Host "  Iniciando Asistente de Voz (Telnyx + VS Code)   " -ForegroundColor Cyan
Write-Host "==================================================" -ForegroundColor Cyan

if (-not (Test-Path $PythonExe)) {
    Write-Host "[ERROR] No se encontro el entorno virtual en: $PythonExe" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path $EnvFile)) {
    Write-Host "[ERROR] No existe el archivo .env en: $EnvFile" -ForegroundColor Red
    exit 1
}

# Leer variables de .env sin imprimir secretos
$envVars = @{}
foreach ($line in Get-Content $EnvFile) {
    $trimmed = $line.Trim()
    if (-not $trimmed -or $trimmed.StartsWith("#")) { continue }
    $parts = $trimmed -split "=", 2
    if ($parts.Count -eq 2) {
        $envVars[$parts[0].Trim()] = $parts[1].Trim()
    }
}

# 1. Asegurar PostgreSQL en Docker
$pgRunning = $false
try {
    $state = & docker inspect -f "{{.State.Running}}" restaurante-postgres 2>$null
    if ($LASTEXITCODE -eq 0 -and $state -eq "true") {
        $pgRunning = $true
    }
} catch {}

if ($pgRunning) {
    Write-Host "[OK] PostgreSQL (restaurante-postgres) ya esta corriendo." -ForegroundColor Green
} else {
    Write-Host "[INFO] Levantando PostgreSQL con Docker Compose..." -ForegroundColor Yellow
    & docker compose -f $ComposeFile up -d
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[ERROR] No se pudo levantar Docker. Asegurate de que Docker Desktop este abierto." -ForegroundColor Red
        exit 1
    }
    Write-Host "[OK] PostgreSQL iniciado." -ForegroundColor Green
}

# 2. Verificar configuracion de IA (Ollama local o proveedor en nube)
$llmUrl = $envVars["LLM_BASE_URL"]
$llmModel = $envVars["LLM_MODEL"]
$llmKey = $envVars["LLM_API_KEY"]
if (-not $llmKey) { $llmKey = $envVars["OPENAI_API_KEY"] }
if (-not $llmKey) { $llmKey = $envVars["ANTHROPIC_API_KEY"] }
if (-not $llmKey) { $llmKey = $envVars["GROQ_API_KEY"] }

if ($llmUrl -and $llmUrl -match "11434") {
    try {
        $null = Invoke-RestMethod -Uri "http://localhost:11434/api/tags" -TimeoutSec 2
        Write-Host "[OK] Ollama activo en localhost:11434 (modelo: $llmModel)." -ForegroundColor Green
    } catch {
        Write-Host "[AVISO] Ollama no responde en localhost:11434. Abre Ollama antes de recibir llamadas." -ForegroundColor Yellow
    }
} else {
    if ($llmKey) {
        Write-Host "[OK] IA en la nube configurada ($llmModel)." -ForegroundColor Green
    } else {
        Write-Host "[AVISO] Falta tu API key del LLM (OPENAI_API_KEY, ANTHROPIC_API_KEY o LLM_API_KEY) en .env." -ForegroundColor Yellow
    }
}

# 3. Revisar variables requeridas antes de lanzar los servidores
$telnyxKey = $envVars["TELNYX_API_KEY"]
$deepgramKey = $envVars["DEEPGRAM_API_KEY"]
$streamUrl = $envVars["TELNYX_STREAM_URL"]

if (-not $telnyxKey) {
    Write-Host "[AVISO] Falta TELNYX_API_KEY en .env (bot_restaurante.py fallara al iniciar)." -ForegroundColor Yellow
}
if (-not $deepgramKey) {
    Write-Host "[AVISO] Falta DEEPGRAM_API_KEY en .env (ws_voicecall.py fallara al iniciar)." -ForegroundColor Yellow
}
if (-not $streamUrl) {
    Write-Host "[AVISO] Falta TELNYX_STREAM_URL en .env (agrega wss://<tu-tunel-8000>/ws al abrir el puerto 8000)." -ForegroundColor Yellow
}

# 4. Lanzar bot_restaurante.py (puerto 5000) y ws_voicecall.py (puerto 8000)
Write-Host ""
Write-Host "[INFO] Abriendo Terminal 1 -> bot_restaurante.py (puerto 5000)..." -ForegroundColor Cyan
$cmdBot = "Set-Location '$BotDir'; Write-Host '=== Telnyx Webhook (:5000) ===' -ForegroundColor Cyan; & '$PythonExe' bot_restaurante.py"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $cmdBot

Write-Host "[INFO] Abriendo Terminal 2 -> ws_voicecall.py (puerto 8000)..." -ForegroundColor Cyan
$cmdWs = "Set-Location '$BotDir'; Write-Host '=== WebSocket Audio (:8000) ===' -ForegroundColor Cyan; & '$UvicornExe' ws_voicecall:app --reload --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $cmdWs

Write-Host ""
Write-Host "==================================================" -ForegroundColor Green
Write-Host "  Pasos en VS Code (Dev Tunnels)                  " -ForegroundColor Green
Write-Host "==================================================" -ForegroundColor Green
Write-Host "1. Abre VS Code en esta carpeta (code .)"
Write-Host "2. Ve a la pestana 'Ports' (Puertos) del panel inferior."
Write-Host "3. Haz 'Forward a Port' para 5000 y para 8000."
Write-Host "4. Clic derecho en ambos -> Port Visibility -> Public."
Write-Host "5. Puerto 5000 -> copia https://<url-5000>/webhook en Telnyx (Call Control App V2)."
Write-Host "   * Panel Web (Login / Dueno / Empleado): http://localhost:5000 (o https://<url-5000> en celular/tablet)"
Write-Host "6. Puerto 8000 -> copia wss://<url-8000>/ws en TELNYX_STREAM_URL dentro de .env."
Write-Host "   (Si cambiaste .env despues de abrir el bot, reinicia la ventana del puerto 5000)."
