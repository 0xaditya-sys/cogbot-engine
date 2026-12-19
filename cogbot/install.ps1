# Usage from PowerShell: .\cogbot\install.ps1
$ErrorActionPreference = "Stop"
$scriptFile = Join-Path $PSScriptRoot 'install.py'
if (Get-Command py.exe -ErrorAction SilentlyContinue) {
    & py.exe -3 -I $scriptFile @args
} else {
    & python.exe -I $scriptFile @args
}
if ($LASTEXITCODE -ne 0) { throw 'Cogbot installation failed.' }
$bin = Join-Path $HOME '.cogbot\bin'
if (($env:Path -split ';') -notcontains $bin) {
    $env:Path = "$bin;$env:Path"
}
& cogbot.cmd --version
if ($LASTEXITCODE -ne 0) { throw 'Could not launch Cogbot.' }
Write-Host 'Ready in this window. Open a project and type cogbot.'
