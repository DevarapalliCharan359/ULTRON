#Requires AutoHotkey v2.0
#SingleInstance Force

; ULTRON AI Butler Global Activation Hotkey: Ctrl+Alt+U (^!u)
^!u:: {
    ultronRoot := StrReplace(A_ScriptDir, "\scripts", "")
    venvPyw := ultronRoot . "\.venv\Scripts\pythonw.exe"
    mainPy := ultronRoot . "\main.py"

    if FileExist(venvPyw) {
        Run('"' . venvPyw . '" "' . mainPy . '" --activate', ultronRoot, "Hide")
        return
    }
    if WinExist("ULTRON — Windows 11") {
        WinRestore()
        WinActivate()
        return
    }
    Run('"' . ultronRoot . '\run_ultron.bat" --activate', ultronRoot, "Hide")
}
