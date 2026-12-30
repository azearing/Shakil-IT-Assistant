# Example capture session (SYNTHETIC)

This folder shows the layout that `capture_fixtures.py` writes. The content was generated from
`tests/fixtures.py`, not captured from a real machine, so `"synthetic": true` is set in
`manifest.json`. Real sessions have `"synthetic": false`.

- `manifest.json`: tool version, Windows and PowerShell versions, and per command: command text,
  start time, duration, exit code, timeout flag, parse status, encoding, and redaction counts.
- `<id>.txt`: redacted output, saved as UTF-8. The original encoding is recorded in the manifest.
- No raw bytes are kept.

`disks` is `partial` in this example because the sample has a disk with an empty health status.
`events_critical` is `empty` and counts as complete, since no events is a valid answer.
