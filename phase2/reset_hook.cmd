@echo off
REM Runs inside Windows Recovery during "Reset this PC" (see ResetConfig.xml).
REM It queues the RigTheme installer to run once Windows is back, from the
REM copy kept in C:\Recovery\OEM, which a reset does not erase.
REM
REM STATUS: written to Microsoft's documented push-button-reset hooks.
REM NOT YET TESTED. Prove it with one "Reset this PC" in a VM before relying on it.

REM Microsoft's documented way to find the Windows folder from inside Recovery:
for /F "tokens=1,2,3 delims= " %%A in ('reg query "HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\RecoveryEnvironment" /v TargetOS') DO SET TARGETOS=%%C
for /F "tokens=1 delims=\" %%A in ('Echo %TARGETOS%') DO SET TARGETOSDRIVE=%%A
if "%TARGETOS%"=="" exit /b 0

if not exist "%TARGETOSDRIVE%\Recovery\OEM\RigTheme\install_rigtheme.ps1" exit /b 0
mkdir "%TARGETOS%\Setup\Scripts" 2>nul
>>"%TARGETOS%\Setup\Scripts\SetupComplete.cmd" echo powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Recovery\OEM\RigTheme\install_rigtheme.ps1" -NoRecovery
exit /b 0
