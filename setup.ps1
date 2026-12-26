# Windows bootstrap. Keep all upstream code outside the public Git tree.
$ErrorActionPreference = 'Stop'
$revision = 'b0e6904a8d70ba3f4d2bb716ea09ab720d3ceade'
$source = 'https://github.com/NousResearch/hermes-agent.git'
$upstream = Join-Path $PSScriptRoot 'hermes-agent'
$profileDir = Join-Path $env:LOCALAPPDATA 'Personal-Assistant'
$previous = $env:UV_PROJECT_ENVIRONMENT
Push-Location $PSScriptRoot
try {
    Get-Command git, uv -ErrorAction Stop | Out-Null
    if (Test-Path (Join-Path $profileDir 'service.pid')) {
        throw 'Stop the personal assistant before running setup.'
    }
    if (!(Test-Path -LiteralPath $upstream)) {
        git init -q $upstream
        if ($LASTEXITCODE) {throw 'Could not initialize Hermes checkout.'}
        git -C $upstream remote add origin $source
        if ($LASTEXITCODE) {throw 'Could not set Hermes upstream.'}
    }
    if (!(Test-Path -LiteralPath (Join-Path $upstream '.git')) -or (git -C $upstream remote get-url origin) -ne $source) {
        throw 'Unexpected hermes-agent folder. Use a clean project directory.'
    }
    $current = git -C $upstream rev-parse --verify --quiet HEAD
    if (!$current) {
        git -C $upstream fetch --no-tags --depth 1 origin $revision
        if ($LASTEXITCODE) {throw 'Could not download the pinned Hermes revision.'}
        git -C $upstream checkout --detach $revision
        if ($LASTEXITCODE) {throw 'Could not check out Hermes.'}
    }
    if ((git -C $upstream rev-parse HEAD) -ne $revision -or (git -C $upstream status --porcelain)) {
        throw 'Hermes revision or working tree differs. Existing files have not been overwritten.'
    }
    $env:UV_PROJECT_ENVIRONMENT = Join-Path $PSScriptRoot 'engine'
    uv sync --project $upstream --frozen --no-dev --python 3.14
    if ($LASTEXITCODE) {throw 'Dependency setup failed.'}
    New-Item -ItemType Directory -Force -Path $profileDir | Out-Null
    Write-Output 'Ready. Start with: .\engine\Scripts\python.exe -X utf8 scripts/server.py'
} finally {
    $env:UV_PROJECT_ENVIRONMENT = $previous
    Pop-Location
}
