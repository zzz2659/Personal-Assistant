param([switch]$Remove)
$ErrorActionPreference="Stop"
$startup=[Environment]::GetFolderPath([Environment+SpecialFolder]::Startup)
$path=Join-Path $startup 'Personal-Assistant-WLAN.lnk'
$file=Join-Path $PSScriptRoot 'control.ps1'
$target=Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$shell=New-Object -ComObject WScript.Shell
$shortcut=$shell.CreateShortcut($path)
if((Test-Path -LiteralPath $path) -and ($shortcut.TargetPath -ne $target -or -not $shortcut.Arguments.Contains($file))){throw 'Existing unrelated shortcut, will not overwrite.'}
if($Remove){
    if(Test-Path -LiteralPath $path){Remove-Item -LiteralPath $path}
    exit 0
}
$shortcut.TargetPath=$target
$shortcut.Arguments='-WindowStyle Hidden -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "'+$file+'" -Action start -NoBrowser -LocalOnly'
$shortcut.WorkingDirectory=Split-Path -Parent $PSScriptRoot
$shortcut.Description="Start Personal Assistant for this user (desktop only)"
$shortcut.WindowStyle=7
$shortcut.Save()
$check=$shell.CreateShortcut($path)
if(-not $check.Arguments.Contains('-LocalOnly')){throw 'Startup verification failed'}
Write-Output 'User logon startup installed, desktop only.'
