; Installer hooks for Shakil. Tauri's NSIS template calls these macros when they are defined.
; Install is per-user (no administrator prompt): $INSTDIR, $DESKTOP and $SMPROGRAMS are the current user's.

!define SHAKIL_EXE "shakil-desktop.exe"
!define SHAKIL_NAME "Shakil - IT Assistant"

!macro NSIS_HOOK_POSTINSTALL
  ; Desktop shortcut (the Start Menu shortcut is created by the template).
  CreateShortCut "$DESKTOP\${SHAKIL_NAME}.lnk" "$INSTDIR\${SHAKIL_EXE}"
  ; Launch after install in normal (interactive) installs only. "IfSilent +2 0" skips the next line when silent.
  IfSilent +2 0
  Exec '"$INSTDIR\${SHAKIL_EXE}"'
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  Delete "$DESKTOP\${SHAKIL_NAME}.lnk"
!macroend
