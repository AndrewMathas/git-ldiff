@echo off
setlocal DisableDelayedExpansion
python "%~dp0git-ldiff" --mode=lpdf %*
exit /b %errorlevel%
