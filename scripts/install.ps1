param(
    [switch] $RtkHeadroom,
    [switch] $DryRun,
    [switch] $Update,
    [switch] $Help,
    [Parameter(ValueFromRemainingArguments = $true)]
    [object[]] $RemainingArgs = @()
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

# Windows PowerShell started from a PowerShell 7 terminal (as gr-update.cmd is) inherits
# pwsh's module paths, then fails to autoload its own built-in modules here and in every
# vendor installer we start. Drop the pwsh paths, as pwsh does when it starts powershell.exe.
if ($PSVersionTable.PSEdition -ne "Core" -and $env:PSModulePath) {
    $env:PSModulePath = @($env:PSModulePath -split ";" | Where-Object {
        $parent = if ($_) { [IO.Path]::GetDirectoryName($_.TrimEnd("\")) }
        -not (
            $parent -and [IO.Path]::GetFileName($_.TrimEnd("\")) -eq "Modules" -and (
                [IO.Path]::GetFileName($parent) -eq "PowerShell" -or
                [IO.File]::Exists((Join-Path $parent "pwsh.exe"))
            )
        )
    }) -join ";"
}

# Filled from the selected release before installation; placeholders are for dry-run.
$PythonRequest = "<release-python>"
$MinUvVersion = "<release-uv-minimum>"
$ClaudeInstallUrl = "https://claude.ai/install.ps1"
$RtkVersion = "0.44.2"
$HeadroomPackage = "headroom-ai[mcp]==0.40.0"
$RtkReleaseBaseUrl = "https://github.com/rtk-ai/rtk/releases/download/v$RtkVersion"
$RtkWindowsAssetName = "rtk-x86_64-pc-windows-msvc.zip"
$RtkWindowsAssetSha256 = "3a1e114edce9080f8a10663e9c87488363a82f14a5ca8aab2ad416817f89d47c"
$UvInstallUrl = "https://astral.sh/uv/install.ps1"
$script:InstallClaudeCode = $true
$script:EnableRtkHeadroom = $RtkHeadroom.IsPresent
$ArInstallVersion = [Environment]::GetEnvironmentVariable("GR_INSTALL_VERSION")
$ArReleasePattern = '\A(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\z'
$script:InstallLog = ""
$script:InstallLogWarning = $false
$script:InstallSteps = [ordered] @{}
$script:CurrentInstallStep = ""
$script:InstallStepOutcome = "Completed"
$script:InstallerPath = $PSCommandPath
$script:InstallStageNumber = 0
$script:InstallStageCount = 0
$script:ArVerified = $false
$script:DesktopReady = $false
$script:HeadroomPath = ""
$ArCommands = @(
    # Every entry point, so updates stop running GravityRoute processes before replacement.
    "gr-desktop",
    "gr-server",
    "gr-claude",
    "gr-doctor",
    "gr-update",
    "gravityroute"
)

function Show-Usage {
    @"
Usage: install.ps1 [options]

Installs or updates GravityRoute and installs or verifies Claude Code.

Options:
  -RtkHeadroom           Install and configure RTK + Headroom token optimization.
  -Update                Skip when GravityRoute is already this release or newer.
  -DryRun                Print commands without running them.
  -Help                  Show this help text.
"@
}

function Write-Step {
    param([string] $Message)

    Write-Host ""
    Write-Host "==> $Message"
}

function Write-InstallLog {
    param([string] $Message)

    if (-not $script:InstallLog) { return }
    try {
        [IO.File]::AppendAllText($script:InstallLog, "$(Get-Date -Format o) $Message`n", [Text.UTF8Encoding]::new($false))
    }
    catch {
        $script:InstallLog = ""
        if (-not $script:InstallLogWarning) {
            $script:InstallLogWarning = $true
            Write-Warning "Could not write the installer log. Installation will continue. $($_.Exception.Message)"
        }
    }
}

function Initialize-InstallLog {
    if ($DryRun) { return }
    try {
        $directory = Join-Path $env:USERPROFILE ".gravityroute\logs"
        [void] [IO.Directory]::CreateDirectory($directory)
        $script:InstallLog = Join-Path $directory ("install-$(Get-Date -Format yyyyMMdd-HHmmss)-$([guid]::NewGuid().ToString('N')).log")
        Write-InstallLog "Starting GravityRoute installer"
    }
    catch {
        $script:InstallLogWarning = $true
        Write-Warning "Could not create the installer log. Installation will continue. $($_.Exception.Message)"
    }
}

function Complete-InstallStep {
    param([string] $Outcome = $script:InstallStepOutcome)

    if (-not $script:CurrentInstallStep) { return }
    $script:InstallSteps[$script:CurrentInstallStep] = $Outcome
    Write-InstallLog "$Outcome`: $script:CurrentInstallStep"
    $script:CurrentInstallStep = ""
}

function Start-InstallStep {
    param([string] $Name, [string] $Message = $Name)

    if ($DryRun) { Write-Step $Message; return }
    if ($script:InstallSteps.Count -eq 0) { return }
    Complete-InstallStep
    $script:CurrentInstallStep = $Name
    $script:InstallStepOutcome = "Completed"
    $script:InstallSteps[$Name] = "Running"
    Write-InstallLog "Starting: $Name"
    if ($script:InstallStageCount -gt 0) {
        $script:InstallStageNumber++
        Write-Host "`n[$($script:InstallStageNumber)/$($script:InstallStageCount)] $Message"
    }
}

function Get-InstallerRetryCommand {
    $options = @()
    $prefix = ""
    $installerRef = "main"
    if ($ArInstallVersion) {
        $prefix = "`$env:GR_INSTALL_VERSION = '$ArInstallVersion'; "
        $installerRef = "v$ArInstallVersion"
    }
    if ($script:EnableRtkHeadroom) { $options += "-RtkHeadroom" }
    if ($script:InstallerPath -and (Test-Path -LiteralPath $script:InstallerPath -PathType Leaf)) {
        return $prefix + "& " + (Format-Command $script:InstallerPath $options)
    }
    return $prefix + "& ([scriptblock]::Create((irm 'https://raw.githubusercontent.com/junaidrajpoot/gravityroute/$installerRef/scripts/install.ps1'))) " + (($options | ForEach-Object { Format-Argument $_ }) -join " ")
}

function Show-InstallReport {
    param([bool] $Succeeded, [bool] $Cancelled = $false)

    if ($DryRun) { return }
    if (-not $Succeeded) {
        if ($Cancelled) { Write-Host "`nInstallation cancelled." }
        else { Write-Host "`nInstallation did not finish." }
        foreach ($outcome in @("Completed", "Reused", "Skipped", "Failed", "Cancelled", "Not attempted")) {
            $labels = @($script:InstallSteps.GetEnumerator() | Where-Object { $_.Value -eq $outcome } | ForEach-Object { $_.Key })
            if ($labels.Count -gt 0) { Write-Host "${outcome}: $($labels -join ', ')" }
        }
        Write-Host "Completed changes have been kept. Rerun the installer to try again."
        Write-Host "Retry: $(Get-InstallerRetryCommand)"
        if (-not $Cancelled) { Write-Host "For help, include the terminal error and the installer log." }
    }
    if ($script:InstallLog) { Write-Host "Installer log: $script:InstallLog" }
}

function Write-WindowsLaunchGuidance {
    param([string] $FilePath, [Exception] $Exception, [string] $Stderr = "")

    $policyFailure = $Stderr -match '\(os error (4551|1260)\)'
    for ($cause = $Exception; $null -ne $cause; $cause = $cause.InnerException) {
        if ($cause -is [ComponentModel.Win32Exception] -and $cause.NativeErrorCode -in @(4551, 1260)) {
            $policyFailure = $true
        }
        # Start-Process on Windows PowerShell drops the native error code.
        foreach ($code in @(4551, 1260)) {
            if ($cause.Message.Contains([ComponentModel.Win32Exception]::new($code).Message)) {
                $policyFailure = $true
            }
        }
    }
    if ($policyFailure) {
        $guidance = @"
Windows application policy prevented this command from running: '$FilePath'.
Inspect recent policy events to identify the blocked file, then ask your administrator to allow the required application:
Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-CodeIntegrity/Operational'; Id=3077,3089; StartTime=(Get-Date).AddMinutes(-15)} | Format-List TimeCreated,Id,Message
"@
        Write-Host $guidance
        Write-InstallLog $guidance
    }
}

function Test-InteractiveInstaller {
    return (-not [Console]::IsInputRedirected) -and (-not [Console]::IsOutputRedirected)
}

function Read-YesNo {
    param(
        [string] $Prompt,
        [bool] $DefaultYes = $false
    )

    while ($true) {
        $hint = if ($DefaultYes) { "[Y/n]" } else { "[y/N]" }
        $answer = ([string] (Read-Host "$Prompt $hint")).Trim().ToLowerInvariant()
        if ($answer -eq "") {
            return $DefaultYes
        }
        if ($answer -in @("y", "yes")) {
            return $true
        }
        if ($answer -in @("n", "no")) {
            return $false
        }
        Write-Host "Please answer Y or N."
    }
}

function Select-InstallerOptions {
    if (Get-ApplicationCommand "claude") {
        Write-Host "Claude Code already installed; will verify."
        $script:InstallClaudeCode = $true
    }
    else {
        $script:InstallClaudeCode = Read-YesNo `
            -Prompt "Install Claude Code for gr-claude?" `
            -DefaultYes $true
        if (-not $script:InstallClaudeCode) {
            Write-Host "Skipping Claude Code. Install it later to use gr-claude; Claude Desktop and IDE extensions can still use GravityRoute."
        }
    }

    if (-not $script:EnableRtkHeadroom) {
        $script:EnableRtkHeadroom = Read-YesNo `
            -Prompt "Enable RTK + Headroom token optimization for Claude Code?" `
            -DefaultYes $false
    }
}

function Format-Argument {
    param([string] $Value)

    if ($Value -match '^[A-Za-z0-9_./:@%+=,\[\]\\-]+$') {
        return $Value
    }

    return "'" + ($Value -replace "'", "''") + "'"
}

function Format-Command {
    param(
        [string] $FilePath,
        [string[]] $Arguments = @()
    )

    $parts = @($FilePath) + $Arguments
    return ($parts | ForEach-Object { Format-Argument ([string] $_) }) -join " "
}

function Invoke-NativeCommand {
    param(
        [string] $FilePath,
        [string[]] $Arguments = @()
    )

    $commandText = Format-Command -FilePath $FilePath -Arguments $Arguments
    Write-Host "+ $commandText"
    if ($DryRun) {
        return
    }

    Write-InstallLog "+ $commandText"
    try {
        $global:LASTEXITCODE = 0
        & $FilePath @Arguments
        $exitCode = $LASTEXITCODE
        Write-InstallLog "Exit code ${exitCode}: $commandText"
        if ($exitCode -ne 0) {
            throw "Command failed with exit code ${exitCode}: $commandText"
        }
    }
    catch {
        Write-InstallLog $_.Exception.Message
        Write-WindowsLaunchGuidance -FilePath $FilePath -Exception $_.Exception
        throw
    }
}

function Invoke-Utf8NativeCapture {
    param(
        [string] $FilePath,
        [string[]] $Arguments = @()
    )

    $commandText = Format-Command -FilePath $FilePath -Arguments $Arguments
    Write-Host "+ $commandText"
    if ($DryRun) { return "" }
    Write-InstallLog "+ $commandText"
    $originalOutputEncoding = [Console]::OutputEncoding
    $originalErrorPreference = $ErrorActionPreference
    try {
        [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
        $ErrorActionPreference = "Continue"
        $global:LASTEXITCODE = $null
        $captured = @(& $FilePath @Arguments 2>&1)
        $exitCode = $LASTEXITCODE
    }
    catch {
        Write-InstallLog $_.Exception.Message
        Write-WindowsLaunchGuidance -FilePath $FilePath -Exception $_.Exception
        throw
    }
    finally {
        [Console]::OutputEncoding = $originalOutputEncoding
        $ErrorActionPreference = $originalErrorPreference
    }
    $output = ($captured | Where-Object { $_ -isnot [Management.Automation.ErrorRecord] } | Out-String).Trim()
    $errors = @($captured | Where-Object { $_ -is [Management.Automation.ErrorRecord] })
    $stderr = ($errors | ForEach-Object { $_.ToString() } | Out-String).Trim()
    Write-InstallLog "Exit code ${exitCode}: $commandText`n$output`n$stderr"
    if ($null -eq $exitCode -or $exitCode -ne 0) {
        $cause = if ($errors.Count) { $errors[0].Exception } else { $null }
        Write-WindowsLaunchGuidance -FilePath $FilePath -Exception $cause -Stderr $stderr
        throw "Command failed with exit code ${exitCode}: $commandText`n$output`n$stderr"
    }

    return $output
}

function Get-ApplicationCommand {
    param([string] $Name)

    $commands = @(Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue)
    if ($commands.Count -eq 0) {
        return $null
    }

    return $commands[0]
}

function Get-PowerShellExecutable {
    param([string] $PowerShellHome = $PSHOME)

    $executableName = if ($PSVersionTable.PSEdition -eq "Core") {
        "pwsh.exe"
    }
    else {
        "powershell.exe"
    }
    $bundledExecutable = Join-Path $PowerShellHome $executableName
    if (Test-Path -LiteralPath $bundledExecutable -PathType Leaf) {
        return $bundledExecutable
    }

    $pathCommand = Get-ApplicationCommand ([IO.Path]::GetFileNameWithoutExtension($executableName))
    if ($pathCommand) {
        return $pathCommand.Source
    }

    throw "Unable to locate a PowerShell executable for the downloaded installer."
}

function Add-PathEntry {
    param([string] $PathEntry)

    if ([string]::IsNullOrWhiteSpace($PathEntry)) {
        return
    }

    $separator = [IO.Path]::PathSeparator
    $entries = @()
    if (-not [string]::IsNullOrEmpty($env:Path)) {
        $entries = $env:Path -split [regex]::Escape([string] $separator)
    }

    if ($entries -notcontains $PathEntry) {
        $env:Path = "$PathEntry$separator$env:Path"
    }
}

function Prioritize-PathEntry {
    param([string] $PathEntry)

    if ([string]::IsNullOrWhiteSpace($PathEntry)) {
        return
    }

    $separator = [IO.Path]::PathSeparator
    $env:Path = "$PathEntry$separator$env:Path"
}

function Add-KnownBinDirectories {
    if (-not [string]::IsNullOrWhiteSpace($env:USERPROFILE)) {
        Add-PathEntry (Join-Path $env:USERPROFILE ".local\bin")
    }
}

# An update stops GravityRoute's own background server first (Claude sessions,
# which gr-claude runs, are left alone) and reopens the desktop app afterwards.
$script:RestartArDesktop = $false

function Stop-ArServersForUpdate {
    if ($DryRun -or -not $Update) { return }
    $stopped = @()
    foreach ($commandName in @("gr-desktop", "gr-server")) {
        foreach ($process in @(Get-Process -Name $commandName -ErrorAction SilentlyContinue)) {
            if ($commandName -eq "gr-desktop") { $script:RestartArDesktop = $true }
            $stopped += $process
        }
    }
    if ($stopped.Count -eq 0) { return }
    Write-Step "Stopping the running GravityRoute so it can be updated"
    foreach ($process in $stopped) {
        try { $process.CloseMainWindow() | Out-Null } catch { }
    }
    foreach ($process in $stopped) {
        if (-not $process.WaitForExit(5000)) {
            Stop-Process -Id $process.Id -ErrorAction SilentlyContinue
            $process.WaitForExit(10000) | Out-Null
        }
    }
}

function Start-ArDesktopAfterUpdate {
    if (-not $script:RestartArDesktop) { return }
    $desktop = Get-Command "gr-desktop" -ErrorAction SilentlyContinue
    if ($null -ne $desktop) {
        Write-Step "Reopening GravityRoute"
        Start-Process -FilePath $desktop.Source -WindowStyle Hidden -ErrorAction SilentlyContinue
    }
}

function Assert-NoArProcessesRunning {
    $running = @()
    foreach ($commandName in $ArCommands) {
        $processes = @(Get-Process -Name $commandName -ErrorAction SilentlyContinue)
        foreach ($process in $processes) {
            $running += "$commandName (PID $($process.Id))"
        }
    }

    if ($running.Count -gt 0) {
        throw "GravityRoute is still running ($($running -join ', ')). Stop those processes, then rerun the installer."
    }
}

function Invoke-DownloadedPowerShellInstaller {
    param(
        [string] $Url,
        [string] $Name,
        [switch] $ReportsFailureInLastExitCode,
        [switch] $BypassExecutionPolicy,
        [string[]] $ScriptArguments = @()
    )

    # Run the script from memory, as each vendor's `irm | iex` does: no temporary
    # file and no execution-policy bypass unless the vendor script refuses to run
    # under a Restricted policy. The child keeps a vendor `exit` from ending ours.
    # Stop before running anything if the download failed, was empty or isn't PowerShell.
    $command = "try { `$arInstallerText = irm $(Format-Argument $Url) -ErrorAction Stop; " +
        "if ([string]::IsNullOrWhiteSpace(`$arInstallerText)) { throw 'The downloaded $Name installer was empty.' }; " +
        "`$arInstaller = [scriptblock]::Create(`$arInstallerText) } " +
        "catch { [Console]::Error.WriteLine(`$_); exit 1 }; & `$arInstaller"
    if ($ScriptArguments.Count -gt 0) {
        $command += " " + (($ScriptArguments | ForEach-Object { Format-Argument $_ }) -join " ")
    }
    if ($ReportsFailureInLastExitCode) {
        # Run as text, the script sets $LASTEXITCODE on failure instead of exiting.
        $command += "; exit `$LASTEXITCODE"
    }

    if ($DryRun) {
        $policyText = if ($BypassExecutionPolicy) { "-ExecutionPolicy Bypass " } else { "" }
        Write-Host "+ powershell -NoProfile ${policyText}-Command $(Format-Argument $command)"
        return
    }

    $powerShellPath = Get-PowerShellExecutable

    $policyArguments = if ($BypassExecutionPolicy) { @("-ExecutionPolicy", "Bypass") } else { @() }
    Invoke-NativeCommand -FilePath $powerShellPath -Arguments ($policyArguments + @("-NoProfile", "-Command", $command))
}

function Confirm-Application {
    param(
        [string] $CommandName,
        [string] $DisplayName
    )

    if ($DryRun) {
        Write-Host "+ $CommandName --version"
        return
    }

    $command = Get-ApplicationCommand $CommandName
    if (-not $command) {
        throw "$DisplayName was installed, but '$CommandName' is not available on PATH."
    }
    Write-Host (Invoke-Utf8NativeCapture -FilePath $command.Source -Arguments @("--version"))
}

function Install-Rtk {
    $archiveUrl = "$RtkReleaseBaseUrl/$RtkWindowsAssetName"
    if ($DryRun) {
        Write-Host "+ irm $archiveUrl -OutFile <temporary-archive>"
        Write-Host "+ verify pinned SHA-256 for $RtkWindowsAssetName"
        Write-Host "+ extract and install rtk.exe to ~/.local/bin"
        return
    }

    $temporaryRoot = Join-Path ([IO.Path]::GetTempPath()) ("gr-rtk-" + [guid]::NewGuid().ToString("N"))
    $archivePath = Join-Path $temporaryRoot $RtkWindowsAssetName
    $extractPath = Join-Path $temporaryRoot "extracted"
    try {
        New-Item -ItemType Directory -Path $temporaryRoot | Out-Null

        Write-Host "+ irm $archiveUrl -OutFile $(Format-Argument $archivePath)"
        Invoke-RestMethod -Uri $archiveUrl -OutFile $archivePath -ErrorAction Stop
        if ((-not (Test-Path -LiteralPath $archivePath -PathType Leaf)) -or ((Get-Item -LiteralPath $archivePath).Length -eq 0)) {
            throw "The RTK release archive was empty."
        }

        $sha256 = [Security.Cryptography.SHA256]::Create()
        $archiveStream = [IO.File]::OpenRead($archivePath)
        try {
            $actualHash = [BitConverter]::ToString($sha256.ComputeHash($archiveStream)).Replace("-", "").ToLowerInvariant()
        }
        finally {
            $archiveStream.Dispose()
            $sha256.Dispose()
        }
        if ($actualHash -ne $RtkWindowsAssetSha256) {
            throw "RTK checksum verification failed for $RtkWindowsAssetName."
        }

        Expand-Archive -LiteralPath $archivePath -DestinationPath $extractPath
        $extractedExecutable = Join-Path $extractPath "rtk.exe"
        if (-not (Test-Path -LiteralPath $extractedExecutable -PathType Leaf)) {
            throw "The verified RTK archive did not contain rtk.exe."
        }

        $installDirectory = Join-Path $env:USERPROFILE ".local\bin"
        New-Item -ItemType Directory -Force -Path $installDirectory | Out-Null
        Copy-Item -LiteralPath $extractedExecutable -Destination (Join-Path $installDirectory "rtk.exe") -Force
    }
    finally {
        if (Test-Path -LiteralPath $temporaryRoot) {
            Remove-Item -LiteralPath $temporaryRoot -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

function Invoke-RtkCommand {
    param([string[]] $Arguments)

    if ($DryRun) {
        Write-Host "+ RTK_TELEMETRY_DISABLED=1 $(Format-Command -FilePath 'rtk' -Arguments $Arguments)"
        return
    }

    $command = Get-ApplicationCommand "rtk"
    if (-not $command) {
        throw "RTK was installed, but 'rtk' is not available on PATH."
    }

    $hadTelemetryDisabled = Test-Path Env:RTK_TELEMETRY_DISABLED
    $previousTelemetryDisabled = $env:RTK_TELEMETRY_DISABLED
    try {
        $env:RTK_TELEMETRY_DISABLED = "1"
        if ($Arguments[0] -in @("--version", "gain")) {
            Write-Host (Invoke-Utf8NativeCapture -FilePath $command.Source -Arguments $Arguments)
        }
        else {
            Invoke-NativeCommand -FilePath $command.Source -Arguments $Arguments
        }
    }
    finally {
        if ($hadTelemetryDisabled) {
            $env:RTK_TELEMETRY_DISABLED = $previousTelemetryDisabled
        }
        else {
            Remove-Item Env:RTK_TELEMETRY_DISABLED -ErrorAction SilentlyContinue
        }
    }
}

function Ensure-RtkClaudeConfigDirectory {
    $claudeConfigDirectory = $env:CLAUDE_CONFIG_DIR
    if ([string]::IsNullOrWhiteSpace($claudeConfigDirectory)) {
        $claudeConfigDirectory = Join-Path $env:USERPROFILE ".claude"
    }

    if ($DryRun) {
        Write-Host "+ mkdir $(Format-Argument $claudeConfigDirectory)"
        return
    }

    New-Item -ItemType Directory -Force -Path $claudeConfigDirectory | Out-Null
}

function Confirm-RtkApplication {
    if ($DryRun) {
        Invoke-RtkCommand -Arguments @("--version")
        Invoke-RtkCommand -Arguments @("gain")
        return
    }

    $command = Get-ApplicationCommand "rtk"
    if (-not $command) {
        throw "RTK was installed, but 'rtk' is not available on PATH."
    }

    try {
        Invoke-RtkCommand -Arguments @("--version")
        Invoke-RtkCommand -Arguments @("gain")
    }
    catch {
        throw "The 'rtk' command at '$($command.Source)' is not a compatible Rust Token Killer installation. Remove the conflicting command from PATH, then rerun the installer. $($_.Exception.Message)"
    }
}

function Ensure-Rtk {
    if (Get-ApplicationCommand "rtk") {
        Write-Host "RTK already found on PATH; verifying it without updating it."
    }
    else {
        Install-Rtk
        Add-KnownBinDirectories
    }

    Confirm-RtkApplication
}

function Configure-RtkForClaude {
    if (-not $script:EnableRtkHeadroom) {
        return
    }

    Write-Step "Installing and configuring RTK token optimization"
    Ensure-Rtk

    if ($script:InstallClaudeCode) {
        Ensure-RtkClaudeConfigDirectory
        Invoke-RtkCommand -Arguments @("init", "--global", "--auto-patch")
    }
    else {
        Write-Host "RTK hook setup skipped: Claude Code was not selected."
    }
}

function Ensure-Headroom {
    $command = Get-ApplicationCommand "headroom"
    if ($command) {
        $script:HeadroomPath = $command.Source
        Write-Host "Headroom already found on PATH; verifying it without updating it."
    }
    else {
        Invoke-NativeCommand -FilePath "uv" -Arguments @("tool", "install", "--python", $PythonRequest, $HeadroomPackage)
        if ($DryRun) {
            $script:HeadroomPath = "<uv-tool-bin>\headroom.exe"
        }
        else {
            $uvCommand = Get-ApplicationCommand "uv"
            $toolBin = Add-UvToolBinDirectory -UvPath $uvCommand.Source
            $command = Get-ApplicationCommand "headroom"
            if (-not $command -or (Split-Path -Parent $command.Source) -ne $toolBin) {
                throw "Headroom installation did not create its command in the uv tool bin directory."
            }
            $script:HeadroomPath = $command.Source
        }
    }
    Invoke-NativeCommand -FilePath $script:HeadroomPath -Arguments @("--version")
    Invoke-NativeCommand -FilePath $script:HeadroomPath -Arguments @("mcp", "install", "--help")
}

function Configure-HeadroomForClaude {
    if (-not $script:InstallClaudeCode) {
        Write-Host "Headroom registration skipped: Claude Code was not selected."
        return
    }
    $previousPath = $env:PATH
    try {
        # Upstream resolves the server executable from PATH.
        $env:PATH = (Split-Path -Parent $script:HeadroomPath) + [IO.Path]::PathSeparator + $env:PATH
        Invoke-NativeCommand -FilePath $script:HeadroomPath -Arguments @("mcp", "install", "--agent", "claude")
    }
    finally {
        $env:PATH = $previousPath
    }
}

function Ensure-ClaudeCode {
    if (Get-ApplicationCommand "claude") {
        $script:InstallStepOutcome = "Reused"
        Write-Host "Claude Code already found on PATH; verifying it."
    }
    else {
        Invoke-DownloadedPowerShellInstaller -Url $ClaudeInstallUrl -Name "Claude Code"
        Add-KnownBinDirectories
    }

    Confirm-Application -CommandName "claude" -DisplayName "Claude Code"
}

function Convert-SemanticVersionOutput {
    param([string] $Output)

    if ([string]::IsNullOrWhiteSpace($Output)) {
        return ""
    }
    if ($Output -match '(?m)^\s*(?:uv\s+|v)?(?<version>\d+\.\d+\.\d+(?:[-+][0-9A-Za-z][0-9A-Za-z.-]*)?)(?:\s+\([^\r\n]*\))?\s*$') {
        return $Matches["version"]
    }
    return ""
}

function Test-SupportedStableVersion {
    param(
        [string] $Version,
        [string] $Minimum
    )

    $parsedVersion = Convert-SemanticVersionOutput $Version
    $parsedMinimum = Convert-SemanticVersionOutput $Minimum
    if ([string]::IsNullOrWhiteSpace($parsedVersion) -or [string]::IsNullOrWhiteSpace($parsedMinimum)) {
        throw "Unable to compare semantic versions."
    }
    if ($parsedVersion.Contains("-")) {
        return $false
    }

    $normalizedVersion = $parsedVersion -replace '\+.*$', ''
    $normalizedMinimum = $parsedMinimum -replace '\+.*$', ''
    return ([version] $normalizedVersion) -ge ([version] $normalizedMinimum)
}

function Add-UvToolBinDirectory {
    param([string] $UvPath)

    $toolBin = Invoke-Utf8NativeCapture -FilePath $UvPath -Arguments @("tool", "dir", "--bin")
    if ([string]::IsNullOrWhiteSpace($toolBin)) {
        throw "uv returned an empty tool bin directory."
    }

    Add-PathEntry $toolBin
    return $toolBin
}

function Get-UvVersion {
    param([string] $UvPath)

    $output = Invoke-Utf8NativeCapture -FilePath $UvPath -Arguments @("--version")
    $version = Convert-SemanticVersionOutput $output
    if ([string]::IsNullOrWhiteSpace($version)) {
        throw "uv is present, but 'uv --version' did not return a valid version."
    }

    return $version
}

function Confirm-Uv {
    if ($DryRun) {
        Write-Host "+ uv --version"
        return
    }

    $uvCommand = Get-ApplicationCommand "uv"
    if (-not $uvCommand) {
        throw "uv was installed, but it is not available on PATH."
    }

    $version = Get-UvVersion $uvCommand.Source
    if (-not (Test-SupportedStableVersion -Version $version -Minimum $MinUvVersion)) {
        throw "Stable uv $MinUvVersion or newer is required; found uv $version after installation."
    }
    Write-Host "Verified uv $version."
}

function Get-UvInstallBinDirectory {
    $forceInstallDirectory = if (-not [string]::IsNullOrWhiteSpace($env:UV_INSTALL_DIR)) {
        $env:UV_INSTALL_DIR
    }
    elseif (-not [string]::IsNullOrWhiteSpace($env:UV_UNMANAGED_INSTALL)) {
        $env:UV_UNMANAGED_INSTALL
    }
    else {
        $null
    }

    if (-not [string]::IsNullOrWhiteSpace($forceInstallDirectory)) {
        $cargoHome = if (-not [string]::IsNullOrWhiteSpace($env:CARGO_HOME)) {
            $env:CARGO_HOME
        }
        elseif (-not [string]::IsNullOrWhiteSpace($HOME)) {
            Join-Path $HOME ".cargo"
        }
        else {
            $null
        }
        if ($cargoHome -and $forceInstallDirectory.Replace("\\", "\") -eq $cargoHome) {
            return Join-Path $forceInstallDirectory "bin"
        }
        return $forceInstallDirectory
    }
    if (-not [string]::IsNullOrWhiteSpace($env:XDG_BIN_HOME)) {
        return $env:XDG_BIN_HOME
    }
    if (-not [string]::IsNullOrWhiteSpace($env:XDG_DATA_HOME)) {
        return Join-Path $env:XDG_DATA_HOME "..\bin"
    }
    if (-not [string]::IsNullOrWhiteSpace($env:USERPROFILE)) {
        return Join-Path $env:USERPROFILE ".local\bin"
    }

    throw "Could not determine where the standalone uv installer places uv."
}

function Ensure-Uv {
    if ($DryRun) {
        if (Get-ApplicationCommand "uv") {
            Write-Host "+ uv --version"
            Write-Host "A compatible existing uv will be left unchanged; an obsolete one will be replaced by the standalone installer."
        }
        else {
            Write-Host "uv is not installed; the current standalone uv would be installed."
            Invoke-DownloadedPowerShellInstaller -Url $UvInstallUrl -Name "uv" -BypassExecutionPolicy
            Confirm-Uv
        }
        return
    }

    $uvCommand = Get-ApplicationCommand "uv"
    if ($uvCommand) {
        $version = Get-UvVersion $uvCommand.Source
        if (Test-SupportedStableVersion -Version $version -Minimum $MinUvVersion) {
            $script:InstallStepOutcome = "Reused"
            Write-Host "uv $version already satisfies >=$MinUvVersion; leaving it unchanged."
            return
        }
        Write-Host "uv $version does not satisfy stable >=$MinUvVersion; installing the current standalone uv."
    }
    else {
        Write-Host "uv is not installed; installing the current standalone uv."
    }

    Invoke-DownloadedPowerShellInstaller -Url $UvInstallUrl -Name "uv" -BypassExecutionPolicy
    Prioritize-PathEntry (Get-UvInstallBinDirectory)
    Confirm-Uv
}

function Get-PackageSpec {
    # This fork is not on PyPI: install the release tag straight from GitHub.
    $spec = "gravityroute"
    # The wheel attached to the GitHub release includes the macOS launcher.
    $version = if ($ArInstallVersion) { $ArInstallVersion } else { "<selected-release>" }
    $spec += " @ https://github.com/junaidrajpoot/gravityroute/releases/download/v$version/gravityroute-$version-py3-none-any.whl"
    return $spec
}

function Install-FreeClaudeCode {
    Assert-NoArProcessesRunning
    $packageSpec = Get-PackageSpec
    $arguments = @(
        "tool",
        "install",
        "--refresh-package",
        "gravityroute",
        "--python",
        $PythonRequest
    )
    $arguments += $packageSpec

    $uvPath = "uv"
    if (-not $DryRun) {
        $uvCommand = Get-ApplicationCommand "uv"
        if (-not $uvCommand) {
            throw "uv is not available for the GravityRoute installation."
        }
        $uvPath = $uvCommand.Source
    }
    Invoke-NativeCommand -FilePath $uvPath -Arguments $arguments
}

function Export-ArDesktopIcon {
    param(
        [string] $DesktopCommand,
        [string] $IconPath
    )

    $arguments = @("--export-icon", $IconPath)
    $commandText = Format-Command -FilePath $DesktopCommand -Arguments $arguments
    Write-Host "+ $commandText"
    if ($DryRun) {
        return
    }

    # PowerShell does not wait when directly invoking a Windows GUI executable.
    $process = Start-Process `
        -FilePath $DesktopCommand `
        -ArgumentList @("--export-icon", ('"' + $IconPath + '"')) `
        -WindowStyle Hidden `
        -Wait `
        -PassThru
    try {
        $exitCode = $process.ExitCode
    }
    finally {
        $process.Dispose()
    }
    if ($exitCode -ne 0) {
        throw "Command failed with exit code ${exitCode}: $commandText"
    }
    if (-not (Test-Path -LiteralPath $IconPath -PathType Leaf)) {
        throw "GravityRoute did not export its Windows app icon to '$IconPath'."
    }
}

function Configure-AndConfirmFreeClaudeCode {
    Start-InstallStep "PATH configuration"
    $iconPath = Join-Path $env:USERPROFILE ".gravityroute\app-icon.ico"
    if ($DryRun) {
        Write-Host "+ uv tool update-shell"
        Write-Host "+ uv tool dir --bin"
        Write-Host "+ verify gr-desktop, gr-server, gr-claude, gr-doctor, and gr-update in the uv tool bin directory"
        Write-Host "+ gr-server --version"
        Export-ArDesktopIcon `
            -DesktopCommand "<uv-tool-bin>\gr-desktop.exe" `
            -IconPath $iconPath
        Install-ArDesktopShortcuts `
            -DesktopCommand "<uv-tool-bin>\gr-desktop.exe" `
            -IconPath $iconPath
        return
    }

    $uvCommand = Get-ApplicationCommand "uv"
    if (-not $uvCommand) {
        throw "uv is not available for PATH configuration."
    }
    Invoke-NativeCommand -FilePath $uvCommand.Source -Arguments @("tool", "update-shell")
    $toolBin = Add-UvToolBinDirectory -UvPath $uvCommand.Source
    Start-InstallStep "GravityRoute verification"
    $toolBinPath = ([IO.Path]::GetFullPath($toolBin)).TrimEnd(
        [IO.Path]::DirectorySeparatorChar,
        [IO.Path]::AltDirectorySeparatorChar
    )
    $installedCommands = @{}
    foreach ($commandName in @("gr-desktop", "gr-server", "gr-claude", "gr-doctor", "gr-update.cmd")) {
        $command = Get-ApplicationCommand $commandName
        if (-not $command) {
            throw "GravityRoute installation did not create '$commandName'."
        }
        $commandDirectory = ([IO.Path]::GetFullPath((Split-Path -Parent $command.Source))).TrimEnd(
            [IO.Path]::DirectorySeparatorChar,
            [IO.Path]::AltDirectorySeparatorChar
        )
        if (-not $commandDirectory.Equals($toolBinPath, [StringComparison]::OrdinalIgnoreCase)) {
            throw "'$commandName' resolved outside the uv tool bin directory: $($command.Source)"
        }
        $installedCommands[$commandName] = $command.Source
    }

    Write-Host (Invoke-Utf8NativeCapture -FilePath $installedCommands["gr-server"] -Arguments @("--version"))
    $script:ArVerified = $true
    Start-InstallStep "Desktop integration"
    Export-ArDesktopIcon `
        -DesktopCommand $installedCommands["gr-desktop"] `
        -IconPath $iconPath
    Install-ArDesktopShortcuts `
        -DesktopCommand $installedCommands["gr-desktop"] `
        -IconPath $iconPath
}

function Test-EquivalentPath {
    param(
        [string] $Left,
        [string] $Right
    )

    if ([string]::IsNullOrWhiteSpace($Left) -or [string]::IsNullOrWhiteSpace($Right)) {
        return $false
    }
    try {
        return [string]::Equals(
            [IO.Path]::GetFullPath($Left),
            [IO.Path]::GetFullPath($Right),
            [StringComparison]::OrdinalIgnoreCase
        )
    }
    catch {
        return $false
    }
}

function Install-ArDesktopShortcuts {
    param(
        [string] $DesktopCommand,
        [string] $IconPath
    )

    $shortcutPaths = @(
        (Join-Path $env:USERPROFILE "Desktop\GravityRoute.lnk"),
        (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\GravityRoute.lnk")
    )
    foreach ($shortcutPath in $shortcutPaths) {
        Write-Host "+ create shortcut $(Format-Argument $shortcutPath) -> $(Format-Argument $DesktopCommand)"
    }
    if ($DryRun) {
        return
    }

    $shell = New-Object -ComObject WScript.Shell
    foreach ($shortcutPath in $shortcutPaths) {
        if (Test-Path -LiteralPath $shortcutPath) {
            try {
                $existingShortcut = $shell.CreateShortcut($shortcutPath)
                $isArShortcut = Test-EquivalentPath -Left $existingShortcut.TargetPath -Right $DesktopCommand
            }
            catch {
                $isArShortcut = $false
            }
            if (-not $isArShortcut) {
                Write-Host "A shortcut not managed by GravityRoute already exists at $shortcutPath; leaving it unchanged."
                continue
            }
        }
        $parent = Split-Path -Parent $shortcutPath
        New-Item -ItemType Directory -Force -Path $parent | Out-Null
        $shortcut = $shell.CreateShortcut($shortcutPath)
        $shortcut.TargetPath = $DesktopCommand
        $shortcut.WorkingDirectory = $env:USERPROFILE
        $shortcut.IconLocation = "$IconPath,0"
        $shortcut.Description = "Run GravityRoute in the background"
        $shortcut.Save()
        if ($shortcutPath -eq $shortcutPaths[0]) { $script:DesktopReady = $true }
    }
}

function Show-InstallerNextSteps {
    Write-Host "`nGravityRoute is installed and verified."
    if ($script:DesktopReady) {
        Write-Host ""
        Write-Host "To start it: press the Windows key, type GravityRoute, and press Enter."
        Write-Host "You can also double-click the GravityRoute shortcut on your desktop."
        Write-Host "It has no window: look for its icon next to the clock on the taskbar."
        Write-Host "If you don't see it, click the small ^ arrow there. Click the icon to"
        Write-Host "open Admin, restart, or quit."
        Write-Host ""
    }
    Write-Host "For terminal use, start the proxy with: gr-server"
    if ($script:InstallClaudeCode) {
        Write-Host "Run Claude Code with: gr-claude"
    }
    Write-Host "Connect Claude Desktop, VS Code, or JetBrains from the GravityRoute Admin UI."
}

function Get-InstalledArVersion {
    # Look where uv usually lives without changing the PATH the installer preserves.
    $originalPath = $env:Path
    $originalErrorPreference = $ErrorActionPreference
    try {
        Add-KnownBinDirectories
        $uv = Get-ApplicationCommand "uv"
        if (-not $uv) { return $null }
        $ErrorActionPreference = "Continue"
        $global:LASTEXITCODE = $null
        $listing = @(& $uv.Source tool list 2>$null)
        if ($LASTEXITCODE -ne 0) { return $null }
        foreach ($line in $listing) {
            if ("$line" -cmatch '\Agravityroute v(\S+)') { return $Matches[1] }
        }
        return $null
    }
    catch { return $null }
    finally {
        $ErrorActionPreference = $originalErrorPreference
        $env:Path = $originalPath
    }
}

function Compare-ArVersions {
    # Returns older, current, or newer for an installed version against a release.
    param([string] $Installed, [string] $Release)

    $pattern = '\A(\d+)\.(\d+)\.(\d+)(.*)\z'
    if ($Release -cnotmatch $pattern -or $Matches[4]) { return $null }
    $releaseParts = @([Numerics.BigInteger]::Parse($Matches[1]), [Numerics.BigInteger]::Parse($Matches[2]), [Numerics.BigInteger]::Parse($Matches[3]))
    if ($Installed -cnotmatch $pattern) { return $null }
    $installedParts = @([Numerics.BigInteger]::Parse($Matches[1]), [Numerics.BigInteger]::Parse($Matches[2]), [Numerics.BigInteger]::Parse($Matches[3]))
    $suffix = $Matches[4]
    for ($i = 0; $i -lt 3; $i++) {
        if ($installedParts[$i] -gt $releaseParts[$i]) { return "newer" }
        if ($installedParts[$i] -lt $releaseParts[$i]) { return "older" }
    }
    # Local and post builds follow the release; dev and pre-releases precede it.
    if (-not $suffix) { return "current" }
    if ($suffix -cmatch '\A(\+|\.post)') { return "newer" }
    return "older"
}

function Test-ArUpdateNeeded {
    $installed = Get-InstalledArVersion
    if (-not $installed) { return $true }
    $comparison = Compare-ArVersions -Installed $installed -Release $ArInstallVersion
    if ($comparison -eq "current") {
        Write-Host "GravityRoute $installed is already up to date."
        return $false
    }
    if ($comparison -eq "newer") {
        Write-Host "GravityRoute $installed is newer than the published version $ArInstallVersion. No update needed."
        return $false
    }
    if ($comparison -eq "older") {
        Write-Host "GravityRoute update available: $installed -> $ArInstallVersion."
    }
    return $true
}

function Invoke-SelectedReleaseInstaller {
    param([hashtable] $InstallerArguments)

    try {
        if (-not $ArInstallVersion) {
            $releaseBase = "https://github.com/junaidrajpoot/gravityroute/releases"
            $response = Invoke-WebRequest -Uri "$releaseBase/latest" -UseBasicParsing -TimeoutSec 10 -MaximumRedirection 5
            $selectedUrl = if ($response.BaseResponse.PSObject.Properties['ResponseUri']) {
                $response.BaseResponse.ResponseUri.AbsoluteUri
            } else { $response.BaseResponse.RequestMessage.RequestUri.AbsoluteUri }
            $prefix = "$releaseBase/tag/v"
            # GitHub sends /releases/latest back to /releases until a release exists.
            if ($selectedUrl.TrimEnd('/') -ceq $releaseBase) { throw "No GravityRoute release has been published yet. Try again in a few minutes." }
            if (-not $selectedUrl.StartsWith($prefix, [StringComparison]::Ordinal)) { throw "GitHub returned an unexpected GravityRoute release URL." }
            $ArInstallVersion = $selectedUrl.Substring($prefix.Length)
            if ($ArInstallVersion -cnotmatch $ArReleasePattern) { throw "GitHub did not return a canonical GravityRoute release version." }
        }
        $text = Invoke-RestMethod -Uri "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/v$ArInstallVersion/scripts/install.ps1" -TimeoutSec 10 -MaximumRedirection 5
        if ($text -isnot [string] -or [string]::IsNullOrWhiteSpace($text)) { throw "The installer for GravityRoute $ArInstallVersion was empty or invalid." }
        $installer = [scriptblock]::Create($text)
    } catch {
        Write-Host "Retry: $(Get-InstallerRetryCommand)"
        throw
    }
    $previousContext = @{}
    foreach ($name in @('GR_INSTALL_VERSION', '_GR_INSTALLER_RELEASE')) {
        $previousContext[$name] = Get-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
    }
    try {
        $env:GR_INSTALL_VERSION = $ArInstallVersion
        $env:_GR_INSTALLER_RELEASE = $ArInstallVersion
        & $installer @InstallerArguments
    } finally {
        foreach ($name in $previousContext.Keys) {
            if ($null -ne $previousContext[$name]) { Set-Item -LiteralPath "Env:$name" -Value $previousContext[$name].Value }
            else { Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue }
        }
    }
}

function Read-ToolchainRequirements {
    param([string] $Text)

    $section = ""
    $sections = @{}
    $values = @{}
    $number = '(0|[1-9][0-9]*)'
    $version = "$number\.$number\.$number"
    foreach ($rawLine in ($Text -split "`n")) {
        $line = $rawLine.Trim()
        if ($line.StartsWith('[')) {
            $section = ""
            if ($line -cmatch '^\[project\]\s*(#.*)?$') { $section = "project" }
            if ($line -cmatch '^\[tool\.uv\]\s*(#.*)?$') { $section = "uv" }
            if ($section) {
                if ($sections.ContainsKey($section)) { throw "Duplicate toolchain table." }
                $sections[$section] = $true
            }
            continue
        }
        if (($section -eq "project" -and $line -cmatch '^requires-python\s*=') -or
            ($section -eq "uv" -and $line -cmatch '^required-version\s*=')) {
            if ($values.ContainsKey($section)) { throw "Duplicate toolchain requirement." }
            $value = ($line -split '=', 2)[1].TrimStart()
            $operator = if ($section -eq "project") { "==" } else { ">=" }
            if ($value -cnotmatch ('^(?<quote>["''])' + $operator + '(?<version>' + $version + ')\k<quote>\s*(#.*)?$')) {
                throw "Invalid $section toolchain requirement."
            }
            $values[$section] = $Matches.version
        }
    }
    if (-not $values.ContainsKey("project") -or -not $values.ContainsKey("uv")) {
        throw "Missing Python or uv requirement in pyproject.toml."
    }
    return @{ Python = $values.project; Uv = $values.uv }
}

function Get-ReleaseToolchain {
    $metadataUrl = "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/v$ArInstallVersion/pyproject.toml"
    $text = Invoke-RestMethod -Uri $metadataUrl -TimeoutSec 10 -MaximumRedirection 5 -ErrorAction Stop
    if ($text -isnot [string]) { throw "Invalid pyproject.toml response for GravityRoute $ArInstallVersion." }
    return Read-ToolchainRequirements -Text $text
}

if ($Help) {
    Show-Usage
    return
}

if ($RemainingArgs.Count -gt 0) {
    Show-Usage
    throw "Unknown option: $($RemainingArgs -join ' ')"
}

if ($ArInstallVersion -and $ArInstallVersion -cnotmatch $ArReleasePattern) {
    throw "GR_INSTALL_VERSION must be a canonical major.minor.patch release."
}

if (-not $DryRun) {
    # A public pin requests a release; only the consumed marker skips dispatch.
    $installerRelease = [Environment]::GetEnvironmentVariable("_GR_INSTALLER_RELEASE")
    if ($installerRelease -and $installerRelease -cne $ArInstallVersion) { throw "Invalid GravityRoute release handoff." }
    Remove-Item Env:_GR_INSTALLER_RELEASE -ErrorAction SilentlyContinue
    if (-not $installerRelease) {
        $installerParameters = @{} + $PSBoundParameters
        Invoke-SelectedReleaseInstaller -InstallerArguments $installerParameters
        return
    }
    if ($Update -and -not (Test-ArUpdateNeeded)) {
        return
    }
    try {
        $requirements = Get-ReleaseToolchain
    } catch {
        if ($ArInstallVersion) {
            Write-Host "Could not load toolchain requirements for GravityRoute $ArInstallVersion."
            Write-Host "Retry: $(Get-InstallerRetryCommand)"
        }
        throw
    }
    # Windows on ARM emulates x64 for broader Python wheel support.
    $PythonRequest = "cpython-$($requirements.Python)-windows-x86_64-none"
    $MinUvVersion = $requirements.Uv
}
Initialize-InstallLog
$script:InstallSteps["Preflight"] = "Not attempted"
$installSucceeded = $false
$installError = $null
try {
    Start-InstallStep "Preflight"
    Add-KnownBinDirectories
    Write-Step "Checking for running GravityRoute processes"
    Stop-ArServersForUpdate
    Assert-NoArProcessesRunning

    if (Test-InteractiveInstaller) {
        Write-Step "Choosing installer options"
        Select-InstallerOptions
    }

    $script:InstallSteps["uv"] = "Not attempted"
    if ($script:InstallClaudeCode) { $script:InstallSteps["Claude Code"] = "Not attempted" }
    foreach ($name in @("GravityRoute package", "PATH configuration", "GravityRoute verification", "Desktop integration")) {
        $script:InstallSteps[$name] = "Not attempted"
    }
    if ($script:EnableRtkHeadroom) {
        $script:InstallSteps["Headroom verification"] = "Not attempted"
        $script:InstallSteps["RTK configuration"] = "Not attempted"
        $script:InstallSteps["Headroom configuration"] = "Not attempted"
    }

    Write-Host "`nInstallation plan:"
    Write-Host "  Install or update GravityRoute."
    if ($script:InstallClaudeCode) { Write-Host "  Verify or install: Claude Code." }
    if ($script:EnableRtkHeadroom) { Write-Host "  Run RTK + Headroom setup for Claude Code." }
    Write-Host "Press Ctrl+C to cancel. You can rerun the installer afterward."
    $script:InstallStageCount = $script:InstallSteps.Count - 1

    Start-InstallStep "uv" "Ensuring uv $MinUvVersion or newer is installed"
    Ensure-Uv

    if ($script:InstallClaudeCode) {
        Start-InstallStep "Claude Code" "Ensuring Claude Code is installed"
        Ensure-ClaudeCode
    }

    Start-InstallStep "GravityRoute package" "Installing or updating GravityRoute"
    Install-FreeClaudeCode

    Configure-AndConfirmFreeClaudeCode

    if ($script:EnableRtkHeadroom) {
        Start-InstallStep "Headroom verification"
        Ensure-Headroom
        Start-InstallStep "RTK configuration"
        Configure-RtkForClaude
        Start-InstallStep "Headroom configuration"
        Configure-HeadroomForClaude
    }
    Complete-InstallStep
    $installSucceeded = $true
    Start-ArDesktopAfterUpdate
}
catch {
    $installError = $_
    Write-InstallLog $_.Exception.Message
    throw
}
finally {
    $cancelled = (-not $installSucceeded) -and ($null -eq $installError)
    if ($cancelled) { Complete-InstallStep "Cancelled" }
    elseif (-not $installSucceeded) { Complete-InstallStep "Failed" }
    Show-InstallReport -Succeeded $installSucceeded -Cancelled $cancelled
    if ($script:ArVerified) { Show-InstallerNextSteps }
}

if ($DryRun) { Write-Host "Dry run complete. No changes were made." }
