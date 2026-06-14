# Launch the Crypto Market app with the project's conda env.
$ErrorActionPreference = "Stop"
$py = "C:\Users\someo\.conda\envs\cryptomarket\python.exe"
Set-Location $PSScriptRoot
& $py -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
