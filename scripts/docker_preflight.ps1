param(
    [string]$Image = "sajangnim-nextstep-mcp:preflight",
    [int]$HostPort = 18000
)

$ErrorActionPreference = "Stop"

$Container = "sajangnim-mcp-preflight"
$body = '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'

docker build --pull -t $Image .
docker rm -f $Container 2>$null
docker run -d --name $Container -p "${HostPort}:8000" -e PORT=8000 $Image | Out-Null

try {
    $health = $null
    for ($i = 0; $i -lt 20; $i++) {
        try {
            $health = Invoke-RestMethod "http://127.0.0.1:$HostPort/health"
            break
        } catch {
            Start-Sleep -Seconds 1
        }
    }
    if (-not $health.ok) { throw "health check failed" }

    $result = Invoke-RestMethod `
        -Uri "http://127.0.0.1:$HostPort/mcp" `
        -Method Post `
        -ContentType "application/json" `
        -Body $body
    if (-not $result.tools) { throw "tools/list returned no tools" }

    Write-Host "PASS: Docker image, process, /health, and /mcp tools/list"
} finally {
    docker rm -f $Container 2>$null
}
