@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "launcher_python=python"
if exist ".venv\Scripts\python.exe" set "launcher_python=.venv\Scripts\python.exe"
"%launcher_python%" -m scripts.start_windows %*
set "launcher_exit=%errorlevel%"
popd
exit /b %launcher_exit%
