# Run with Python 3.11 x64 on PATH. Models and venv stay out of the repository.
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
New-Item -ItemType Directory -Force runtime,cache | Out-Null
if (!(Test-Path runtime\voice\Scripts\python.exe)) {
    python -m venv runtime\voice
    if ($LASTEXITCODE) {throw 'Python 3.11 required'}
}
& .\runtime\voice\Scripts\python.exe -m pip install --disable-pip-version-check --only-binary=:all: --index-url https://pypi.org/simple numpy==2.2.6 sherpa-onnx==1.13.3
if ($LASTEXITCODE) {throw 'Speech runtime unavailable'}
$model='sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17'
$archive='cache\sense-int8.tar.bz2'
if (!(Test-Path $archive)) {
    curl.exe -fsSL --retry 2 -o $archive "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/$model.tar.bz2"
    if ($LASTEXITCODE) {throw 'Model download failed'}
}
if ((Get-FileHash $archive).Hash -ne '7D1EFA2138A65B0B488DF37F8B89E3D91A60676E416F515B952358D83DFD347E') {throw 'Archive checksum mismatch'}
tar.exe -xf $archive -C runtime "$model/tokens.txt" "$model/model.int8.onnx" "$model/LICENSE" "$model/test_wavs/zh.wav"
if ($LASTEXITCODE) {throw 'Model extraction failed'}
Write-Output 'Local voice recognition installed.'
