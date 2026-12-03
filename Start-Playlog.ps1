$ErrorActionPreference = 'Stop'
$docker = 'C:\Program Files\Docker\Docker\resources\bin\docker.exe'
Set-Location -LiteralPath $PSScriptRoot
$env:PLAYLEASE_LAN_IP = ''
$lan = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } | Select-Object -First 1
if ($lan) { $env:PLAYLEASE_LAN_IP = $lan.IPv4Address.IPAddress | Select-Object -First 1 }

try {
    if (-not (Test-Path -LiteralPath '\\.\pipe\dockerDesktopLinuxEngine')) {
        & $docker desktop start --detach
    }

    $deadline = [DateTime]::UtcNow.AddMinutes(3)
    do {
        if (Test-Path -LiteralPath '\\.\pipe\dockerDesktopLinuxEngine') {
            & $docker --context desktop-linux info --format '{{.ServerVersion}}'
            if ($LASTEXITCODE -eq 0) {
                & $docker --context desktop-linux compose up -d --build --wait --wait-timeout 60
                if ($LASTEXITCODE -eq 0) {
                    Write-Host 'Local: http://127.0.0.1:5185/'
                    if ($env:PLAYLEASE_LAN_IP) { Write-Host "Wi-Fi IPv4: $env:PLAYLEASE_LAN_IP`nMobile: http://$($env:PLAYLEASE_LAN_IP):5185/" }
                    exit 0
                }
            }
        }
        Start-Sleep -Seconds 5
    } while ([DateTime]::UtcNow -lt $deadline)
    throw 'Docker or Playlog did not become ready.'
} catch {
    Write-Error -ErrorAction Continue $_
    exit 1
}
