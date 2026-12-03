[CmdletBinding(DefaultParameterSetName='Install')]
param(
    [Parameter(Mandatory,ParameterSetName='NetBird')][switch]$NetBird,
    [Parameter(Mandatory,ParameterSetName='Start')][switch]$StartOnly
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$configPath = Join-Path $root '.env.deploy'
$project = 'thrift-for-good'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Open PowerShell as Administrator under the Windows account that will run Docker Desktop.'
}
if ((Get-CimInstance Win32_OperatingSystem).ProductType -ne 1) {
    throw 'Docker Desktop requires Windows 11 client. Use the Ubuntu installer in a Linux VM for Windows Server.'
}
Set-Location -LiteralPath $root

foreach ($name in 'POSTGRES_PASSWORD','PII_POSTGRES_PASSWORD','POSTGRES_PORT','APP_BIND_ADDRESS','APP_PORT','SEED_DEMO_DATA','STAFF_PERSISTENT_SESSIONS','PUBLIC_BASE_URL','COOKIE_SECURE','STAFF_EMAIL','STAFF_PASSWORD') {
    [Environment]::SetEnvironmentVariable($name, $null, 'Process')
}

function Resolve-Executable($name, $installedPath) {
    $tool = Get-Command $name -ErrorAction SilentlyContinue
    if ($tool) { return $tool.Source }
    if (Test-Path -LiteralPath $installedPath) { return $installedPath }
    return $null
}

function Invoke-Checked($executable, [string[]]$arguments) {
    & $executable @arguments
    if ($LASTEXITCODE -ne 0) { throw "$([IO.Path]::GetFileName($executable)) failed with exit code $LASTEXITCODE." }
}

function Compose([string[]]$arguments) {
    Invoke-Checked $docker (@('compose','--env-file',$configPath,'--project-name',$project) + $arguments)
}

function Wait-Docker {
    if (-not $docker) { throw 'Docker Desktop is missing. Run the installer first.' }
    $desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    for ($attempt = 0; $attempt -lt 36; $attempt++) {
        $previousPreference = $ErrorActionPreference
        try {
            $ErrorActionPreference = 'SilentlyContinue'
            $engine = & $docker info --format '{{.OSType}}' 2>$null
        } finally { $ErrorActionPreference = $previousPreference }
        if ($LASTEXITCODE -eq 0) {
            if ($engine -ne 'linux') { throw 'Switch Docker Desktop to Linux containers and run this script again.' }
            return
        }
        if ($attempt -eq 0 -and (Test-Path -LiteralPath $desktop) -and -not (Get-Process 'Docker Desktop' -ErrorAction SilentlyContinue)) {
            Start-Process -FilePath $desktop -WindowStyle Hidden
        }
        Start-Sleep -Seconds 5
    }
    throw 'Docker Desktop did not start. Open it once to complete its first-run or license prompt, then rerun this script.'
}

$docker = Resolve-Executable 'docker.exe' (Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin\docker.exe')
$netbirdExe = Resolve-Executable 'netbird.exe' (Join-Path $env:ProgramFiles 'NetBird\netbird.exe')

if ($StartOnly -or $NetBird) {
    if (-not (Test-Path -LiteralPath $configPath)) { throw 'Run deployment before starting or linking the server.' }
    Wait-Docker
    if ($StartOnly) {
        Compose @('up','-d','--no-build','--wait','--wait-timeout','180')
        return
    }
    if (-not $netbirdExe) { throw 'Install and enroll NetBird first.' }
    $address = (& $netbirdExe status --ipv4 | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $address -notmatch '^100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.[0-9]{1,3}\.[0-9]{1,3}$') {
        throw 'Enroll this Windows account and server in NetBird, then rerun with -NetBird.'
    }
    $adapter = Get-NetIPAddress -AddressFamily IPv4 -IPAddress $address | Select-Object -First 1
    $previous = [IO.File]::ReadAllLines($configPath)
    $portLine = $previous | Where-Object { $_ -match '^APP_PORT=\d+$' } | Select-Object -First 1
    $port = if ($portLine) { [int]($portLine.Split('=')[1]) } else { 8000 }
    $config = @($previous | Where-Object { $_ -notmatch '^(APP_BIND_ADDRESS|PUBLIC_BASE_URL)=' })
    $config += "APP_BIND_ADDRESS=$address", "PUBLIC_BASE_URL=http://${address}:$port"
    [IO.File]::WriteAllLines($configPath, [string[]]$config)
    try { Compose @('up','-d','--no-build','--wait','--wait-timeout','180') }
    catch {
        [IO.File]::WriteAllLines($configPath, $previous)
        Compose @('up','-d','--no-build')
        throw
    }
    $rule = @{
        Name='ThriftForGood-PrivateNetBird'; Direction='Inbound'; Action='Allow'; Profile='Any'
        Protocol='TCP'; LocalAddress=$address; LocalPort=$port; RemoteAddress='100.64.0.0/10'
        InterfaceAlias=$adapter.InterfaceAlias; Enabled='True'
    }
    if (Get-NetFirewallRule -Name $rule.Name -ErrorAction SilentlyContinue) {
        Set-NetFirewallRule @rule | Out-Null
    } else {
        New-NetFirewallRule @rule -DisplayName 'Thrift for Good over NetBird' | Out-Null
    }
    Write-Output "Open http://${address}:$port on authorized NetBird devices."
    return
}

if (-not $docker -or -not $netbirdExe) {
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if (-not $winget) { throw 'Install Microsoft App Installer (WinGet), then rerun this script.' }
}
if (-not $docker) {
    & wsl.exe --version | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Invoke-Checked 'wsl.exe' @('--install','--no-distribution')
        throw 'Restart Windows to finish enabling WSL 2, then rerun this script.'
    }
    Invoke-Checked $winget.Source @('install','--exact','--id','Docker.DockerDesktop','--source','winget','--accept-package-agreements','--accept-source-agreements')
    $docker = Resolve-Executable 'docker.exe' (Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin\docker.exe')
}
if (-not $netbirdExe) {
    Invoke-Checked $winget.Source @('install','--exact','--id','Netbird.Netbird','--source','winget','--accept-package-agreements','--accept-source-agreements')
}
Set-Service -Name NetBird -StartupType Automatic
Start-Service -Name NetBird
Invoke-Checked 'powercfg.exe' @('/change','standby-timeout-ac','0')
Invoke-Checked 'powercfg.exe' @('/change','hibernate-timeout-ac','0')
Wait-Docker

if (-not (Test-Path -LiteralPath $configPath)) {
    New-Item -ItemType File -Path $configPath | Out-Null
    $acl = Get-Acl -LiteralPath $configPath
    $acl.SetAccessRuleProtection($true,$false)
    foreach ($sid in @($identity.User, [Security.Principal.SecurityIdentifier]::new('S-1-5-18'))) {
        $acl.SetAccessRule([Security.AccessControl.FileSystemAccessRule]::new($sid,'FullControl','Allow'))
    }
    Set-Acl -LiteralPath $configPath -AclObject $acl
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $databasePassword = [BitConverter]::ToString($bytes).Replace('-','').ToLowerInvariant()
    [IO.File]::WriteAllLines($configPath, [string[]]@(
        "POSTGRES_PASSWORD=$databasePassword", 'APP_BIND_ADDRESS=127.0.0.1', 'APP_PORT=8000',
        'PUBLIC_BASE_URL=http://localhost:8000', 'SEED_DEMO_DATA=false', 'STAFF_PERSISTENT_SESSIONS=true'
    ))
}
$demoSetting = [IO.File]::ReadAllLines($configPath) | Where-Object { $_ -like 'SEED_DEMO_DATA=*' } | Select-Object -Last 1
if ($demoSetting -cne 'SEED_DEMO_DATA=false') {
    throw 'The deployment configuration must disable demo seeding.'
}
if (-not (Select-String -LiteralPath $configPath -Pattern '^PII_POSTGRES_PASSWORD=\S+$' -Quiet)) {
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $privatePassword = [BitConverter]::ToString($bytes).Replace('-','').ToLowerInvariant()
    [IO.File]::AppendAllText($configPath, "`nPII_POSTGRES_PASSWORD=$privatePassword`n")
}
Compose @('up','-d','--build','--wait','--wait-timeout','180')
Compose @('exec','app','python','-m','backend.manage_staff','ensure')

$powershell = Join-Path $PSHOME 'powershell.exe'
if (-not (Test-Path -LiteralPath $powershell)) { $powershell = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" }
$action = New-ScheduledTaskAction -Execute $powershell -Argument ('-NoProfile -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "{0}" -StartOnly' -f $PSCommandPath)
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity.Name
$taskPrincipal = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Highest
$taskSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName 'Thrift for Good server' -Action $action -Trigger $trigger -Principal $taskPrincipal -Settings $taskSettings -Force | Out-Null
Write-Output 'The app and PostgreSQL are running. Keep this Windows account signed in after restarting the PC.'
Write-Output 'See docs/DEPLOYMENT.md for the NetBird enrollment and linking steps.'
