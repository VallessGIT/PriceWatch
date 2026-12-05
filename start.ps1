Set-Location -LiteralPath $PSScriptRoot -ErrorAction Stop
if (-not (Test-Path '.venv\Scripts\python.exe')) {
    py -m venv .venv
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
}
& .\.venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -r requirements-chrome.txt
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& .\.venv\Scripts\python.exe -u -m prices.chrome
exit $LASTEXITCODE
