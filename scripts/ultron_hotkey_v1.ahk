#SingleInstance Force
SetWorkingDir %A_ScriptDir%\..

; ULTRON AI Butler Global Activation Hotkey (AutoHotkey v1 fallback): Ctrl+Alt+U (^!u)
^!u::
    ultronRoot := A_WorkingDir
    venvPyw := ultronRoot . "\.venv\Scripts\pythonw.exe"
    mainPy := ultronRoot . "\main.py"
    if FileExist(venvPyw) {
        Run, "%venvPyw%" "%mainPy%" --activate, %ultronRoot%, Hide
        return
    }
    IfWinExist, ULTRON
    {
        WinRestore
        WinActivate
        return
    }
    Run, "%ultronRoot%\run_ultron.bat" --activate, %ultronRoot%, Hide
return
