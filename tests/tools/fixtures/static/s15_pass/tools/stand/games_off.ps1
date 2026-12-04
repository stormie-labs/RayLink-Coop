$ErrorActionPreference = 'Stop'
if (Get-Process -Name 'AnomalyCoop*', 'RayLinkServer*' -ErrorAction SilentlyContinue) { throw 'a game is running' }
$clock = '\d\d:\d\d:\d\d'
