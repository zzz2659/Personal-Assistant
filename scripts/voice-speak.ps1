# Local Windows speech only. Input is plain UTF-8, never evaluated or passed as SSML.
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$synthType=[Windows.Media.SpeechSynthesis.SpeechSynthesizer,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime]
$streamType=[Windows.Media.SpeechSynthesis.SpeechSynthesisStream,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime]
$synth=New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
$voice=$synthType::AllVoices | Where-Object {$_.Language -eq 'zh-CN'} | Select-Object -First 1
if (!$voice) {throw 'Install Chinese text to speech in Windows'}
$synth.Voice=$voice
$reader=New-Object IO.StreamReader([Console]::OpenStandardInput(),[Text.Encoding]::UTF8)
$op=$synth.SynthesizeTextToStreamAsync($reader.ReadToEnd())
$method=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
} | Select-Object -First 1
$stream=$method.MakeGenericMethod($streamType).Invoke($null,@($op)).GetAwaiter().GetResult()
$audio=[System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream)
$audio.CopyTo([Console]::OpenStandardOutput())
$audio.Dispose()
$synth.Dispose()
