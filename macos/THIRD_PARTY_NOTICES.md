# Third-party notices

This source kit does not redistribute FFmpeg or Real-ESRGAN binaries, model weights, Python, Tk, Pillow or PyInstaller. They are installed separately through the included macOS scripts. Preserve notices from actual installed binaries. XResora IO application source is licensed under the MIT license; see the repository LICENSE. Third-party dependencies retain their respective licenses.

- Real-ESRGAN, Xintao Wang and contributors, BSD-3-Clause: https://github.com/xinntao/Real-ESRGAN/blob/master/LICENSE
- Official release v0.2.5.0: https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0
- Exact macOS archive: https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-macos.zip
- NCNN implementation and license: https://github.com/xinntao/Real-ESRGAN-ncnn-vulkan ; https://github.com/xinntao/Real-ESRGAN-ncnn-vulkan/blob/master/LICENSE
- Tencent ncnn source/license: https://github.com/Tencent/ncnn/blob/master/LICENSE.txt
- MoltenVK: https://github.com/KhronosGroup/MoltenVK
- FFmpeg source: https://ffmpeg.org/download.html ; license obligations: https://ffmpeg.org/legal.html . Homebrew FFmpeg may be GPL-enabled: https://formulae.brew.sh/formula/ffmpeg . Do not redistribute binaries without applicable license/corresponding source obligations.
- Python: https://www.python.org/downloads/macos/ ; https://docs.python.org/3/license.html
- Tcl/Tk: https://www.tcl.tk/software/tcltk/ ; https://www.tcl.tk/software/tcltk/license.html
- Homebrew: https://brew.sh/ ; Python/Tk: https://formulae.brew.sh/formula/python-tk@3.12
- Pillow: https://github.com/python-pillow/Pillow/blob/main/LICENSE
- PyInstaller local build: https://pyinstaller.org/en/stable/usage.html ; https://github.com/pyinstaller/pyinstaller/blob/develop/COPYING
- Apple VideoToolbox system framework: https://developer.apple.com/documentation/videotoolbox ; FFmpeg implementation: https://github.com/FFmpeg/FFmpeg/blob/master/libavcodec/videotoolboxenc.c

Before distributing a built .app, review the exact installed dependencies, preserve required notices and corresponding source; these scripts are intended for local builds rather than a standalone public installer.
