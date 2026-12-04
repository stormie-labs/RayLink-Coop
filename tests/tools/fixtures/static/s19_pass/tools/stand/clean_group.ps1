param([string]$Stand)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')
Show-StandLogLines $Stand 'x'
# function Wait-Log is the helper's job
function Wait-LogLines { }
$text = 'function New-Profile'
