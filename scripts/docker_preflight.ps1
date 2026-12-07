param(
    [string]$Image = "sajangnim-nextstep-mcp:preflight",
    [int]$HostPort = 18000
)

$ErrorActionPreference = "Stop"

$Container = "sajangnim-mcp-preflight-$PID"
$initialize = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"docker-preflight","version":"1.0"}}}'
$body = '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}'

function Invoke-Docker {
    param([string[]]$Arguments)
    $output = & docker @Arguments 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "docker $($Arguments -join ' ') failed (exit $LASTEXITCODE): $($output -join ' ')"
    }
    return $output
}

try {
    Invoke-Docker @("info") | Out-Null
} catch {
    throw "Docker 엔진에 연결할 수 없습니다. Docker Desktop을 실행하고 Linux containers 모드가 준비된 뒤 다시 실행하세요. 원인: $($_.Exception.Message)"
}

Invoke-Docker @("build", "--pull", "-t", $Image, ".") | Out-Null
& docker rm -f $Container 2>$null | Out-Null

$runOutput = Invoke-Docker @(
    "run", "-d", "--name", $Container,
    "-p", "${HostPort}:8000",
    "-e", "HOST=0.0.0.0",
    "-e", "PORT=8000",
    $Image
)

try {
    $health = $null
    $lastHealthError = $null
    for ($i = 0; $i -lt 20; $i++) {
        try {
            $health = Invoke-RestMethod "http://127.0.0.1:$HostPort/health"
            break
        } catch {
            $lastHealthError = $_.Exception.Message
            $state = (& docker inspect -f '{{.State.Status}}' $Container 2>$null)
            if ($state -in @("exited", "dead")) {
                $logs = (& docker logs $Container 2>&1) -join "`n"
                throw "컨테이너가 $state 상태로 종료되었습니다. 로그:`n$logs"
            }
            Start-Sleep -Seconds 1
        }
    }
    if ($null -eq $health -or $health.ok -ne $true) {
        throw "health check failed: $lastHealthError"
    }

    $init = Invoke-RestMethod `
        -Uri "http://127.0.0.1:$HostPort/mcp" `
        -Method Post `
        -ContentType "application/json" `
        -Body $initialize
    if ($init.error) { throw "initialize failed: $($init.error.message)" }

    $result = Invoke-RestMethod `
        -Uri "http://127.0.0.1:$HostPort/mcp" `
        -Method Post `
        -ContentType "application/json" `
        -Body $body
    if ($result.error) { throw "tools/list failed: $($result.error.message)" }
    if (-not $result.tools -or $result.tools.Count -lt 1) { throw "tools/list returned no tools" }

    Write-Host "PASS: Docker image, process, /health, MCP initialize, and tools/list ($($result.tools.Count) tools)"
} finally {
    & docker rm -f $Container 2>$null | Out-Null
}
