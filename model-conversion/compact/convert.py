import hashlib, struct
from pathlib import Path
import torch
import numpy as np
ROOT=Path(__file__).parent
SRC=ROOT/'realesr-general-x4v3.pth'
DEST=ROOT/'models'; DEST.mkdir(exist_ok=True)
NAME='realesr-general-x4v3'
expected='8dc7edb9ac80ccdc30c3a5dca6616509367f05fbc184ad95b731f05bece96292'
assert hashlib.sha256(SRC.read_bytes()).hexdigest()==expected
sd=torch.load(SRC,map_location='cpu',weights_only=True)['params']
# Official SRVGGNetCompact: 32 body conv blocks, PReLU, final conv, DCR PixelShuffle,
# nearest-neighbor residual. ncnn fp32 weights have tag 0; bias and PReLU slopes untagged.
layers=['Input input 0 1 data','Split split 1 2 data data_nn data_base']
last='data_nn'; data=bytearray()
def tensor(key):
    a=sd[key].detach().numpy().astype('<f4',copy=False)
    assert np.isfinite(a).all(),key
    return a.tobytes(order='C')
for i in range(67):
    k=f'body.{i}.weight'; w=sd[k]; top=f'body_{i}'
    if w.ndim==4:
        assert w.shape[2:]==(3,3)
        layers.append(f'Convolution conv_{i} 1 1 {last} {top} 0={w.shape[0]} 1=3 4=1 5=1 6={w.numel()}')
        data.extend(struct.pack('<I',0)); data.extend(tensor(k)); data.extend(tensor(f'body.{i}.bias'))
    elif w.ndim==1:
        layers.append(f'PReLU prelu_{i} 1 1 {last} {top} 0={w.numel()}')
        data.extend(tensor(k))
    else: raise ValueError(k)
    last=top
layers.extend([f'PixelShuffle shuffle 1 1 {last} sr 0=4 1=0','Interp nearest 1 1 data_base base 0=1 1=4.0 2=4.0','BinaryOp add 2 1 sr base output 0=0'])
# Count all produced blobs, independent of graph layout.
blobs=sum(int(line.split()[3]) for line in layers)
(DEST/(NAME+'.param')).write_text(f'7767517\n{len(layers)} {blobs}\n'+'\n'.join(layers)+'\n',encoding='ascii')
(DEST/(NAME+'.bin')).write_bytes(data)
for p in [DEST/(NAME+'.param'),DEST/(NAME+'.bin')]:
    print(p.name,p.stat().st_size,hashlib.sha256(p.read_bytes()).hexdigest())
