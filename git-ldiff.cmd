@echo off
setlocal DisableDelayedExpansion
python "%~dp0git-ldiff" --mode=ldiff %*
exit /b %errorlevel%
