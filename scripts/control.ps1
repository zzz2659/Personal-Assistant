param([ValidateSet("start","stop","status","restart")][string]$Action="start",[switch]$NoBrowser,[switch]$LocalOnly,[switch]$HotspotOnly)
$ErrorActionPreference = "Stop"
$root=Split-Path -Parent $PSScriptRoot
$priv=Join-Path $env:LOCALAPPDATA "Personal-Assistant"
$exe=Join-Path $root 'engine\Scripts\python.exe'
$entry=Join-Path $root 'scripts\server.py'
if(-not (Test-Path -LiteralPath $priv)) { throw 'Private directory missing. Finish setup first.' }
$env:PYTHONUTF8="1"
$env:PYTHONIOENCODING="utf-8"
# Windows login may not inherit the desktop app's CLI search path.
$codexPackage=Get-AppxPackage -Name OpenAI.Codex -ErrorAction SilentlyContinue | Select-Object -First 1
if($codexPackage){
    $candidate=Join-Path $codexPackage.InstallLocation 'app\resources\codex.exe'
    if(Test-Path -LiteralPath $candidate){$env:PA_CODEX_EXE=$candidate}
}
$localUrl='http://127.0.0.1:9144/'
function Test-AssistantReady {
    try {
        $wc=New-Object System.Net.WebClient
        $wc.Proxy=$null
        $result=$wc.DownloadString($localUrl+'health') | ConvertFrom-Json
        return ($result.service -eq 'personal-assistant-p0' -and $result.desktop)
    } catch {return $false} finally {if($wc){$wc.Dispose()}}
}
$running=Test-AssistantReady
$stopFile=Join-Path $priv 'stop.request'
if($Action -in 'stop','restart'){
    if($running){
        New-Item -ItemType File -Path $stopFile -Force | Out-Null
        for($i=0;$i -lt 550;$i++){
            Start-Sleep -Milliseconds 300
            if(-not (Test-Path -LiteralPath (Join-Path $priv 'service.pid'))){break}
        }
        if((Test-Path -LiteralPath (Join-Path $priv 'service.pid')) -or (Test-AssistantReady)){throw "Still shutting down. Wait for the current conversation."}
        $running=$false
    }
    if($Action -eq 'stop'){Write-Host "Assistant stopped.";exit 0}
}
if($Action -eq 'status'){
    if(-not $running){Write-Host 'Assistant is offline.';exit 1}
    Write-Host ('Desktop: '+$localUrl)
    Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object {$_.LocalPort -in 9143,9144} | Format-Table LocalAddress,LocalPort,OwningProcess
    exit 0
}
if(-not $running){
    if(Test-Path -LiteralPath $stopFile){Remove-Item -LiteralPath $stopFile}
    $arguments=@('-u',('"' + $entry + '"'))
    # LocalOnly and HotspotOnly are accepted for old shortcuts. Always loopback.
    $p=Start-Process -FilePath $exe -ArgumentList $arguments -WorkingDirectory $priv -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $priv 'service.log') -RedirectStandardError (Join-Path $priv 'error.log')
    for($i=0;$i -lt 45;$i++){
        Start-Sleep -Milliseconds 400
        if($p.HasExited){throw ('Startup failed. Check '+$priv+'\error.log')}
        if(Test-AssistantReady){$running=$true;break}
    }
}
if(-not $running){throw 'Service did not start.'}
Write-Host ('Desktop: '+$localUrl)
if(-not $NoBrowser){Start-Process -FilePath $localUrl}
