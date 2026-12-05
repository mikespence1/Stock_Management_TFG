[CmdletBinding()]
param([string]$ConfigFile = '.env', [string]$ProjectName = '', [switch]$CpuOnly)

$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
$image = 'ollama/ollama:0.13.0'
$model = 'qwen2.5vl:3b'
$configPath = (Resolve-Path -LiteralPath $ConfigFile).Path
$originalConfig = [IO.File]::ReadAllText($configPath)
$config = $originalConfig
$encoding = [Text.UTF8Encoding]::new($false)
$composeOptions = @('--env-file', $configPath)
if ($ProjectName) { $composeOptions += @('--project-name', $ProjectName) }

function Compose([string[]]$arguments) {
    & docker compose @composeOptions @arguments
    if ($LASTEXITCODE -ne 0) { throw "Docker Compose failed: $($arguments[0])" }
}

function Set-ConfigValue([string]$name, [string]$value) {
    $script:config = [regex]::Replace($script:config, "(?m)^$name=[^\r\n]*\r?\n?", '')
    $script:config = $script:config.TrimEnd("`r", "`n") + "`r`n$name=$value`r`n"
    [IO.File]::WriteAllText($configPath, $script:config, $encoding)
}

$project = (Compose @('config', '--format', 'json') | ConvertFrom-Json).name
if (-not $project) { throw 'Could not determine the Docker Compose project.' }
$volume = "${project}_photo_models"
$provisioner = "${project}-photo-model-provision"
$createdProvisioner = $false

try {
    & docker pull $image
    if ($LASTEXITCODE -ne 0) { throw 'Could not download the local inference runtime.' }
    $gpu = $false
    if (-not $CpuOnly -and (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
        & docker run --rm --gpus all --entrypoint nvidia-smi $image --query-gpu=name --format=csv,noheader
        $gpu = $LASTEXITCODE -eq 0
    }
    if ($gpu) {
        # Explicit separator makes these relative Compose paths work on Windows and Linux.
        $currentFiles = [regex]::Match($config, '(?m)^COMPOSE_FILE=([^\r\n]+)')
        if ($currentFiles.Success -and $currentFiles.Groups[1].Value -notin @('compose.yaml', 'compose.yaml;compose.gpu.yaml')) {
            throw 'Custom COMPOSE_FILE detected. Add compose.gpu.yaml to that configuration before enabling GPU analysis.'
        }
        Set-ConfigValue 'COMPOSE_PATH_SEPARATOR' ';'
        Set-ConfigValue 'COMPOSE_FILE' 'compose.yaml;compose.gpu.yaml'
        Write-Output 'Using the NVIDIA GPU for local photo analysis.'
    } else {
        if ($CpuOnly -and [regex]::IsMatch($config, '(?m)^COMPOSE_FILE=compose.yaml;compose.gpu.yaml\r?$')) {
            Set-ConfigValue 'COMPOSE_FILE' 'compose.yaml'
        }
        Write-Output 'Using CPU inference. Photo analysis can take longer without a supported Docker GPU.'
    }

    Compose @('--profile', 'photo-ai', 'up', '-d', '--no-deps', '--wait', 'photo-model')
    $models = Compose @('--profile', 'photo-ai', 'exec', '-T', 'photo-model', 'ollama', 'list')
    if (($models -join "`n") -notmatch [regex]::Escape($model)) {
        # Only the downloader has internet access. The inference service remains isolated.
        & docker run -d --name $provisioner --network bridge -e OLLAMA_NO_CLOUD=1 -v "${volume}:/root/.ollama" $image
        if ($LASTEXITCODE -ne 0) { throw 'Could not start the model downloader. Check for an existing provisioning container.' }
        $createdProvisioner = $true
        for ($attempt = 0; $attempt -lt 30; $attempt++) {
            & docker exec $provisioner ollama list 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) { break }
            Start-Sleep -Seconds 1
        }
        & docker exec $provisioner ollama pull $model
        if ($LASTEXITCODE -ne 0) { throw 'The Qwen model download failed. Rerun this script to resume.' }
        & docker rm -f $provisioner | Out-Null
        $createdProvisioner = $false
    }

    Compose @('build', 'app')
    $sample = @"
import io
from PIL import Image, ImageDraw
from backend.photo_ai import LocalVision, suggest

image = Image.new('RGB', (400, 400), 'white')
ImageDraw.Draw(image).polygon([(140,65),(170,65),(185,85),(215,85),(230,65),(260,65),
    (320,120),(282,172),(263,155),(263,330),(137,330),(137,155),(118,172),(80,120)], fill='royalblue')
sample = io.BytesIO()
image.save(sample, format='JPEG')
result = suggest(LocalVision('qwen2.5vl:3b'), [sample.getvalue()] * 3)
assert result['item_type'] == 'clothing' and result['description'], 'Qwen did not identify the test garment.'
print('Qwen successfully analysed the three test photos through the application broker.')
"@
    $sample | & docker compose @composeOptions run --rm --no-deps -T app python -
    if ($LASTEXITCODE -ne 0) { throw 'Qwen could not analyse the test photos. The previous configuration will be restored.' }

    Set-ConfigValue 'PHOTO_AI_LOCAL_MODEL' $model
    $profiles = [regex]::Match($config, '(?m)^COMPOSE_PROFILES=([^\r\n]*)').Groups[1].Value.Trim('"', "'")
    $enabledProfiles = @($profiles -split ',' | Where-Object { $_.Trim() }) + 'photo-ai'
    Set-ConfigValue 'COMPOSE_PROFILES' (($enabledProfiles | Select-Object -Unique) -join ',')
    Compose @('up', '-d', '--no-build', '--wait', '--wait-timeout', '180')
} catch {
    [IO.File]::WriteAllText($configPath, $originalConfig, $encoding)
    throw
} finally {
    if ($createdProvisioner) { & docker rm -f $provisioner | Out-Null }
}

Write-Output 'Qwen is installed and enabled. Docker Compose will start it with the app.'
Write-Output 'Refresh the app, take three photos, and confirm the photo check to start analysis automatically.'
