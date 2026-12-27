# Local embeddings and streaming Chinese/English ASR. Run after install-voice.ps1.
$ErrorActionPreference='Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
New-Item -ItemType Directory -Force runtime\bge,cache | Out-Null
function Get-VerifiedAsset([string]$Url,[string]$Target,[string]$Digest) {
    if (!(Test-Path -LiteralPath $Target) -or (Get-FileHash -LiteralPath $Target).Hash -ne $Digest) {
        curl.exe -fsSL --retry 2 --max-time 360 -o "$Target.part" $Url
        if ($LASTEXITCODE -or (Get-FileHash -LiteralPath "$Target.part").Hash -ne $Digest) {throw 'Download failed or unexpected asset hash'}
        Move-Item -LiteralPath "$Target.part" -Destination $Target -Force
    }
}
$base="https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/75c43b069aac4d136ba6bc1122f995fedcfd2781"
Get-VerifiedAsset "$base/onnx/model_quantized.onnx" 'runtime\bge\model.onnx' '15B717C382BCB518BA457B93EA6850EDE7F4F1CD8937454AA06972366CD19BCC'
Get-VerifiedAsset "$base/vocab.txt" 'runtime\bge\vocab.txt' '45BBAC6B341C319ADC98A532532882E91A9CEFC0329AA57BAC9AE761C27B291C'
$zip="sherpa-onnx-x-asr-480ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05"
Get-VerifiedAsset "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/$zip.tar.bz2" 'cache\online480.tar.bz2' 'FA5F63D618E5A01526E275A358BB7772E403F84808A4769FBA52CFFD8160BF74'
tar.exe -xf cache/online480.tar.bz2 -C runtime "$zip/tokens.txt" "$zip/decoder.onnx" "$zip/encoder.int8.onnx" "$zip/joiner.int8.onnx"
if ($LASTEXITCODE) {throw 'ASR extraction failed'}
if (!(Test-Path runtime\vectors\Scripts\python.exe)) {
    python -m venv runtime\vectors
    if ($LASTEXITCODE) {throw 'Python 3.11 x64 required'}
}
& .\runtime\vectors\Scripts\python.exe -m pip install --disable-pip-version-check --only-binary=:all: --index-url https://pypi.org/simple numpy==2.2.6 onnxruntime==1.20.1
if ($LASTEXITCODE) {throw 'Embedding runtime failed'}
