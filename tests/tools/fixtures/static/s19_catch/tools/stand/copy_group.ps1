param([string]$Stand)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\stand_common.ps1')

function Wait-Log([string]$Path, [string]$Pattern) {
    return $true
}

function get-startkit { }
