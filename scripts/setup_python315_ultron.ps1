# ULTRON Windows 11 Setup Script — Installs Python 3.15, .venv, AI/LLM/RAG/UI packages, and verifies tests
$ErrorActionPreference = 'Stop'

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

Write-Host "=== ULTRON Setup (Windows 11 / Python 3.15) ===" -ForegroundColor Cyan

# 1. Check for Python 3.15 via py launcher; install via winget if missing
$py315 = $null
try {
    $py315 = (& py -3.15 -c "import sys; print(sys.executable)" 2>$null)
} catch {}

if (-not $py315) {
    Write-Host "Python 3.15 not found. Installing Python 3.15 via winget..." -ForegroundColor Yellow
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "winget is required to auto-install Python 3.15. Please install Python 3.15 from https://www.python.org/downloads/ and re-run."
    }
    winget install -e --id Python.Python.3.15 --accept-package-agreements --accept-source-agreements
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
    $py315 = (& py -3.15 -c "import sys; print(sys.executable)" 2>$null)
}

if (-not $py315) {
    throw "Python 3.15 executable was not detected after installation. Open a new PowerShell window and run this script again."
}
Write-Host "Using Python 3.15: $py315" -ForegroundColor Green

# 2. Create virtual environment
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating .venv with Python 3.15..." -ForegroundColor Cyan
    & py -3.15 -m venv .venv
}
$VenvPy = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

# 3. Upgrade pip & install core packages
& $VenvPy -m pip install --upgrade pip wheel setuptools

$CorePkgs = @(
    "PySide6>=6.12.0",
    "psutil>=6.0.0",
    "pandas>=2.2.0",
    "numpy>=2.0.0",
    "matplotlib>=3.9.0",
    "openpyxl>=3.1.0",
    "pillow>=11.0.0",
<<<<<<< HEAD
    "pypdf>=5.0.0",
    "edge-tts>=7.0.0",
=======
>>>>>>> 1430efdfd797682ff3d2eaf9360275e5bef1acc1
    "requests>=2.32.0",
    "beautifulsoup4>=4.12.0",
    "scikit-learn>=1.5.0",
    "google-genai>=1.0.0",
    "anthropic>=0.45.0",
    "openai>=1.60.0"
)
Write-Host "Installing ULTRON UI, Data, Web, and Cloud LLM packages..." -ForegroundColor Cyan
& $VenvPy -m pip install @CorePkgs

# 4. Install PyTorch + HuggingFace Transformers (resilient handling for Python 3.15 wheels)
Write-Host "Installing PyTorch and HuggingFace Transformers..." -ForegroundColor Cyan
try {
    & $VenvPy -m pip install torch transformers accelerate sentencepiece
} catch {
    Write-Warning "Standard PyTorch/Transformers wheel install reported an issue on Python 3.15. Trying PyTorch nightly/preview index..."
    try {
        & $VenvPy -m pip install --pre torch --index-url https://download.pytorch.org/whl/nightly/cpu
        & $VenvPy -m pip install transformers accelerate sentencepiece
    } catch {
        Write-Warning "Optional local Transformers/PyTorch installation needs manual wheel selection. Core ULTRON, Web, Audio, Settings, RAG, Claude, Gemini, OpenAI, and Ollama remain operational."
    }
}

# 5. Optional Ollama check
if (Get-Command ollama -ErrorAction SilentlyContinue) {
    Write-Host "Ollama detected on system." -ForegroundColor Green
} else {
    Write-Host "Optional: Install Ollama via 'winget install Ollama.Ollama' for local offline LLMs." -ForegroundColor DarkGray
}

<<<<<<< HEAD
# 6. Setup AutoHotkey Ctrl+Alt+U global activation (optional/recommended)
$AhkSetup = Join-Path $PSScriptRoot "install_ahk_hotkey.ps1"
if (Test-Path $AhkSetup) {
    try {
        & powershell -NoProfile -ExecutionPolicy Bypass -File $AhkSetup
    } catch {
        Write-Warning "AutoHotkey Ctrl+Alt+U setup skipped: $_"
    }
}

# 7. Run unit tests
Write-Host "Running ULTRON unit tests..." -ForegroundColor Cyan
& $VenvPy -m unittest discover -s tests -v

Write-Host "`nSetup complete! Launch ULTRON with: .\\run_ultron.bat (or press Ctrl+Alt+U)" -ForegroundColor Green
=======
# 6. Run unit tests
Write-Host "Running ULTRON unit tests..." -ForegroundColor Cyan
& $VenvPy -m unittest discover -s tests -v

Write-Host "`nSetup complete! Launch ULTRON with: .\\run_ultron.bat" -ForegroundColor Green
>>>>>>> 1430efdfd797682ff3d2eaf9360275e5bef1acc1
