"""Reproduce RealESRGAN native 2x ncnn weights from official checkpoints.

Requires Python 3.12, PyTorch (CPU build sufficient), NumPy. No GPU required.
The model is converted from the official BSD-3-Clause Real-ESRGAN checkpoint;
the original ncnn x4plus model is used as a binary-format/graph template.
"""
from pathlib import Path
import argparse
import hashlib
import struct
import numpy as np
import torch
import torch.nn.functional as F

def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def conv_names():
    yield 'conv_first'
    for block in range(23):
        for dense in range(1,4):
            for conv in range(1,6):
                yield f'body.{block}.rdb{dense}.conv{conv}'
    yield from ('conv_body','conv_up1','conv_up2','conv_hr','conv_last')

def fuse_pixel_unshuffle(w):
    # Conv2d(PixelUnshuffle(2)(input), 3x3, stride 1, padding 1)
    # is exactly Conv2d(input, 6x6, stride 2, padding 2).
    return w.reshape(64,3,2,2,3,3).permute(0,1,4,2,5,3).contiguous().reshape(64,3,6,6)

def fp16_truncate(w):
    # ncnnoptimize's fp16 conversion truncates toward zero.
    raw=w.numpy()
    half=raw.astype('<f2')
    overshoot=np.abs(half.astype(np.float32)) > np.abs(raw)
    bits=half.view(np.uint16)
    bits[overshoot]-=1
    return bits.tobytes()

def convert(scale,checkpoint,base_param,out_dir):
    expected_checkpoint_hash={
       2:'49fafd45f8fd7aa8d31ab2a22d14d91b536c34494a5cfe31eb5d89c2fa266abb',
       4:'4fa0d38905f75ac06eb49a7951b426670021be3018265fd191d2125df9d682f1',
    }[scale]
    assert sha256(checkpoint)==expected_checkpoint_hash, 'Checkpoint hash mismatch'
    d=torch.load(checkpoint,map_location='cpu',weights_only=True)['params_ema']
    lines=base_param.read_text(encoding='ascii').splitlines()
    indices=[i for i,l in enumerate(lines) if l.startswith('Convolution ')]
    names=list(conv_names())
    assert len(indices)==len(names)==351 and len(d)==702, 'Unexpected network structure'
    name=f'realesrgan-x{scale}plus'
    if scale==2:
        q=indices[0]
        lines[q]=lines[q].replace('1=3','1=6').replace('4=1','4=2').replace('6=1728','6=6912')+' 3=2'
        generator=torch.Generator().manual_seed(2026)
        test=torch.rand(1,3,40,52,generator=generator)
        a=F.conv2d(F.pixel_unshuffle(test,2),d['conv_first.weight'],d['conv_first.bias'],padding=1)
        b=F.conv2d(test,fuse_pixel_unshuffle(d['conv_first.weight']),d['conv_first.bias'],stride=2,padding=2)
        error=float((a-b).abs().max())
        assert torch.allclose(a,b,atol=1e-5,rtol=1e-4),error
        print('fused_first_layer_max_error',error)
    bin_path=out_dir/(name+'.bin')
    with bin_path.open('wb') as f:
        for i,n in zip(indices,names):
            w=d[n+'.weight']
            b=d[n+'.bias']
            if scale==2 and n=='conv_first':
                w=fuse_pixel_unshuffle(w)
            config=dict(item.split('=',1) for item in lines[i].split() if '=' in item)
            assert w.numel()==int(config['6']) and b.numel()==int(config['0']),n
            f.write(struct.pack('<I',0x01306b47))
            data=fp16_truncate(w)
            f.write(data)
            f.write(bytes(-len(data)%4))
            f.write(b.numpy().astype('<f4').tobytes())
    param_path=out_dir/(name+'.param')
    param_path.write_text('\n'.join(lines)+'\n',encoding='ascii',newline='\n')
    print(name,'bin',bin_path.stat().st_size,sha256(bin_path),'param',sha256(param_path))
    if scale==4:
        identical=base_param.with_suffix('.bin').read_bytes()==bin_path.read_bytes()
        print('installed_x4_binary_exact_match:',identical)
        assert identical, 'Baseline conversion does not reproduce bundled model'
    else:
        assert sha256(bin_path)=='1f726ca339d7905754f7556f282060cfe43512835728c389a4b8c7070def094d'
        assert sha256(param_path)=='56d21ad484dc59661189d2cd8ff74e906aa57375e0b3b4766f4b90948d4c1306'

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--base-param',type=Path,required=True,help='official ncnn x4plus .param, beside its .bin')
    parser.add_argument('--checkpoint-dir',type=Path,required=True,help='directory containing the two official .pth files')
    parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args()
    torch.set_num_threads(2)
    assert args.output_dir.resolve()!=args.base_param.resolve().parent, 'Use a separate output directory'
    args.output_dir.mkdir(parents=True,exist_ok=True)
    for scale in (4,2):
        convert(scale,args.checkpoint_dir/f'RealESRGAN_x{scale}plus.pth',args.base_param,args.output_dir)
