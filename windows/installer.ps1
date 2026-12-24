<#
  Installe (ou met à jour) imap-mail-mcp sur un PC ou un serveur Windows, sans Docker.

  À lancer sur la machine, dans « Invite de commandes (admin) », depuis le dossier décompressé :

      powershell -ExecutionPolicy Bypass -File installer.ps1

  Ce que fait le script (rien d'autre n'est modifié) :
    1. copie le programme dans C:\ProgramData\ImapMailMcp\appli, modifiable par les seuls administrateurs ;
    2. crée reglages.env avec des jetons tout neufs. Au premier lancement, il s'arrête là :
       remplir le serveur, l'adresse et le mot de passe, puis relancer la même commande ;
    3. crée la tâche planifiée « imap-mail-mcp » (compte intégré SERVICE LOCAL, droits minimaux) :
       au démarrage de la machine, puis toutes les 5 minutes si elle s'est arrêtée ;
    4. la lance, et vérifie que la boîte mail répond.

  Le serveur n'écoute que la machine elle-même (127.0.0.1) : aucun port n'est ouvert dans le pare-feu.
  Certains antivirus interdisent à PowerShell de lancer un programme : ce script n'en lance aucun,
  c'est le Planificateur de tâches qui démarre Python.
  Pour tout retirer : même commande avec -Desinstaller (les réglages et le journal restent).
#>
#Requires -RunAsAdministrator
param(
    [switch]$Desinstaller,
    [int]$Port = 8790,
    [string[]]$Jetons = @('vibe', 'api', 'stock')
)
$ErrorActionPreference = 'Stop'
$tache = 'imap-mail-mcp'
$local = Join-Path $env:ProgramData 'ImapMailMcp'
$copie = Join-Path $local 'appli'
$dossierJournal = Join-Path $local 'journal'
$journal = Join-Path $dossierJournal 'serveur.log'
$reglages = Join-Path $local 'reglages.env'
$administrateurs, $systeme, $serviceLocal = 'S-1-5-32-544', 'S-1-5-18', 'S-1-5-19'

function Etape([string]$texte) { Write-Host "`n$texte" -ForegroundColor Cyan }

function Reserver-Dossier([string]$Chemin, [string]$DroitServiceLocal) {
    # Administrateurs et Système : tout ; SERVICE LOCAL : ce qui est indiqué ; rien d'hérité du parent.
    $acl = New-Object Security.AccessControl.DirectorySecurity
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($droit in @($administrateurs, 'FullControl'), @($systeme, 'FullControl'), @($serviceLocal, $DroitServiceLocal)) {
        $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule(
            (New-Object Security.Principal.SecurityIdentifier $droit[0]),
            [Security.AccessControl.FileSystemRights]$droit[1], 'ContainerInherit, ObjectInherit', 'None', 'Allow')))
    }
    ([IO.DirectoryInfo]$Chemin).SetAccessControl($acl)
}

function Nouveau-Jeton {
    $octets = New-Object byte[] 32
    $alea = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $alea.GetBytes($octets) } finally { $alea.Dispose() }
    ([BitConverter]::ToString($octets) -replace '-').ToLower()
}

function Lire-Reglages {
    $valeurs = @{}
    foreach ($ligne in [IO.File]::ReadAllLines($reglages)) {
        if ($ligne -match '^\s*([A-Z_]+)\s*=\s*(.*?)\s*$') { $valeurs[$Matches[1]] = $Matches[2].Trim("'", '"') }
    }
    $valeurs
}

function Fin-Journal { if (Test-Path $journal) { Write-Host 'Fin du journal :'; Get-Content $journal -Tail 10 -Encoding UTF8 } }

$existante = Get-ScheduledTask -TaskName $tache -ErrorAction SilentlyContinue
if ($existante) { Stop-ScheduledTask -TaskName $tache -ErrorAction SilentlyContinue; Start-Sleep -Seconds 2 }

if ($Desinstaller) {
    if ($existante) { Unregister-ScheduledTask -TaskName $tache -Confirm:$false; Write-Host "tâche retirée : $tache" }
    if (Test-Path $copie) { Remove-Item $copie -Recurse -Force; Write-Host "programme retiré : $copie" }
    Write-Host "Restent en place : $reglages et $dossierJournal."
    return
}

Etape '1. Copie protégée du programme'
$source = Join-Path $PSScriptRoot 'python'
if (-not (Test-Path (Join-Path $source 'pythonw.exe'))) { throw "Dossier « python » absent à côté du script : utiliser l'archive publiée, décompressée en entier." }
New-Item -ItemType Directory -Force -Path $local | Out-Null
Reserver-Dossier $local 'ReadAndExecute'
New-Item -ItemType Directory -Force -Path $dossierJournal | Out-Null
Reserver-Dossier $dossierJournal 'Modify'
if (Test-Path $copie) { Remove-Item $copie -Recurse -Force }
Copy-Item $source $copie -Recurse
Write-Host "   $copie"

Etape '2. Réglages'
if (-not (Test-Path $reglages)) {
    $listeJetons = ($Jetons | ForEach-Object { "$($_):$(Nouveau-Jeton)" }) -join ','
    $modele = @"
# Réglages de imap-mail-mcp. Ce fichier ouvre la boîte mail : ne pas le copier ailleurs.
# Après une modification, relancer installer.ps1.

IMAP_HOST=
IMAP_PORT=993
IMAP_USER=
IMAP_PASSWORD=''

# Nom affiché dans les brouillons (facultatif)
MAIL_FROM_NAME=
# À remplir seulement si le dossier des brouillons n'est pas trouvé
IMAP_DRAFTS_FOLDER=

# Un jeton par usage, générés à l'installation. Pour en révoquer un : le remplacer ici.
MCP_TOKENS=$listeJetons
# Nom public du serveur, sans https://, seulement s'il est joignable depuis Internet
MCP_PUBLIC_HOST=
MCP_LISTEN_PORT=$Port
"@
    [IO.File]::WriteAllText($reglages, $modele, (New-Object Text.UTF8Encoding $false))
}
$valeurs = Lire-Reglages
$manquants = @('IMAP_HOST', 'IMAP_USER', 'IMAP_PASSWORD' | Where-Object { -not $valeurs[$_] })
if ($manquants) {
    Write-Host "   À remplir : $($manquants -join ', ')" -ForegroundColor Yellow
    Write-Host "   1. notepad $reglages" -ForegroundColor Yellow
    Write-Host '   2. enregistrer, puis relancer cette même commande' -ForegroundColor Yellow
    return
}
if ($valeurs['MCP_LISTEN_PORT']) { $Port = [int]$valeurs['MCP_LISTEN_PORT'] }
Write-Host "   $reglages"

Etape '3. Tâche planifiée'
$compte = New-ScheduledTaskPrincipal -LogonType ServiceAccount -RunLevel Limited `
    -UserId ([Security.Principal.SecurityIdentifier]$serviceLocal).Translate([Security.Principal.NTAccount]).Value
$action = New-ScheduledTaskAction -Execute (Join-Path $copie 'pythonw.exe') -WorkingDirectory $copie `
    -Argument "-I -m imap_mail_mcp --config `"$reglages`" --log-file `"$journal`""
$declencheurs = @(
    (New-ScheduledTaskTrigger -AtStartup),
    (New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650))
)
$options = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable
Register-ScheduledTask -TaskName $tache -Description 'Accès limité à la boîte mail pour les outils IA (lecture et brouillons)' `
    -Action $action -Trigger $declencheurs -Principal $compte -Settings $options -Force | Out-Null
Start-ScheduledTask -TaskName $tache
Write-Host "   $tache : au démarrage, et relancée sous 5 minutes si elle s'arrête"

Etape '4. Vérification'
$adresse = "http://127.0.0.1:$Port"
$vivant = $false
foreach ($essai in 1..30) {
    Start-Sleep -Seconds 1
    try { $vivant = (Invoke-RestMethod "$adresse/health" -TimeoutSec 5) -eq 'ok' } catch { $vivant = $false }
    if ($vivant) { break }
    # Programme déjà arrêté : inutile d'attendre davantage.
    if ($essai -ge 3 -and (Get-ScheduledTask -TaskName $tache).State -ne 'Running') { break }
}
if (-not $vivant) {
    Write-Warning ('Le serveur ne répond pas (résultat de la tâche : 0x{0:X8}).' -f (Get-ScheduledTaskInfo -TaskName $tache).LastTaskResult)
    Fin-Journal
    exit 1
}
Write-Host "   serveur en marche : $adresse/mcp"

$jeton = ($valeurs['MCP_TOKENS'] -split ',')[0].Split(':', 2)[1].Trim()
$demande = '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"list_folders","arguments":{}}}'
$reponse = Invoke-RestMethod "$adresse/mcp" -Method Post -Body $demande -ContentType 'application/json' -TimeoutSec 60 `
    -Headers @{ Authorization = "Bearer $jeton"; Accept = 'application/json, text/event-stream' }
if ($reponse.error -or $reponse.result.isError) {
    Write-Warning "La boîte mail ne répond pas : $($reponse.error.message)$($reponse.result.content[0].text)"
    Write-Warning "Corriger $reglages, puis relancer cette commande."
    exit 2
}
Write-Host "   boîte mail lue : $(@($reponse.result.content).Count) dossier(s)"
Write-Host "`nInstallé. Les jetons à donner à chaque outil sont dans $reglages" -ForegroundColor Green
