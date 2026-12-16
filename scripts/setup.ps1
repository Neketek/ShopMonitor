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

function Refresh-SessionPath {
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $combined = @($machinePath, $userPath) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
    $env:Path = ($combined -join ";")
}

function Test-CommandExists([string]$Name) {
    return $null -ne (Get-Command $Name -ErrorAction SilentlyContinue)
}

function Install-WingetPackage([string]$PackageId, [string]$DisplayName) {
    if (-not (Test-CommandExists "winget")) {
        throw "winget is not available on this system. Please install $DisplayName manually and re-run setup.ps1."
    }
    Write-Info "Installing $DisplayName via winget ($PackageId)..."
    & winget install --id $PackageId -e --source winget --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) {
        throw "winget failed to install $DisplayName ($PackageId) with exit code $LASTEXITCODE."
    }
    Refresh-SessionPath
}

function Test-IsShopMonitorRoot([string]$DirPath) {
    if ([string]::IsNullOrWhiteSpace($DirPath)) {
        return $false
    }
    $pyproject = Join-Path $DirPath "pyproject.toml"
    if (-not (Test-Path $pyproject)) {
        return $false
    }
    $content = Get-Content -Path $pyproject -Raw -ErrorAction SilentlyContinue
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
    if (Test-Path $uvExe) {
        Write-Info "Using existing local uv: $uvExe"
        return $uvExe
    }

    New-Item -ItemType Directory -Path $LocalUvDir -Force | Out-Null
    $url = Get-UvDownloadUrl
    $zipPath = Join-Path $LocalUvDir "uv-download.zip"
    Write-Info "Downloading uv from $url ..."
    Invoke-WebRequest -Uri $url -OutFile $zipPath -UseBasicParsing

    $extractDir = Join-Path $LocalUvDir "_extract"
    if (Test-Path $extractDir) {
        Remove-Item -Path $extractDir -Recurse -Force
    }
    Expand-Archive -Path $zipPath -DestinationPath $extractDir -Force

    $foundUv = Get-ChildItem -Path $extractDir -Filter "uv.exe" -Recurse | Select-Object -First 1
    if ($null -eq $foundUv) {
        throw "Downloaded uv archive did not contain uv.exe."
    }
    Copy-Item -Path $foundUv.FullName -Destination $uvExe -Force

    $foundUvx = Get-ChildItem -Path $extractDir -Filter "uvx.exe" -Recurse | Select-Object -First 1
    if ($null -ne $foundUvx) {
        Copy-Item -Path $foundUvx.FullName -Destination (Join-Path $LocalUvDir "uvx.exe") -Force
    }

    Remove-Item -Path $extractDir -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -Path $zipPath -Force -ErrorAction SilentlyContinue
    Write-Info "Installed local uv to $uvExe"
    return $uvExe
}

function Find-Python312Executable {
    $candidates = @()
    if (Test-CommandExists "py") {
        try {
            $pyPath = & py -3.12 -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $pyPath) {
                $candidates += $pyPath.Trim()
            }
        } catch {}
    }
    $localPrograms = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
    if (Test-Path $localPrograms) {
        $candidates += $localPrograms
    }
    if (Test-CommandExists "python") {
        $cmd = Get-Command "python" -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source) {
            $candidates += $cmd.Source
        }
    }
    foreach ($cand in $candidates) {
        if (Test-Path $cand) {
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
    Install-WingetPackage -PackageId $WINGET_GIT_ID -DisplayName "Git"
    if (-not (Test-CommandExists "git")) {
        $gitBin = "C:\Program Files\Git\cmd"
        if (Test-Path (Join-Path $gitBin "git.exe")) {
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

if (Test-IsShopMonitorRoot $parentOfScript) {
    $projectRoot = $parentOfScript
    Write-Info "Detected existing checkout at $projectRoot"
} elseif (Test-IsShopMonitorRoot (Get-Location).Path) {
    $projectRoot = (Get-Location).Path
    Write-Info "Detected existing checkout at $projectRoot"
} else {
    if ($RepoUrl -like "*YOUR_USERNAME*") {
        throw "Repository URL is still set to the placeholder ($DEFAULT_REPO_URL). Pass -RepoUrl <your-public-repo-url> or update `$DEFAULT_REPO_URL at the top of scripts/setup.ps1."
    }
    if ([string]::IsNullOrWhiteSpace($InstallDir)) {
        $InstallDir = Join-Path (Get-Location).Path "ShopMonitor"
    }
    if (Test-IsShopMonitorRoot $InstallDir) {
        $projectRoot = (Resolve-Path $InstallDir).Path
        Write-Info "Using existing checkout at $projectRoot"
    } else {
        Write-Info "Cloning $RepoUrl (branch: $Branch) into $InstallDir ..."
        & git clone --branch $Branch $RepoUrl $InstallDir
        if ($LASTEXITCODE -ne 0) {
            throw "git clone failed with exit code $LASTEXITCODE."
        }
        $projectRoot = (Resolve-Path $InstallDir).Path
    }
}

Set-Location $projectRoot

# ==============================================================================
# Step 3: Ensure Node.js & npm are installed
# ==============================================================================
if (-not $SkipFrontendBuild) {
    Write-Step "Checking Node.js and npm..."
    if (-not (Test-CommandExists "node") -or -not (Test-CommandExists "npm")) {
        Install-WingetPackage -PackageId $WINGET_NODE_ID -DisplayName "Node.js LTS"
        $nodeBin = "C:\Program Files\nodejs"
        if (Test-Path (Join-Path $nodeBin "node.exe")) {
            $env:Path = "$nodeBin;$env:Path"
        }
    }
    if (-not (Test-CommandExists "node") -or -not (Test-CommandExists "npm")) {
        throw "Node.js / npm is still not available in PATH. Restart your terminal and re-run setup.ps1."
    }
    Write-Info "Node.js $(& node --version), npm $(& npm --version)"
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
    & $uvCmd python install $PYTHON_VERSION --install-dir $localPythonDir --no-bin --no-registry
    if ($LASTEXITCODE -eq 0) {
        $localPythonReady = $true
        Write-Info "Local Python $PYTHON_VERSION is ready under $localPythonDir"
    } else {
        Write-Warn "uv could not download managed Python $PYTHON_VERSION directly (exit $LASTEXITCODE)."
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
        & $pyExe -m pip install --upgrade uv
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to install uv via pip."
        }
        $uvInScripts = Join-Path (Split-Path -Parent $pyExe) "Scripts\uv.exe"
        if (Test-Path $uvInScripts) {
            $uvCmd = $uvInScripts
        } elseif (Test-CommandExists "uv") {
            $uvCmd = (Get-Command "uv").Source
        } else {
            throw "uv installed via pip but uv.exe could not be found."
        }
    }

    # Retry local managed Python once uv is installed; if still unavailable, allow fallback Python
    & $uvCmd python install $PYTHON_VERSION --install-dir $localPythonDir --no-bin --no-registry
    if ($LASTEXITCODE -eq 0) {
        $localPythonReady = $true
        $env:UV_PYTHON_PREFERENCE = "only-managed"
    } else {
        Write-Warn "Proceeding with installed Python $pyExe for .venv creation."
        $env:UV_PYTHON_PREFERENCE = "managed"
    }
}

# ==============================================================================
# Step 5: Create .venv & sync Python dependencies
# ==============================================================================
Write-Step "Creating virtual environment (.venv) and syncing Python dependencies..."
& $uvCmd sync
if ($LASTEXITCODE -ne 0) {
    throw "uv sync failed with exit code $LASTEXITCODE."
}

$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    throw "Expected virtual environment Python at $venvPython was not created."
}
Write-Info "Virtual environment ready: $venvPython"

# ==============================================================================
# Step 6: Install & build frontend bundle
# ==============================================================================
if (-not $SkipFrontendBuild) {
    Write-Step "Building frontend bundle..."
    $frontendDir = Join-Path $projectRoot "frontend"
    Push-Location $frontendDir
    try {
        & npm install
        if ($LASTEXITCODE -ne 0) {
            throw "npm install failed with exit code $LASTEXITCODE."
        }
        & npm run build
        if ($LASTEXITCODE -ne 0) {
            throw "npm run build failed with exit code $LASTEXITCODE."
        }
    } finally {
        Pop-Location
    }
}

# ==============================================================================
# Step 7: Initialize database & run Alembic migrations
# ==============================================================================
Write-Step "Applying database migrations..."
& $venvPython -c "from app.db import init_db; init_db()"
if ($LASTEXITCODE -ne 0) {
    throw "Database initialization / migration failed with exit code $LASTEXITCODE."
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
& $venvPython @shortcutArgs
if ($LASTEXITCODE -ne 0) {
    throw "Shortcut creation failed with exit code $LASTEXITCODE."
}

Write-Host ""
Write-Host "ShopMonitor setup complete!" -ForegroundColor Green
Write-Host "  - Launch GUI:  double-click ShopMonitor.lnk (right-click -> Pin to taskbar)"
Write-Host "  - CLI start:   $uvCmd run app"

if ($LaunchAfterSetup) {
    $pythonw = Get-ChildItem -Path (Join-Path $localPythonDir "*\pythonw.exe") -File -ErrorAction SilentlyContinue |
        Sort-Object FullName |
        Select-Object -First 1
    if ($null -ne $pythonw) {
        Start-Process -FilePath $pythonw.FullName -ArgumentList "`"$(Join-Path $projectRoot 'scripts\launcher.py')`"" -WorkingDirectory $projectRoot
    } else {
        $venvPythonw = Join-Path $projectRoot ".venv\Scripts\pythonw.exe"
        Start-Process -FilePath $venvPythonw -ArgumentList "`"$(Join-Path $projectRoot 'scripts\launcher.py')`"" -WorkingDirectory $projectRoot
    }
}
