param(
    [string]$ProjectPath = (Resolve-Path (Join-Path $PSScriptRoot "..")),
    [string]$TaskName = "Monitoramento de Computadores",
    [string]$BackupTime = "02:00",
    [switch]$StartNow
)

$ErrorActionPreference = "Stop"

function Assert-Administrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "Execute este script em um PowerShell aberto como Administrador."
    }
}

function Assert-LocalPath([string]$PathValue) {
    if ($PathValue.StartsWith("\\")) {
        throw "O projeto não pode ficar em caminho UNC para a tarefa 24x7. Use um caminho local, como C:\Monitoramento_PCs."
    }

    $root = [System.IO.Path]::GetPathRoot($PathValue)
    if ($root) {
        $driveName = $root.TrimEnd('\').TrimEnd(':')
        $drive = Get-PSDrive -Name $driveName -ErrorAction SilentlyContinue
        if ($drive -and $drive.DisplayRoot) {
            throw "O projeto está em unidade de rede mapeada ($($drive.DisplayRoot)). Copie-o para o disco local do servidor."
        }
    }
}

Assert-Administrator
$ProjectPath = (Resolve-Path $ProjectPath).Path
Assert-LocalPath $ProjectPath

$PythonPath = Join-Path $ProjectPath ".venv\Scripts\python.exe"
$RunScript = Join-Path $ProjectPath "run_waitress.py"
$BackupScript = Join-Path $ProjectPath "scripts\backup_banco.py"

foreach ($required in @($PythonPath, $RunScript, $BackupScript, (Join-Path $ProjectPath ".env"))) {
    if (-not (Test-Path $required)) {
        throw "Arquivo obrigatório não encontrado: $required"
    }
}

$serviceAction = New-ScheduledTaskAction `
    -Execute $PythonPath `
    -Argument ('"{0}"' -f $RunScript) `
    -WorkingDirectory $ProjectPath

$serviceTrigger = New-ScheduledTaskTrigger -AtStartup
$servicePrincipal = New-ScheduledTaskPrincipal `
    -UserId "SYSTEM" `
    -LogonType ServiceAccount `
    -RunLevel Highest

$serviceSettings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $serviceAction `
    -Trigger $serviceTrigger `
    -Principal $servicePrincipal `
    -Settings $serviceSettings `
    -Description "Inicia o Monitoramento de Computadores no boot e reinicia o processo em caso de falha." `
    -Force | Out-Null

try {
    $backupAt = [datetime]::ParseExact($BackupTime, "HH:mm", [Globalization.CultureInfo]::InvariantCulture)
} catch {
    throw "Horário de backup inválido. Use HH:mm, por exemplo 02:00."
}

$backupTaskName = "$TaskName - Backup"
$backupAction = New-ScheduledTaskAction `
    -Execute $PythonPath `
    -Argument ('"{0}"' -f $BackupScript) `
    -WorkingDirectory $ProjectPath
$backupTrigger = New-ScheduledTaskTrigger -Daily -At $backupAt
$backupSettings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1)

Register-ScheduledTask `
    -TaskName $backupTaskName `
    -Action $backupAction `
    -Trigger $backupTrigger `
    -Principal $servicePrincipal `
    -Settings $backupSettings `
    -Description "Gera o backup diário do banco SQLite do Monitoramento de Computadores." `
    -Force | Out-Null

Write-Host "Tarefa criada: $TaskName" -ForegroundColor Green
Write-Host "Backup diário criado: $backupTaskName às $BackupTime" -ForegroundColor Green
Write-Host "Pasta de trabalho: $ProjectPath"

if ($StartNow) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Tarefa iniciada. Aguarde e execute scripts\verificar_saude_servidor.bat." -ForegroundColor Cyan
} else {
    Write-Host "A tarefa não foi iniciada automaticamente. Pare qualquer execução manual e inicie-a pelo Agendador de Tarefas." -ForegroundColor Yellow
}