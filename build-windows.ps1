$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Create .venv and pip install -r requirements.txt first.' }
$required = @('tools\ffmpeg.exe','tools\ffprobe.exe','engine\realesrgan-ncnn-vulkan.exe','engine\models\realesrgan-x4plus.bin','engine\models\realesrgan-x4plus.param')
foreach ($item in $required) { if (!(Test-Path -LiteralPath $item)) { throw "Missing $item; see README.md." } }
$opts = @('--noconfirm','--clean','--onefile','--windowed','--name','XResora IO','--icon','AI Scale.ico','--add-data','AI Scale.ico:.','--add-data','AI Scale.png:.','--add-data','engine\realesrgan-ncnn-vulkan.exe:engine','--add-data','engine\models\realesrgan-x4plus.bin:engine/models','--add-data','engine\models\realesrgan-x4plus.param:engine/models','--add-data','tools\ffmpeg.exe:tools','--add-data','tools\ffprobe.exe:tools','--add-data','third_party:third_party')
if (Test-Path -LiteralPath 'engine\vcomp140.dll') { $opts += @('--add-data','engine\vcomp140.dll:engine') }
& $python -m PyInstaller @opts XResora.py
exit $LASTEXITCODE
