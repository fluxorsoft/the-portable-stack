# Windows PowerShell: deletes the kind cluster and stops PostgreSQL, keeping the data (scripts/down.sh).
#
#   .\scripts\down.ps1             the data stays in its Docker volume
#   .\scripts\down.ps1 --purge     and delete the data too
& "$PSScriptRoot\bash.ps1" -Script 'down.sh' -ScriptArgs $args
