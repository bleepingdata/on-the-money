#Requires -Version 7.0
<#
.SYNOPSIS
    Creates the private (non-repository) data folder for one On The Money environment.

.DESCRIPTION
    Creates the folder named by privatePath OUTSIDE the git repository, holding data that must
    never be committed or shared with AI tools. The content comes from the repository's
    template\ folder: every file is copied across (a ".template" suffix is dropped and placeholders are
    filled in; a ".sample" suffix, used by the fictional bank files, is dropped and the file copied as it
    is) with these placeholders filled in: {{ENVIRONMENT}}, {{DATABASE}}, {{DB_HOST}}, {{DB_PORT}}, {{DB_USER}}.
    The standard folders init\, bank-exports\ and notes\ are created too, plus the incoming
    folder of each bank account in the chosen configuration set's bank-accounts.json.

    Only one configuration set (a start-up data folder such as default-data\ or test-data\) is copied: the one
    named by -ConfigSet. Its bank-exports\ subfolder (sample bank files) is copied to the private bank-exports\.

    The environment must already be defined in a git-ignored environments\*.json file, which
    names the environment and gives the private folder location (privatePath).
    Existing files are never overwritten.

.PARAMETER Environment
    Mandatory. Environment name, e.g. 'sample_environment'.

.PARAMETER Database
    Database name for a newly created connection_strings.py. Default: otm_<Environment>.

.PARAMETER DbHost
    Host for a newly created connection_strings.py. Default: localhost.

.PARAMETER DbPort
    Port for a newly created connection_strings.py. Default: 5432.

.PARAMETER DbUser
    User for a newly created connection_strings.py. Default: postgres.

.PARAMETER ConfigSet
    The start-up configuration set to copy from the template, a complete set of data files in a folder of
    that name. Default: default-data. Use test-data for a development or test environment (fictional bank accounts,
    richer rules and sample bank files). Other sets (for example for another locale) are added as further
    template folders.

.EXAMPLE
    .\init-environment.ps1 -Environment sample_environment
    # Creates the folder named by privatePath in the sample_environment config
#>

Param(
    [Parameter(Mandatory, Position = 0)]
    [ValidatePattern('^[a-z][a-z0-9_]{0,62}$')]
    [string]$Environment,

    [ValidatePattern('^[a-z][a-z0-9_]{0,62}$')]
    [string]$Database = "otm_$Environment",

    [string]$DbHost = 'localhost',
    [int]$DbPort = 5432,
    [string]$DbUser = 'postgres',

    [ValidatePattern('^[a-z][a-z0-9_-]*$')]
    [string]$ConfigSet = 'default-data'
)

$ErrorActionPreference = 'Stop'
$RepoRoot = $PSScriptRoot

. (Join-Path $RepoRoot 'otm-environment.ps1')
$envConfig = Get-OtmEnvironment -Environment $Environment -RepoRoot $RepoRoot -SkipConnection
$envPath = $envConfig.PrivatePath

# Refuse a location inside the repository, where git and AI tools could see it
$repoFull = [System.IO.Path]::GetFullPath($RepoRoot).TrimEnd('\') + '\'
if (($envPath.TrimEnd('\') + '\').StartsWith($repoFull, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "Private path '$envPath' is inside the repository. Change privatePath in '$($envConfig.ConfigPath)'."
}

foreach ($folder in 'init', 'bank-exports', 'notes') {
    New-Item -ItemType Directory -Path (Join-Path $envPath $folder) -Force | Out-Null
}

# Copy the template into the private folder, filling in placeholders; existing files are kept
$templateRoot = Join-Path $RepoRoot 'template'
if (-not (Test-Path $templateRoot)) {
    throw "Template folder not found: $templateRoot"
}
# A configuration set is a template folder holding chart-of-accounts.json; only the chosen one is copied
if (-not (Test-Path (Join-Path $templateRoot "$ConfigSet\chart-of-accounts.json"))) {
    throw "Configuration set '$ConfigSet' not found in the template folder $templateRoot."
}
$otherSets = @(Get-ChildItem -Path $templateRoot -Directory |
    Where-Object { $_.Name -ne $ConfigSet -and (Test-Path (Join-Path $_.FullName 'chart-of-accounts.json')) } |
    ForEach-Object { $_.Name + '\' })
$placeholders = @{
    '{{ENVIRONMENT}}' = $Environment
    '{{DATABASE}}'    = $Database
    '{{DB_HOST}}'     = $DbHost
    '{{DB_PORT}}'     = [string]$DbPort
    '{{DB_USER}}'     = $DbUser
}
foreach ($file in Get-ChildItem -Path $templateRoot -Recurse -File) {
    # A ".sample" suffix keeps fictional bank files from matching the ignore rules for real ones (*.ofx, *.xlsx); it is
    # dropped here, and the file copied as it is, because an Excel file is binary and has no placeholders
    $isSample = $file.Name.EndsWith('.sample')
    $relative = [System.IO.Path]::GetRelativePath($templateRoot, $file.FullName) -replace '\.(template|sample)$', ''
    if ($otherSets | Where-Object { $relative.StartsWith($_, [System.StringComparison]::OrdinalIgnoreCase) }) { continue }
    # Sample bank files of the chosen set go to the private bank-exports\, where bank-accounts.json's incomingFolder points
    $bankExportsPrefix = "$ConfigSet\bank-exports\"
    if ($relative.StartsWith($bankExportsPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        $relative = $relative.Substring($ConfigSet.Length + 1)
    }
    $target = Join-Path $envPath $relative
    if (Test-Path $target) { continue }

    New-Item -ItemType Directory -Path (Split-Path $target -Parent) -Force | Out-Null
    if ($isSample) {
        Copy-Item -Path $file.FullName -Destination $target
    }
    else {
        $content = Get-Content -Path $file.FullName -Raw
        foreach ($key in $placeholders.Keys) { $content = $content.Replace($key, $placeholders[$key]) }
        Set-Content -Path $target -Value $content -Encoding utf8 -NoNewline
    }
    Write-Host "  Created $relative"
}

# Incoming folder for each bank account that has one in the configuration set's bank-accounts.json
$bankConfigPath = Join-Path $envPath "$ConfigSet\bank-accounts.json"
if (Test-Path $bankConfigPath) {
    foreach ($account in @((Get-Content -Path $bankConfigPath -Raw | ConvertFrom-Json).bankAccounts)) {
        if ($account.incomingFolder) {
            New-Item -ItemType Directory -Path (Join-Path $envPath $account.incomingFolder) -Force | Out-Null
        }
    }
}

$database = (Read-OtmConnection -Path $envConfig.ConnectionPath).DbName

Write-Host "Private folder ready for '$Environment' (database '$database'): $envPath" -ForegroundColor Green
Write-Host "Next: set s_password in connection_strings.py and, for the default set, add your bank accounts to default-data\bank-accounts.json (before the first deploy: the set is only applied once). For a development or test environment, run init-environment.ps1 and deploy.ps1 with -ConfigSet test-data instead." -ForegroundColor Yellow