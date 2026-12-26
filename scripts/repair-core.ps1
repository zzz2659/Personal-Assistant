# Recreate locked dependencies using the public installer.
$ErrorActionPreference = 'Stop'
& (Join-Path (Split-Path -Parent $PSScriptRoot) 'setup.ps1')
