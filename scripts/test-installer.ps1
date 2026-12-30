# Tests the real Shakil installer on a clean Windows machine. Every step is checked against an observable
# result. A step is PASS only when its check succeeds. Steps that need a person (for example, judging what
# the window looks like) are reported as SKIP with the reason, never as PASS.
param(
  [Parameter(Mandatory = $true)][string]$Installer,
  [string]$Report = "installer-test-report.txt"
)

$ErrorActionPreference = "Stop"
$lines = New-Object System.Collections.Generic.List[string]
$script:failures = 0
$script:appDir = $null
$script:appExe = $null

function Record([string]$status, [string]$name, [string]$detail = "") {
  $line = "{0,-5} {1}" -f $status, $name
  if ($detail) { $line += " - $detail" }
  $lines.Add($line)
  Write-Host $line
}

function Check([string]$name, [scriptblock]$body) {
  try {
    $detail = & $body
    Record "PASS" $name ([string]$detail)
  } catch {
    $script:failures++
    Record "FAIL" $name $_.Exception.Message
  }
}

function Wait-Until([scriptblock]$condition, [int]$seconds) {
  for ($i = 0; $i -lt $seconds; $i++) {
    if (& $condition) { return $true }
    Start-Sleep -Seconds 1
  }
  return $false
}

function Stop-Quietly($proc) {
  if ($proc -and -not $proc.HasExited) { try { $proc.Kill() } catch {} }
}

$installerPath = (Resolve-Path $Installer).Path
$tempData = Join-Path $env:TEMP ("shakil-test-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $tempData | Out-Null
$startedAt = Get-Date
Record "INFO" "installer" ("{0} ({1:N1} MB, SHA256 {2})" -f (Split-Path $installerPath -Leaf), ((Get-Item $installerPath).Length / 1MB), (Get-FileHash $installerPath -Algorithm SHA256).Hash)

Check "installer size is plausible (15 to 400 MB)" {
  $mb = (Get-Item $installerPath).Length / 1MB
  if ($mb -lt 15 -or $mb -gt 400) { throw ("{0:N1} MB is outside 15-400 MB" -f $mb) }
  "{0:N1} MB" -f $mb
}

Check "silent install exits with code 0" {
  $p = Start-Process -FilePath $installerPath -ArgumentList "/S" -PassThru -Wait
  if ($p.ExitCode -ne 0) { throw "installer exit code $($p.ExitCode)" }
  "exit 0"
}

Check "program files are installed" {
  $exe = Get-ChildItem $env:LOCALAPPDATA -Recurse -Filter "shakil-desktop.exe" -Depth 4 -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $exe) { throw "shakil-desktop.exe not found under LOCALAPPDATA" }
  $script:appExe = $exe.FullName
  $script:appDir = $exe.DirectoryName
  $api = Join-Path $script:appDir "binaries\shakil-api.exe"
  if (-not (Test-Path $api)) { throw "bundled backend not found at $api" }
  "app: $script:appDir"
}

Check "uninstaller is installed" {
  $u = Get-ChildItem $script:appDir -Filter "uninstall*.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $u) { throw "no uninstall*.exe in $script:appDir" }
  $u.Name
}

Check "Start Menu shortcut exists" {
  $s = Get-ChildItem (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs") -Recurse -Filter "Shakil*.lnk" -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $s) { throw "no Shakil*.lnk in the Start Menu" }
  $s.Name
}

Check "desktop shortcut exists" {
  $desktop = [Environment]::GetFolderPath("Desktop")
  $s = Get-ChildItem $desktop -Filter "Shakil*.lnk" -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $s) { throw "no Shakil*.lnk on the desktop" }
  $s.Name
}

$script:api = $null
Check "installed backend starts, answers health, and enforces the token" {
  $env:SHAKIL_DATA_DIR = $tempData
  $script:api = Start-Process -FilePath (Join-Path $script:appDir "binaries\shakil-api.exe") -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $tempData "api-out.txt")
  $info = $null
  $ok = Wait-Until {
    $l = Get-Content (Join-Path $tempData "api-out.txt") -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($l) { $script:info = $l | ConvertFrom-Json; return $true }
    return $false
  } 60
  if (-not $ok) { throw "backend did not print its launch line within 60 seconds" }
  $base = "http://127.0.0.1:$($script:info.port)"
  $health = Invoke-RestMethod -Uri "$base/health" -TimeoutSec 10
  if ($health.status -ne "ok") { throw "health status was '$($health.status)'" }
  $denied = $false
  try { Invoke-RestMethod -Uri "$base/models" -TimeoutSec 10 | Out-Null } catch { $denied = $true }
  if (-not $denied) { throw "a request without the token was not refused" }
  "version $($health.version)"
}
Stop-Quietly $script:api
Remove-Item Env:SHAKIL_DATA_DIR -ErrorAction SilentlyContinue

$script:app = $null
Check "application window opens" {
  $script:app = Start-Process -FilePath $script:appExe -PassThru
  $ok = Wait-Until { $p = Get-Process -Id $script:app.Id -ErrorAction SilentlyContinue; return ($p -and $p.MainWindowHandle -ne 0) } 60
  if (-not $ok) { throw "no window appeared within 60 seconds" }
  $title = (Get-Process -Id $script:app.Id).MainWindowTitle
  if ($title -ne "Shakil - IT Assistant") { throw "window title was '$title'" }
  "title: $title"
}

Check "application starts its backend as a child process" {
  $ok = Wait-Until {
    $kids = Get-CimInstance Win32_Process -Filter "Name='shakil-api.exe'" -ErrorAction SilentlyContinue |
      Where-Object { $_.ParentProcessId -eq $script:app.Id }
    return [bool]$kids
  } 30
  if (-not $ok) { throw "no shakil-api.exe child process found" }
  "child process running"
}

Record "SKIP" "page content loads and in-app requests succeed" "needs screen automation; covered by the frontend integration tests, confirm by eye on first run"

Check "closing the window stops the application and its backend" {
  if ($script:app.HasExited) { throw "application exited before the test closed it" }
  [void]$script:app.CloseMainWindow()
  $gone = Wait-Until { return $script:app.HasExited } 30
  if (-not $gone) { throw "application did not exit 30 seconds after the window was closed" }
  $orphan = Wait-Until {
    return -not (Get-CimInstance Win32_Process -Filter "Name='shakil-api.exe'" -ErrorAction SilentlyContinue)
  } 15
  if (-not $orphan) { throw "shakil-api.exe is still running after the application closed" }
  "application and backend stopped"
}

Check "uninstall removes program files and shortcuts" {
  $u = Get-ChildItem $script:appDir -Filter "uninstall*.exe" | Select-Object -First 1
  $p = Start-Process -FilePath $u.FullName -ArgumentList "/S" -PassThru -Wait
  if ($p.ExitCode -ne 0) { throw "uninstaller exit code $($p.ExitCode)" }
  Start-Sleep -Seconds 3
  if (Test-Path $script:appDir) { throw "program folder still exists: $script:appDir" }
  $leftover = @(
    Get-ChildItem (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs") -Recurse -Filter "Shakil*.lnk" -ErrorAction SilentlyContinue
    Get-ChildItem ([Environment]::GetFolderPath("Desktop")) -Filter "Shakil*.lnk" -ErrorAction SilentlyContinue
  )
  if ($leftover.Count -gt 0) { throw "shortcuts left behind: $($leftover.Name -join ', ')" }
  "program files and shortcuts removed"
}

# Cleanup in case a step failed part way through.
Stop-Quietly $script:app
Get-Process -Name "shakil-api" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force $tempData -ErrorAction SilentlyContinue

$os = (Get-CimInstance Win32_OperatingSystem).Caption
$summary = if ($script:failures -eq 0) { "RESULT: all checks passed" } else { "RESULT: $script:failures check(s) FAILED" }
$header = @(
  "Shakil installer test report",
  "Started:  $($startedAt.ToString('u'))",
  "Finished: $((Get-Date).ToUniversalTime().ToString('u'))",
  "Runner:   $os",
  "Installer: $(Split-Path $installerPath -Leaf)",
  ""
)
($header + $lines + @("", $summary)) | Set-Content -Path $Report -Encoding utf8
Write-Host $summary
if ($script:failures -gt 0) { exit 1 }
