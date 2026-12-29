# Contrôle de sécurité (secrets, paquets Python et npm) : liste seulement, ne corrige rien. Voir tools/securite.py.
#   powershell -ExecutionPolicy Bypass -File tools\securite.ps1 [--indexe]
$racine = Split-Path -Parent $PSScriptRoot
$python = Join-Path $racine '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
& $python (Join-Path $PSScriptRoot 'securite.py') @args
exit $LASTEXITCODE
