<#
.SYNOPSIS
    Transcribe en batch una carpeta de audios usando la imagen Docker de DIVA.

.DESCRIPTION
    Monta la carpeta de audios (solo lectura) y la de resultados en el
    contenedor, monta code/batch_transcribe.py del repo y lo ejecuta sin
    acceso a red. Cada audio se transcribe uno a uno y su .txt se guarda
    apenas termina. Si se interrumpe, al volver a ejecutar el mismo comando
    se retoma con los audios pendientes.

    Usa por defecto la imagen diva-transcriptor-batch:latest, independiente
    de la imagen de la UI (diva-transcriptor:latest).

.EXAMPLE
    .\scripts\run_batch.ps1 -Audios "D:\llamadas\lote1" -Resultados "D:\llamadas\lote1_txt"

.EXAMPLE
    .\scripts\run_batch.ps1 -Audios "D:\llamadas" -Resultados "D:\txt" -Recursive -Overwrite
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, HelpMessage = "Carpeta con los audios")]
    [string]$Audios,

    [Parameter(Mandatory = $true, HelpMessage = "Carpeta donde se guardan los .txt")]
    [string]$Resultados,

    [string]$Image = "diva-transcriptor-batch:latest",

    # Incluir subcarpetas de -Audios (la estructura se replica en -Resultados).
    [switch]$Recursive,

    # Volver a transcribir audios que ya tienen .txt.
    [switch]$Overwrite
)

function Fail([string]$Message) {
    Write-Host "ERROR: $Message" -ForegroundColor Red
    exit 2
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Fail "No se encontró 'docker'. Instala Docker Desktop y vuelve a intentarlo."
}

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Fail "Docker no está respondiendo. Abre Docker Desktop y espera a que inicie."
}

docker image inspect $Image *> $null
if ($LASTEXITCODE -ne 0) {
    Fail "No existe la imagen '$Image'. Constrúyela primero (ver docs/BATCH.md)."
}

if (-not (Test-Path -LiteralPath $Audios -PathType Container)) {
    Fail "No existe la carpeta de audios: $Audios"
}
$audiosPath = (Resolve-Path -LiteralPath $Audios).Path

New-Item -ItemType Directory -Force -Path $Resultados | Out-Null
$resultadosPath = (Resolve-Path -LiteralPath $Resultados).Path

# El script batch se monta desde el repo: funciona con cualquier imagen ya
# construida y los cambios al script no obligan a reconstruir la imagen.
$batchScript = Join-Path $PSScriptRoot "..\code\batch_transcribe.py"
if (-not (Test-Path -LiteralPath $batchScript -PathType Leaf)) {
    Fail "No se encontró code\batch_transcribe.py en el repositorio."
}
$batchScript = (Resolve-Path -LiteralPath $batchScript).Path

$scriptArgs = @("batch_transcribe.py", "--input", "/data/input", "--output", "/data/output")
if ($Recursive) { $scriptArgs += "--recursive" }
if ($Overwrite) { $scriptArgs += "--overwrite" }

$containerName = "diva-batch-$(Get-Date -Format 'yyyyMMdd-HHmmss')"

# Zona horaria del equipo en formato POSIX (p. ej. UTC-05:00 -> "<-05>5"),
# para que los logs del contenedor muestren la hora local y no UTC.
$offset = [TimeZoneInfo]::Local.GetUtcOffset([DateTime]::Now)
$sign = if ($offset -lt [TimeSpan]::Zero) { "-" } else { "+" }
$abs = $offset.Duration()
$label = "{0}{1:00}{2}" -f $sign, $abs.Hours, $(if ($abs.Minutes) { "{0:00}" -f $abs.Minutes } else { "" })
$posixOffset = "{0}{1}{2}" -f $(if ($sign -eq "-") { "" } else { "-" }), $abs.Hours, $(if ($abs.Minutes) { ":{0:00}" -f $abs.Minutes } else { "" })
$containerTz = "<$label>$posixOffset"

Write-Host "Audios:     $audiosPath"
Write-Host "Resultados: $resultadosPath"
Write-Host "Imagen:     $Image  (contenedor: $containerName)"
Write-Host "Ctrl+C detiene el lote; al relanzar se retoma con los pendientes."
Write-Host ""

docker run --rm --init `
    --name $containerName `
    --network none `
    -e "TZ=$containerTz" `
    -v "${audiosPath}:/data/input:ro" `
    -v "${resultadosPath}:/data/output" `
    -v "${batchScript}:/app/batch_transcribe.py:ro" `
    --entrypoint python `
    $Image @scriptArgs

$exitCode = $LASTEXITCODE
switch ($exitCode) {
    0       { Write-Host "`nLote completado sin errores." -ForegroundColor Green }
    1       { Write-Host "`nLote completado con errores. Revisa $resultadosPath\_errores.txt" -ForegroundColor Yellow }
    130     { Write-Host "`nLote interrumpido. Ejecuta el mismo comando para continuar." -ForegroundColor Yellow }
    default { Write-Host "`nEl lote terminó con código $exitCode." -ForegroundColor Red }
}
exit $exitCode
