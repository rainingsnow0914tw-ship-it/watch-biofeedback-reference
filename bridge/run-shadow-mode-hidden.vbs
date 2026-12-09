Option Explicit
Dim shell
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = "C:\Users\<you>\Desktop\<repo>\bridge"
shell.Run "cmd.exe /c ""C:\Users\<you>\Desktop\<repo>\bridge\啟動影子模式.bat""", 0, False
