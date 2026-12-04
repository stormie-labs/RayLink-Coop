$ErrorActionPreference = 'Stop'
$when = '2026-11-18 # R32'
Write-Host "temp/x is a value: $when" # the value is printed as is
$hash = 'a#R32'
$text = @'
# TZ R32 inside a here-string
'@
