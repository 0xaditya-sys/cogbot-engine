# Run in a child scope so activation does not change the user's interactive profile.
$ErrorActionPreference = 'Stop'
$projectPath = (Get-Location).Path
$sourceRoot = Split-Path -Parent $PSScriptRoot
$priorHome = $env:HERMES_HOME
$forwarded = @($args)
Push-Location $sourceRoot
try {
    $env:HERMES_HOME = Join-Path $HOME '.cogbot\hermes'
    . .\activate.ps1
    try {
        & python -m cogbot --runtime hermes --repo $projectPath @forwarded
        $resultCode = $LASTEXITCODE
    } finally {
        deactivate
    }
} finally {
    Pop-Location
    $env:HERMES_HOME = $priorHome
}
exit $resultCode
