$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $compiler /nologo /target:winexe /reference:System.Windows.Forms.dll /win32icon:vroom.ico /out:vroom.exe launcher.cs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
