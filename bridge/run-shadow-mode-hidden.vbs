' Starts the watch-data puller (shadow mode) with no console window.
'
' For starting it by hand. To keep it running for good, use Task Scheduler instead
' (docs/DEVELOPMENT.md): it comes up sooner after a reboot and restarts what died.
' To run this at logon anyway, make a SHORTCUT to it, do not copy it: it looks for
' the batch file next to itself.
'
' Pure ASCII on purpose. Windows Script Host reads .vbs files in the system code page,
' so a Chinese file name written here as UTF-8 turns into garbage, the batch file is
' not found, and nothing starts and nothing is said. The name is spelled out instead.
Option Explicit
Dim fso, here, bat, shell
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
bat = fso.BuildPath(here, ChrW(&H555F) & ChrW(&H52D5) & ChrW(&H5F71) & ChrW(&H5B50) & ChrW(&H6A21) & ChrW(&H5F0F) & ".bat")
If Not fso.FileExists(bat) Then
  WScript.Echo "Batch file not found next to this script, nothing was started: " & here
  WScript.Quit 1
End If
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = here
shell.Run Chr(34) & bat & Chr(34), 0, False
