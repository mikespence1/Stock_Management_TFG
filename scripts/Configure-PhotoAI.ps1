[CmdletBinding()]
param([string]$ConfigFile = '.env')

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$configPath = Join-Path $root $ConfigFile
if (-not (Test-Path -LiteralPath $configPath -PathType Leaf)) {
    throw 'Select the existing .env or .env.deploy file for this server.'
}

$endpoint = (Read-Host 'Azure OpenAI endpoint from Keys and Endpoint').Trim()
$deployment = (Read-Host 'Exact deployment name from Microsoft Foundry').Trim()
$deploymentType = (Read-Host 'Deployment type as shown in Microsoft Foundry').Trim()
$region = (Read-Host 'Resource region as shown in Azure').Trim()
if ($endpoint -notmatch '^https://[a-z0-9][a-z0-9-]*\.openai\.azure\.com(?:/openai/v1)?/?$' -or $deployment -notmatch '^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$') {
    throw 'Enter the Azure OpenAI HTTPS endpoint and exact deployment name.'
}
if ($region -notmatch '^UAE[ -]?North$' -or $deploymentType -notin @('Standard', 'Regional Standard', 'Regional Provisioned', 'Provisioned Managed')) {
    throw 'Enable this integration only for a verified UAE North regional deployment.'
}
if ((Read-Host 'Confirm that your organisation approved this deployment for product-only images. Type ENABLE') -cne 'ENABLE') {
    return
}

$privateDirectory = Join-Path $root 'private-config'
New-Item -Path $privateDirectory -ItemType Directory -Force | Out-Null
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$acl = Get-Acl -LiteralPath $privateDirectory
$acl.SetAccessRuleProtection($true, $false)
foreach ($sid in @($identity.User, [Security.Principal.SecurityIdentifier]::new('S-1-5-18'))) {
    $acl.SetAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
        $sid, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow'
    ))
}
Set-Acl -LiteralPath $privateDirectory -AclObject $acl

$key = Read-Host 'Paste Azure OpenAI Key 1 or Key 2 (hidden)' -AsSecureString
if (!$key.Length) { throw 'A key is required.' }
$keyPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($key)
try {
    $secret = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($keyPointer).Trim()
    if (!$secret) { throw 'A key is required.' }
    [IO.File]::WriteAllText((Join-Path $privateDirectory 'azure-openai.key'), $secret)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($keyPointer)
    Remove-Variable secret -ErrorAction SilentlyContinue
    $key.Dispose()
}

$config = [IO.File]::ReadAllText($configPath)
$config = [regex]::Replace($config, '(?m)^PHOTO_AI_(ENDPOINT|DEPLOYMENT|UAE_REGIONAL_CONFIRMED)=[^\r\n]*\r?\n?', '')
$config += "`nPHOTO_AI_ENDPOINT=$endpoint`nPHOTO_AI_DEPLOYMENT=$deployment`nPHOTO_AI_UAE_REGIONAL_CONFIRMED=true`n"
[IO.File]::WriteAllText($configPath, $config)
Write-Output 'Photo AI settings were saved locally. Restart the app using the same Compose project and environment file used for deployment.'
