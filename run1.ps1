# Set error action preference to stop on errors
$ErrorActionPreference = "Stop"

# Define the GitHub repository URL and the branch or release tag
$GitHubRepoURL = "https://github.com/natanrauber/klebertibiabot"
$BranchOrTag = "master" # or whatever branch or tag you want to download

# Define the temporary folder path
if ([string]::IsNullOrWhiteSpace($env:TEMP)) {
    throw "TEMP environment variable is not set; cannot choose a safe temporary folder."
}
$TempRoot = $env:TEMP.TrimEnd('\')
$TempFolder = Join-Path $TempRoot "kleber"

# Safety check before any recursive delete below: only ever remove the
# exact "$env:TEMP\kleber" folder, never anything else.
if ((Split-Path $TempFolder -Leaf) -ne "kleber" -or (Split-Path $TempFolder -Parent) -ne $TempRoot) {
    throw "Refusing to remove unexpected temporary folder path: $TempFolder"
}

# If the current directory is inside a leftover folder, step out of it
# first so the folder can actually be removed.
$CurrentPath = (Get-Location).Path
if ($CurrentPath -eq $TempFolder -or $CurrentPath.StartsWith($TempFolder + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
    Set-Location $TempRoot
}

# Remove a leftover temporary folder from a previous run before cloning.
# Cloning into an existing non-empty folder fails, and a failed native
# git command does not stop the script, so without this the script would
# silently run whatever stale code was left behind.
if (Test-Path $TempFolder) {
    Remove-Item -Path $TempFolder -Recurse -Force
}

# Download the contents of the GitHub repository to the temporary folder
git clone --single-branch --branch $BranchOrTag $GitHubRepoURL $TempFolder
if ($LASTEXITCODE -ne 0) {
    throw "git clone of $BranchOrTag failed with exit code $LASTEXITCODE; not running any code."
}

# Change directory to the temporary folder
Set-Location $TempFolder

# Run update pip
python -m pip install --upgrade pip

# Run install dependencies
python -m pip install -r .\requirements.txt

# Run program
python .\runner.py

# Get uid from uid.txt
$uid = Get-Content -Path ".\uid.txt"

# Wait for uid.exe to finish before deleting uid.txt
do {
Start-Sleep -Seconds 1
} until (-not (Get-Process -Name "$uid" -ErrorAction SilentlyContinue))

# Delete uid.txt
Remove-Item -Path ".\uid.txt" -ErrorAction SilentlyContinue

# Change directory back to the original directory
Set-Location ..

# Remove the temporary folder and its contents
Remove-Item -Path $TempFolder -Recurse -Force
