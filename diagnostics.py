"""Read-only Windows health checks. They change nothing, so they run without approval.
Some checks (Disks, Defender, Crashes) may return less detail without administrator rights."""

CHECKS = {
    "System": "Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,LastBootUpTime | Format-List",
    "CPU": "Get-CimInstance Win32_Processor | Select-Object Name,LoadPercentage,NumberOfCores | Format-List",
    "RAM": ("Get-CimInstance Win32_OperatingSystem | Select-Object "
            "@{n='FreeGB';e={[math]::Round($_.FreePhysicalMemory/1MB,2)}},"
            "@{n='TotalGB';e={[math]::Round($_.TotalVisibleMemorySize/1MB,2)}} | Format-List"),
    "Disks": "Get-PhysicalDisk | Select-Object FriendlyName,MediaType,HealthStatus,OperationalStatus | Format-Table -AutoSize",
    "GPU": "Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion,Status | Format-List",
    "Internet": "Test-Connection 1.1.1.1 -Count 2 -Quiet",
    "DNS": "Resolve-DnsName microsoft.com | Select-Object -First 1 Name,IPAddress",
    "Defender": "Get-MpComputerStatus | Select-Object AMServiceEnabled,RealTimeProtectionEnabled,AntivirusSignatureLastUpdated | Format-List",
    "Firewall": "Get-NetFirewallProfile | Select-Object Name,Enabled | Format-Table -AutoSize",
    "Recent critical errors": ("Get-WinEvent -FilterHashtable @{LogName='System';Level=1,2} -MaxEvents 10 "
                               "| Select-Object TimeCreated,Id,ProviderName | Format-Table -AutoSize"),
    "Minidumps (BSOD)": "Get-ChildItem C:\\Windows\\Minidump -ErrorAction SilentlyContinue | Select-Object Name,LastWriteTime",
}


def run_all(agent):
    """Run every check through the agent's audit log and return {name: output}."""
    return {name: agent.run_trusted(cmd).strip() for name, cmd in CHECKS.items()}
