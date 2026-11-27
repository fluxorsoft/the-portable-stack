# Windows PowerShell: starts the port-forwards in the background (scripts/forward.sh); --stop stops them.
& "$PSScriptRoot\bash.ps1" -Script 'forward.sh' -ScriptArgs $args
