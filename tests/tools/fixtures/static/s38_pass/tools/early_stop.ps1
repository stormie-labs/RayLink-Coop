<#
.SYNOPSIS
  Runs one step (the help block comes first).
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Out,
    [ValidateSet('a', 'b')][string]$Kind = 'a',
    [string]$Dir = (Join-Path $PSScriptRoot 'out')
)
$ErrorActionPreference = 'Stop'
Write-Host $Out
