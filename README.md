# Shakil — IT Assistant (v0.2: repair and reporting engine)

Shakil diagnoses a Windows PC, explains each problem in plain language, proposes repairs,
runs them only after you approve, verifies each one, and writes reports.

## What's included

- **AI router:** OpenAI-compatible providers in priority order, with retry and exponential backoff on 429, 500, 502, 503 and timeouts. Auth errors skip the provider for 10 minutes. Token usage is tracked (`/models`).
- **Diagnosis (`/scan`):** nine repair modules analyze the diagnostic output and produce findings with a severity (critical, high, medium, low, info), a cause, a plain-language explanation and optional steps.
- **Repair modules:** SFC/DISM system files, network and DNS, temp-folder cleanup, disk health, Windows services, startup apps, Defender status, firewall profiles, and crashes (BSOD dumps, unexpected shutdowns, repeated app crashes).
- **Repair engine (`/repair`, `/repair-approve <id>`):** shows the full plan, then on approval it checks for Administrator rights, creates a restore point, backs up config for each step, runs the step, verifies it against a regex, re-diagnoses, and reports what was resolved, what remains and what failed. Each step includes rollback guidance.
- **Reports (`/report [json txt html]`):** system info, problems with severity, repair actions, before and after status, failed operations and recommendations. Saved to `~/.shakil/reports/`.
- **PowerShell agent and safety (unchanged in behavior):** read-only commands run automatically. Changes need `/approve`. A blocklist covers formatting, disabling Defender or the firewall, shutdowns and download-and-run. Registry writes are never run by the agent.
- **Audit log:** every proposal, backup, repair, verification and summary goes to `~/.shakil/audit.db`.

## Safety rules enforced in code

- Every repair needs the plan ID typed by you (`/repair-approve <id>`). Plans are one-time.
- Administrator steps are refused, with nothing changed, unless the session is elevated. Shakil never elevates silently.
- Defender and the firewall are never turned off. The firewall profile step only turns a profile on, and Defender real-time protection is report-only.
- Deletions are limited to the temp folders and never touch Documents, Desktop, Downloads, Pictures, Videos, Music or OneDrive.
- Registry edits are blocked. `chkdsk /f` is never run automatically.
- Each step's config is backed up before it runs. The backup is stored with the run in `~/.shakil/backups/<run-id>/`.

## Setup (Windows 10/11, Python 3.11+)

```
cd shakil
pip install -r requirements.txt
set OPENAI_API_KEY=sk-...
set GROQ_API_KEY=your-key-here
python main.py
```

Keys are read from environment variables. Edit `providers.json` to change providers, models, tiers or priority. The model names are examples, so check each provider's current list. Run the terminal **as Administrator** for repairs that need it.

## Usage

| Command | Action |
|---|---|
| (any text) | Chat with the AI |
| `/diag` | Raw diagnostic output, explained by the AI |
| `/scan` | Full diagnosis with severity-ranked findings |
| `/repair` | Build a repair plan from the last scan (nothing runs) |
| `/repair-approve <id>` | Execute the approved plan |
| `/report [json] [txt] [html]` | Save reports (all three by default) |
| `/models` | Provider status and token usage |
| `/approve <id>` | Approve a single AI-suggested change |
| `/exit` | Quit |

Typical session: `/scan`, then `/repair`, read the plan, `/repair-approve <id>`, restart if asked, `/scan` again to confirm, then `/report`.

## Rollback

1. Per-step guidance is printed after every repair and saved in the run's `result.json`.
2. For a full undo, open **System Restore** (`rstrui.exe`) and choose the point named `Shakil repair <id>`.
3. Config backups are in `~/.shakil/backups/<run-id>/`. Compare them with the current state before restoring anything by hand.

## Testing

```
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

The 122 Python tests run on any OS. They mock all Windows commands and HTTP calls, and cover:

- command classification and blocklist
- every module's analysis, including a healthy-system case with no findings
- router retry, backoff, fallback, cooldown and total failure
- approval flow, including unknown IDs, blocked commands and restore-point ordering
- repair engine: admin refusal, backup, verification pass and fail, one-time plans, unsafe deletion refused, and rollback output
- reports: HTML escaping, JSON and TXT content, and writing all three formats

### Not yet tested (needs a real Windows machine)

- Every real PowerShell command in `repair_modules.py` and `diagnostics.py`, and their output formats. Parsers were written against documented output and not run against real output.
- `Checkpoint-Computer` (restore points are limited to one per 24 hours by default, and may be disabled).
- `sfc`, `DISM` (may exceed 30 minutes on a damaged image), `chkdsk`, and `netsh` resets.
- The Administrator check and admin refusal in a real elevated versus non-elevated session.
- Date parsing for Defender signature age, which depends on the system locale (the code expects US format).
- Temp-folder cleanup on a real profile, including locked files.
- The live AI providers and their rate-limit responses.

## Known limitations

- Crash-dump and Kernel-Power checks report a symptom. They don't identify the failing driver.
- Startup and app-crash findings are advice-only. Shakil never uninstalls apps or disables startup entries.
- The CBS log check can match old, already-fixed entries. The SFC and DISM verification steps are what confirm the real state.

## Phase 3 handoff (Tauri + React GUI)

The core is ready for a GUI without changes to its logic:

- `diagnose(agent)` returns `(outputs, findings)`. Findings and reports are plain dicts with `summary()`.
- `RepairEngine.plan()` and `execute()` return plain dicts and text, so they map to UI state.
- `build_report()` and `save_reports()` produce the same data in JSON, TXT and HTML.

The next step is to wrap these in a JSON-over-stdio sidecar process that Tauri starts, with one method per action (scan, plan, approve, report, models). The React UI then becomes a client for that API. Approval stays a separate, explicit call that the UI can only make after the user clicks.

## Parser hardening (v0.3)

### How parsing decides success

- Parsers never raise. Each returns a status: `ok`, `partial`, `empty`, `error`, `timeout`, `access_denied`, `localized`, or `unexpected`.
- `ok` requires a known success phrase. Output alone is never success.
- A non-zero exit code downgrades `ok` to `error`. A timeout or cancel is recorded and never parsed as a result.
- Repairs are verified twice: the verification command must match, and must also exit 0. A repair that timed out or was cancelled is never reported as resolved.
- A check that is `partial` or `unexpected` is reported as "Could not fully verify" (info). It is never treated as healthy, and a repair that depends on it is not counted as resolved.
- Repair commands must fully match an approved policy (`policy.py`). AI-suggested or user-typed changes that are not on that list are refused, at proposal time and again at approval time.
- Output is decoded from UTF-16, UTF-8 or OEM code page. Table columns are read from the dash line, so single-space gaps work.

### Supported Windows versions (intended, not verified)

- Windows 10 (22H2) and Windows 11 (23H2 and later), PowerShell 5.1 (default) and PowerShell 7+.
- English output is the tested target. Other languages are reported as `localized`, not parsed.
- Windows Server, Windows 8 and earlier, and ARM64 are not targeted.

### Parser limitations

- Parsers match English phrases in SFC, DISM and CHKDSK. Their wording can change between Windows builds, and a changed phrase shows up as `unexpected`, not as a false pass.
- Date parsing covers en-US (`M/d/yyyy h:mm:ss tt`), ISO 8601, and day-first `dd.MM.yyyy HH:mm:ss`. Other locales are reported as unrecognized.
- `Get-ChildItem ... -ErrorAction SilentlyContinue` hides access errors, so an empty result can mean "no files" or "no access". Crash-dump and CBS checks have this limit.
- Format-Table with `-Wrap` produces continuation lines. These are skipped and reported, which makes the result `partial`.
- Parsers work from the text the diagnostic commands print. They do not read the event log or CBS.log directly.

### Known issues

- DISM and SFC can run longer than 30 minutes on a damaged image. The repair timeout is 30 minutes and then the run is reported as `timeout`.
- Cancellation stops PowerShell but cannot undo a change that was already applied. Use the restore point.
- The command prefix sets UTF-8 console output. Native tools (sfc, chkdsk) may still print in the OEM code page. The decoder handles that, but the mojibake check is heuristic.
- A per-command exit code of `-1` means PowerShell was not found. It is treated as a failure.

### Testing

```
cd shakil
python -m unittest discover -s tests -v
python -m py_compile main.py model_router.py powershell_agent.py diagnostics.py repair_modules.py repair_engine.py reporting.py parsers.py policy.py
```

Test layout:

- `tests/fixtures.py`: realistic output samples: success, failure, partial, empty, localized, access denied, UTF-16 and wrapped tables. These are modeled on documented output, not captured from real machines.
- `tests/test_parsers.py`: one or more tests per parser, plus date formats, table alignment, exit-code and timeout handling, and completeness.
- `tests/test_safety.py`: policy (including a regression test that every module's repair command is approved), the decoder, timeout and cancel with a mocked process, approval re-checks, and engine verification.
- `tests/test_core.py`: the original 22 tests, unchanged in behavior.

All Windows commands and HTTP calls are mocked. A passing run proves the parsers and safety logic, not that the commands work on Windows.

### Real Windows validation checklist

Run these on a test machine as an administrator, and save the raw output of each one as a fixture. Do not claim Windows compatibility until each item passes.

1. `sfc /scannow` and `sfc /verifyonly`: confirm the success and failure phrases and the exit codes. Check the UTF-16 handling in a redirected run.
2. `DISM /Online /Cleanup-Image /CheckHealth` and `/RestoreHealth`: confirm the progress-bar cleanup and the 740 (not elevated) path.
3. `chkdsk C: /scan`: confirm the phrases and exit codes.
4. `Get-PhysicalDisk | Select-Object FriendlyName,MediaType,HealthStatus,OperationalStatus | Format-Table -AutoSize`: confirm column alignment on a machine with an NVMe and a USB drive.
5. `Get-MpComputerStatus` on Defender and on a machine with third-party antivirus. Check the date format on your locale.
6. `Get-NetFirewallProfile | Select-Object Name,Enabled | Format-Table -AutoSize`.
7. `Get-Service` with the critical names. Confirm `StartType` values.
8. `Get-CimInstance Win32_StartupCommand ... -Wrap` with long commands. Check how wrapped rows look.
9. `Get-WinEvent` with no matches (confirm the "No events were found" message) and with matches (confirm the table columns).
10. `Checkpoint-Computer` on a machine where restore points are on and off. Check the 24-hour limit.
11. `Test-Connection 1.1.1.1 -Quiet` and `Resolve-DnsName microsoft.com`, both with and without internet access.
12. A non-admin session running a repair. Confirm the plan is refused and nothing runs.
13. A DISM run longer than 300 seconds. Confirm it is not cut off.
14. A cancel during a long SFC run. Confirm the process stops.

Save the raw output of each run under `tests/fixtures/real/` and add a test for each one. The synthetic fixtures in `tests/fixtures.py` should then be replaced or checked against them.

### Modified files in v0.3

New: `parsers.py`, `policy.py`, `tests/fixtures.py`, `tests/test_parsers.py`, `tests/test_safety.py`.
Changed: `powershell_agent.py` (decoding, timeout and cancel, exit codes, policy checks at propose and approval), `repair_engine.py` (policy, exit-code verification, completeness, verified-only resolution), `diagnostics.py` (empty output is kept as empty), `README.md`.
Unchanged: `main.py`, `model_router.py`, `repair_modules.py`, `reporting.py`, `providers.json`, `requirements.txt`, `tests/test_core.py`.

### Remaining Windows-specific risks

- Every parser is written against documented output, not captured output. A changed string on a real build shows up as `unexpected` at best.
- Restore point creation may fail silently under some group policies. The restore point result is recorded but does not block a repair.
- Services can be stopped by policy, and starting one may fail. The result is reported as unverified.
- The `Checkpoint-Computer` limit of once per 24 hours means some repairs will not get their own restore point.
- Localized Windows builds are not parsed. They are reported, but a German or Japanese machine will get less coverage.
- The Defender signature update step depends on Microsoft's update service being reachable.

## Fixture capture (v0.4)

`capture_fixtures.py` collects real, read-only Windows diagnostic output so the parsers can be tested against it. It is the first step of the real-Windows validation checklist.

**Status: not yet run on Windows.** Its commands, parsers and privacy checks are tested with mocks only. Until someone runs it on a real machine and reviews the output, nothing here is verified against real Windows output.

### What it runs

Only the fixed commands in `CAPTURE_COMMANDS`. `python capture_fixtures.py --list` prints them without running anything.

| Area | Commands |
|---|---|
| System | OS (caption, version, boot time), CPU, RAM, GPU, PowerShell and Windows version probe |
| Storage | `Get-PhysicalDisk`, `Get-Volume`, `chkdsk C: /scan` |
| System files | `sfc /verifyonly`, `DISM /Online /Cleanup-Image /CheckHealth` |
| Security | `Get-MpComputerStatus`, `Get-NetFirewallProfile` |
| Services and startup | `Get-Service` (critical names), `Win32_StartupCommand` |
| Events and crashes | System error and critical events (last 10), minidump listing |
| Network | `Test-Connection 1.1.1.1`, `Resolve-DnsName microsoft.com` |

`--deep` adds `DISM /Online /Cleanup-Image /ScanHealth`, which can run for 10 minutes or more.

### What it never runs

Every command is checked before it runs. The check refuses `/scannow`, `/RestoreHealth`, `/f`, any `Set-`, `Start-`, `Stop-`, `Remove-`, `New-`, `Clear-`, `Update-`, `Invoke-` or `Checkpoint-` command, `reg add/delete/import`, `netsh`, `diskpart`, `bcdedit`, `shutdown`, and any command not in the fixed list. The capture list is also tested to never contain a repair-only command. The only overlap with the repair policy is three read-only verification commands: `sfc /verifyonly`, `DISM CheckHealth`, and `chkdsk /scan`.

### Consent, redaction and export

1. **Consent.** The tool shows what it collects and what it does, then requires you to type `YES`. Anything else cancels, and nothing runs.
2. **Redaction before saving.** Usernames in `C:\Users\<name>` paths, the current username and computer name, email addresses, MAC addresses, IPv4 addresses, and secret values (`password=`, `token=`, `api_key=`) are replaced. IPs get stable RFC 5737 documentation addresses (`198.51.100.N`), so parsers still see a valid address. Loopback and version numbers are kept.
3. **No raw bytes.** Only redacted UTF-8 text is saved. The original encoding is recorded in the manifest, not the bytes.
4. **Review.** After capture, a table shows each command's status, exit code, duration and redaction count. You can exclude any command by id. The files stay local.
5. **Export.** A zip is created only if you type `EXPORT`. Pressing Enter keeps the files local.

### Windows execution

1. Install Python 3.11 or later for Windows, and open PowerShell in the `shakil` folder.
2. Check what will run: `python capture_fixtures.py --list`
3. Run it. Administrator gives fuller output for SFC, DISM and events, but the tool works as a normal user too:
   `python capture_fixtures.py`
   To include the slow DISM scan: `python capture_fixtures.py --deep --timeout 900`
4. Type `YES` when prompted. Capture takes 1 to 5 minutes, and longer with `--deep`.
5. Review the table. Exclude anything you don't want, then type `EXPORT` to make a zip, or press Enter.
6. Output goes to `%USERPROFILE%\.shakil\fixtures\<timestamp>\` (zip in the same folder).
7. Check the redaction. Open a few `.txt` files and confirm no personal data remains before you share anything.

Use the output to replace the synthetic fixtures. Copy the `.txt` files into `tests/fixtures/real/`, add a parser test for each, and run the parser tests against them.

### Output layout

```
<timestamp>/
  manifest.json          versions, per-command status, exit code, duration, encoding, redactions
  os.txt, disks.txt, ... redacted output, UTF-8
```

`examples/example_session/` shows the layout. It is synthetic (`"synthetic": true`), so its statuses come from the test fixtures, not from a real machine.

### Encoding detection

The tool checks for a UTF-16 BOM, a UTF-8 BOM, and NUL bytes (UTF-16 without a BOM, as sfc writes when redirected). It then tries UTF-8 and falls back to the OEM code page (cp437). The method used is recorded per command as `encoding_basis`. A wrong guess shows up as garbled text in the `.txt` file, so check a few files after the first run.

### Testing

`tests/test_capture.py` covers the command guard, consent refusal, exclusion and export, permission errors (flagged, not parsed), timeouts (process killed, status recorded), encoding detection, redaction (including a check that redacted DNS output still parses), the manifest fields, and incomplete output. All commands are mocked, so the tests run on any OS.

### Modified files in v0.4

New: `capture_fixtures.py`, `tests/test_capture.py`, `examples/example_session/` (synthetic).
Changed: `parsers.py` (`parse_result` takes an explicit parser), `README.md`.
Unchanged: everything else, including all 78 earlier tests.

### Remaining Windows-specific risks for this tool

- `Get-MpComputerStatus` output for third-party antivirus, and its date format on non-US locales.
- `chkdsk C: /scan` can take several minutes on large disks. The default timeout is 120 seconds, so use `--timeout` for big drives.
- `Get-Volume` and `Get-PhysicalDisk` may need Administrator rights on some machines. Non-admin runs will show `access_denied` for those.
- Redaction is pattern-based. It cannot find a personal name that appears in free text, so check the output before exporting.

## Desktop application status (v0.5) — read this first

**What exists now**

- `shakil_api.py`: a local API (FastAPI) that the desktop UI calls. It binds to 127.0.0.1 on a free port, generates a new random token at each launch, and rejects every request without it. It exposes hardware status, scans, approval-gated repairs, reports, the activity log, provider management and connection tests, chat, and settings. API keys are write-only: they go to the OS credential store and are never returned.
- 22 new API tests (118 in total). They cover token enforcement, the typed APPROVE gate, the administrator refusal, key secrecy, HTTPS-only provider URLs (localhost allowed), report path traversal, chat without a provider, settings validation, and the activity log.
- `installer/shakil.iss`: an Inno Setup script that installs the API, the README and the default provider file, with an uninstaller. It is a packaging preview.
- `.github/workflows/build-windows.yml`: a GitHub Actions workflow that runs on a real Windows runner. It runs the tests, builds `shakil-api.exe` with PyInstaller, smoke-tests it (startup, health check, token enforcement), compiles the installer, runs a silent install and uninstall, and uploads `Shakil-IT-Assistant-Setup-PREVIEW.exe` as an artifact.

**What does not exist yet**

- **The desktop GUI.** There is no React or Tauri frontend, no welcome screen, no dashboard, and no first-run wizard. The 10 screens in the brief are not built.
- **The final installer.** `Shakil-IT-Assistant-Setup.exe` is not produced. The preview installs only the API, and creates no shortcuts because there is no UI to launch.
- **Windows validation.** The API has been run on Linux only. The CI workflow has never been run, so the PyInstaller build, the Inno Setup compile and the silent install are all unverified.
- **Model integration.** `providers.json` ships with example model names, not confirmed working ones. Nothing has been tested against a live provider.
- **Secure key storage on Windows.** It depends on the `keyring` package and Windows Credential Manager. Neither has been tested on Windows. On a PC without them, saving a key returns 503 and nothing is stored.

**How the CI artifact is produced**

Pushing this folder to a GitHub repository runs the workflow on `main`, or you can start it manually from the Actions tab (`build-windows`). When it finishes, download the artifact `Shakil-IT-Assistant-Setup-PREVIEW` from the run page. If any step fails, the run log shows the step and the error. Send that log back and the next fix can be made from it.

**Decision needed before the GUI is built**

The brief names Tauri and React. Tauri needs a Node toolchain and a Rust build on Windows, which adds CI complexity. A simpler option is a React web UI, built to static files and served by this API, shown in an Edge or WebView2 app window. The app would then need no Node runtime on the user's PC and fewer build steps. Confirm which you prefer and the GUI can be built on the API as it stands.

**Behavior rules that the GUI must keep**

- Chat replies are text only. A command in a reply is never run from the chat endpoint.
- Repairs run only after `POST /repair/{id}/approve` with `confirm` set to `APPROVE`, and only if the session is already running as administrator.
- The API never elevates privileges and never disables Defender or the firewall.

## Desktop GUI status (v0.6) — read this first

**Built and verified in this environment (Linux, Node 22, Python 3.12)**

- React UI in `desktop/web/` (TypeScript, Vite). Type check passes, the production build succeeds, and 16 frontend tests passed at the v0.6 milestone.
- Integration tests start the real `shakil_api.py` and call it through the TypeScript client (7 tests, including token rejection, the HTTPS-only provider rule, and settings persistence).
- Five screens, connected to real endpoints:
  - **PC Health** (`/hardware`): processor, memory, graphics, drives and volumes, with per-item status and problems.
  - **AI Assistant** (`/chat`): text-only replies, with the provider and model shown.
  - **Model Manager** (`/models`, `/models/{name}/key`, `/models/{name}/test`, `DELETE`): add providers, save keys (write-only), test connections, and delete with a confirmation step.
  - **Activity Log** (`/activity`).
  - **Settings** (`/settings`): theme and re-running the setup.
- First-launch setup: explains Shakil, adds an AI provider (optional), shows detected hardware, and then opens the app.
- Tauri shell in `desktop/src-tauri/`: starts the bundled API, reads its launch line, and passes port and token to the UI through an initialization script. The token is never written to disk or logged.
- Fixed in this version: the sidecar printed its port before it was accepting connections. It now listens first, then announces the port. This race would also have broken the earlier Windows smoke test.

**Not built yet**

- **Five of the ten screens:** Diagnostics, Auto Repair, Security Center, Network Center, and Reports. Auto Repair is the one that needs the most care, because it has to present the approval flow and the typed APPROVE confirmation before any change runs.
- **Tauri build verification.** Rust is not installed here, so the Tauri shell has not been compiled. CI is the first place it will be checked.
- **The Windows installer.** CI has not run, so `Shakil-IT-Assistant-Setup.exe` has not been produced.
- **Windows-only behavior:** credential storage, the NSIS install and uninstall paths, WebView2, and the window itself have not been tested on Windows.

**How the installer will be produced**

Push this folder to a GitHub repository. The `build-desktop` workflow runs on `main`, or you can start it from the Actions tab. It runs the Python tests, the frontend tests (including the integration tests), builds the API, builds the Tauri installer, renames it to `Shakil-IT-Assistant-Setup.exe`, and tests a silent install and uninstall. The artifact is `Shakil-IT-Assistant-Setup`. The older `build-windows` workflow builds only the API preview and can be deleted.

**Cleanup**

`desktop/web/node_modules` is left over from a failed install on this file system. It is not used by CI. Delete the folder before you push.

## Complete application status (v0.7) — read this first

**All ten screens are built and connected to real endpoints:** AI Assistant, PC Health, System Diagnostics, Auto Repair, Security Center, Network Center, Model Manager, Reports, Settings, Activity Log. The first-launch setup runs before them.

**Verified in this environment (Linux, Python 3.12, Node 22)**

- Python: 122 tests pass (the earlier 118, plus four for the new `/security` and `/network` endpoints).
- Frontend: TypeScript type check passes, the production build succeeds, and 27 tests pass. These include seven integration tests that start the real Python API and call it through the TypeScript client.
- The repair approval gate is tested directly: a repair can only start with a plan ID and the exact word `APPROVE`.

**Not verified here**

- The Tauri desktop shell has not been compiled. Rust is not installed in this environment.
- The Windows installer has not been built or tested. It is produced by `.github/workflows/build-desktop.yml`, which has never run.
- The screens have not been opened in a real browser or Tauri window. The tests render them to HTML and check the logic, not the appearance.
- Windows-only behavior is untested: credential storage, the PowerShell checks, restore points, the repair commands, WebView2, the installer's install and uninstall, and the window itself.

**Known gaps against the original brief**

- Notifications: there are no toast notifications. Results and errors appear inline on each screen.
- Loading indicators are text messages, not spinners.
- The About section shows the version only.
- Reports: HTML reports are displayed as source text, not rendered.
- Logs: the Activity Log shows operations. There is no separate file-log viewer.
- Network: the checks cover internet reachability and name resolution. There is no adapter or IP-configuration view.

**To produce `Shakil-IT-Assistant-Setup.exe`**

1. Create a GitHub repository and upload this `shakil` folder to it.
2. Open the repository's Actions tab, choose `build-desktop`, and run it.
3. When the run finishes, download the `Shakil-IT-Assistant-Setup` artifact from the run page.
4. If a step fails, send the log for that step.

I cannot access GitHub, so I cannot run the workflow, and I cannot provide a download link.

## User guide (intended flow — to be confirmed by the first CI run)

1. Run `Shakil-IT-Assistant-Setup.exe` and follow the installer. It does not need administrator rights.
2. Open Shakil from the desktop or Start Menu shortcut.
3. On first launch, add an AI provider: enter a name, the provider's HTTPS address, the model name, and your API key. Shakil tests the connection. You can skip this and add a provider later in Model Manager.
4. **PC Health** shows processor, memory, graphics, drives and volumes.
5. **System Diagnostics** runs a full scan. It explains each problem and changes nothing.
6. **Auto Repair** builds a plan from the latest scan and lists every action. To run it, type `APPROVE` and confirm. Shakil creates a restore point where Windows allows one, backs up affected settings, runs the actions, checks the result, and lists how to undo each change.
7. **Security Center** and **Network Center** report current status and never change settings.
8. **Reports** creates JSON, text or HTML reports from the latest scan and repair run.
9. **Activity Log** lists every operation. **Settings** changes the theme and can re-run the first-launch setup.

Shakil never disables Windows Defender or the firewall, never raises its own privileges, and never runs a command from an AI reply.

## Final build milestone (v0.7.0) — what is verified and what is not

**Verified in this environment (Linux)**

- Python: 122 tests pass.
- Frontend: type check, production build, and 27 tests pass, including 7 integration tests against the real Python API.
- Rust shell: `rustfmt` parses `desktop/src-tauri/src/main.rs` without errors. It has not been compiled, because the Tauri and GTK/WebKit build dependencies aren't installed here.
- Installer hooks: `desktop/src-tauri/installer/hooks.nsi` compiles with NSIS 3.09 (checked as a standalone snippet, not inside Tauri's installer template).
- Frozen backend: PyInstaller builds `shakil-api` with the CI flags. The built binary starts, prints its launch line, answers `/health`, rejects requests without the token, serves protected endpoints, and exits on SIGTERM.
- Configuration: every path the workflow and Tauri config reference exists. Versions are aligned at 0.7.0.

**Not verified (needs the Windows CI run)**

- The Tauri compile and the NSIS installer build.
- `scripts/test-installer.ps1`. PowerShell isn't available here, so the script hasn't been parsed or run.
- Every installer test: silent install, shortcuts, uninstall, the app window, and backend shutdown on close.
- WebView2 on a clean machine. The NSIS installer downloads the WebView2 runtime if it's missing, which requires internet access during install.
- Page content. The installer test checks that the window opens and its backend starts. It does not check that the screens render or that requests from the UI succeed. Those are covered only by the frontend integration tests, which run against the Python API and not inside the packaged app.

**Installer technology**

The brief asked for Inno Setup. The installer is built by Tauri's NSIS bundler, which packages the Tauri app, its bundled backend and the WebView2 bootstrapper. Inno Setup would need those pieces assembled by hand. The NSIS hooks add the desktop shortcut and launch the app after an interactive install.

**Artifacts from the `build-desktop` workflow**

- `Shakil-IT-Assistant-Setup` contains `Shakil-IT-Assistant-Setup.exe`, `SHA256SUMS.txt`, `build-info.txt` (versions and commit), and `build-logs/`.
- `Installer-Test-Report` contains `installer-test-report.txt`, with a PASS, FAIL or SKIP line for each check.

A portable build is not produced. The Tauri app needs its bundled backend and WebView2, so a single-folder build would need separate testing.

**Access needed to run the build**

The sandbox can reach GitHub's API, but anonymous requests are rate-limited, and I have no credential. To run the workflow and fetch the artifacts for you, I need a GitHub fine-grained personal access token with access to one repository. It needs Contents (read and write), Actions (read and write), and Metadata (read). If the repository doesn't exist yet, the token also needs permission to create it. Revoke the token when we're done. Without it, the minimum action is to upload this folder to a new repository and run the `build-desktop` workflow from the Actions tab.
