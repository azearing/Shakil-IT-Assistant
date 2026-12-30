// Shakil desktop shell. It starts the bundled Python API (shakil-api.exe) as a child process,
// reads the one launch line it prints (port + per-launch token), and gives the token to the
// web UI through an initialization script. The token is never written to disk or logged.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::Deserialize;
use std::io::{BufRead, BufReader};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use tauri::{Manager, RunEvent, WebviewUrl, WebviewWindowBuilder};

#[derive(Deserialize)]
struct Launch {
    port: u16,
    token: String,
}

struct Sidecar(Mutex<Option<Child>>);

fn main() {
    let app = tauri::Builder::default()
        .manage(Sidecar(Mutex::new(None)))
        .setup(|app| {
            let exe = app
                .path()
                .resource_dir()?
                .join("binaries")
                .join("shakil-api.exe");

            let mut cmd = Command::new(&exe);
            cmd.stdout(Stdio::piped()).stderr(Stdio::null());
            #[cfg(windows)]
            {
                use std::os::windows::process::CommandExt;
                cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: no console window
            }
            let mut child = cmd.spawn()?;

            let stdout = child.stdout.take().ok_or("sidecar has no stdout")?;
            let mut reader = BufReader::new(stdout);
            let mut first = String::new();
            reader.read_line(&mut first)?;
            let launch: Launch = serde_json::from_str(first.trim())?;

            // Keep draining stdout so the sidecar never blocks on a full pipe.
            std::thread::spawn(move || for _ in reader.lines() {});

            let init = format!(
                "window.__SHAKIL__ = {{ port: {}, token: {} }};",
                launch.port,
                serde_json::to_string(&launch.token)?
            );
            WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title("Shakil - IT Assistant")
                .inner_size(1200.0, 800.0)
                .min_inner_size(900.0, 600.0)
                .initialization_script(&init)
                .build()?;

            *app.state::<Sidecar>().0.lock().unwrap() = Some(child);
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Shakil");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(mut child) = handle.state::<Sidecar>().0.lock().unwrap().take() {
                let _ = child.kill();
            }
        }
    });
}
