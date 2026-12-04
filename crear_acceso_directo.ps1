$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$TargetBat = Join-Path $ProjectDir "iniciar_agente.bat"
$DesktopDir = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $DesktopDir "Career Sync Agent.lnk"

if (-not (Test-Path $TargetBat)) {
    throw "No se encontro iniciar_agente.bat en: $TargetBat"
}

$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $TargetBat
$Shortcut.WorkingDirectory = $ProjectDir
$Shortcut.Description = "Iniciar Career Sync Agent (Panel Local 127.0.0.1:8010)"
$Shortcut.WindowStyle = 1
$Shortcut.Save()

if (Test-Path $ShortcutPath) {
    Write-Output "Acceso directo creado correctamente en: $ShortcutPath"
} else {
    throw "No se pudo verificar la creacion del acceso directo en $ShortcutPath"
}
