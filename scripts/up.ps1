# Windows PowerShell: builds the lab stack, with exactly the same steps as scripts/up.sh (it runs it in Git Bash).
#
#   .\scripts\up.ps1
#   $env:ACCESS = 'nodeport'; $env:KFP_UI_PORT = '9080'; .\scripts\up.ps1     no port-forward, another port
#
# Settings are environment variables, the same as for up.sh: see the README.
& "$PSScriptRoot\bash.ps1" -Script 'up.sh' -ScriptArgs $args
