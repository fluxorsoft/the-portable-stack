# Finds Git Bash and runs one of the lab's bash scripts with it. Used by up.ps1, down.ps1 and status.ps1.
# The steps live in the .sh scripts only, so Windows and Linux or macOS run exactly the same commands.
param([Parameter(Mandatory = $true)][string]$Script, [string[]]$ScriptArgs = @())

$ErrorActionPreference = 'Stop'
$candidates = @(
    "$env:ProgramFiles\Git\bin\bash.exe",
    "${env:ProgramFiles(x86)}\Git\bin\bash.exe",
    "$env:LOCALAPPDATA\Programs\Git\bin\bash.exe"
)
# Not C:\Windows\System32\bash.exe: that is WSL's bash, which cannot see Docker Desktop's kind cluster the same way.
$bash = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $bash) {
    Write-Error 'Git Bash was not found. Install Git for Windows (https://git-scm.com/download/win) and try again.'
}
$repo = Split-Path -Parent $PSScriptRoot
Push-Location $repo
try {
    & $bash "scripts/$Script" @ScriptArgs
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
