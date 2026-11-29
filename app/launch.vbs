' Starts Audio Converter without a console window (works from any location).
Set fso = CreateObject("Scripting.FileSystemObject")
appDir = fso.GetParentFolderName(WScript.ScriptFullName)
root = fso.GetParentFolderName(appDir)
CreateObject("WScript.Shell").Run """" & root & "\python\pythonw.exe"" """ & appDir & "\audio_converter.py""", 1, False
