# Run this script from an elevated PowerShell window.
$ErrorActionPreference = 'Stop'
$serviceName = 'ShakilITAssistantAgent'
$exe = Join-Path $PSScriptRoot '..\publish\Agent\ShakilITAssistant.Agent.exe'
$exe = [System.IO.Path]::GetFullPath($exe)
if (-not (Test-Path -LiteralPath $exe)) {
    $exe = Join-Path $PSScriptRoot 'ShakilITAssistant.Agent.exe'
}
if (-not (Test-Path -LiteralPath $exe)) {
    throw "Agent executable not found. Put this script beside ShakilITAssistant.Agent.exe, or use the publish/Agent folder."
}
$existing = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
if ($existing) {
    if ($existing.Status -eq 'Running') { Stop-Service -Name $serviceName -Force }
    sc.exe delete $serviceName | Out-Null
    Start-Sleep -Seconds 2
}
New-Service -Name $serviceName -DisplayName 'Shakil IT Assistant Background Agent' -BinaryPathName "`"$exe`"" -Description 'Monitors basic Windows health and performs limited, predefined safe diagnostics.' -StartupType Automatic
Start-Service -Name $serviceName
Get-Service -Name $serviceName | Format-List Name, DisplayName, Status, StartType
Write-Host "Agent installed. Logs: $env:ProgramData\ShakilITAssistant\agent.log"
