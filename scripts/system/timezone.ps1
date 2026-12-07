param(
    [Parameter(Mandatory)][string]$AppRoot,
    [Parameter(Mandatory)][string]$TimeZoneId
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $AppRoot
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

if ((Get-TimeZone).Id -eq $TimeZoneId) {
    'WS-RESULT already_configured'
    exit 0
}
Set-TimeZone -Id $TimeZoneId
if ((Get-TimeZone).Id -ne $TimeZoneId) {
    'WS-MESSAGE После изменения Windows сообщает другой часовой пояс.'
    exit 1
}
'WS-RESULT verified'
