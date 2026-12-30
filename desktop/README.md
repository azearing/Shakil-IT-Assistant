# Shakil desktop app (Tauri + React)

- `web/`: the React UI (Vite, TypeScript). It talks only to the local Python API on 127.0.0.1.
- `src-tauri/`: the Tauri shell. It starts the bundled `shakil-api.exe`, reads its launch line (port and token), and gives those to the UI through an initialization script.
- `make_icon.py`: writes the application icon (standard library only).

Build (done by CI on Windows, see `.github/workflows/build-desktop.yml`):

1. `npm ci` in `web/`, then `npm run build` and `npm test`.
2. Build `shakil-api.exe` with PyInstaller into `src-tauri/binaries/`.
3. In `src-tauri/`, run `npx @tauri-apps/cli@2 build --bundles nsis`.
