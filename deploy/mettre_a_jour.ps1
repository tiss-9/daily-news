# Envoie le CODE seul (src, web, deploy...) sur la VM. Ne touche NI a la base, NI au .env, NI aux campagnes.
param(
    [Parameter(Mandatory = $true)][string]$Ip,
    [Parameter(Mandatory = $true)][string]$Cle,
    [switch]$ChangerMotDePasse
)
$ErrorActionPreference = "Stop"
$projet = Split-Path -Parent $PSScriptRoot
$archive = Join-Path $env:TEMP "daily-briefing-code.tgz"

icacls $Cle /inheritance:r /grant:r "$($env:USERNAME):R" | Out-Null

Write-Host "==> Archive du code (sans data, .env, bases, .venv, .git)"
if (Test-Path $archive) { Remove-Item $archive }
tar -czf $archive -C $projet --exclude=data --exclude=.env --exclude=*.db --exclude=*.zip --exclude=.venv --exclude=.git --exclude=__pycache__ --exclude=*.pyc .

Write-Host "==> Envoi sur la VM"
scp -i $Cle -o StrictHostKeyChecking=accept-new $archive "ubuntu@${Ip}:/tmp/daily-briefing-code.tgz"

$reset = if ($ChangerMotDePasse) { "RESET_PASSWORD=1 " } else { "" }
Write-Host "==> Mise a jour et activation du login"
ssh -t -i $Cle "ubuntu@$Ip" "mkdir -p ~/daily-briefing && tar -xzf /tmp/daily-briefing-code.tgz -C ~/daily-briefing && rm /tmp/daily-briefing-code.tgz && ${reset}bash ~/daily-briefing/deploy/activer_public.sh"

Remove-Item $archive
