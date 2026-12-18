$runtimePath = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
$entry = Join-Path $PSScriptRoot 'batch_studio.py'
if (Test-Path -LiteralPath $runtimePath) {
    & $runtimePath -B $entry @args
} else {
    & python -B $entry @args
}
exit $LASTEXITCODE
