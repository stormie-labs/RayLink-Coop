using namespace System.IO
#Requires -Version 5.1
param([string]$Out)

$ErrorActionPreference = 'Stop'; Set-StrictMode -Version Latest
[File]::Exists($Out)
