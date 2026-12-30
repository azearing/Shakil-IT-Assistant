# Building Shakil-IT-Assistant-Setup.exe on GitHub

No software needs to be installed on your PC. GitHub builds the installer on a Windows machine.

## 1. Create a repository

1. Sign in to github.com and select **New repository**.
2. Name it, for example `shakil-it-assistant`. Choose **Private** if you do not want the code public.
3. Do not add a README or .gitignore; the project already has them. Select **Create repository**.

## 2. Upload the project

1. Unzip `Shakil-IT-Assistant-v0.7.0-source.zip` on your PC.
2. On the new repository page, select **uploading an existing file**.
3. Drag the unzipped **contents** of the folder (not the folder itself) into the page, then select **Commit changes**.

Make sure the hidden file `.github` and the folder `.github/workflows` were uploaded. If they are missing, the build will not start.

If the browser upload skips `.github` (some browsers hide dot-folders), add the workflow by hand: on the repository page select **Add file > Create new file**, type `.github/workflows/build-desktop.yml` as the name (GitHub creates the folders), open `build-desktop.yml` from the unzipped project in a text editor, copy all of it, paste it in, and select **Commit changes**.

## 3. Run the build

1. Open the **Actions** tab. If GitHub asks, enable workflows.
2. Select **build-desktop** in the left column, then **Run workflow** and **Run workflow** again. (It also runs automatically on each push to `main`.)
3. Wait for both jobs. The first takes roughly 20 to 40 minutes. The second tests the installer on a fresh Windows machine.

## 4. Download the installer

Open the finished run. Under **Artifacts**, download:

- **Shakil-IT-Assistant-Setup**: the installer, `SHA256SUMS.txt`, `build-info.txt`, and build logs.
- **Installer-Test-Report**: a line for each installer test, marked PASS, FAIL or SKIP.

Unzip the download and check that the installer's SHA-256 matches `SHA256SUMS.txt`.

## If a step fails

Open the failed step in the run log, copy the red error lines, and send them with the step name. The build logs are also in the **Shakil-IT-Assistant-Setup** artifact.
