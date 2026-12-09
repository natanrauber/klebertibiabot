# Run the KleberTibiaBot benchmark (benchmark.py).
# This script clones the benchmark branch to a temporary folder, installs
# dependencies, runs benchmark.py and deletes the temporary folder afterwards.
# It mirrors run1.ps1, so it works the same way: no local clone needed.
# The Tibia client must be open and logged in on the selected server,
# otherwise the locates find nothing and the timings are only the
# screenshot-plus-match cost. See benchmark.md for details.
#
# Run it from anywhere (defaults: Tibia.com, 10 iterations, monitor 0):
#   (irm https://raw.githubusercontent.com/natanrauber/klebertibiabot/feature/benchmark-play-mode/benchmark.ps1) | iex
#
# Run it on Pagodera instead (replace the default server before running):
#   (irm https://raw.githubusercontent.com/natanrauber/klebertibiabot/feature/benchmark-play-mode/benchmark.ps1) -replace '"Tibia.com"','"Pagodera"' | iex
#
# Run the playable decision-loop benchmark instead (bot plays for 60s).
# Note: use .Replace() (literal text), not -replace, because -replace treats
# $ as a regex anchor and would never match '$Play = $false':
#   (irm https://raw.githubusercontent.com/natanrauber/klebertibiabot/feature/benchmark-play-mode/benchmark.ps1).Replace('"Tibia.com"','"Pagodera"').Replace('$Play = $false','$Play = $true') | iex
#
# Or save it, edit the settings below, and run it as a file:
#   .\benchmark.ps1

# Set error action preference to stop on errors
$ErrorActionPreference = "Stop"

# --- Settings ---
# Edit these values to change the run. When using iex, override the server
# with -replace (see the Pagodera one-liner above).
$BranchOrTag = "feature/benchmark-play-mode"
$Server = "Tibia.com"
$Iterations = 10
$Monitor = 0
$Output = ""
# Playable mode (issue #22): when $true, the bot actually plays for
# $Duration seconds and the decision-loop state checks are timed instead
# of the image-locator operations. The bot WILL attack/loot/walk/heal.
$Play = $false
$Duration = 60

if ($Server -ne "Tibia.com" -and $Server -ne "Pagodera") {
    throw "Server must be 'Tibia.com' or 'Pagodera' (got '$Server')."
}

# Remember where the script was started from, so an output file can be
# copied there before the temporary folder is deleted
$OriginalLocation = Get-Location

# Define the GitHub repository URL
$GitHubRepoURL = "https://github.com/natanrauber/klebertibiabot"

# Define the temporary folder path
$TempFolder = "$env:TEMP\kleber-bench"

# Remove the temporary folder if it already exists
if (Test-Path $TempFolder) {
    Remove-Item -Path $TempFolder -Recurse -Force
}

# Download the contents of the GitHub repository to the temporary folder
git clone --single-branch --branch $BranchOrTag $GitHubRepoURL $TempFolder

# Change directory to the temporary folder
Set-Location $TempFolder

# Run update pip
python -m pip install --upgrade pip

# Run install dependencies
python -m pip install -r .\requirements.txt

# Build the benchmark arguments
$BenchmarkArgs = @(
    ".\benchmark.py",
    "--iterations", $Iterations,
    "--server", $Server,
    "--monitor", $Monitor
)
if ($Play) {
    $BenchmarkArgs += @("--play", "--duration", $Duration)
}
if ($Output -ne "") {
    $BenchmarkArgs += @("--output", $Output)
}

# Run the benchmark
python @BenchmarkArgs

# If an output file was requested, copy it to the directory the script was
# started from before the temporary folder is deleted
if ($Output -ne "") {
    Copy-Item -Path (Join-Path $TempFolder $Output) -Destination (Join-Path $OriginalLocation.Path $Output) -Force
}

# Change directory back to the original directory
Set-Location $OriginalLocation.Path

# Remove the temporary folder and its contents
Remove-Item -Path $TempFolder -Recurse -Force
