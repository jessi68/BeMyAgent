param(
    [string]$Image = "sajangnim-nextstep-mcp:release-preflight",
    [int]$HostPort = 18001,
    [switch]$SkipRemote
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $status = @(git status --porcelain)
    $unexpected = @($status | Where-Object { $_ -and ($_ -notmatch '^\?\? site(?:/|\\)') })
    if ($unexpected.Count -gt 0) {
        throw "working tree has uncommitted files; commit or intentionally remove them before release:`n$($unexpected -join "`n")"
    }

    $local = (git rev-parse HEAD).Trim()
    if (-not $local) { throw "cannot determine local HEAD" }
    if (-not $SkipRemote) {
        $remoteLine = git ls-remote origin refs/heads/main
        $remote = ($remoteLine -split '\s+')[0]
        if (-not $remote) { throw "cannot read origin/main; push/authentication must be fixed first" }
        if ($local -ne $remote) {
            throw "origin/main does not contain local HEAD. local=$local remote=$remote; push first, then rerun"
        }
    }

    & "$PSScriptRoot\docker_preflight.ps1" -Image $Image -HostPort $HostPort
    if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw "Docker preflight failed" }

    Write-Host "PASS: release gate; commit $local is pushed and Docker/MCP preflight passed"
} finally {
    Pop-Location
}
