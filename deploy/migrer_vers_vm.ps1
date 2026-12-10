# Envoie le projet (code + data/ + .env) sur la VM Oracle et lance l'installation.
param(
    [Parameter(Mandatory = $true)][string]$Ip,
    [Parameter(Mandatory = $true)][string]$Cle
)
$ErrorActionPreference = "Stop"
$projet = Split-Path -Parent $PSScriptRoot
$archive = Join-Path $env:TEMP "daily-briefing.tgz"

# OpenSSH refuse une clé lisible par d'autres utilisateurs Windows
icacls $Cle /inheritance:r /grant:r "$($env:USERNAME):R" | Out-Null

Write-Host "==> Archive du projet (sans .venv, .git ni caches)"
if (Test-Path $archive) { Remove-Item $archive }
tar -czf $archive -C $projet --exclude=.venv --exclude=.git --exclude=__pycache__ --exclude=*.pyc .

Write-Host "==> Envoi sur la VM"
scp -i $Cle -o StrictHostKeyChecking=accept-new $archive "ubuntu@${Ip}:/tmp/daily-briefing.tgz"

Write-Host "==> Installation sur la VM"
ssh -t -i $Cle "ubuntu@$Ip" "mkdir -p ~/daily-briefing && tar -xzf /tmp/daily-briefing.tgz -C ~/daily-briefing && rm /tmp/daily-briefing.tgz && sed -i 's/\r$//' ~/daily-briefing/deploy/setup_vm.sh && bash ~/daily-briefing/deploy/setup_vm.sh"

Remove-Item $archive
Write-Host ""
Write-Host "Fini. Ne relance plus le serveur sur ton PC, sinon chaque campagne partira deux fois."