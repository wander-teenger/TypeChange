@echo off
setlocal DisableDelayedExpansion

set "typechange_compiler=%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%typechange_compiler%" (
    >&2 echo The 64-bit .NET Framework C# compiler is missing.
    exit /b 1
)

"%typechange_compiler%" /nologo /target:winexe /codepage:65001 /optimize+ ^
    "/win32icon:%~dp0TypeChange.ico" /reference:System.Windows.Forms.dll ^
    /reference:System.Drawing.dll /reference:System.Web.Extensions.dll ^
    "/out:%~dp0TypeChange.exe" "%~dp0TypeChange.cs"
if errorlevel 1 exit /b %errorlevel%

echo Built "%~dp0TypeChange.exe"
