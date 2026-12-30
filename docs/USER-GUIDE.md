# Shakil - IT Assistant: user guide

Shakil checks your Windows PC, explains problems in plain language, and offers repairs. It never changes anything without your approval.

## Install

1. Download `Shakil-IT-Assistant-Setup.exe`.
2. Double-click it and follow the installer. It installs for your user account only and does not ask for administrator rights.
3. Shakil opens when setup finishes. Later, open it from the desktop or Start Menu shortcut.

Windows 10 and 11 need the Microsoft Edge WebView2 runtime. Most PCs already have it. If it is missing, the installer downloads it, which requires an internet connection.

## First launch

1. Read the welcome screen.
2. Optional: add an AI provider. Enter a name, the provider's secure (https) address, the model name, and your API key. Shakil tests the connection. The key is stored in Windows Credential Manager and is never shown again. You can skip this and add a provider later in **Model Manager**.
3. Shakil shows your processor, memory and graphics. Click **Open Shakil**.

## The screens

- **AI Assistant:** ask questions about a problem or an error message. Replies are advice only. Shakil never runs a command from a reply.
- **PC Health:** processor, memory, graphics, drives and volumes, with status for each.
- **System Diagnostics:** runs a full scan and explains each problem it finds. The scan changes nothing and takes a minute or two.
- **Auto Repair:** builds a plan from the latest scan and lists every action. To run it, type `APPROVE` and confirm. Shakil creates a restore point where Windows allows one, backs up the settings it changes, runs the actions, checks each result, and lists how to undo them. It needs administrator rights, so start Shakil as administrator to run repairs.
- **Security Center:** shows Microsoft Defender and firewall status. Shakil reports these and never turns them off. To change them, use Windows Security.
- **Network Center:** checks internet access and name lookups. Use Auto Repair to fix network problems.
- **Model Manager:** add, test and remove AI providers, and update their keys.
- **Reports:** creates JSON, text or HTML reports from the latest scan and repair run, and lets you view them.
- **Settings:** theme (dark or light), and re-running the first-launch setup.
- **Activity Log:** every operation Shakil has run, with its result.

## Your data

Shakil keeps its settings, provider list, reports and activity log under your user profile (`%APPDATA%\Shakil`). Your API keys are kept in Windows Credential Manager. Uninstalling removes the program. Your data folder stays unless you delete it yourself.

## Uninstall

Open **Settings > Apps > Installed apps**, choose **Shakil - IT Assistant**, and select **Uninstall**. The desktop and Start Menu shortcuts are removed with the program.

## Safety

- Repairs run only after you type `APPROVE`.
- Shakil never disables Windows Defender or the firewall.
- Shakil never raises its own privileges. Repairs that need administrator rights are refused unless Shakil is running as administrator.
- Shakil deletes files only in the temporary folders. It never touches your documents, desktop, downloads, pictures, videos, music or OneDrive.
- Shakil does not edit the registry.
