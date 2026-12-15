@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem 优先使用完整安装的 Python 3.9（含 tkinter），其次 py 启动器，最后 PATH 中的 pythonw
set "PYW=%LOCALAPPDATA%\Programs\Python\Python39\pythonw.exe"
if exist "%PYW%" (
    start "" "%PYW%" "ADB投屏调试助手.py"
    goto :eof
)

py -3.9 -c "import tkinter" >nul 2>&1
if %errorlevel%==0 (
    start "" pyw -3.9 "ADB投屏调试助手.py"
    goto :eof
)

where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "ADB投屏调试助手.py"
    goto :eof
)

msg * 未找到带 tkinter 的 Python，请直接双击同目录下的 ADB投屏调试助手.exe
