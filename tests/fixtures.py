"""Realistic Windows output samples. Tables are built like Format-Table -AutoSize (single-space gaps,
dash line under the header). These are modeled on documented output, not captured from a real machine:
see README 'Real Windows validation checklist'."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from parsers import SERVICES_EXPECTED  # noqa: E402


def ps_table(headers, rows):
    widths = [max([len(h)] + [len(r[i]) for r in rows]) for i, h in enumerate(headers)]
    fmt = lambda cells: " ".join(c.ljust(w) for c, w in zip(cells, widths)).rstrip()  # noqa: E731
    dash = " ".join("-" * w for w in widths)
    return "\n".join([fmt(headers), dash] + [fmt(r) for r in rows]) + "\n"


# ----- SFC -----
SFC_CLEAN = ("\nBeginning system scan.  This process will take some time.\n\n"
             "Beginning verification phase of system scan.\nVerification 100% complete.\n\n"
             "Windows Resource Protection did not find any integrity violations.\n")
SFC_REPAIRED = ("\nVerification 100% complete.\n\n"
                "Windows Resource Protection found corrupt files and successfully repaired them.\n"
                "For online repairs, details are included in the CBS log file located at\n"
                "windir\\Logs\\CBS\\CBS.log.\n")
SFC_UNFIXED = ("\nVerification 100% complete.\n\n"
               "Windows Resource Protection found corrupt files but was unable to fix some of them. "
               "Details are included in the CBS.Log.\n")
SFC_DENIED = "Access is denied.\n"
SFC_UNKNOWN_EN = "Something new Windows printed that Shakil has never seen.\n"

# ----- DISM -----
DISM_OK = ("Deployment Image Servicing and Management tool\nVersion: 10.0.26100.1\n\n"
           "Image Version: 10.0.26100.2454\n\n"
           "[==========================100.0%==========================]\n"
           "The restore operation completed successfully.\nThe operation completed successfully.\n")
DISM_HEALTHY = ("Deployment Image Servicing and Management tool\nVersion: 10.0.26100.1\n\n"
                "Image Version: 10.0.26100.2454\n\nNo component store corruption detected.\n"
                "The operation completed successfully.\n")
DISM_740 = ("Deployment Image Servicing and Management tool\nVersion: 10.0.26100.1\n\n"
            "Error: 740\n\nThe requested operation requires elevation.\n")
DISM_NO_SOURCE = "Error: 0x800f081f\n\nThe source files could not be found.\n"
DISM_GERMAN = "Das Wiederherstellen des Vorgangs wurde erfolgreich abgeschlossen. Größe: OK\n"

# ----- CHKDSK -----
CHKDSK_CLEAN = ("The type of the file system is NTFS.\nStage 1: Examining basic file system structure ...\n"
                "Windows has scanned the file system and found no problems.\nNo further action is required.\n")
CHKDSK_PROBLEMS = "Windows has found problems on the disk. Run chkdsk /f to repair.\n"

# ----- Storage -----
DISKS_OK = ps_table(["FriendlyName", "MediaType", "HealthStatus", "OperationalStatus"],
                    [["Samsung SSD 980 PRO 1TB", "SSD", "Healthy", "OK"],
                     ["WDC WD10EZEX-00BN5A0", "HDD", "Warning", "OK"]])
DISKS_MISSING_HEALTH = ps_table(["FriendlyName", "MediaType", "HealthStatus", "OperationalStatus"],
                                [["Samsung SSD 980 PRO 1TB", "SSD", "Healthy", "OK"],
                                 ["Generic USB", "Unspecified", "", "OK"]])
VOLUMES_OK = ps_table(["DriveLetter", "FileSystemLabel", "SizeRemaining", "Size"],
                      [["C", "Windows", "212.4 GB", "475.9 GB"], ["D", "Data", "1.1 TB", "2 TB"]])

# ----- Services / firewall -----
SERVICES_FULL = ps_table(["Name", "Status", "StartType"],
                         [[n, "Stopped" if n == "WinDefend" else "Running", "Automatic"]
                          for n in SERVICES_EXPECTED])
SERVICES_PARTIAL = ps_table(["Name", "Status", "StartType"],
                            [["BFE", "Running", "Automatic"], ["WinDefend", "Stopped", "Automatic"]])
FIREWALL_OK = ps_table(["Name", "Enabled"], [["Domain", "True"], ["Private", "True"], ["Public", "True"]])
FIREWALL_PARTIAL = ps_table(["Name", "Enabled"], [["Domain", "False"], ["Private", "True"]])

# ----- Defender -----
DEFENDER_OK = ("AMServiceEnabled                 : True\nAntivirusEnabled                 : True\n"
               "RealTimeProtectionEnabled        : True\n"
               "AntivirusSignatureLastUpdated    : 12/29/2026 8:15:00 AM\n"
               "AntivirusSignatureAge            : 1\n")
DEFENDER_ISO = ("AMServiceEnabled : True\nRealTimeProtectionEnabled : False\n"
                "AntivirusSignatureLastUpdated : 2026-12-20T08:15:00+00:00\n")
DEFENDER_NOT_INSTALLED = ("Get-MpComputerStatus : The term 'Get-MpComputerStatus' is not recognized as the "
                          "name of a cmdlet, function, script file, or operable program.\n")

# ----- System info -----
OS_OK = ("Caption        : Microsoft Windows 11 Pro\nVersion        : 10.0.26100\n"
         "LastBootUpTime : 12/28/2026 9:10:00 AM\n")
OS_NULL_CAPTION = "Caption        : \nVersion        : 10.0.26100\nLastBootUpTime : null\n"
OS_NUMERIC_DATE_ONLY = "Caption : Windows 10 Pro\nVersion : 10.0.19045\nLastBootUpTime : 2026-12-28\n"

# ----- Startup / events / dumps -----
STARTUP_OK = ps_table(["Name", "Command", "Location"],
                      [["OneDrive", '"C:\\Users\\me\\AppData\\Local\\Microsoft\\OneDrive\\OneDrive.exe" /background',
                        "HKU\\S-1-5-21\\Run"],
                       ["Updater", "C:\\Users\\me\\AppData\\Local\\Temp\\updater.exe", "Startup"]])
STARTUP_WRAPPED = STARTUP_OK + "                 /silent\n"
EVENTS_NONE = "No events were found that match the specified selection criteria.\n"
EVENTS_KERNEL_POWER = ps_table(["TimeCreated", "Id", "ProviderName"],
                               [["12/28/2026 9:08:00 AM", "41", "Microsoft-Windows-Kernel-Power"]])
MINIDUMPS = ps_table(["Name", "LastWriteTime"], [["122826-9437-01.dmp", "12/28/2026 9:12:44 AM"]])
APP_CRASHES = ("Faulting application name: chrome.exe, version: 131.0.1\n"
               "Faulting application name: chrome.exe, version: 131.0.1\n")
CBS_HITS = "2026-12-20 10:01:02, Info CSI 00000001 [SR] Corrupt file found in component store\n"

# ----- Network -----
INTERNET_TRUE = "True\n"
INTERNET_FALSE = "False\n"
DNS_OK = ps_table(["Name", "IPAddress"], [["microsoft.com", "20.112.52.29"]])
DNS_NO_ANSWER = "Resolve-DnsName : DNS name does not exist\n"

# ----- Temp -----
TEMP_LARGE = "2048.5\n"
TEMP_UNEXPECTED = "Access to the path is denied\n"
