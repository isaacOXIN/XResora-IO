# -*- mode: python ; coding: utf-8 -*-


import os
from pathlib import Path

# Launch PyInstaller with the approved DirectML runtime on PYTHONPATH.
# Standard ONNX Runtime and NumPy hooks collect their package dependencies;
# list CAPI DLLs explicitly as well for the DirectML EP.
runtime = Path(os.environ.get("XRESORA_DML_RUNTIME") or os.environ["XRESORA_DIRECTML_RUNTIME"]).resolve()
capi = runtime / "onnxruntime" / "capi"
required = ["DirectML.dll", "onnxruntime.dll", "onnxruntime_providers_shared.dll"]
for name in required:
    if not (capi / name).is_file(): raise RuntimeError("Missing DirectML runtime: " + name)

a = Analysis(
    ['XResora.py'],
    pathex=[str(runtime)],
    binaries=[(str(capi / name), "onnxruntime/capi") for name in required],
    datas=[('AI Scale.ico', '.'), ('AI Scale.png', '.'), ('engine', 'engine'), ('tools', 'tools'), ('third_party', 'third_party'), ('directml_models', 'directml_models')],
    hiddenimports=["onnxruntime.capi.onnxruntime_pybind11_state", "onnxruntime.capi._pybind_state"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='XResora-IO-Windows-x64-v1.0.1',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['AI Scale.ico'],
    version="version-1.0.1.txt",
)
