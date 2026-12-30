# Installs the Voice Mouse hands so they start at every logon and keep running (like a server).
#   -Signed   (install_hands_signed.bat)  UI access AND administrator in one: make a certificate, trust it, sign the
#             hands, install them under Program Files. Windows then gives them the top window layer and full
#             administrator rights, with no prompt.
#   (default) (install_hands_task.bat)    the plain version: administrator only, no UI access, no signing.
# Both start the hands from a scheduled task (the only way to get an administrator program at logon without a
# prompt). The task runs "voice_mouse_hands.exe --spawn": that copy starts the real, long-lived copy as a separate
# process and exits at once, so Task Scheduler's time limit and "stop the task" can never kill the hands. The task
# also re-runs every 10 minutes; a copy that is already running just says so and exits, a dead one is replaced.
# Run it as administrator (the .bat files check that). Nothing here touches the speech program or its models.
param([switch]$Signed)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$taskName = 'VoiceMouseHands'
$user = "$env:USERDOMAIN\$env:USERNAME"
$dataDir = Join-Path $env:LOCALAPPDATA 'voice_mouse'
$tokenFile = Join-Path $dataDir 'hands.json'
$logFile = Join-Path $dataDir 'hands.log'

function Stop-Hands {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    Get-Process -Name voice_mouse_hands -ErrorAction SilentlyContinue | Stop-Process -Force
    Remove-Item $tokenFile -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 500
}

$src = Join-Path $here 'dist\hands'
$dst = Join-Path $env:ProgramFiles 'VoiceMouse\hands'
$exe = Join-Path $dst 'voice_mouse_hands.exe'
if (-not (Test-Path (Join-Path $src 'voice_mouse_hands.exe'))) {
    throw "dist\hands\voice_mouse_hands.exe not found. Run build.bat first (part 1 builds it)."
}
Stop-Hands

if ($Signed) {
    # 1. a code-signing certificate that only this PC trusts
    $subject = 'CN=Voice Mouse (local certificate)'
    $cert = Get-ChildItem Cert:\LocalMachine\My | Where-Object {
        $_.Subject -eq $subject -and $_.HasPrivateKey -and $_.NotAfter -gt (Get-Date).AddDays(30) } | Select-Object -First 1
    if (-not $cert) {
        Write-Host 'Creating a local code-signing certificate ...'
        $cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject $subject -KeyUsage DigitalSignature `
            -CertStoreLocation Cert:\LocalMachine\My -NotAfter (Get-Date).AddYears(10)
    }
    # 2. trust it (public part only), as a root and as a publisher
    $pub = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2(, $cert.Export('Cer'))
    foreach ($name in 'Root', 'TrustedPublisher') {
        $store = New-Object System.Security.Cryptography.X509Certificates.X509Store($name, 'LocalMachine')
        $store.Open('ReadWrite'); $store.Add($pub); $store.Close()
    }
}

# 3. install into a protected folder. Windows only grants UI access from there, and an administrator program must
#    not live where ordinary programs can overwrite it.
Write-Host "Copying the hands to $dst ..."
& robocopy $src $dst /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed ($LASTEXITCODE)" }
if ($Signed) {
    $sig = Set-AuthenticodeSignature -FilePath $exe -Certificate $cert -HashAlgorithm SHA256
    if ($sig.Status -ne 'Valid') { throw "Signing did not give a valid signature: $($sig.Status) $($sig.StatusMessage)" }
    Write-Host 'Signed.'
}
# an older version started this from a Startup shortcut; an administrator program cannot start that way
Remove-Item (Join-Path ([Environment]::GetFolderPath('Startup')) 'Voice Mouse hands.lnk') -ErrorAction SilentlyContinue

# 4. the task: logon + every 10 minutes, administrator, launcher that exits at once
# The task does not run the exe itself: Task Scheduler cannot start a UI-access program directly (Windows answers
# "requires elevation", error 740). PowerShell asks the shell to open it instead, which goes through Windows'
# application-launch service; that service also creates the process outside the task, so the task ending cannot
# take the hands with it. --spawn then makes the hands start their long-lived copy and exit.
$launch = "Start-Process -FilePath '$exe' -ArgumentList '--spawn' -Verb Open -WindowStyle Hidden"
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $dst `
    -Argument ('-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -Command "' + $launch + '"')
$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$again = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 10) `
    -RepetitionDuration (New-TimeSpan -Days 3650)
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 10) -MultipleInstances IgnoreNew `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger @($logon, $again) -Principal $principal `
    -Settings $settings -Force | Out-Null
Write-Host "Task '$taskName' installed for $user."

# 5. start it now and check that it really came up
Start-ScheduledTask -TaskName $taskName
$ok = $false
for ($i = 0; $i -lt 30 -and -not $ok; $i++) {
    Start-Sleep -Seconds 1
    $ok = Test-Path $tokenFile
}
if ($ok) {
    Start-Sleep -Seconds 1
    $line = Get-Content $logFile -ErrorAction SilentlyContinue | Where-Object { $_ -match 'hands ready' } | Select-Object -Last 1
    Write-Host "The hands are running: $line"
    if ($Signed -and $line -notmatch 'UI access: yes') {
        Write-Warning 'They are running, but WITHOUT UI access. Rebuild with build.bat and install again; if it persists see the notes in install_hands_signed.bat.'
    }
}
else {
    $info = Get-ScheduledTaskInfo -TaskName $taskName
    Write-Warning ("The hands did not start. Last task result: 0x{0:X}. Look at {1}." -f $info.LastTaskResult, $logFile)
    if ($info.LastTaskResult -eq 0x800702E4) {
        Write-Warning 'Windows refused to start the program (error 740). Run diagnose_hands.bat as administrator and send me its output.'
    }
    exit 1
}
Write-Host 'Done. Start the program with run_voice_mouse.bat'
