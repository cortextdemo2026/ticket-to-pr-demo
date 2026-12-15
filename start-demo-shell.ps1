<#
  Opens an isolated PowerShell session for the demo. Dot-source or run it:   .\start-demo-shell.ps1
  It changes this session only. Nothing global is written, and closing the window undoes it.

  What it isolates:
    - Snowflake / CoCo   : SNOWFLAKE_HOME  -> C:\demo\home\.snowflake  (own connections, own MCP config)
    - GitHub CLI         : GH_CONFIG_DIR   -> C:\demo\home\gh
    - git identity       : GIT_CONFIG_GLOBAL -> C:\demo\home\gitconfig  (no system config, no stored credentials)
    - tokens from other work: removed from this session so they can never be sent to a demo service
    - demo credentials   : loaded from .env (git-ignored)
#>
$repo   = Split-Path -Parent $MyInvocation.MyCommand.Path
$demoHome = Join-Path (Split-Path -Parent $repo) "home"
foreach ($d in @("", ".snowflake", ".snowflake\cortex", "gh", "ssh")) { New-Item -ItemType Directory -Force -Path (Join-Path $demoHome $d) | Out-Null }

$gitconfig = Join-Path $demoHome "gitconfig"
if (-not (Test-Path $gitconfig)) {
@"
[user]
    name = Demo Presenter
    email = demo@example.invalid
[credential]
    helper =
[init]
    defaultBranch = main
"@ | Set-Content -Path $gitconfig -Encoding ascii
}

$env:SNOWFLAKE_HOME     = Join-Path $demoHome ".snowflake"
$env:GH_CONFIG_DIR      = Join-Path $demoHome "gh"
$env:GIT_CONFIG_GLOBAL  = $gitconfig
$env:GIT_CONFIG_NOSYSTEM = "1"
$env:GIT_TERMINAL_PROMPT = "0"
$key = Join-Path $demoHome "ssh\id_ed25519"
if (Test-Path $key) { $env:GIT_SSH_COMMAND = "ssh -i `"$key`" -o IdentitiesOnly=yes" }

# Tokens that belong to other work must not be visible to anything started from this window.
foreach ($name in @("JIRA_PERSONAL_TOKEN", "JIRA_API_TOKEN", "GITHUB_PERSONAL_ACCESS_TOKEN", "GH_TOKEN", "GITHUB_TOKEN",
                    "SNOWFLAKE_PASSWORD", "SNOWFLAKE_ACCOUNT", "SNOWFLAKE_USER", "SNOWFLAKE_CONNECTION_NAME", "SNOWFLAKE_DEFAULT_CONNECTION_NAME")) {
    Remove-Item "Env:$name" -ErrorAction SilentlyContinue
}

$envFile = Join-Path $repo ".env"
if (Test-Path $envFile) {
    Get-Content $envFile | ForEach-Object {
        if ($_ -match '^\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$' -and -not $_.TrimStart().StartsWith("#")) {
            Set-Item -Path "Env:$($Matches[1])" -Value $Matches[2]
        }
    }
}

Set-Location $repo
$loaded = (Get-ChildItem Env: | Where-Object { $_.Name -like "DEMO_*" }).Count
Write-Host ""
Write-Host "  DEMO SHELL" -ForegroundColor Green
Write-Host "  folder          : $repo"
Write-Host "  SNOWFLAKE_HOME  : $env:SNOWFLAKE_HOME"
Write-Host "  git identity    : $(git config user.name) <$(git config user.email)>"
Write-Host "  demo variables  : $loaded loaded from .env"
Write-Host "  (work tokens removed from this session; close the window to leave the demo)"
Write-Host ""
