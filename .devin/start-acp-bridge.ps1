$ProjectRoot = Split-Path $PSScriptRoot -Parent
$BridgeUrl = "http://127.0.0.1:8000/mcp"

function Test-Bridge {
    try {
        $body = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"probe","version":"0"}}}'
        $resp = Invoke-WebRequest -UseBasicParsing -Method Post -Uri $BridgeUrl -Headers @{ "Accept" = "application/json, text/event-stream" } -Body $body -ContentType "application/json" -TimeoutSec 2
        return $resp.StatusCode -eq 200
    } catch { return $false }
}

if (-not (Test-Bridge)) {
    $listener = (netstat -ano | findstr :8000) 2>$null
    if ($listener) {
        $pidToKill = ($listener -split '\s+')[-1] | Select-Object -First 1
        if ($pidToKill -and $pidToKill -ne "0") {
            taskkill /PID $pidToKill /F 2>$null
            Start-Sleep -Seconds 1
        }
    }
    Start-Process -FilePath "uv" -ArgumentList "run acp serve" -WorkingDirectory $ProjectRoot -WindowStyle Hidden
    $timeout = 30
    while ($timeout -gt 0 -and -not (Test-Bridge)) {
        Start-Sleep -Milliseconds 500
        $timeout--
    }
    if (-not (Test-Bridge)) { throw "ACP Bridge nao subiu em 15s" }
    Write-Host "ACP Bridge iniciado em $BridgeUrl"
} else {
    Write-Host "ACP Bridge ja estava rodando"
}
