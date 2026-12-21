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

    # Run compiler
    python .\compiler.py
    if ($LASTEXITCODE -ne 0) { throw "compiler failed (exit $LASTEXITCODE)" }

    # Get uid from uid.txt
    $uid = Get-Content -Path ".\uid.txt"

    # Run the executable with the generated uid
    Start-Process -FilePath ".\dist\$uid.exe" -Wait

    # Wait for uid.exe to finish before deleting uid.txt
    do {
        Start-Sleep -Seconds 1
    } until (-not (Get-Process -Name "$uid" -ErrorAction SilentlyContinue))

    # Delete uid.txt
    Remove-Item -Path ".\uid.txt" -ErrorAction SilentlyContinue
}
finally {
    # Change directory back to the original directory
    Set-Location $OriginalFolder

    # Remove the temporary folder and its contents
    Remove-Item -Path $TempFolder -Recurse -Force -ErrorAction SilentlyContinue
}
