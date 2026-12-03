[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
$image = 'ollama/ollama:0.13.0'
$model = 'qwen2.5vl:3b'
$configPath = (Resolve-Path '.env').Path
$project = docker compose config --format json | ConvertFrom-Json | Select-Object -ExpandProperty name
if (!$project) { throw 'Could not determine the Docker Compose project.' }
$volume = "${project}_photo_models"
$provisioner = 'tfg-photo-model-provision'

# Reuse a download already started for this workspace.
$deadline = (Get-Date).AddHours(2)
while ((Get-Date) -lt $deadline) {
    $active = Get-CimInstance Win32_Process -Filter "Name = 'docker.exe'" |
        Where-Object { $_.CommandLine -match $provisioner }
    $container = docker ps --filter "name=^/$provisioner$" --format '{{.Names}}'
    if (!$active -and !$container) { break }
    Start-Sleep -Seconds 15
}
if ($active -or $container) { throw 'The previous photo model download has not finished.' }

docker compose --profile photo-ai up -d --no-deps photo-model
if ($LASTEXITCODE) { throw 'Could not start the private photo model service.' }
Start-Sleep -Seconds 5
$models = docker compose --profile photo-ai exec -T photo-model ollama list
if (($models -join '') -notmatch [regex]::Escape($model)) {
    docker run -d --name $provisioner --network bridge -e OLLAMA_NO_CLOUD=1 -v "${volume}:/root/.ollama" $image
    if ($LASTEXITCODE) { throw 'Could not start the model downloader.' }
    try {
        docker exec $provisioner ollama pull $model
        if ($LASTEXITCODE) { throw 'The model download failed.' }
    } finally {
        docker rm -f $provisioner | Out-Null
    }
}

$sample = @'
import io
from PIL import Image, ImageDraw
from backend.photo_ai import LocalVision, suggest

image = Image.new("RGB", (400, 400), "white")
ImageDraw.Draw(image).polygon([(140,65),(170,65),(185,85),(215,85),(230,65),(260,65),
    (320,120),(282,172),(263,155),(263,330),(137,330),(137,155),(118,172),(80,120)], fill="royalblue")
sample = io.BytesIO()
image.save(sample, format="JPEG")
result = suggest(LocalVision("qwen2.5vl:3b"), [sample.getvalue()])
assert result["item_type"] == "clothing" and result["description"], (
    f'Expected clothing and a description, got category {result["item_type"]!r} '
    f'and description present: {bool(result["description"])}'
)
print("The private vision service identified the synthetic shirt.")
'@
$sample | docker compose run --rm --no-deps app python -
if ($LASTEXITCODE) { throw 'The local vision smoke test failed. The app configuration was left alone.' }

$config = [IO.File]::ReadAllText($configPath)
if ($config -notmatch '(?m)^PHOTO_AI_LOCAL_MODEL=qwen2\.5vl:3b\s*$') {
    $config = [regex]::Replace($config, '(?m)^PHOTO_AI_LOCAL_MODEL=[^\r\n]*\r?\n?', '')
    [IO.File]::WriteAllText($configPath, $config + "`nPHOTO_AI_LOCAL_MODEL=$model`n")
    docker compose up -d --no-deps --wait app
    if ($LASTEXITCODE) {
        [IO.File]::WriteAllText($configPath, $config)
        docker compose up -d --no-deps --wait app
        throw 'The app failed to start with local photo AI enabled.'
    }
}
Write-Output 'Local photo AI is ready. Open Warehouse and select Suggest from photos.'
