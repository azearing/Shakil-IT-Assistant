# Run this script from an elevated PowerShell window.
$ErrorActionPreference = 'Stop'
$serviceName = 'ShakilITAssistantAgent'
$service = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
if (-not $service) {
    Write-Host 'Shakil IT Assistant Agent service is not installed.'
    exit 0
}
if ($service.Status -ne 'Stopped') { Stop-Service -Name $serviceName -Force }
sc.exe delete $serviceName | Out-Null
Write-Host 'Agent service removed. Existing diagnostic logs were kept in ProgramData\ShakilITAssistant.'
