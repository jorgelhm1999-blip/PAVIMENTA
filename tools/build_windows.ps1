$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$version = (Get-Content VERSION -Raw).Trim()
if ($version -notmatch '^V[1-9][0-9]*$') { throw 'VERSION debe tener formato V1, V2, V3…' }
python tools/make_icon.py
if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el icono' }
python -m PyInstaller --noconfirm --clean --windowed --onedir --name PAVIMENTA --icon build/pavimenta.ico --add-data 'VERSION:.' --collect-data ezdxf --collect-all shapely main.py
if ($LASTEXITCODE -ne 0) { throw 'Falló la compilación' }
Copy-Item LEEME.txt dist/PAVIMENTA/LEEME.txt
Copy-Item VERSION dist/PAVIMENTA/VERSION
New-Item -ItemType Directory -Force dist/PAVIMENTA/Ejemplos | Out-Null
python -c "from pavimenta.demo import create_demo; from pavimenta import __version__; create_demo(f'dist/PAVIMENTA/Ejemplos/Glorieta_{__version__}.dxf')"
if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el ejemplo' }
python -c "from pavimenta.demo import create_open_demo; from pavimenta import __version__; create_open_demo(f'dist/PAVIMENTA/Ejemplos/Glorieta_contorno_abierto_{__version__}.dxf')"
if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el ejemplo de contorno abierto' }
# Launching a windowed frozen executable requires waiting explicitly in PowerShell.
$marker = Join-Path (Get-Location) 'build/frozen_smoke.json'
Remove-Item $marker -ErrorAction SilentlyContinue
$process = Start-Process -FilePath 'dist/PAVIMENTA/PAVIMENTA.exe' -ArgumentList @('--self-test', ('"' + $marker + '"')) -Wait -PassThru
if ($process.ExitCode -ne 0 -or -not (Test-Path $marker)) { throw 'Falló la comprobación del ejecutable Windows' }
$result = Get-Content $marker -Raw | ConvertFrom-Json
if (-not $result.ok) { throw 'Comprobación del ejecutable incompleta' }
$zip = "dist/PAVIMENTA_${version}_Windows_x64.zip"
Compress-Archive -Path dist/PAVIMENTA -DestinationPath $zip -Force
Write-Output "Generado: $zip"
