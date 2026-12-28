from pathlib import Path
import struct, hashlib
import numpy as np
import torch
R=Path(__file__).parent
P=R/'models'; state=torch.load(R/'realesr-general-x4v3.pth',map_location='cpu',weights_only=True)['params']
# Derive mathematically identical x4 -> 2x box average, fusing the last 4x4 phase grid.
w=state['body.66.weight'].reshape(3,2,2,2,2,64,3,3).mean((2,4)).reshape(12,64,3,3).numpy().astype('<f4')
b=state['body.66.bias'].reshape(3,2,2,2,2).mean((2,4)).reshape(12).numpy().astype('<f4')
orig=(P/'realesr-general-x4v3.bin').read_bytes()
old_tail=4+48*64*3*3*4+48*4
new=orig[:-old_tail]+struct.pack('<I',0)+w.tobytes()+b.tobytes()
param=(P/'realesr-general-x4v3.param').read_text(); param=param.replace('0=48 1=3 4=1 5=1 6=27648','0=12 1=3 4=1 5=1 6=6912').replace('sr 0=4 1=0','sr 0=2 1=0').replace('base 0=1 1=4.0 2=4.0','base 0=1 1=2.0 2=2.0')
assert '0=12 1=3 4=1 5=1 6=6912' in param
(P/'realesr-general-x2box-v3.bin').write_bytes(new);(P/'realesr-general-x2box-v3.param').write_text(param,encoding='ascii')
for p in [P/'realesr-general-x2box-v3.bin',P/'realesr-general-x2box-v3.param']:print(p.name,p.stat().st_size,hashlib.sha256(p.read_bytes()).hexdigest())
