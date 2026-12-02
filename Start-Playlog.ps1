$ErrorActionPreference = 'Stop'
$docker = 'C:\Program Files\Docker\Docker\resources\bin\docker.exe'
Set-Location -LiteralPath $PSScriptRoot

try {
    if (-not (Test-Path -LiteralPath '\\.\pipe\dockerDesktopLinuxEngine')) {
        & $docker desktop start --detach
    }

    $deadline = [DateTime]::UtcNow.AddMinutes(3)
    do {
        if (Test-Path -LiteralPath '\\.\pipe\dockerDesktopLinuxEngine') {
            & $docker --context desktop-linux info --format '{{.ServerVersion}}'
            if ($LASTEXITCODE -eq 0) {
                & $docker --context desktop-linux compose up -d --wait --wait-timeout 60
                if ($LASTEXITCODE -eq 0) { exit 0 }
            }
        }
        Start-Sleep -Seconds 5
    } while ([DateTime]::UtcNow -lt $deadline)
    throw 'Docker or Playlog did not become ready.'
} catch {
    Write-Error -ErrorAction Continue $_
    exit 1
}
