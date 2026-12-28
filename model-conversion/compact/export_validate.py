import sys, hashlib
from pathlib import Path
import numpy as np
import torch
import torch.nn.functional as F
ROOT=Path(__file__).parent
import onnx
from onnx import helper as h, numpy_helper as nh, TensorProto as TP
import onnxruntime as ort
torch.set_num_threads(1)
state=torch.load(ROOT/'realesr-general-x4v3.pth',map_location='cpu',weights_only=True)['params']

def make(scale,dtype):
    nd=[]; init=[]; last='input'; t=TP.FLOAT16 if dtype==np.float16 else TP.FLOAT
    def add_init(name,a): init.append(nh.from_array(np.asarray(a),name));return name
    for i in range(67):
        weight=state[f'body.{i}.weight'];out=f'body{i}'
        if weight.ndim==4:
            bias=state[f'body.{i}.bias']
            if scale==2 and i==66:
                weight=weight.reshape(3,2,2,2,2,64,3,3).mean((2,4)).reshape(12,64,3,3)
                bias=bias.reshape(3,2,2,2,2).mean((2,4)).reshape(12)
            w=add_init(f'w{i}',weight.numpy().astype(dtype));b=add_init(f'b{i}',bias.numpy().astype(dtype))
            nd.append(h.make_node('Conv',[last,w,b],[out],name=f'conv{i}',kernel_shape=[3,3],pads=[1,1,1,1],strides=[1,1]))
        else:
            slope=add_init(f'slope{i}',weight.numpy().reshape(-1,1,1).astype(dtype))
            nd.append(h.make_node('PRelu',[last,slope],[out],name=f'prelu{i}'))
        last=out
    nd.append(h.make_node('DepthToSpace',[last],['sr'],blocksize=scale,mode='CRD'))
    scales=add_init('resize_scales',np.array([1,1,scale,scale],np.float32));roi=add_init('roi',np.array([],np.float32))
    nd.append(h.make_node('Resize',['input',roi,scales],['base'],mode='nearest',coordinate_transformation_mode='asymmetric',nearest_mode='floor'))
    nd.append(h.make_node('Add',['sr','base'],['output']))
    graph=h.make_graph(nd,'RealESRGANGeneralCompact',[h.make_tensor_value_info('input',t,[1,3,'height','width'])],[h.make_tensor_value_info('output',t,[1,3,'height_scaled','width_scaled'])],init)
    model=h.make_model(graph,producer_name='XResora local model conversion',opset_imports=[h.make_opsetid('',13)],ir_version=8)
    onnx.checker.check_model(model,full_check=True)
    p=ROOT/f'general-x{scale}-{np.dtype(dtype).name}.onnx';onnx.save(model,p)
    print('MODEL',p.name,p.stat().st_size,hashlib.sha256(p.read_bytes()).hexdigest(),flush=True);return p

def reference(x,scale):
    y=x
    for i in range(67):
        p=state[f'body.{i}.weight'];y=F.conv2d(y,p,state[f'body.{i}.bias'],padding=1) if p.ndim==4 else F.prelu(y,p)
    y=F.pixel_shuffle(y,4)+F.interpolate(x,scale_factor=4,mode='nearest')
    return y if scale==4 else F.avg_pool2d(y,2)

for scale in (2,4):
    for dtype in (np.float32,np.float16):
        p=make(scale,dtype);opt=ort.SessionOptions();opt.intra_op_num_threads=1;opt.inter_op_num_threads=1;opt.enable_mem_pattern=False;opt.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
        s=ort.InferenceSession(str(p),sess_options=opt,providers=['CPUExecutionProvider'])
        for H,W in [(24,36),(35,31),(12,17)]:
            x=torch.rand(1,3,H,W,generator=torch.Generator().manual_seed(H+W));expected=reference(x,scale).numpy();actual=s.run(None,{'input':x.numpy().astype(dtype)})[0].astype(np.float32);err=np.abs(expected-actual)
            print('CPU',p.name,actual.shape,'mae',err.mean(),'max_abs',err.max(),flush=True);assert actual.shape==expected.shape and err.max() < (.005 if dtype==np.float16 else .0001)
print('CPU VALIDATED ALL FOUR MODELS',flush=True)
