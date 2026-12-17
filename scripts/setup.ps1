<#
.SYNOPSIS
    Standalone Windows environment setup script for ShopMonitor.

.DESCRIPTION
    Bootstraps a fresh Windows machine (or an existing ShopMonitor checkout):
      1. Installs Git via winget if missing.
      2. Clones the public ShopMonitor repository if run outside an existing checkout.
      3. Installs Node.js LTS via winget if missing.
      4. Downloads uv locally into .tools\uv\ (or falls back to winget / Python pip)
         and installs a project-local Python copy into .tools\python\ so .venv
         does not rely on any global system Python.
      5. Syncs Python dependencies (.venv), builds the frontend, runs DB migrations,
         and generates the taskbar-pinnable ShopMonitor.lnk shortcut.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
    powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -RepoUrl "https://github.com/<user>/ShopMonitor.git" -CreateDesktopShortcut
#>
[CmdletBinding()]
param(
    [string]$RepoUrl = "",
    [string]$Branch = "",
    [string]$InstallDir = "",
    [switch]$CreateDesktopShortcut,
    [switch]$CreateStartMenuShortcut,
    [switch]$SkipFrontendBuild,
    [switch]$LaunchAfterSetup
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# ==============================================================================
# Configuration & Direct Download URLs (visible constants — update before release)
# ==============================================================================
$DEFAULT_REPO_URL      = "https://github.com/Neketek/ShopMonitor.git"
$DEFAULT_REPO_BRANCH   = "main"
$PYTHON_VERSION        = "3.12.10"

# Direct official uv release archives (used to keep uv self-contained in .tools\uv\)
$UV_DOWNLOAD_URL_X64   = "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip"
$UV_DOWNLOAD_URL_ARM64 = "https://github.com/astral-sh/uv/releases/latest/download/uv-aarch64-pc-windows-msvc.zip"

# Windows Package Manager (winget) IDs
$WINGET_GIT_ID         = "Git.Git"
$WINGET_NODE_ID        = "OpenJS.NodeJS.LTS"
$WINGET_UV_ID          = "astral-sh.uv"
$WINGET_PYTHON_ID      = "Python.Python.3.12"
# ==============================================================================

$explicitInstallDir = $PSBoundParameters.ContainsKey("InstallDir") -and (-not [string]::IsNullOrWhiteSpace($InstallDir))
$explicitRepoUrl    = $PSBoundParameters.ContainsKey("RepoUrl") -and (-not [string]::IsNullOrWhiteSpace($RepoUrl))
$explicitBranch     = $PSBoundParameters.ContainsKey("Branch") -and (-not [string]::IsNullOrWhiteSpace($Branch))

if ([string]::IsNullOrWhiteSpace($RepoUrl)) {
    if ($env:SHOPMONITOR_REPO_URL) {
        $RepoUrl = $env:SHOPMONITOR_REPO_URL.Trim()
    } else {
        $RepoUrl = $DEFAULT_REPO_URL
    }
}
if ([string]::IsNullOrWhiteSpace($Branch)) {
    $Branch = $DEFAULT_REPO_BRANCH
}

# Ensure TLS 1.2 for Invoke-WebRequest on Windows PowerShell 5.1
try {
    [Net.ServicePointManager]::SecurityProtocol = `
        [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
} catch {
    # Ignore on newer .NET runtimes where TLS is OS-managed
}

function Write-Step([string]$Message) {
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-Info([string]$Message) {
    Write-Host "    $Message" -ForegroundColor Gray
}

function Write-Warn([string]$Message) {
    Write-Host "    [WARN] $Message" -ForegroundColor Yellow
}

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @()
    )
    # Prevent PowerShell 5.1 ISE / 2>&1 redirection from turning normal native stderr progress into terminating errors
    # and force UTF-8 stdio so piped Python/Node children never crash on non-ASCII paths (e.g. Ukrainian Desktop) or Vite glyphs.
    $prevEap = $ErrorActionPreference
    $prevPyUtf8 = $env:PYTHONUTF8
    $prevPyIoEnc = $env:PYTHONIOENCODING
    $ErrorActionPreference = "Continue"
    $env:PYTHONUTF8 = "1"
    $env:PYTHONIOENCODING = "utf-8"
    try {
        & $FilePath @Arguments | Out-Host
        return [int]$LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
        if ($null -eq $prevPyUtf8) { Remove-Item Env:PYTHONUTF8 -ErrorAction SilentlyContinue } else { $env:PYTHONUTF8 = $prevPyUtf8 }
        if ($null -eq $prevPyIoEnc) { Remove-Item Env:PYTHONIOENCODING -ErrorAction SilentlyContinue } else { $env:PYTHONIOENCODING = $prevPyIoEnc }
    }
}

function Invoke-GitCapture {
    param([string[]]$Arguments = @())
    # PowerShell 5.1 turns redirected native stderr (2>$null) into terminating errors when $ErrorActionPreference = "Stop"
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = & git @Arguments 2>$null
        return [pscustomobject]@{
            ExitCode = [int]$LASTEXITCODE
            Output   = if ($null -eq $output) { "" } else { (@($output) -join "`n").Trim() }
        }
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

function Refresh-SessionPath {
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $currentPath = $env:Path
    $seen = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
    $merged = New-Object 'System.Collections.Generic.List[string]'
    foreach ($source in @($machinePath, $userPath, $currentPath)) {
        if ([string]::IsNullOrWhiteSpace($source)) { continue }
        foreach ($entry in ($source -split ";")) {
            $trimmed = $entry.Trim()
            if ($trimmed -and $seen.Add($trimmed)) {
                $merged.Add($trimmed)
            }
        }
    }
    $env:Path = ($merged -join ";")
}

function Test-CommandExists([string]$Name) {
    return $null -ne (Get-Command $Name -ErrorAction SilentlyContinue)
}

function Get-NpmCommand {
    # Always prefer npm.cmd over npm.ps1 to avoid PS 5.1 StrictMode crashes inside Node's npm.ps1 wrapper
    $cmd = Get-Command "npm.cmd" -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) {
        return $cmd.Source
    }
    $fallback = "C:\Program Files\nodejs\npm.cmd"
    if (Test-Path -LiteralPath $fallback) {
        return $fallback
    }
    $anyNpm = Get-Command "npm" -ErrorAction SilentlyContinue
    if ($anyNpm -and $anyNpm.Source) {
        return $anyNpm.Source
    }
    return $null
}

function Install-WingetPackage([string]$PackageId, [string]$DisplayName) {
    if (-not (Test-CommandExists "winget")) {
        throw "winget is not available on this system. Please install $DisplayName manually and re-run setup.ps1."
    }
    Write-Info "Installing $DisplayName via winget ($PackageId)..."
    $code = Invoke-Native -FilePath "winget" -Arguments @(
        "install", "--id", $PackageId, "-e", "--source", "winget",
        "--accept-package-agreements", "--accept-source-agreements"
    )
    # 0 = installed; -1978335189 (0x8A15002B) = already installed / no upgrade; -1978335135 (0x8A150061) = already installed
    if ($code -ne 0 -and $code -ne -1978335189 -and $code -ne -1978335135) {
        throw "winget failed to install $DisplayName ($PackageId) with exit code $code."
    }
    Refresh-SessionPath
}

function Test-IsShopMonitorRoot([string]$DirPath) {
    if ([string]::IsNullOrWhiteSpace($DirPath)) {
        return $false
    }
    $pyproject = Join-Path $DirPath "pyproject.toml"
    if (-not (Test-Path -LiteralPath $pyproject)) {
        return $false
    }
    $content = Get-Content -LiteralPath $pyproject -Raw -ErrorAction SilentlyContinue
    return ($content -match 'name\s*=\s*"shopmonitor"')
}

function Get-UvDownloadUrl {
    $arch = $env:PROCESSOR_ARCHITECTURE
    if ($arch -eq "ARM64") {
        return $UV_DOWNLOAD_URL_ARM64
    }
    return $UV_DOWNLOAD_URL_X64
}

function Download-LocalUv([string]$LocalUvDir) {
    $uvExe = Join-Path $LocalUvDir "uv.exe"
    if (Test-Path -LiteralPath $uvExe) {
        Write-Info "Using existing local uv: $uvExe"
        return $uvExe
    }

    New-Item -ItemType Directory -Path $LocalUvDir -Force | Out-Null
    $url = Get-UvDownloadUrl
    $zipPath = Join-Path $LocalUvDir "uv-download.zip"
    Write-Info "Downloading uv from $url ..."
    $prevProgress = $ProgressPreference
    $ProgressPreference = "SilentlyContinue"
    try {
        Invoke-WebRequest -Uri $url -OutFile $zipPath -UseBasicParsing
    } finally {
        $ProgressPreference = $prevProgress
    }

    $extractDir = Join-Path $LocalUvDir "_extract"
    if (Test-Path -LiteralPath $extractDir) {
        Remove-Item -LiteralPath $extractDir -Recurse -Force
    }
    Expand-Archive -LiteralPath $zipPath -DestinationPath $extractDir -Force

    $foundUv = Get-ChildItem -LiteralPath $extractDir -Filter "uv.exe" -Recurse | Select-Object -First 1
    if ($null -eq $foundUv) {
        throw "Downloaded uv archive did not contain uv.exe."
    }
    $uvTmp = "$uvExe.tmp"
    Copy-Item -LiteralPath $foundUv.FullName -Destination $uvTmp -Force
    Move-Item -LiteralPath $uvTmp -Destination $uvExe -Force

    $foundUvx = Get-ChildItem -LiteralPath $extractDir -Filter "uvx.exe" -Recurse | Select-Object -First 1
    if ($null -ne $foundUvx) {
        $uvxDest = Join-Path $LocalUvDir "uvx.exe"
        $uvxTmp = "$uvxDest.tmp"
        Copy-Item -LiteralPath $foundUvx.FullName -Destination $uvxTmp -Force
        Move-Item -LiteralPath $uvxTmp -Destination $uvxDest -Force
    }

    Remove-Item -LiteralPath $extractDir -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $zipPath -Force -ErrorAction SilentlyContinue
    Write-Info "Installed local uv to $uvExe"
    return $uvExe
}

function Test-ValidPython312([string]$ExePath) {
    if ([string]::IsNullOrWhiteSpace($ExePath)) { return $false }
    if ($ExePath -like "*\Microsoft\WindowsApps\*") { return $false }
    if (-not (Test-Path -LiteralPath $ExePath)) { return $false }
    try {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $ver = & $ExePath -c "import sys; print(1 if sys.version_info >= (3, 12) else 0)" 2>$null
            $ok = ($LASTEXITCODE -eq 0) -and ((@($ver) -join "").Trim() -eq "1")
            return $ok
        } finally {
            $ErrorActionPreference = $prevEap
        }
    } catch {
        return $false
    }
}

function Find-Python312Executable {
    $candidates = @()
    if (Test-CommandExists "py") {
        try {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            try {
                $pyOut = & py -3.12 -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $pyOut) {
                    $firstLine = (@($pyOut) | Select-Object -First 1)
                    if ($firstLine) {
                        $candidates += $firstLine.ToString().Trim()
                    }
                }
            } finally {
                $ErrorActionPreference = $prevEap
            }
        } catch {}
    }
    foreach ($known in @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
        "C:\Program Files\Python312\python.exe"
    )) {
        if (Test-Path -LiteralPath $known) {
            $candidates += $known
        }
    }
    if (Test-CommandExists "python") {
        $cmd = Get-Command "python" -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source) {
            $candidates += $cmd.Source
        }
    }
    foreach ($cand in $candidates) {
        if (Test-ValidPython312 $cand) {
            return $cand
        }
    }
    return $null
}

# ==============================================================================
# Step 1: Ensure Git is installed
# ==============================================================================
Write-Step "Checking Git..."
if (-not (Test-CommandExists "git")) {
    $gitBin = "C:\Program Files\Git\cmd"
    if (Test-Path -LiteralPath (Join-Path $gitBin "git.exe")) {
        $env:Path = "$gitBin;$env:Path"
    }
}
if (-not (Test-CommandExists "git")) {
    Install-WingetPackage -PackageId $WINGET_GIT_ID -DisplayName "Git"
    if (-not (Test-CommandExists "git")) {
        $gitBin = "C:\Program Files\Git\cmd"
        if (Test-Path -LiteralPath (Join-Path $gitBin "git.exe")) {
            $env:Path = "$gitBin;$env:Path"
        }
    }
}
if (-not (Test-CommandExists "git")) {
    throw "Git is still not available in PATH. Restart your terminal and re-run setup.ps1."
}
Write-Info (& git --version)

# ==============================================================================
# Step 2: Locate or clone ShopMonitor repository
# ==============================================================================
Write-Step "Locating ShopMonitor project directory..."
$projectRoot = $null

$scriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$parentOfScript = Split-Path -Parent $scriptDir

$usedExistingCheckout = $false
if (-not $explicitInstallDir -and (Test-IsShopMonitorRoot $parentOfScript)) {
    $projectRoot = $parentOfScript
    $usedExistingCheckout = $true
    Write-Info "Detected existing checkout at $projectRoot"
} elseif (-not $explicitInstallDir -and (Test-IsShopMonitorRoot (Get-Location).Path)) {
    $projectRoot = (Get-Location).Path
    $usedExistingCheckout = $true
    Write-Info "Detected existing checkout at $projectRoot"
} else {
    if ($RepoUrl -like "*YOUR_USERNAME*") {
        throw "Repository URL is still set to the placeholder ($DEFAULT_REPO_URL). Pass -RepoUrl <your-public-repo-url> or update `$DEFAULT_REPO_URL at the top of scripts/setup.ps1."
    }
    if ([string]::IsNullOrWhiteSpace($InstallDir)) {
        $InstallDir = Join-Path (Get-Location).Path "ShopMonitor"
    }
    if (Test-IsShopMonitorRoot $InstallDir) {
        $projectRoot = (Resolve-Path -LiteralPath $InstallDir).Path
        $usedExistingCheckout = $true
        Write-Info "Using existing checkout at $projectRoot"
    } else {
        Write-Info "Cloning $RepoUrl (branch: $Branch) into $InstallDir ..."
        $cloneCode = Invoke-Native -FilePath "git" -Arguments @("clone", "--branch", $Branch, $RepoUrl, $InstallDir)
        if ($cloneCode -ne 0) {
            throw "git clone failed with exit code $cloneCode."
        }
        $projectRoot = (Resolve-Path -LiteralPath $InstallDir).Path
    }
}

$origLocation = (Get-Location).Path
$savedUvEnv = @{}
foreach ($uvVar in @("UV_MANAGED_PYTHON", "UV_NO_MANAGED_PYTHON", "UV_PYTHON_INSTALL_DIR", "UV_PYTHON_PREFERENCE", "UV_PYTHON_DOWNLOADS", "UV_CACHE_DIR")) {
    $savedUvEnv[$uvVar] = [Environment]::GetEnvironmentVariable($uvVar, "Process")
}

try {
Set-Location -LiteralPath $projectRoot

if ($usedExistingCheckout) {
    if ($explicitRepoUrl) {
        $originRes = Invoke-GitCapture -Arguments @("remote", "get-url", "origin")
        if ($originRes.ExitCode -eq 0 -and $originRes.Output -and ($originRes.Output -ne $RepoUrl)) {
            Write-Warn "Existing checkout remote 'origin' ($($originRes.Output)) differs from -RepoUrl ($RepoUrl). Pass -InstallDir to clone separately or update origin manually."
        }
    }
    if ($explicitBranch) {
        $branchRes = Invoke-GitCapture -Arguments @("rev-parse", "--abbrev-ref", "HEAD")
        if ($branchRes.ExitCode -eq 0 -and $branchRes.Output -and ($branchRes.Output -ne $Branch)) {
            $dirtyRes = Invoke-GitCapture -Arguments @("status", "--porcelain", "--untracked-files=no")
            if ($dirtyRes.Output) {
                throw "Cannot switch existing checkout to branch '$Branch': uncommitted changes present."
            }
            Write-Info "Switching existing checkout to branch '$Branch'..."
            $swCode = Invoke-Native -FilePath "git" -Arguments @("checkout", $Branch)
            if ($swCode -ne 0) {
                throw "git checkout $Branch failed with exit code $swCode."
            }
        }
    }
}

# ==============================================================================
# Step 3: Ensure Node.js & npm are installed
# ==============================================================================
$npmCmd = $null
if (-not $SkipFrontendBuild) {
    Write-Step "Checking Node.js and npm..."
    if (-not (Test-CommandExists "node") -or $null -eq (Get-NpmCommand)) {
        $nodeBin = "C:\Program Files\nodejs"
        if (Test-Path -LiteralPath (Join-Path $nodeBin "node.exe")) {
            $env:Path = "$nodeBin;$env:Path"
        }
    }
    if (-not (Test-CommandExists "node") -or $null -eq (Get-NpmCommand)) {
        Install-WingetPackage -PackageId $WINGET_NODE_ID -DisplayName "Node.js LTS"
        $nodeBin = "C:\Program Files\nodejs"
        if (Test-Path -LiteralPath (Join-Path $nodeBin "node.exe")) {
            $env:Path = "$nodeBin;$env:Path"
        }
    }
    $npmCmd = Get-NpmCommand
    if (-not (Test-CommandExists "node") -or $null -eq $npmCmd) {
        throw "Node.js / npm is still not available in PATH. Restart your terminal and re-run setup.ps1."
    }
    $nodeVer = & node --version
    $npmVer = & $npmCmd --version
    Write-Info "Node.js $nodeVer, npm $npmVer"
}

# ==============================================================================
# Step 4: Set up local uv + local managed Python (no reliance on global Python)
# ==============================================================================
Write-Step "Setting up local uv and project-local Python $PYTHON_VERSION..."
$toolsDir       = Join-Path $projectRoot ".tools"
$localUvDir     = Join-Path $toolsDir "uv"
$localPythonDir = Join-Path $toolsDir "python"
$localCacheDir  = Join-Path $toolsDir "uv-cache"

New-Item -ItemType Directory -Path $localPythonDir -Force | Out-Null
New-Item -ItemType Directory -Path $localCacheDir -Force | Out-Null

# Force uv to keep and prefer its managed Python copy inside .tools\python\
# Clear UV_MANAGED_PYTHON / UV_NO_MANAGED_PYTHON so they never conflict with UV_PYTHON_PREFERENCE
Remove-Item Env:UV_MANAGED_PYTHON -ErrorAction SilentlyContinue
Remove-Item Env:UV_NO_MANAGED_PYTHON -ErrorAction SilentlyContinue
$env:UV_PYTHON_INSTALL_DIR = $localPythonDir
$env:UV_PYTHON_PREFERENCE  = "only-managed"
$env:UV_PYTHON_DOWNLOADS   = "automatic"
$env:UV_CACHE_DIR          = $localCacheDir

$uvCmd = $null
$fallbackPythonExe = $null

# 4a. Try direct download of local uv.exe
try {
    $uvCmd = Download-LocalUv -LocalUvDir $localUvDir
} catch {
    Write-Warn "Direct uv download failed: $($_.Exception.Message)"
}

# 4b. Fallback: install uv via winget if direct download failed
if (-not $uvCmd) {
    try {
        if (Test-CommandExists "uv") {
            $uvCmd = (Get-Command "uv").Source
        } elseif (Test-CommandExists "winget") {
            Install-WingetPackage -PackageId $WINGET_UV_ID -DisplayName "uv"
            if (Test-CommandExists "uv") {
                $uvCmd = (Get-Command "uv").Source
            }
        }
    } catch {
        Write-Warn "winget uv setup failed: $($_.Exception.Message)"
    }
}

# 4c. Try installing project-local managed Python copy via uv
$localPythonReady = $false
if ($uvCmd) {
    Write-Info "Installing local uv-managed Python $PYTHON_VERSION into $localPythonDir ..."
    $pyCode = Invoke-Native -FilePath $uvCmd -Arguments @(
        "python", "install", $PYTHON_VERSION, "--install-dir", $localPythonDir, "--no-bin", "--no-registry"
    )
    if ($pyCode -eq 0) {
        $localPythonReady = $true
        Write-Info "Local Python $PYTHON_VERSION is ready under $localPythonDir"
    } else {
        Write-Warn "uv could not download managed Python $PYTHON_VERSION directly (exit $pyCode)."
    }
}

# 4d. Final fallback: install Python 3.12 via winget, then install uv using it
if (-not $uvCmd -or -not $localPythonReady) {
    Write-Warn "Falling back to installing Python $PYTHON_VERSION via winget and installing uv via pip..."
    $pyExe = Find-Python312Executable
    if (-not $pyExe) {
        Install-WingetPackage -PackageId $WINGET_PYTHON_ID -DisplayName "Python 3.12"
        $pyExe = Find-Python312Executable
    }
    if (-not $pyExe) {
        throw "Failed to locate Python 3.12 after installation."
    }

    if (-not $uvCmd) {
        Write-Info "Installing uv with $pyExe -m pip install --upgrade uv ..."
        $pipCode = Invoke-Native -FilePath $pyExe -Arguments @("-m", "pip", "install", "--upgrade", "uv")
        if ($pipCode -ne 0) {
            throw "Failed to install uv via pip (exit $pipCode)."
        }
        $uvCandidates = @(
            (Join-Path (Split-Path -Parent $pyExe) "Scripts\uv.exe"),
            (Join-Path $env:APPDATA "Python\Python312\Scripts\uv.exe")
        )
        foreach ($cand in $uvCandidates) {
            if (Test-Path -LiteralPath $cand) {
                $uvCmd = $cand
                break
            }
        }
        if (-not $uvCmd -and (Test-CommandExists "uv")) {
            $uvCmd = (Get-Command "uv").Source
        }
        if (-not $uvCmd) {
            throw "uv installed via pip but uv.exe could not be found."
        }
    }

    # Retry local managed Python once uv is installed; if still unavailable, allow fallback Python
    $retryCode = Invoke-Native -FilePath $uvCmd -Arguments @(
        "python", "install", $PYTHON_VERSION, "--install-dir", $localPythonDir, "--no-bin", "--no-registry"
    )
    if ($retryCode -eq 0) {
        $localPythonReady = $true
        $env:UV_PYTHON_PREFERENCE = "only-managed"
    } else {
        Write-Warn "Proceeding with installed Python $pyExe for .venv creation."
        $env:UV_PYTHON_PREFERENCE = "managed"
        $fallbackPythonExe = $pyExe
    }
}

# ==============================================================================
# Step 5: Create .venv & sync Python dependencies
# ==============================================================================
Write-Step "Creating virtual environment (.venv) and syncing Python dependencies..."
$syncArgs = @("sync")
if ($fallbackPythonExe) {
    $syncArgs += @("--python", $fallbackPythonExe)
}
$syncCode = Invoke-Native -FilePath $uvCmd -Arguments $syncArgs
if ($syncCode -ne 0) {
    throw "uv sync failed with exit code $syncCode."
}

$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPython)) {
    throw "Expected virtual environment Python at $venvPython was not created."
}
Write-Info "Virtual environment ready: $venvPython"

# ==============================================================================
# Step 6: Install & build frontend bundle
# ==============================================================================
if (-not $SkipFrontendBuild) {
    Write-Step "Building frontend bundle..."
    $frontendDir = Join-Path $projectRoot "frontend"
    Push-Location -LiteralPath $frontendDir
    try {
        $niCode = Invoke-Native -FilePath $npmCmd -Arguments @("install")
        if ($niCode -ne 0) {
            throw "npm install failed with exit code $niCode."
        }
        $nbCode = Invoke-Native -FilePath $npmCmd -Arguments @("run", "build")
        if ($nbCode -ne 0) {
            throw "npm run build failed with exit code $nbCode."
        }
    } finally {
        Pop-Location
    }
}

# ==============================================================================
# Step 7: Initialize database & run Alembic migrations
# ==============================================================================
Write-Step "Applying database migrations..."
$migCode = Invoke-Native -FilePath $venvPython -Arguments @("-c", "from app.db import init_db; init_db()")
if ($migCode -ne 0) {
    throw "Database initialization / migration failed with exit code $migCode."
}

# ==============================================================================
# Step 8: Generate Windows taskbar shortcut
# ==============================================================================
Write-Step "Creating Windows shortcut (ShopMonitor.lnk)..."
$shortcutArgs = @((Join-Path $projectRoot "scripts\create_shortcut.py"))
if ($CreateDesktopShortcut) {
    $shortcutArgs += "--desktop"
}
if ($CreateStartMenuShortcut) {
    $shortcutArgs += "--start-menu"
}
$scCode = Invoke-Native -FilePath $venvPython -Arguments $shortcutArgs
if ($scCode -ne 0) {
    throw "Shortcut creation failed with exit code $scCode."
}

Write-Host ""
Write-Host "ShopMonitor setup complete!" -ForegroundColor Green
Write-Host "  - Launch GUI:  double-click ShopMonitor.lnk (right-click -> Pin to taskbar)"
Write-Host "  - CLI start:   $uvCmd run app"

if ($LaunchAfterSetup) {
    $pythonw = $null
    if (Test-Path -LiteralPath $localPythonDir) {
        $pyDirs = Get-ChildItem -LiteralPath $localPythonDir -Directory -ErrorAction SilentlyContinue | Sort-Object Name
        foreach ($dir in $pyDirs) {
            $cand = Join-Path $dir.FullName "pythonw.exe"
            if (Test-Path -LiteralPath $cand) {
                $pythonw = $cand
                break
            }
        }
    }
    if ($null -ne $pythonw) {
        Start-Process -FilePath $pythonw -ArgumentList "`"$(Join-Path $projectRoot 'scripts\launcher.py')`"" -WorkingDirectory $projectRoot
    } else {
        $venvPythonw = Join-Path $projectRoot ".venv\Scripts\pythonw.exe"
        Start-Process -FilePath $venvPythonw -ArgumentList "`"$(Join-Path $projectRoot 'scripts\launcher.py')`"" -WorkingDirectory $projectRoot
    }
}
} finally {
    if ($origLocation -and (Test-Path -LiteralPath $origLocation)) {
        Set-Location -LiteralPath $origLocation
    }
    foreach ($uvVar in $savedUvEnv.Keys) {
        $origVal = $savedUvEnv[$uvVar]
        if ($null -eq $origVal) {
            Remove-Item "Env:$uvVar" -ErrorAction SilentlyContinue
        } else {
            [Environment]::SetEnvironmentVariable($uvVar, $origVal, "Process")
        }
    }
}
