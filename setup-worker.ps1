<#
.SYNOPSIS
  Prepares a Windows PC as a MaestroDesk worker. Run in PowerShell AS ADMINISTRATOR.

.DESCRIPTION
  1. Installs and starts OpenSSH Server.
  2. Authorizes YOUR Maestro server's public SSH key (the -MaestroKey you pass; nothing is built in).
  3. Limits inbound SSH (port 22) to the Tailscale network (100.64.0.0/10).
  4. Checks that the `claude` CLI is installed.

  The key is added to C:\ProgramData\ssh\administrators_authorized_keys: whoever holds the matching
  private key gets an administrator shell on this PC. Only pass the key of a server you control.

.PARAMETER MaestroKey
  Public key of the Maestro server: either the path of its .pub file (e.g. id_ed25519.pub copied
  from the server) or the public key line itself ("<type> <base64> [comment]"). Required.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\setup-worker.ps1 -MaestroKey "ssh-ed25519 AAAA... me@host"
#>
param(
    [string]$MaestroKey
)
$ErrorActionPreference = 'Stop'

function Stop-Usage([string]$Message) {
    [Console]::Error.WriteLine("setup-worker: $Message")
    [Console]::Error.WriteLine("Usage: .\setup-worker.ps1 -MaestroKey <path to the server's .pub file | public key line>")
    exit 2
}

# 0. Checks before any change: the key first, then administrator rights
if ([string]::IsNullOrWhiteSpace($MaestroKey)) {
    Stop-Usage "-MaestroKey is required: the public SSH key of YOUR Maestro server (on the server: cat ~/.ssh/id_ed25519.pub)."
}
$keyLine = $MaestroKey.Trim()
if (Test-Path -LiteralPath $keyLine -PathType Leaf) {
    $keyLine = ((Get-Content -LiteralPath $keyLine -Raw) -as [string]).Trim()
}
if ($keyLine -match 'PRIVATE KEY') {
    Stop-Usage "this is a PRIVATE key. Pass the public key (.pub file) and keep the private key on the server."
}
# OpenSSH public key types; one single line
$keyPattern = '^(ssh-(ed25519|rsa)|ecdsa-sha2-nistp(256|384|521)|sk-(ssh-(ed25519)|ecdsa-sha2-nistp256)@openssh\.com) [A-Za-z0-9+/]+={0,3}( [^\r\n]*)?$'
if ($keyLine -notmatch $keyPattern) {
    Stop-Usage "not a valid OpenSSH public key (expected one line '<type> <base64> [comment]', or the path of a .pub file)."
}
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Stop-Usage "run this script in a PowerShell window opened as administrator."
}

# 1. OpenSSH Server
if ((Get-WindowsCapability -Online -Name 'OpenSSH.Server~~~~0.0.1.0').State -ne 'Installed') {
    Add-WindowsCapability -Online -Name 'OpenSSH.Server~~~~0.0.1.0' | Out-Null
}
Set-Service sshd -StartupType Automatic
Start-Service sshd

# 2. Maestro's key (administrator account -> shared file of the administrators)
$auth = 'C:\ProgramData\ssh\administrators_authorized_keys'
if (-not (Test-Path $auth)) { New-Item -ItemType File -Path $auth | Out-Null }
if (-not (Select-String -Path $auth -SimpleMatch $keyLine -Quiet)) {
    Add-Content -Path $auth -Value $keyLine -Encoding ascii
}
# SIDs (Administrators, SYSTEM): group names depend on the Windows language
icacls $auth /inheritance:r /grant '*S-1-5-32-544:F' /grant '*S-1-5-18:F' | Out-Null

# 3. Firewall: port 22 only from the tailnet (100.64.0.0/10)
Get-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -ErrorAction SilentlyContinue | Disable-NetFirewallRule
if (-not (Get-NetFirewallRule -Name 'Maestro-SSH-Tailnet' -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name 'Maestro-SSH-Tailnet' -DisplayName 'SSH from the tailnet (MaestroDesk)' `
        -Direction Inbound -Protocol TCP -LocalPort 22 -RemoteAddress '100.64.0.0/10' -Action Allow | Out-Null
}

# 4. Checks
Get-Service sshd | Select-Object Name, Status, StartType
$claude = Get-Command claude -ErrorAction SilentlyContinue
if ($claude) { "claude found: $($claude.Source)" } else { "WARNING: 'claude' not found. Install it: irm https://claude.ai/install.ps1 | iex   then: claude auth login" }
"Done. Ask your Maestro to test this PC (register_machine)."
