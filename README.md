# XResora IO

Local video enhancement and upscaling, by isaacOXIN.

XResora IO combines Real-ESRGAN, FFmpeg and a bilingual queue interface. Processing is performed locally; no video upload to cloud services is required.

## Features

- Native X2 and X4 Real-ESRGAN enhancement, gentle enhancement, fast AI (DirectML with Vulkan fallback), and conventional upscaling.
- Output resolution up to 4K; frame-rate conversion using CPU motion interpolation.
- Adjustable sharpness, denoise and grain.
- Automatic hardware allocation and per-stage CPU/GPU selection.
- Batch queue, individual cancellation, estimated completion time, frame counters and actual elapsed render time.
- One-second video preview, single-frame preview, and output-folder access.
- Descriptive output names and asynchronous GitHub release checks.
- Russian and English interface.
- Window position, monitor, size and maximized/fullscreen state are remembered between launches.

## Before / after

Original 640×360 versus XResora IO 3840×2160 (24 FPS), synchronized at the same timestamps. The GIFs are resized for display.

| City at night | Autumn forest |
|:---:|:---:|
| ![Car animated comparison](car-comparison.gif) | ![Fox animated comparison](fox-comparison.gif) |
| [![Car still comparison](car-comparison.png)](car-comparison.png) | [![Fox still comparison](fox-comparison.png)](fox-comparison.png) |
| [Open full-resolution PNG](car-comparison.png) | [Open full-resolution PNG](fox-comparison.png) |

## Download

Use the GitHub **Releases** tab for ready-to-run Windows x64 builds. Windows 10/11 x64 is the intended target. Unpack the release if it is a ZIP and run XResora-IO-Windows-x64-v1.0.1.exe. Python does not need to be installed. AI requires a compatible Vulkan graphics driver; NVIDIA hardware encoding depends on NVENC compatibility. Conventional CPU processing is available without a Vulkan GPU. Unsigned executables can trigger a Windows SmartScreen warning; verify their provenance and checksum.

## Build on Windows

Install Python 3.12 x64 with Tcl/Tk. Obtain the official Windows Real-ESRGAN ncnn Vulkan distribution and an FFmpeg x64 build supporting Vulkan/libplacebo, libx264/libx265 and desired hardware encoders.

- Real-ESRGAN: https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0
- FFmpeg builds: https://github.com/BtbN/FFmpeg-Builds/releases

Extract the official engine into engine/ so it includes the executable, release runtime DLL and models/realesrgan-x4plus.bin and models/realesrgan-x4plus.param. Place ffmpeg.exe and ffprobe.exe in tools/ (or use installed FFmpeg for development). Extract the optional models archive from the v1.0.1 release into the source root; it supplies the additional ncnn and DirectML model folders. Do not put binaries or models in Git. The model conversion scripts and provenance are in `model-conversion/` and `third_party/`.

    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe XResora.py
    .\build-windows.ps1

The build script produces a versioned Windows EXE in dist/. DirectML is used only when supported; Vulkan is the fallback. Update third-party notices and source references if you change the engine or FFmpeg versions.

## Third-party software

See third_party/THIRD-PARTY.txt and included licenses. FFmpeg is a separately executed GPL component; distributing its binaries requires compliance with applicable licenses, including providing corresponding source. XResora IO's application code and third-party tools are separate. See https://ffmpeg.org/legal.html.

No script automatically publishes Releases.

---

Local video enhancement without cloud uploading. AI upscaling, 4K, frame interpolation, sharpness, denoising, grain and batch processing. Russian and English UI.
