# Real-ESRGAN compact general-purpose model

XResora IO includes optional general-scene Real-ESRGAN compact inference graphs. Original checkpoint and architecture: Xintao Wang, Real-ESRGAN, BSD 3-Clause; https://github.com/xinntao/Real-ESRGAN/blob/master/docs/model_zoo.md. Official checkpoint: https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-general-x4v3.pth, SHA256 8dc7edb9ac80ccdc30c3a5dca6616509367f05fbc184ad95b731f05bece96292.

The x4 graph is a format conversion of the original SRVGGNetCompact model. The x2box graph fuses an area-downsampling operation into the final layer of the same model and is not separately trained. It is used only for exact 2x output dimensions in the optional AI Fast mode. Both retain the original license; no PyTorch runtime dependency is included.

Generated artifacts (SHA256):
- realesr-general-x4v3.param: 7f03cf4b6a238a4ba3c15127a5ef57f421375f53635d3751c891c26ae645b243
- realesr-general-x4v3.bin: bfdfaebf0b26be9442faa30b8cec617fe04a808ae2aa3616ece85b92d81ae0ce
- realesr-general-x2box-v3.param: 2a784e6a1a8a9df6b64e752bc1c3f11ae7f58d1f1ec25628e329c3acebe02e69
- realesr-general-x2box-v3.bin: 29fbe65c163cc3744ca89b8cf718bd2039ee42e7e806447a0a828893e09e1001

For reproduction, save the official checkpoint next to convert.py and convert_box2.py, then run both scripts in that order using a CPU Python environment with PyTorch and NumPy. The converted graphs were numerically checked and tested using the bundled ncnn Vulkan runtime. The compact model trades some fine texture detail and restoration strength for speed; the original quality mode remains available.
