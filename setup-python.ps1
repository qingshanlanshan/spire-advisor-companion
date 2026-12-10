# Gives SpireAdvisor Companion its own Python environment, in %USERPROFILE%\.spire-advisor-companion\venv.
# Not needed to run it: without one, the companion uses SpireAdvisor's own Python. Make one to run the model on
# an NVIDIA graphics card (faster), when SpireAdvisor's Python can't run the companion, or for the window the
# companion draws its box in if our mod can't draw it in the game (it needs Tk, which SpireAdvisor's Python
# lacks). Delete that folder to go back to SpireAdvisor's.
#
#   setup-python.cmd            NVIDIA graphics card if there is one, else the processor
#   setup-python.cmd -Cpu       the processor only (a much smaller download)
param([switch]$Cpu, [string]$Cuda = 'cu132')
$ErrorActionPreference = 'Stop'
$venv = Join-Path $env:USERPROFILE '.spire-advisor-companion\venv'
$vpy = Join-Path $venv 'Scripts\python.exe'

function Test-Python([string[]]$cmd) {
    # Python 3.10 or newer, with venv and Tk (SpireAdvisor's portable Python has neither)
    try {
        $exe = $cmd[0]; $rest = @($cmd | Select-Object -Skip 1)
        & $exe @rest -c "import sys, venv, tkinter; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>$null | Out-Null
        return $LASTEXITCODE -eq 0
    } catch { return $false }
}

if (-not (Test-Path $vpy)) {
    $base = $null
    foreach ($c in @(@('py', '-3.12'), @('py', '-3.11'), @('py', '-3.13'), @('py', '-3'), @('python'))) {
        if (Test-Python $c) { $base = $c; break }
    }
    if ($null -eq $base) {
        Write-Host 'No Python 3.10 or newer was found. Install one from https://www.python.org/downloads/'
        Write-Host '(tick "Add python.exe to PATH"), then run this again.'
        exit 1
    }
    Write-Host "Making $venv with $($base -join ' ') ..."
    $exe = $base[0]; $rest = @($base | Select-Object -Skip 1)
    & $exe @rest -m venv $venv
    if ($LASTEXITCODE -ne 0) { exit 1 }
}

& $vpy -m pip install --upgrade pip
$gpu = (-not $Cpu) -and [bool](Get-Command nvidia-smi -ErrorAction SilentlyContinue)
if ($gpu) {
    Write-Host "Installing PyTorch for NVIDIA graphics cards ($Cuda; about 3 GB) ..."
    & $vpy -m pip install 'torch>=2.15' --index-url "https://download.pytorch.org/whl/$Cuda"
} else {
    Write-Host 'Installing PyTorch for the processor ...'
    & $vpy -m pip install 'torch>=2.15' --index-url 'https://download.pytorch.org/whl/cpu'
}
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Installing PyTorch failed. Pick the right command for your PC at https://pytorch.org/get-started/locally/'
    Write-Host "and run it with $vpy -m pip install ..."
    exit 1
}
& $vpy -m pip install numpy
if ($LASTEXITCODE -ne 0) { exit 1 }
& $vpy -c "import torch; print('PyTorch', torch.__version__, '- graphics card:', torch.cuda.is_available())"
Write-Host ''
Write-Host 'Done. The companion uses this Python from the next time the game starts.'
