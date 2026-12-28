"""Optional experimental DirectML compact super-resolution backend.

No packages are installed by this module. Use a local, verified ONNX Runtime
DirectML installation, NumPy, and official model conversion artifacts.
Session is created once per job; callers must keep a Vulkan fallback and handle
exceptions before replacing their existing render path.
"""
from pathlib import Path
from threading import Lock
from typing import Callable
import numpy as np

_INPUT_LUT=np.arange(256,dtype=np.float16)/np.float16(255)
with np.errstate(invalid='ignore',over='ignore'):
    _OUTPUT_LUT=np.rint(np.clip(np.arange(65536,dtype=np.uint16).view(np.float16).astype(np.float32),0,1)*255).astype(np.uint8)

class DirectMLUnavailable(RuntimeError):pass

class DirectMLCompact:
    MAX_INPUT_PIXELS=1920*1080
    MAX_OUTPUT_PIXELS=3840*2160
    def __init__(self,model_dir,width,height,scale,*,device_id=0,pad=10):
        import onnxruntime as ort
        w,h=int(width),int(height); scale=int(scale);pad=int(pad)
        if min(w,h)<=0 or scale not in (2,4) or not 0<=pad<=32:
            raise ValueError('Invalid DirectML geometry')
        if w*h>self.MAX_INPUT_PIXELS or w*h*scale*scale>self.MAX_OUTPUT_PIXELS or max(w,h)*scale>3840:
            raise DirectMLUnavailable('Native frame exceeds the currently validated DirectML size cap; use Vulkan fallback')
        if 'DmlExecutionProvider' not in ort.get_available_providers():
            raise DirectMLUnavailable('ONNX Runtime DirectML execution provider not installed')
        model=Path(model_dir)/f'general-x{scale}-float16.onnx'
        if not model.is_file():raise DirectMLUnavailable(f'Missing model: {model.name}')
        self.width=w;self.height=h;self.scale=scale;self.out_width=w*scale;self.out_height=h*scale;self.pad=pad;self.device_id=int(device_id);self._lock=Lock();self._session=None
        options=ort.SessionOptions();options.enable_mem_pattern=False;options.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL;options.intra_op_num_threads=1;options.inter_op_num_threads=1;options.graph_optimization_level=ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        options.add_free_dimension_override_by_name('height',h+2*pad);options.add_free_dimension_override_by_name('width',w+2*pad)
        options.add_session_config_entry('session.disable_cpu_ep_fallback','1')
        try:
            s=ort.InferenceSession(str(model),sess_options=options,providers=[('DmlExecutionProvider',{'device_id':self.device_id})])
            if 'DmlExecutionProvider' not in s.get_providers():raise DirectMLUnavailable('DirectML provider failed to load')
            i=s.get_inputs();o=s.get_outputs()
            if len(i)!=1 or len(o)!=1 or i[0].name!='input' or o[0].name!='output' or i[0].type!='tensor(float16)' or o[0].type!='tensor(float16)' or i[0].shape!=[1,3,h+2*pad,w+2*pad]:
                raise DirectMLUnavailable('Unexpected DirectML model input or output')
            s.disable_fallback()  # Never silently retry using the CPU EP.
            self._session=s
        except Exception as exc:
            raise DirectMLUnavailable(f'DirectML session unavailable: {exc}') from exc
    @property
    def closed(self):return self._session is None
    def process_rgb(self,frame,*,cancelled:Callable[[],bool]|None=None)->bytes:
        """Exact RGB24 input at source geometry, RGB24 output at native scale."""
        with self._lock:
            if self._session is None:raise DirectMLUnavailable('Session closed')
            if cancelled is not None and cancelled():raise InterruptedError('Frame cancelled')
            if isinstance(frame,np.ndarray):
                if frame.dtype!=np.uint8 or frame.shape!=(self.height,self.width,3):raise ValueError('Expected HWC RGB uint8 frame')
                img=frame
            else:
                buf=memoryview(frame)
                if buf.nbytes!=self.width*self.height*3:raise ValueError('Incorrect RGB24 frame length')
                img=np.frombuffer(buf,dtype=np.uint8).reshape(self.height,self.width,3)
            p=self.pad;r=self.scale;oh=self.out_height;ow=self.out_width
            z=np.pad(img.transpose(2,0,1),((0,0),(p,p),(p,p)),mode='reflect') if p else img.transpose(2,0,1)
            x=np.ascontiguousarray(_INPUT_LUT[z][None]);y=self._session.run(['output'],{'input':x})[0]
            if cancelled is not None and cancelled():raise InterruptedError('Frame cancelled')
            expected=(1,3,(self.height+2*p)*r,(self.width+2*p)*r)
            if y.shape!=expected or y.dtype!=np.float16:raise DirectMLUnavailable(f'Unexpected model output {y.shape}, {y.dtype}')
            y=y[0,:,p*r:p*r+oh,p*r:p*r+ow].view(np.uint16);out=np.empty((oh,ow,3),np.uint8)
            for channel in range(3):out[...,channel]=_OUTPUT_LUT[y[channel]]
            return out.tobytes()
    def process_image(self,frame,*,cancelled=None):
        from PIL import Image
        if frame.size!=(self.width,self.height):raise ValueError('Incorrect source image geometry')
        return Image.frombytes('RGB',(self.out_width,self.out_height),self.process_rgb(frame.convert('RGB').tobytes(),cancelled=cancelled))
    def close(self):
        with self._lock:self._session=None
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
