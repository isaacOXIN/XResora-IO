# Native 2x Real-ESRGAN model for ncnn

## Source and redistribution

The new model is a format conversion of the official, general-purpose **RealESRGAN_x2plus** RRDBNet model. It is not the anime-specific model. The Real-ESRGAN project is distributed under the BSD 3-Clause License (Copyright (c) 2021, Xintao Wang). Preserve the accompanying `Real-ESRGAN-LICENSE.txt` in both source and binary distributions. The separately bundled Real-ESRGAN-ncnn-vulkan engine retains its own license.

Official source references:
- https://github.com/xinntao/Real-ESRGAN
- https://github.com/xinntao/Real-ESRGAN/blob/master/docs/model_zoo.md
- https://github.com/xinntao/Real-ESRGAN/blob/master/inference_realesrgan.py
- Native X2 weights: https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.1/RealESRGAN_x2plus.pth
- Original X4 weights (verification only): https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth
- Official ncnn release containing X4 binary/param template: https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-windows.zip

SHA-256 digests:

| File | SHA-256 |
|---|---|
| RealESRGAN_x2plus.pth (67,061,725 bytes) | 49fafd45f8fd7aa8d31ab2a22d14d91b536c34494a5cfe31eb5d89c2fa266abb |
| RealESRGAN_x4plus.pth (67,040,989 bytes) | 4fa0d38905f75ac06eb49a7951b426670021be3018265fd191d2125df9d682f1 |
| bundled original realesrgan-x4plus.bin | 713ee713b0353afaa27976f0563a64a5043bd70b9bd8936c2e26e25ebcdbcddf |
| generated realesrgan-x2plus.bin (33,434,888 bytes) | 1f726ca339d7905754f7556f282060cfe43512835728c389a4b8c7070def094d |
| generated realesrgan-x2plus.param | 56d21ad484dc59661189d2cd8ff74e906aa57375e0b3b4766f4b90948d4c1306 |

## Conversion

Download the two official .pth checkpoints to a local folder. Extract the official Windows ncnn archive and locate its models/realesrgan-x4plus.param and matching .bin. In a throwaway CPU Python environment with Python 3.12, torch 2.6.0+cpu and NumPy 2.2.4, run:

```powershell
python convert_rrdb.py --base-param "path/to/official/models/realesrgan-x4plus.param" --checkpoint-dir "path/to/checkpoints" --output-dir "generated-models"
```

The converter reads weights only, recreates the original X4 ncnn binary byte-for-byte as a validation, then writes the native X2 model. The 2x pixel-unshuffle plus first 3x3 convolution is algebraically fused into a 6x6 stride-2 convolution; the following 350 convolution layers keep the existing graph and receive the official 2x weights. The CPU first-layer equivalence check passes at float32 numerical precision. The same FP16 truncation as the bundled model is used.

The two generated `realesrgan-x2plus` files are all that need to be shipped in the application's ncnn models directory (additional 33.55 MB uncompressed). Python/PyTorch are **not** runtime dependencies of the executable. The original X4 model remains useful when the requested target exceeds 2x.

## Runtime and tests

The installed Real-ESRGAN-ncnn-vulkan 20220424 executable accepts the converted model. Use:

```
realesrgan-ncnn-vulkan.exe -i input_dir -o output_dir -n realesrgan-x2plus -s 2 -m models -g 0 -t 256 -j 1:1:1 -f png
```

Select native X2 when source width and height are both even and the desired scale does not exceed 2x. For odd dimensions, pad and crop correctly or use X4 fallback; keep even tile size and prepadding. Both preview and video paths should use the same scale-selection rule, and batch memory estimation should use scale squared.

Measured on RTX 3060 Ti, 3 actual video frames per X2 run, end-to-end ncnn command including PNG encoding:

| Input | Tile / threads | Time | Output |
|---|---|---:|---|
| 640x360 | 256 / 1:1:1 | 3.172 s | 1280x720 |
| 640x360 | 512 / 2:1:2 | 3.259 s | 1280x720 |
| 1280x720 | 256 / 1:1:1 | 5.594 s | 2560x1440 |
| 1280x720 | 512 / 2:1:2 | 5.506 s | 2560x1440 |

All 12 output PNGs decoded and their dimensions were exact. With the same t256/j1:1:1 setting, previous baseline X4 runs (different frame counts) produced approximately 1.377 s/frame at 640x360 and 4.418 s/frame at 1280x720, versus 1.057 and 1.865 s/frame respectively for native X2. Thus the latter comparison is about 2.37x in these preliminary engine-only tests; full-video performance, other GPUs and frame rate interpolation are separate.

A visual comparison on a real input frame showed clean improvement over the original and a slightly softer native X2 image than X4 downscaled to 2x; not identical because the models were trained separately. No channel swaps or obvious tiling defects were observed in this sample. This is not a comprehensive quality or temporal-consistency audit.
