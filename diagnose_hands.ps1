# Reports why the hands are not running. Run it as administrator (diagnose_hands.bat does) and send the output.
$ErrorActionPreference = 'Continue'
$taskName = 'VoiceMouseHands'
$exe = Join-Path $env:ProgramFiles 'VoiceMouse\hands\voice_mouse_hands.exe'
$dataDir = Join-Path $env:LOCALAPPDATA 'voice_mouse'
$tokenFile = Join-Path $dataDir 'hands.json'
$logFile = Join-Path $dataDir 'hands.log'
function Section($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }

Section 'Windows and user'
Write-Host ([Environment]::OSVersion.VersionString), "user:", "$env:USERDOMAIN\$env:USERNAME"
Write-Host 'UAC EnableLUA:', (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System').EnableLUA
Write-Host 'Only elevate UIAccess apps installed in secure locations:', (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System').EnableSecureUIAPaths

Section 'The installed exe'
if (Test-Path $exe) {
    $item = Get-Item $exe
    Write-Host "found $exe ($([math]::Round($item.Length/1KB)) KB, modified $($item.LastWriteTime))"
    $sig = Get-AuthenticodeSignature $exe
    Write-Host 'signature:', $sig.Status, '-', $sig.StatusMessage
    if ($sig.SignerCertificate) { Write-Host 'signer:', $sig.SignerCertificate.Subject, $sig.SignerCertificate.Thumbprint }
    $text = [System.Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($exe))
    Write-Host 'manifest has uiAccess="true":', ($text -match 'uiAccess\s*=\s*"true"')
    Write-Host 'manifest has requireAdministrator:', ($text -match 'requireAdministrator')
    if ($sig.SignerCertificate) {
        $t = $sig.SignerCertificate.Thumbprint
        foreach ($store in 'Root', 'TrustedPublisher') {
            $hit = Get-ChildItem "Cert:\LocalMachine\$store" | Where-Object Thumbprint -eq $t
            Write-Host "certificate trusted in LocalMachine\$store :", [bool]$hit
        }
    }
} else { Write-Host "NOT FOUND: $exe  (run build.bat, then install_hands_signed.bat)" -ForegroundColor Yellow }

Section 'The scheduled task'
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($task) {
    $info = Get-ScheduledTaskInfo -TaskName $taskName
    Write-Host 'state:', $task.State, ' last run:', $info.LastRunTime, ' last result: 0x{0:X}' -f $info.LastTaskResult
    Write-Host 'runs as:', $task.Principal.UserId, 'level:', $task.Principal.RunLevel
    Write-Host 'action:', $task.Actions[0].Execute, $task.Actions[0].Arguments
} else { Write-Host 'task not installed' -ForegroundColor Yellow }

Section 'Running now?'
Get-Process -Name voice_mouse_hands -ErrorAction SilentlyContinue | Format-Table Id, StartTime, Path -AutoSize | Out-String | Write-Host
Write-Host 'token file exists:', (Test-Path $tokenFile)

Section 'hands.log (last 25 lines)'
if (Test-Path $logFile) { Get-Content $logFile -Tail 25 } else { Write-Host "no log at $logFile" }

Section 'Event log: application errors / side-by-side for the exe (last 5)'
Get-WinEvent -FilterHashtable @{LogName = 'Application'; ProviderName = 'Application Error', 'SideBySide'; StartTime = (Get-Date).AddDays(-2)} -MaxEvents 20 -ErrorAction SilentlyContinue |
    Where-Object { $_.Message -match 'voice_mouse_hands' } | Select-Object -First 5 | ForEach-Object { Write-Host $_.TimeCreated, $_.Message.Split("`n")[0] }

if ((Test-Path $exe) -and -not (Test-Path $tokenFile)) {
    Section 'Trying to start it by hand (the same way the task does)'
    try {
        Start-Process -FilePath $exe -ArgumentList '--spawn' -Verb Open -WindowStyle Hidden -ErrorAction Stop
        for ($i = 0; $i -lt 15 -and -not (Test-Path $tokenFile); $i++) { Start-Sleep -Seconds 1 }
        Write-Host 'started and published its token file:', (Test-Path $tokenFile)
    } catch { Write-Host 'Start-Process failed:', $_.Exception.Message -ForegroundColor Red }
    if (Test-Path $logFile) { Write-Host '--- hands.log now:'; Get-Content $logFile -Tail 8 }
}
Write-Host ""; Write-Host 'Copy everything above and send it.' -ForegroundColor Green
