# Set error action preference to stop on errors
$ErrorActionPreference = "Stop"

# Define the GitHub repository URL and the branch or release tag
$GitHubRepoURL = "https://github.com/natanrauber/klebertibiabot"
$BranchOrTag = "master" # or whatever branch or tag you want to download

# Define the temporary folder path
$TempFolder = "$env:TEMP\kleber"
$OriginalFolder = Get-Location

# Remove leftover clone from a previous crashed/interrupted run,
# otherwise git clone fails: destination already exists and is not empty
if (Test-Path $TempFolder) {
    Remove-Item -Path $TempFolder -Recurse -Force
}

try {
    # Download the contents of the GitHub repository to the temporary folder
    git clone --single-branch --branch $BranchOrTag $GitHubRepoURL $TempFolder
    if ($LASTEXITCODE -ne 0) { throw "git clone failed (exit $LASTEXITCODE)" }

    # Change directory to the temporary folder
    Set-Location $TempFolder

    # Run update pip
    python -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed (exit $LASTEXITCODE)" }

    # Run install dependencies
    python -m pip install -r .\requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "pip install failed (exit $LASTEXITCODE)" }

    # Run program
    python .\runner.py

    # main.py relaunches itself elevated when not admin, so runner.py can
    # return while the bot is still starting: wait for uid.txt, then wait
    # for the bot window (titled with the uid) to close before cleanup
    for ($i = 0; $i -lt 30 -and -not (Test-Path ".\uid.txt"); $i++) {
        Start-Sleep -Seconds 1
    }
    if (Test-Path ".\uid.txt") {
        # The watchdog parent (watchdog.alive holds its pid) relaunches
        # the bot after a crash, with a NEW uid/window title: keep
        # waiting while it lives, or cleanup would delete the clone
        # from under it during the restart gap
        do {
            Start-Sleep -Seconds 1
            $uid = Get-Content -Path ".\uid.txt" -ErrorAction SilentlyContinue
            $watchdogAlive = $false
            if (Test-Path ".\watchdog.alive") {
                $watchdogPid = Get-Content -Path ".\watchdog.alive" -ErrorAction SilentlyContinue
                if ($watchdogPid -and (Get-Process -Id $watchdogPid -ErrorAction SilentlyContinue)) {
                    $watchdogAlive = $true
                }
            }
        } until (-not $watchdogAlive -and -not (Get-Process | Where-Object { $_.MainWindowTitle -eq $uid }))
        Remove-Item -Path ".\uid.txt" -ErrorAction SilentlyContinue
    }
}
finally {
    # Change directory back to the original directory
    Set-Location $OriginalFolder

    # Remove the temporary folder and its contents
    Remove-Item -Path $TempFolder -Recurse -Force -ErrorAction SilentlyContinue
}
