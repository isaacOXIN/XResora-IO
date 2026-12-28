$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Create .venv and install requirements.txt first.' }
$env:XRESORA_DML_RUNTIME = Join-Path $PSScriptRoot '.venv\Lib\site-packages'
$required = @('tools\ffmpeg.exe','tools\ffprobe.exe','engine\realesrgan-ncnn-vulkan.exe','engine\models\realesrgan-x4plus.bin','engine\models\realesrgan-x2plus.bin','engine\models\realesr-general-x4v3.bin','engine\models\realesr-general-x2box-v3.bin','directml_models\general-x2-float16.onnx','directml_models\general-x4-float16.onnx','version-1.0.1.txt')
foreach ($item in $required) { if (!(Test-Path -LiteralPath $item)) { throw "Missing $item; see README.md." } }
& $python -m PyInstaller --noconfirm --clean 'XResora IO.spec'
exit $LASTEXITCODE
