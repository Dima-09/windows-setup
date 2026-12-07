param([Parameter(Mandatory)][string]$AppRoot)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $AppRoot
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$w32tm = Join-Path ([Environment]::SystemDirectory) 'w32tm.exe'

function Get-SyncStamp {
    $encoding = [Console]::OutputEncoding
    try {
        [Console]::OutputEncoding = [Text.Encoding]::GetEncoding((Get-Culture).TextInfo.OEMCodePage)
        $lines = & $w32tm /query /status
        $code = $LASTEXITCODE
    } finally {
        [Console]::OutputEncoding = $encoding
    }
    if ($code -ne 0) {
        [Console]::WriteLine("WS-MESSAGE Ошибка чтения состояния W32Time (код $code).")
        exit $code
    }
    foreach ($line in $lines) {
        if ($line -match '^(?:Last Successful Sync Time|Время последней успешной синхронизации)\s*:\s*(.+)$') {
            $stamp = [datetime]::MinValue
            if ([datetime]::TryParse($Matches[1], [ref]$stamp)) { return $stamp }
        }
    }
}

$before = Get-SyncStamp
& $w32tm /resync | Out-Null
if ($LASTEXITCODE -ne 0) {
    'WS-MESSAGE Запрос синхронизации отклонён. Проверьте службу, сеть и политику.'
    exit $LASTEXITCODE
}
$after = Get-SyncStamp
if ($before -and $after -and $before -ne $after -and [math]::Abs(((Get-Date) - $after).TotalSeconds) -lt 120) {
    'WS-RESULT verified'
} else {
    'WS-MESSAGE Запрос принят. Новую недавнюю отметку синхронизации подтвердить не удалось.'
}
