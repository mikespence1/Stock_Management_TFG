$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$config = Join-Path $root '.env.deploy'
if (-not (Test-Path -LiteralPath $config)) { throw 'Deploy the application first.' }
$docker = Get-Command docker.exe -ErrorAction SilentlyContinue
$executable = if ($docker) { $docker.Source } else { Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin\docker.exe' }
& $executable compose --project-directory $root --env-file $config --project-name thrift-for-good exec app python -m backend.manage_staff reset
if ($LASTEXITCODE -ne 0) { throw 'Password reset did not complete.' }
