# -*- coding: utf-8 -*-
"""AI Scale — локальное улучшение видео, Real-ESRGAN + FFmpeg."""
from __future__ import annotations
import argparse, json, math, os, pathlib, queue, re, shutil, subprocess, sys, tempfile, threading, time
from fractions import Fraction
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent
ENGINE = ROOT / "engine" / "realesrgan-ncnn-vulkan.exe"
MODELS = ROOT / "engine" / "models"
DML_MODELS = ROOT / "directml_models"
TMP = pathlib.Path(tempfile.gettempdir()) / "XResora IO" / "work"
FFMPEG = str(ROOT/"tools"/"ffmpeg.exe") if (ROOT/"tools"/"ffmpeg.exe").is_file() else (shutil.which("ffmpeg") or "ffmpeg")
FFPROBE = str(ROOT/"tools"/"ffprobe.exe") if (ROOT/"tools"/"ffprobe.exe").is_file() else (shutil.which("ffprobe") or "ffprobe")
HIDE = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
MODES = ("ИИ — чёткие детали", "ИИ — бережный", "Быстро — чёткость (без ИИ)", "ИИ — быстро")
DEFAULT_DEVICE = "\u0410\u0432\u0442\u043e"
GPU_PRESET="\u0412\u0441\u0451 \u043d\u0430 GPU"
CPU_PRESET="\u0412\u0441\u0451 \u043d\u0430 CPU"
CUSTOM_PRESET="\u0421\u0432\u043e\u0451"
DEVICE_OPTIONS=(DEFAULT_DEVICE,GPU_PRESET,CPU_PRESET,CUSTOM_PRESET)
def detect_hardware():
    cpu=os.environ.get("PROCESSOR_IDENTIFIER","CPU")
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            cpu=winreg.QueryValueEx(key,"ProcessorNameString")[0].strip()
    except Exception:pass
    try:
        probe=subprocess.run([FFMPEG,"-hide_banner","-loglevel","verbose","-init_hw_device","vulkan=vk:0","-filter_hw_device","vk","-f","lavfi","-i","color=size=32x32:rate=1:duration=1","-vf","format=yuv420p,hwupload,libplacebo=w=64:h=64,hwdownload,format=yuv420p","-frames:v","1","-f","null","-"],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=HIDE,timeout=12)
        report=probe.stdout.decode("utf-8","replace")
        found=re.search(r"Using device: ([^\r\n]+)",report)
        gpu=found.group(1).strip() if found else ""
        capable=probe.returncode==0 and bool(gpu) and not any(x in gpu.lower() for x in ("llvmpipe","lavapipe","swiftshader","software"))
        return cpu,gpu or "Vulkan GPU unavailable",capable
    except Exception:return cpu,"Vulkan GPU unavailable",False
CPU_NAME,GPU_NAME,GPU_AVAILABLE=detect_hardware()
def effective_device(device=DEFAULT_DEVICE):
    return "GPU" if device not in ("CPU",CPU_PRESET) and GPU_AVAILABLE else "CPU"
def hardware_filters(sharp,denoise,grain,ow,oh):
    f=["format=yuv420p","hwupload"]
    if denoise:f.append(f"nlmeans_vulkan=s={1+denoise*.07:.3f}:p=3:r=7")
    lp=f"libplacebo=w={ow}:h={oh}:upscaler=ewa_lanczossharp"
    if sharp:
        shader="""//!HOOK LUMA
//!BIND HOOKED
//!DESC AI Scale adaptive sharpening
vec4 hook() {
    vec4 c=HOOKED_tex(HOOKED_pos);
    float l=HOOKED_texOff(vec2(-1,0)).r;
    float r=HOOKED_texOff(vec2(1,0)).r;
    float t=HOOKED_texOff(vec2(0,-1)).r;
    float b=HOOKED_texOff(vec2(0,1)).r;
    float d=c.r-(l+r+t+b)*0.25;
    c.r=clamp(c.r+clamp(d*GAIN,-0.07,0.07),0.0,1.0);
    return c;
}
""".replace("GAIN",f"{sharp/100:.4f}")
        lp+=":custom_shader_bin="+shader.encode("ascii").hex()
    f.extend([lp,"hwdownload","format=yuv420p"])
    if grain:f.extend(post_filters(0,0,grain))
    return f
VULKAN_ARGS=["-init_hw_device","vulkan=vk:0","-filter_hw_device","vk"]
SIZES = ("Исходное разрешение", "x2 (до 4K)", "1080p", "1440p", "4K")
FPS_OPTIONS = ("Как в исходнике", "60 FPS", "30 FPS", "120 FPS", "x2")
def get_fps(source,choice):
    if choice=="Как в исходнике":return source
    if choice=="x2":return min(source*2,Fraction(240))
    return Fraction(int(choice.split()[0]))
def post_filters(sharp,denoise,grain):
    f=[]
    if denoise:
        a=denoise/100
        f.append(f"hqdn3d={a*5:.3f}:{a*3.5:.3f}:{a*7:.3f}:{a*5:.3f}")
    if sharp:f.append(f"cas=strength={sharp/100:.3f}")
    if grain:f.append(f"noise=c0s={round(grain*0.20)}:c0f=t+u:c1s=0:c2s=0")
    return f
def rate_filter(source,target,duration):
    if target<=source:return f"fps={target}"
    pad=max(.12,3/float(source))
    vf=f"tpad=stop_mode=clone:stop_duration={pad:.5f},minterpolate=fps={target}:mi_mode=mci:mc_mode=aobmc:me_mode=bilat:vsbmc=1:scd=fdiff"
    if duration>0:vf+=f",trim=duration={duration:.6f},setpts=PTS-STARTPTS"
    return vf
class Cancelled(Exception): pass
class DirectMLBackendError(RuntimeError): pass

class RetryJobTempDirectory(tempfile.TemporaryDirectory):
    """Wait briefly for Windows child/AV file handles after cancellation."""
    def __init__(self,*args,log=lambda *_:None,**kwargs):
        self.log=log;super().__init__(*args,**kwargs)
    def cleanup(self):
        for attempt in range(8):
            try:super().cleanup();return
            except OSError:
                if attempt==7:raise
                time.sleep(.15)
    def __exit__(self,exc_type,exc,tb):
        try:self.cleanup()
        except OSError as cleanup_error:
            # A locked temporary file must not convert a user cancellation
            # into a failed render. Keep the original error if cleanup loses.
            if exc_type is not None:self.log(f"Temporary cleanup deferred: {cleanup_error}")
            else:raise
        return False


def info(path):
    p = subprocess.run([FFPROBE, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=HIDE)
    if p.returncode: raise RuntimeError(p.stderr.decode("utf-8", "replace"))
    obj = json.loads(p.stdout); v = next((s for s in obj["streams"] if s["codec_type"]=="video" and not s.get("disposition",{}).get("attached_pic")), None)
    if not v: raise RuntimeError("В файле нет видео.")
    w,h=int(v["width"]),int(v["height"])
    rot=next((s.get("rotation",0) for s in v.get("side_data_list",[]) if "rotation" in s),0)
    if abs(int(rot))%180==90:w,h=h,w
    fps=Fraction(v.get("avg_frame_rate","0/1"))
    if fps<=0: fps=Fraction(v.get("r_frame_rate","25/1"))
    if fps<=0 or fps>240: raise RuntimeError("Не удалось определить частоту кадров.")
    dur=float(v.get("duration") or obj["format"].get("duration") or 0)
    return dict(w=w,h=h,fps=fps,duration=dur,audio=[s for s in obj["streams"] if s["codec_type"]=="audio"], subs=[s for s in obj["streams"] if s["codec_type"]=="subtitle"],codec=v.get("codec_name"),nominal_fps=Fraction(v.get("r_frame_rate","0/1")))

def dims(w,h,choice):
    long=max(w,h)
    target={"Исходное разрешение":long,"x2 (до 4K)":min(max(long, min(long*2,3840)),3840),"1080p":1920,"1440p":2560,"4K":3840}[choice]
    def even(x):return max(2,round(x/2)*2)
    return even(w*target/long),even(h*target/long)

def select_neural_model(w,h,ow,oh,fast=False):
    # Native 2x restores the image at the requested scale without a 4x intermediate.
    # Use the original 4x on odd input dimensions, or if the optional 2x model is absent.
    if fast:
        if ow==w*2 and oh==h*2 and all((MODELS/("realesr-general-x2box-v3"+ext)).is_file() for ext in (".bin",".param")):
            name,scale="realesr-general-x2box-v3",2
        else:
            name,scale="realesr-general-x4v3",4
    elif w%2==0 and h%2==0 and ow<=w*2 and oh<=h*2 and all((MODELS/("realesrgan-x2plus"+ext)).is_file() for ext in (".bin",".param")):
        name,scale="realesrgan-x2plus",2
    else:
        name,scale="realesrgan-x4plus",4
    if not all((MODELS/(name+ext)).is_file() for ext in (".bin",".param")):
        raise RuntimeError("Model files missing: "+name)
    return name,scale

def unique(path):
    path=pathlib.Path(path)
    for n in range(10000):
        p=path if n==0 else path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not p.exists():return p
    raise RuntimeError("Не удалось подобрать свободное имя файла.")

def encoder_args(codec):
    if "NVIDIA" in codec and "NVENC_AVAILABLE" in globals() and not NVENC_AVAILABLE:
        codec="H.265 HEVC CPU" if "265" in codec else "H.264 CPU (\u0441\u043e\u0432\u043c\u0435\u0441\u0442\u0438\u043c\u044b\u0439)"
    if codec=="H.265 HEVC CPU":
        return ["-c:v","libx265","-preset","fast","-crf","18","-pix_fmt","yuv420p"]
    if codec=="H.265 HEVC NVIDIA":
        return ["-c:v","hevc_nvenc","-preset","p5","-tune","hq","-rc","vbr","-cq","18","-b:v","0","-pix_fmt","yuv420p"]
    if codec=="H.264 CPU (совместимый)":
        return ["-c:v","libx264","-preset","fast","-crf","16","-pix_fmt","yuv420p"]
    return ["-c:v","h264_nvenc","-preset","p5","-tune","hq","-rc","vbr","-cq","17","-b:v","0","-pix_fmt","yuv420p"]

def stage_plan(device,assignments=None):
    if device==DEFAULT_DEVICE:plan={k:AUTO_ASSIGNMENTS[k] for k in ("scale","sharp","denoise")}
    elif device in ("CPU",CPU_PRESET):plan={k:"CPU" for k in ("scale","sharp","denoise")}
    elif device==CUSTOM_PRESET:plan={k:(assignments or {}).get(k,AUTO_ASSIGNMENTS[k]) for k in ("scale","sharp","denoise")}
    else:plan={k:"GPU" for k in ("scale","sharp","denoise")}
    return {k:("GPU" if v=="GPU" and GPU_AVAILABLE else "CPU") for k,v in plan.items()}
def stage_filters(plan,sharp,denoise,grain,ow,oh,resize):
    use_gpu=(resize and plan["scale"]=="GPU") or (sharp and plan["sharp"]=="GPU") or (denoise and plan["denoise"]=="GPU")
    f=[]
    if resize and plan["scale"]=="CPU":f.extend([f"scale={ow}:{oh}:flags=lanczos","format=yuv420p"])
    if use_gpu:
        f.extend(hardware_filters(sharp if plan["sharp"]=="GPU" else 0,denoise if plan["denoise"]=="GPU" else 0,0,ow,oh))
    f.extend(post_filters(sharp if plan["sharp"]=="CPU" else 0,denoise if plan["denoise"]=="CPU" else 0,grain))
    return f,bool(use_gpu)
def calibrate_defaults():
    cpu={k:"CPU" for k in ("scale","sharp","denoise","codec")}
    if not GPU_AVAILABLE:return cpu
    stamp=f"{CPU_NAME}|{GPU_NAME}|stage-calibration-v3"
    try:
        cache=TMP/"hardware-calibration.json"
        if cache.is_file():
            obj=json.loads(cache.read_text(encoding="utf-8"))
            if obj.get("hardware")==stamp:return obj["assignments"]
    except Exception:pass
    def measure(f,gpu):
        c=[FFMPEG,"-hide_banner","-loglevel","error"]+(VULKAN_ARGS if gpu else [])+["-f","lavfi","-i","testsrc2=size=640x360:rate=24:duration=0.5","-vf",",".join(f),"-f","null","-"]
        start=time.monotonic()
        try:
            r=subprocess.run(c,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=HIDE,timeout=12)
            return time.monotonic()-start if r.returncode==0 else float("inf")
        except Exception:return float("inf")
    result={}
    for key,sharp,denoise in [("scale",0,0),("sharp",35,0),("denoise",0,35)]:
        a={"scale":"CPU","sharp":"CPU","denoise":"CPU"};g=dict(a);g[key]="GPU"
        cf,cg=stage_filters(a,sharp,denoise,0,1280,720,True);gf,gg=stage_filters(g,sharp,denoise,0,1280,720,True)
        tc=measure(cf,cg);tg=measure(gf,gg)
        # Favor GPU when timings are close, since it frees CPU cycles.
        result[key]="GPU" if tg<=tc*1.12 and math.isfinite(tg) else "CPU"
    # NVENC availability is tested below. Startup-time microbenchmarks can
    # choose CPU on short synthetic clips even when NVENC wins for long jobs.
    result["codec"]="GPU" if "NVIDIA" in GPU_NAME.upper() else "CPU"
    try:
        TMP.mkdir(parents=True,exist_ok=True)
        cache.write_text(json.dumps({"hardware":stamp,"assignments":result}),encoding="utf-8")
    except Exception:pass
    return result
AUTO_ASSIGNMENTS=calibrate_defaults()
def nvenc_available():
    try:
        r=subprocess.run([FFMPEG,"-hide_banner","-loglevel","error","-f","lavfi","-i","color=size=640x360:duration=0.1","-frames:v","1","-c:v","h264_nvenc","-f","null","-"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=HIDE,timeout=8)
        return r.returncode==0
    except Exception:return False
NVENC_AVAILABLE=nvenc_available()
AUTO_ASSIGNMENTS["codec"]="GPU" if NVENC_AVAILABLE else "CPU"
CODECS=("H.264 NVIDIA","H.265 HEVC NVIDIA","H.264 CPU (\u0441\u043e\u0432\u043c\u0435\u0441\u0442\u0438\u043c\u044b\u0439)","H.265 HEVC CPU") if NVENC_AVAILABLE else ("H.264 CPU (\u0441\u043e\u0432\u043c\u0435\u0441\u0442\u0438\u043c\u044b\u0439)","H.265 HEVC CPU")



class Job:
    def __init__(self, log=print, progress=lambda *a:None):
        self.log=log;self.progress=progress;self.cancelled=threading.Event();self.procs=[];self.lock=threading.Lock()
    def check(self):
        if self.cancelled.is_set():raise Cancelled("Отменено.")
    def launch(self,cmd,**kw):
        self.check()
        p=subprocess.Popen([str(x) for x in cmd],creationflags=HIDE,**kw)
        with self.lock:self.procs.append(p)
        return p
    def cancel(self):
        self.cancelled.set()
        with self.lock:
            for p in self.procs:
                if p.poll() is None:
                    try:p.terminate()
                    except OSError:pass
    def stop_remaining(self):
        with self.lock:
            for p in self.procs:
                if p.poll() is None:
                    try:p.terminate()
                    except OSError:pass
            for p in self.procs:
                if p.poll() is None:
                    try:p.wait(timeout=3)
                    except subprocess.TimeoutExpired:p.kill()
    def run_capture(self,cmd,cwd=None,on_tick=None):
        p=self.launch(cmd,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        if on_tick is None:
            raw=p.communicate()[0]
        else:
            while True:
                try:
                    raw=p.communicate(timeout=.25)[0]
                    break
                except subprocess.TimeoutExpired:
                    if not self.cancelled.is_set():on_tick()
            if not self.cancelled.is_set() and not p.returncode:on_tick()
        output=raw.decode("utf-8","replace")
        self.check()
        if p.returncode:raise RuntimeError("Ошибка процесса:\n"+output[-2800:])
        return output
    def run_ffmpeg(self,cmd,duration,target_fps=None):
        p=self.launch(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace",bufsize=1)
        tail=[];frame=0
        expected=max(1,round(duration*float(target_fps))) if duration>0 and target_fps else None
        for line in p.stdout:
            self.check();line=line.strip()
            if line.startswith("frame="):
                try:frame=int(line.split("=",1)[1])
                except ValueError:pass
            elif line.startswith("out_time_us=") and duration>0:
                try:self.progress(min(.99,max(0,int(line.split("=")[1])/1e6/duration)),f"Frames: {frame}/{('~'+str(max(frame,expected))) if expected else '?'}")
                except ValueError:pass
            elif not re.match(r"^[a-z_0-9]+=",line):
                tail.append(line);tail=tail[-30:]
        p.wait();self.check()
        if p.returncode:raise RuntimeError("FFmpeg: "+"\n".join(tail))
    def pilot(self,cmd,data=None):
        self.check()
        proc=self.launch(cmd,stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        start=time.monotonic()
        try:
            _,err=proc.communicate(data,timeout=25)
            self.check()
            return time.monotonic()-start if proc.returncode==0 else float("inf")
        except subprocess.TimeoutExpired:
            proc.kill();proc.communicate();self.check();return float("inf")
    def report_balance(self,cpu,gpu,chosen):
        self.log(f"Auto test: CPU {cpu:.2f}s / GPU {gpu:.2f}s; filters -> {chosen}")
        self.progress(0,f"Auto: filters {chosen}")
    def balance_fast(self,src,seek,codec,ow,oh,sharp,denoise,grain,plan):
        self.progress(0,"Auto: measuring CPU/GPU filters...")
        tail=encoder_args(codec)+["-f","null","-"]
        common=(["-ss",str(seek)] if seek else [])+["-i",src,"-map","0:v:0","-an","-frames:v","8"]
        candidates=[plan,{k:"GPU" for k in plan},{k:"CPU" for k in plan},{"scale":"GPU","sharp":"CPU","denoise":"CPU"}]
        best=None;seen=set()
        for candidate in candidates:
            key=tuple(candidate.values())
            if key in seen:continue
            seen.add(key);filters,gpu=stage_filters(candidate,sharp,denoise,grain,ow,oh,True)
            base=[FFMPEG,"-hide_banner","-loglevel","error","-nostdin"]+(VULKAN_ARGS if gpu else [])
            elapsed=self.pilot(base+common+["-vf",",".join(filters)]+tail)
            self.log("Auto candidate: "+str(candidate)+f" {elapsed:.2f}s")
            if best is None or elapsed<best[0]:best=(elapsed,candidate,filters,gpu)
        if not best or not math.isfinite(best[0]):raise RuntimeError("Automatic filter tests failed.")
        _,chosen,filters,gpu=best
        self.log("Assignment: "+" ".join(f"{k}={v}" for k,v in chosen.items())+" fps=CPU grain=CPU")
        return filters,gpu
    def balance_neural(self,data,frames,ow,oh,fps,codec,sharp,denoise,grain,neural_seconds):
        self.progress(0,"Auto: testing first reconstructed frames...")
        base=[FFMPEG,"-hide_banner","-loglevel","error"]
        raw=["-f","rawvideo","-pix_fmt","rgb24","-s",f"{ow}x{oh}","-r",fps,"-i","pipe:0","-an"]
        tail=encoder_args(codec)+["-f","null","-"]
        cf=post_filters(sharp,denoise,grain);gf=hardware_filters(sharp,denoise,grain,ow,oh)
        tc=self.pilot(base+raw+["-vf",",".join(["format=yuv420p"]+cf)]+tail,data)
        tg=self.pilot(base+VULKAN_ARGS+raw+["-vf",",".join(gf)]+tail,data)
        # CPU postprocessing can overlap the next GPU inference batch.
        # Compare estimated pipelined throughput, rather than isolated filter timings alone.
        projected_cpu=max(neural_seconds,tc/frames)
        projected_gpu=neural_seconds+tg/frames
        chosen="CPU" if projected_cpu<projected_gpu*.9 else "GPU"
        if not math.isfinite(tc) and not math.isfinite(tg):raise RuntimeError("Both CPU and GPU automatic filter tests failed.")
        self.report_balance(tc,tg,chosen)
        self.log(f"Assignment: scale=GPU sharp={chosen} denoise={chosen} fps=CPU grain=CPU")
        return (cf,False) if chosen=="CPU" else (gf,True)
    def directml_session(self,w,h,scale):
        self.check()
        if os.environ.get("XRESORA_DISABLE_DIRECTML")=="1":raise DirectMLBackendError("DirectML disabled for comparison")
        try:
            from directml_compact import DirectMLCompact
            session=DirectMLCompact(DML_MODELS,w,h,scale,device_id=0)
        except Cancelled:raise
        except Exception as exc:
            self.check();raise DirectMLBackendError(str(exc)) from exc
        try:self.check()
        except Cancelled:
            session.close();raise
        return session
    def directml_rgb(self,session,buf):
        self.check()
        try:
            output=session.process_rgb(buf,cancelled=self.cancelled.is_set)
            if len(output)!=session.out_width*session.out_height*3:raise RuntimeError("Invalid RGB output length")
        except Cancelled:raise
        except Exception as exc:
            self.check();raise DirectMLBackendError(str(exc)) from exc
        self.check();return output
    def preview_frame(self,src,mode,size,sharp=0,denoise=0,grain=0,device=DEFAULT_DEVICE,assignments=None,at=None):
        src=pathlib.Path(src).resolve()
        if not src.is_file():raise RuntimeError("Source file missing.")
        meta=info(src);w,h=meta["w"],meta["h"];ow,oh=dims(w,h,size)
        seek=max(0,meta["duration"]/2 if at is None else float(at))
        if meta["duration"]>0:seek=min(seek,max(0,meta["duration"]-1/float(meta["fps"])))
        plan=stage_plan(device,assignments)
        neural=mode!=MODES[2]
        if neural:
            if not GPU_AVAILABLE:raise RuntimeError("Real-ESRGAN requires Vulkan GPU.")
            if max(w,h)>2560:raise RuntimeError("Real-ESRGAN is limited to sources up to 2560 pixels.")
            plan["scale"]="GPU"
        destroot=pathlib.Path(tempfile.gettempdir())/"XResora IO";destroot.mkdir(parents=True,exist_ok=True)
        output=unique(destroot/(src.stem[:70]+"_frame.png"))
        self.progress(0,"Preview frame")
        try:
            with tempfile.TemporaryDirectory(prefix="frame-",dir=destroot) as work:
                tmp=pathlib.Path(work);raw=tmp/"source.png";model=tmp/"neural.png";scaled=tmp/"scaled.png";result=tmp/"result.png"
                cmd=[FFMPEG,"-hide_banner","-loglevel","error","-ss",str(seek),"-i",src,"-map","0:v:0","-an","-frames:v","1","-c:v","png","-pix_fmt","rgb24","-threads","1","-y",raw]
                self.run_capture(cmd);self.check()
                if not raw.is_file():raise RuntimeError("No frame could be decoded.")
                if neural:
                    self.progress(.2,"Reconstructing frame")
                    model_name,scale=select_neural_model(w,h,ow,oh,mode==MODES[3])
                    enhanced=None
                    if mode==MODES[3]:
                        try:
                            with self.directml_session(w,h,scale) as session:
                                with Image.open(raw) as original:
                                    rgb=self.directml_rgb(session,original.convert("RGB").tobytes())
                                enhanced=Image.frombytes("RGB",(w*scale,h*scale),rgb)
                            self.log("AI preview backend: DirectML GPU-only")
                        except DirectMLBackendError as exc:
                            self.check();self.log(f"AI preview backend: Vulkan fallback ({str(exc)[:500]})")
                    if enhanced is None:
                        self.run_capture([ENGINE,"-i",raw,"-o",model,"-n",model_name,"-s",str(scale),"-t","256","-m","models","-g","0","-j","1:1:1","-f","png"],cwd=ENGINE.parent)
                        self.check()
                        with Image.open(model) as im:
                            if im.size!=(w*scale,h*scale):raise RuntimeError("AI model output dimensions did not match native scale")
                            enhanced=im.convert("RGB")
                    if enhanced.size!=(ow,oh):enhanced=enhanced.resize((ow,oh),Image.Resampling.LANCZOS)
                    if mode==MODES[1]:
                        with Image.open(raw) as im:base=im.convert("RGB").resize((ow,oh),Image.Resampling.LANCZOS)
                        enhanced=Image.blend(base,enhanced,.72)
                    enhanced.save(scaled,compress_level=1)
                    source=scaled;filters,gpu=stage_filters(plan,sharp,denoise,grain,ow,oh,False)
                else:
                    source=raw;filters,gpu=stage_filters(plan,sharp,denoise,grain,ow,oh,True)
                self.progress(.85,"Saving frame")
                cmd=[FFMPEG,"-hide_banner","-loglevel","error"]+(VULKAN_ARGS if gpu else [])+["-i",source,"-vf",",".join(filters+["format=rgb24"]),"-frames:v","1","-c:v","png","-threads","1","-y",result]
                self.run_capture(cmd);self.check()
                with Image.open(result) as im:
                    if im.size!=(ow,oh):raise RuntimeError("Preview dimensions mismatch.")
                    im.verify()
                if output.exists():output=unique(output)
                result.rename(output)
                self.progress(1,"Ready")
                return output
        finally:self.stop_remaining()
    def process(self,src,dst,mode,size,codec,sample=0,sharp=0,denoise=0,grain=0,fps_choice="Как в исходнике",device=DEFAULT_DEVICE,assignments=None):
        src=pathlib.Path(src).resolve();dst=pathlib.Path(dst).resolve()
        if not src.is_file():raise RuntimeError("Исходный видеофайл не найден.")
        if src==dst or dst.exists():raise RuntimeError("Выберите новое имя; исходник не перезаписывается.")
        dst.parent.mkdir(parents=True,exist_ok=True)
        meta=info(src);w,h=meta["w"],meta["h"];ow,oh=dims(w,h,size);target_fps=get_fps(meta["fps"],fps_choice);fps=str(target_fps)
        duration=min(meta["duration"],sample) if sample and meta["duration"]>0 else (sample or meta["duration"])
        seek=max(0,(meta["duration"]-sample)/2) if sample else 0
        pre=rate_filter(meta["fps"],target_fps,duration)
        auto_balance=device==DEFAULT_DEVICE and GPU_AVAILABLE and (mode==MODES[2] or bool(sharp or denoise))
        plan=stage_plan(device,assignments)
        if mode!=MODES[2] and not GPU_AVAILABLE:raise RuntimeError("Real-ESRGAN requires a supported Vulkan GPU. Select the fast CPU mode.")
        if mode!=MODES[2]:plan["scale"]="GPU"
        post,gpu_post=stage_filters(plan,sharp,denoise,grain,ow,oh,False)
        self.log("Assignment: "+ " ".join(f"{k}={v}" for k,v in plan.items())+" fps=CPU grain=CPU")
        self.log(f"Actual encoder: {encoder_args(codec)[1]}; frame interpolation: {'CPU before AI' if target_fps>meta['fps'] and mode!=MODES[2] else 'CPU' if target_fps>meta['fps'] else 'off'}")
        self.log(f"Hardware: {GPU_NAME if plan['scale']=='GPU' else CPU_NAME}; FPS interpolation / grain: CPU")
        self.log(f"Чёткость {sharp}%, шумоподавление {denoise}%, зерно {grain}%; FPS {float(target_fps):.3f}")
        if target_fps>meta["fps"]:self.log("Интерполяция движения: CPU → GPU. Это не дублирование кадров; на склейках возможны артефакты.")
        self.log(f"Исходник {w}×{h}, {float(meta['fps']):.3f} FPS → {ow}×{oh}")
        if sample:self.log(f"Проба: {duration:.1f} сек. со времени {seek:.1f} сек.")
        if mode.startswith("ИИ") and max(w,h)>2560:
            raise RuntimeError("Нейросеть x4 на таком исходнике создаёт очень большие кадры. Используйте быстрый GPU-режим или предварительно уменьшите исходник до 1440p.")
        TMP.mkdir(parents=True,exist_ok=True)
        with RetryJobTempDirectory(prefix="job-",dir=TMP,log=self.log) as temp_name:
            temp=pathlib.Path(temp_name); video=temp/"scaled.mp4"; self.log("Обработка локально. Исходник не изменяется.")
            try:
                if mode==MODES[2]:
                    filters,gpu_chain=self.balance_fast(src,seek,codec,ow,oh,sharp,denoise,grain,plan) if auto_balance else stage_filters(plan,sharp,denoise,grain,ow,oh,True)
                    vf=",".join(([pre] if target_fps!=meta["fps"] else [])+filters)
                    cmd=[FFMPEG,"-hide_banner","-loglevel","error","-nostats","-progress","pipe:1"]+(VULKAN_ARGS if gpu_chain else [])
                    if seek:cmd+=["-ss",str(seek)]
                    cmd+=["-i",src]
                    if sample:cmd+=["-t",str(duration)]
                    cmd+=["-map","0:v:0","-an","-vf",vf]+encoder_args(codec)+["-y",video]
                    self.run_ffmpeg(cmd,duration,target_fps)
                else:
                    self.neural(src,video,meta,(ow,oh),codec,seek,duration if sample else 0,mode==MODES[1],temp,target_fps,pre,post,gpu_post,(sharp,denoise,grain) if auto_balance else None,fast=mode==MODES[3])
                self.check()
                self.progress(.99,"Сохраняю звук и видео…")
                # Remux the original audio tracks; use AAC only where MP4 compatibility requires it.
                part=dst.with_name(dst.stem+".partial-"+str(os.getpid())+dst.suffix)
                if part.exists():raise RuntimeError("Временный файл уже существует: "+str(part))
                try:
                    cmd=[FFMPEG,"-hide_banner","-loglevel","error","-i",video]
                    if seek:cmd+=["-ss",str(seek)]
                    cmd+=["-i",src,"-map","0:v:0","-map","1:a?","-map_metadata","1","-c:v","copy"]
                    if dst.suffix.lower()==".mkv":
                        if not sample:cmd+=["-map","1:s?","-c:s","copy"]
                        cmd+=["-c:a","copy"]
                    else:
                        compat={"aac","mp3","alac","ac3","eac3"}
                        cmd+=["-c:a","copy"] if all(a["codec_name"] in compat for a in meta["audio"]) else ["-c:a","aac","-b:a","320k"]
                        cmd+=["-movflags","+faststart"]
                    if sample:cmd+=["-t",str(duration)]
                    cmd+=["-n",part]
                    self.run_capture(cmd)
                    self.check();out=info(part)
                    if (out["w"],out["h"])!=(ow,oh):raise RuntimeError("Размер результата не совпал с настройкой.")
                    if len(out["audio"])!=len(meta["audio"]):raise RuntimeError("Не все аудиодорожки сохранены.")
                    if abs(float(out["fps"])-float(target_fps))>.06 and abs(float(out["nominal_fps"])-float(target_fps))>.06 and target_fps!=meta["fps"]:raise RuntimeError("Не совпала запрошенная частота кадров.")
                    if dst.exists():raise RuntimeError("Выходной файл уже существует.")
                    part.rename(dst)
                    self.progress(1,"Готово")
                    self.log(f"Сохранено: {dst}\n{out['w']}×{out['h']}, {float(out['fps']):.3f} FPS, {len(out['audio'])} аудиодорожек.")
                    return dst
                finally:
                    if part.exists():part.unlink()
            finally:self.stop_remaining()
    def neural(self,src,video,meta,target,codec,seek,duration,gentle,temp,target_fps,pre,post,gpu_post=False,auto_config=None,fast=False):
        if fast:
            try:
                self.neural_directml(src,video,meta,target,codec,seek,duration,temp,target_fps,pre,post,gpu_post,auto_config)
                return
            except DirectMLBackendError as exc:
                self.check()  # Never retry a cancelled job.
                # Only the job-owned temporary intermediate is removed. The
                # DirectML method has already closed the session and children.
                for attempt in range(8):
                    try:video.unlink(missing_ok=True);break
                    except PermissionError:
                        if attempt==7:raise
                        self.check();time.sleep(.15)
                self.check()
                self.log(f"AI backend: Vulkan fallback ({str(exc)[:500]})")
                self.progress(0,"DirectML fallback: restarting with Vulkan")
        self.neural_vulkan(src,video,meta,target,codec,seek,duration,gentle,temp,target_fps,pre,post,gpu_post,auto_config,fast)
    def neural_directml(self,src,video,meta,target,codec,seek,duration,temp,target_fps,pre,post,gpu_post=False,auto_config=None):
        w,h=meta["w"],meta["h"];ow,oh=target;fps=str(target_fps)
        model_name,scale=select_neural_model(w,h,ow,oh,True)
        init_start=time.monotonic()
        session=self.directml_session(w,h,scale)
        count=0;inferred=0;dec=None;enc=None;pending=[];started=time.monotonic()
        timing={"session_init":started-init_start,"decode":0.,"inference_resize":0.,"encoder_feed":0.,"auto_test":0.,"flush":0.}
        total_seconds=duration or meta["duration"];total=max(1,round(total_seconds*float(target_fps))) if total_seconds else 0
        frame_bytes=w*h*3
        pilot_limit=max(1,min(8,48*1024*1024//(ow*oh*3)))
        dcmd=[FFMPEG,"-hide_banner","-loglevel","error"]
        if seek:dcmd+=["-ss",str(seek)]
        dcmd+=["-i",src]
        if duration:dcmd+=["-t",str(duration)]
        dcmd+=["-map","0:v:0","-an","-sn","-vf",pre,"-pix_fmt","rgb24","-f","rawvideo","pipe:1"]
        def start_encoder(filters,gpu,el):
            ecmd=[FFMPEG,"-hide_banner","-loglevel","error"]+(VULKAN_ARGS if gpu else [])+["-f","rawvideo","-pix_fmt","rgb24","-s",f"{ow}x{oh}","-r",fps,"-i","pipe:0","-an"]+(["-vf",",".join(([] if gpu else ["format=yuv420p"])+filters)] if filters else [])+encoder_args(codec)+["-y",video]
            return self.launch(ecmd,stdin=subprocess.PIPE,stderr=el,bufsize=1024*1024)
        def stop_child(proc):
            if proc is None:return
            if proc.poll() is None:
                try:proc.terminate()
                except OSError:pass
                try:proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill();proc.wait(timeout=3)
            if os.name=="nt" and hasattr(proc,"_handle"):
                import _winapi
                if _winapi.WaitForSingleObject(proc._handle,5000)!=_winapi.WAIT_OBJECT_0:
                    raise RuntimeError("FFmpeg child did not stop")
            for pipe in (getattr(proc,"stdout",None),getattr(proc,"stdin",None)):
                if pipe is not None and not pipe.closed:
                    try:pipe.close()
                    except OSError:pass
        def write_frame(data):
            nonlocal count
            self.check();t=time.monotonic()
            try:enc.stdin.write(data)
            except BrokenPipeError:
                self.check();raise RuntimeError("Encoder stopped: "+(temp/"encode.log").read_text(errors="replace")[-1500:])
            timing["encoder_feed"]+=time.monotonic()-t;count+=1
            self.progress(min(.98,count/total) if total else 0,f"DirectML: {count}/{total or '?'} frames")
        def finish_pilot(el):
            nonlocal enc,post,gpu_post
            t=time.monotonic()
            post,gpu_post=self.balance_neural(b"".join(pending),len(pending),ow,oh,fps,codec,*auto_config,timing["inference_resize"]/len(pending))
            enc=start_encoder(post,gpu_post,el)
            timing["auto_test"]+=time.monotonic()-t
            for data in pending:write_frame(data)
            pending.clear()
        try:
            self.log(f"AI backend: DirectML GPU-only adapter 0; {model_name} (native {scale}x), intermediate {w*scale}x{h*scale}")
            with open(temp/"decode.log","wb") as dl,open(temp/"encode.log","wb") as el:
                try:
                    dec=self.launch(dcmd,stdout=subprocess.PIPE,stderr=dl,bufsize=1024*1024)
                    if not auto_config:enc=start_encoder(post,gpu_post,el)
                    buf=bytearray(frame_bytes);view=memoryview(buf)
                    while True:
                        self.check();t=time.monotonic();read=0
                        while read<frame_bytes:
                            amount=dec.stdout.readinto(view[read:])
                            if not amount:break
                            read+=amount
                        timing["decode"]+=time.monotonic()-t
                        self.check()
                        if not read:break
                        if read!=frame_bytes:raise RuntimeError("Incomplete decoded RGB frame")
                        t=time.monotonic();data=self.directml_rgb(session,buf)
                        if (w*scale,h*scale)!=(ow,oh):
                            data=Image.frombytes("RGB",(w*scale,h*scale),data).resize((ow,oh),Image.Resampling.LANCZOS).tobytes()
                        timing["inference_resize"]+=time.monotonic()-t;inferred+=1
                        if enc is None:
                            pending.append(data)
                            self.progress(min(.98,inferred/total) if total else 0,f"DirectML: {inferred}/{total or '?'} frames; preparing encoder")
                            if len(pending)>=pilot_limit:finish_pilot(el)
                        else:write_frame(data)
                    t=time.monotonic();dec.wait();self.check()
                    if dec.returncode:raise RuntimeError("Decoder failed: "+(temp/"decode.log").read_text(errors="replace")[-1200:])
                    if enc is None and pending:finish_pilot(el)
                    if enc is None or count==0:raise RuntimeError("No video frames decoded.")
                    enc.stdin.close();enc.wait();self.check();timing["flush"]+=time.monotonic()-t
                    if enc.returncode:raise RuntimeError("Encoder failed: "+(temp/"encode.log").read_text(errors="replace")[-1200:])
                    self.log("DirectML timing (seconds): "+", ".join(f"{k}={v:.2f}" for k,v in timing.items())+f", total={time.monotonic()-started+timing['session_init']:.2f}, frames={count}")
                finally:
                    try:stop_child(dec)
                    finally:stop_child(enc)
        finally:
            session.close()
    def neural_vulkan(self,src,video,meta,target,codec,seek,duration,gentle,temp,target_fps,pre,post,gpu_post=False,auto_config=None,fast=False):
        if not ENGINE.is_file() or not (MODELS/"realesrgan-x4plus.bin").is_file():raise RuntimeError("Не найден локальный движок Real-ESRGAN.")
        w,h=meta["w"],meta["h"];ow,oh=target;fps=str(target_fps)
        model_name,scale=select_neural_model(w,h,ow,oh,fast)
        self.log(f"AI model: {model_name} (native {scale}x); intermediate {w*scale}x{h*scale}")
        total_seconds=duration or meta["duration"];total=max(1,round(total_seconds*float(target_fps))) if total_seconds else 0
        inp=temp/"input";out=temp/"output";inp.mkdir();out.mkdir()
        dcmd=[FFMPEG,"-hide_banner","-loglevel","error"]
        if seek:dcmd+=["-ss",str(seek)]
        dcmd+=["-i",src]
        if duration:dcmd+=["-t",str(duration)]
        dcmd+=["-map","0:v:0","-an","-sn","-vf",pre,"-pix_fmt","rgb24","-f","rawvideo","pipe:1"]
        def start_encoder(filters,gpu,el):
            ecmd=[FFMPEG,"-hide_banner","-loglevel","error"]+(VULKAN_ARGS if gpu else [])+["-f","rawvideo","-pix_fmt","rgb24","-s",f"{ow}x{oh}","-r",fps,"-i","pipe:0","-an"]+(["-vf",",".join(([] if gpu else ["format=yuv420p"])+filters)] if filters else [])+encoder_args(codec)+["-y",video]
            return self.launch(ecmd,stdin=subprocess.PIPE,stderr=el,bufsize=1024*1024)
        def enhanced_frame(name):
            with Image.open(out/name) as im:
                if im.size!=(w*scale,h*scale):raise RuntimeError("AI model output dimensions did not match native scale")
                enhanced=im.convert("RGB").resize((ow,oh),Image.Resampling.LANCZOS)
            if gentle:
                with Image.open(inp/name) as original:base=original.convert("RGB").resize((ow,oh),Image.Resampling.LANCZOS)
                enhanced=Image.blend(base,enhanced,.72)
            return enhanced.tobytes()
        with open(temp/"decode.log","wb") as dl,open(temp/"encode.log","wb") as el:
            dec=self.launch(dcmd,stdout=subprocess.PIPE,stderr=dl,bufsize=0)
            enc=None if auto_config else start_encoder(post,gpu_post,el)
            count=0;started=time.monotonic();frame_bytes=w*h*3
            timing={"decode_png":0.,"engine_wall":0.,"encoder_feed":0.,"auto_test":0.,"flush":0.}
            batch=max(2,min(24, int(750_000_000/(w*h*scale*scale*3))))
            try:
                while True:
                    self.check();names=[];read_start=time.monotonic()
                    for k in range(batch):
                        buf=bytearray()
                        while len(buf)<frame_bytes:
                            data=dec.stdout.read(frame_bytes-len(buf))
                            if not data:break
                            buf.extend(data)
                        if not buf:break
                        if len(buf)!=frame_bytes:raise RuntimeError("Неполный кадр при декодировании.")
                        name=f"{k:06d}.png";Image.frombytes("RGB",(w,h),bytes(buf)).save(inp/name,compress_level=1);names.append(name)
                    timing["decode_png"]+=time.monotonic()-read_start
                    if not names:break
                    cmd=[ENGINE,"-i",inp,"-o",out,"-n",model_name,"-s",str(scale),"-t","256","-m","models","-g","0","-j","1:1:1","-f","png"]
                    self.progress(min(.98,count/total) if total else 0,f"Real-ESRGAN: {count}/{total or '?'} frames; processing batch {len(names)}...")
                    completed=set()
                    base_count=count
                    next_output=0
                    def write_ready(final=False):
                        # Drain completed files in source order while GPU processing continues.
                        nonlocal count,next_output
                        if enc is None:return
                        while next_output<len(names):
                            self.check();name=names[next_output]
                            if not final and name not in completed:break
                            p=out/name
                            if final and not p.exists():raise RuntimeError("Real-ESRGAN output missing: "+name)
                            feed_start=time.monotonic()
                            try:data=enhanced_frame(name)
                            except OSError:
                                if final:raise
                                break  # Writer may still own the file handle on Windows.
                            try:enc.stdin.write(data)
                            except BrokenPipeError:raise RuntimeError("Encoder stopped: "+(temp/"encode.log").read_text(errors="replace")[-1500:])
                            timing["encoder_feed"]+=time.monotonic()-feed_start
                            count+=1;next_output+=1
                    def report_batch():
                        for name in names:
                            if name in completed:continue
                            try:
                                with (out/name).open("rb") as frame:
                                    frame.seek(-12,2)
                                    if frame.read()!=b"\x00\x00\x00\x00IEND\xaeB\x60\x82":continue
                            except OSError:continue
                            completed.add(name)
                        write_ready()
                        current=base_count+len(completed)
                        if current>report_batch.last:
                            report_batch.last=current
                            self.progress(min(.98,current/total) if total else 0,f"Real-ESRGAN: {current}/{total or '?'} frames")
                    report_batch.last=count
                    batch_start=time.monotonic();result=self.run_capture(cmd,cwd=ENGINE.parent,on_tick=report_batch)
                    batch_seconds=time.monotonic()-batch_start
                    timing["engine_wall"]+=batch_seconds
                    if enc is None:
                        pilot_start=time.monotonic()
                        n=max(1,min(8,len(names),48*1024*1024//(ow*oh*3)))
                        data=b"".join(enhanced_frame(name) for name in names[:n])
                        post,gpu_post=self.balance_neural(data,n,ow,oh,fps,codec,*auto_config,batch_seconds/len(names))
                        del data
                        enc=start_encoder(post,gpu_post,el)
                        timing["auto_test"]+=time.monotonic()-pilot_start
                    write_ready(final=True)
                    # The engine is now closed; avoid removing files it could still own.
                    for name in names:
                        (inp/name).unlink();(out/name).unlink()
                    elapsed=max(.001,time.monotonic()-started);speed=count/elapsed
                    self.progress(min(.98,count/total) if total else 0,f"Real-ESRGAN: {count}/{total or '?'} frames | batch complete; {speed:.2f} fps")
                flush_start=time.monotonic()
                dec.wait();self.check()
                if enc is None:raise RuntimeError("No video frames decoded.")
                enc.stdin.close();enc.wait();self.check()
                timing["flush"]+=time.monotonic()-flush_start
                if dec.returncode or enc.returncode or not count:
                    raise RuntimeError("Ошибка декодирования/кодирования: "+(temp/"decode.log").read_text(errors="replace")[-1200:]+"\n"+(temp/"encode.log").read_text(errors="replace")[-1200:])
                self.log("Timing (seconds; overlapping stages): "+ ", ".join(f"{k}={v:.2f}" for k,v in timing.items())+f", total={time.monotonic()-started:.2f}, frames={count}")
                self.log(f"Нейросеть обработала {count} кадров за {time.monotonic()-started:.1f} сек.")
            finally:
                if dec.stdout:dec.stdout.close()
                if enc is not None and enc.stdin and not enc.stdin.closed:
                    try:enc.stdin.close()
                    except OSError:pass

def gui():
    import tkinter as tk
    from tkinter import ttk,filedialog,messagebox
    root=tk.Tk();root.title("AI Scale • локальный видеоускоритель");root.geometry("940x745");root.minsize(850,690)
    root.configure(bg="#10131b")
    style=ttk.Style(root);style.theme_use("clam")
    style.configure(".",background="#10131b",foreground="#e8ebf4",font=("Segoe UI",10))
    style.configure("TFrame",background="#10131b");style.configure("TLabel",background="#10131b",foreground="#e8ebf4")
    style.configure("TButton",background="#303c59",foreground="#f2f6ff",padding=10);style.map("TButton",background=[("active","#465a85"),("disabled","#252934")])
    style.configure("Accent.TButton",background="#506ce4",foreground="white",font=("Segoe UI Semibold",11),padding=12)
    style.configure("TEntry",fieldbackground="#1e2433",foreground="#f2f6ff",insertcolor="white",padding=6)
    style.configure("TCombobox",fieldbackground="#1e2433",foreground="#f2f6ff",padding=5)
    style.map("TCombobox",fieldbackground=[("readonly","#1e2433")],foreground=[("readonly","#f2f6ff")])
    style.configure("Horizontal.TProgressbar",troughcolor="#292e3b",background="#6e8aff",bordercolor="#292e3b",lightcolor="#6e8aff",darkcolor="#6e8aff")
    root.option_add("*TCombobox*Listbox.background","#1e2433");root.option_add("*TCombobox*Listbox.foreground","#e8ebf4");root.option_add("*TCombobox*Listbox.selectBackground","#506ce4")
    frame=ttk.Frame(root,padding=22);frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="AI SCALE",font=("Segoe UI Semibold",24),foreground="#91a6ff").pack(anchor="w")
    ttk.Label(frame,text="Локальная реконструкция деталей • Real-ESRGAN / RTX",foreground="#a4aec5").pack(anchor="w",pady=(0,16))
    src=tk.StringVar();dest=tk.StringVar();mode=tk.StringVar(value=MODES[0]);size=tk.StringVar(value="x2 (до 4K)");codec=tk.StringVar(value="H.264 NVIDIA");fps_choice=tk.StringVar(value=FPS_OPTIONS[0]);sharp=tk.IntVar(value=0);denoise=tk.IntVar(value=0);grain=tk.IntVar(value=0);status=tk.StringVar(value="Выберите видео");summary=tk.StringVar(value="Исходный файл останется нетронутым.")
    def pick():
        q=filedialog.askopenfilename(filetypes=[("Видео","*.mp4 *.mkv *.mov *.webm *.avi *.m4v *.ts"),("Все файлы","*.*")])
        if q:src.set(q);p=pathlib.Path(q);dest.set(str(unique(p.with_name(p.stem+"_AI"+(".mkv" if p.suffix.lower()==".mkv" else ".mp4")))));refresh()
    def saveas():
        q=filedialog.asksaveasfilename(defaultextension=".mp4",initialfile=pathlib.Path(dest.get()).name or "upscaled.mp4",filetypes=[("MP4","*.mp4"),("Matroska","*.mkv")])
        if q:dest.set(q)
    def line(label,var,command,button):
        ttk.Label(frame,text=label,font=("Segoe UI Semibold",10)).pack(anchor="w")
        r=ttk.Frame(frame);r.pack(fill="x",pady=(4,10));ttk.Entry(r,textvariable=var).pack(side="left",fill="x",expand=True,padx=(0,8));ttk.Button(r,text=button,command=command).pack(side="right")
    line("Исходное видео",src,pick,"Выбрать…");line("Куда сохранить",dest,saveas,"Путь…")
    opts=ttk.Frame(frame);opts.pack(fill="x",pady=(0,12))
    for j,(label,var,values) in enumerate([("Обработка",mode,MODES),("Разрешение",size,SIZES),("Кодек",codec,("H.264 NVIDIA","H.265 HEVC NVIDIA","H.264 CPU (совместимый)")),("Частота кадров",fps_choice,FPS_OPTIONS)]):
        o=ttk.Frame(opts);o.grid(row=0,column=j,sticky="ew",padx=(0,8));opts.columnconfigure(j,weight=2 if j==0 else 1)
        ttk.Label(o,text=label).pack(anchor="w");c=ttk.Combobox(o,textvariable=var,values=values,state="readonly",width=25 if j==0 else 17);c.pack(fill="x",pady=3);c.bind("<<ComboboxSelected>>",lambda e:refresh())
    sliders=ttk.Frame(frame);sliders.pack(fill="x",pady=(0,12))
    for j,(label,var) in enumerate([("Чёткость",sharp),("Уменьшение шума",denoise),("Добавление зерна",grain)]):
        col=ttk.Frame(sliders);col.grid(row=0,column=j,sticky="ew",padx=(0,12));sliders.columnconfigure(j,weight=1)
        ttk.Label(col,text=label,font=("Segoe UI Semibold",10)).pack(anchor="w")
        tk.Scale(col,from_=0,to=100,orient="horizontal",variable=var,resolution=1,showvalue=True,bg="#10131b",fg="#e8ebf4",activebackground="#506ce4",troughcolor="#30394d",highlightthickness=0,bd=0).pack(fill="x")
    ttk.Label(frame,textvariable=summary,foreground="#a4aec5",wraplength=840).pack(anchor="w",pady=(0,10))
    prog=ttk.Progressbar(frame,maximum=100);prog.pack(fill="x")
    ttk.Label(frame,textvariable=status,foreground="#b9c8ff").pack(anchor="w",pady=6)
    box=tk.Text(frame,height=6,bg="#191e2b",fg="#d7e0f4",font=("Cascadia Mono",9),relief="flat",wrap="word");box.pack(fill="both",expand=True)
    box.configure(state="disabled")
    buttons=ttk.Frame(frame);buttons.pack(fill="x",pady=(12,0));events=queue.Queue();running=[None];last=[None]
    def log(msg):events.put(("log",str(msg)))
    def refresh():
        if not src.get():return
        try:
            m=info(src.get());a,b=dims(m["w"],m["h"],size.get());tf=get_fps(m["fps"],fps_choice.get());summary.set(f"{m['w']}×{m['h']} → {a}×{b} · {float(m['fps']):.3f} → {float(tf):.3f} FPS · {m['duration']:.1f} сек. | Интерполяция FPS на CPU; ИИ-режим может быть медленным.")
        except Exception as e:summary.set(str(e))
    def begin(sample=0):
        if running[0]:return
        p=pathlib.Path(src.get()) if src.get() else None
        if not p or not p.is_file():messagebox.showerror("AI Scale","Сначала выберите видео.");return
        q=pathlib.Path(dest.get()) if dest.get() else unique(p.with_name(p.stem+"_AI.mp4"))
        if sample:q=unique(q.with_name(q.stem+"_preview"+q.suffix))
        if q.exists() or q.resolve()==p.resolve():messagebox.showerror("AI Scale","Выберите новое имя выходного файла.");return
        if q.suffix.lower() not in (".mp4",".mkv"):messagebox.showerror("AI Scale","Выберите MP4 или MKV.");return
        settings=(mode.get(),size.get(),codec.get());tuning=dict(sharp=sharp.get(),denoise=denoise.get(),grain=grain.get(),fps_choice=fps_choice.get())
        job=Job(log,lambda f,s:events.put(("progress",f,s)));running[0]=job
        prog["value"]=0;status.set("Запуск…");start["state"]="disabled";preview["state"]="disabled";stop["state"]="normal"
        def worker():
            try:result=job.process(p,q,*settings,sample=sample,**tuning);events.put(("finished",str(result)))
            except Cancelled:events.put(("cancelled",))
            except Exception as e:events.put(("error",str(e)))
        threading.Thread(target=worker,daemon=True).start()
    def cancel():
        if running[0]:running[0].cancel();status.set("Останавливаю…")
    start=ttk.Button(buttons,text="Улучшить видео",style="Accent.TButton",command=begin);start.pack(side="left",padx=(0,8))
    preview=ttk.Button(buttons,text="Проба 5 секунд",command=lambda:begin(5));preview.pack(side="left",padx=(0,8))
    stop=ttk.Button(buttons,text="Отмена",state="disabled",command=cancel);stop.pack(side="left")
    ttk.Button(buttons,text="Открыть результат",command=lambda:os.startfile(last[0]) if last[0] and pathlib.Path(last[0]).exists() else None).pack(side="right")
    def poll():
        for _ in range(100):
            try:ev=events.get_nowait()
            except queue.Empty:break
            if ev[0]=="log":box.configure(state="normal");box.insert("end",ev[1]+"\n");box.see("end");box.configure(state="disabled")
            elif ev[0]=="progress":prog["value"]=ev[1]*100;status.set(ev[2])
            else:
                running[0]=None;start["state"]="normal";preview["state"]="normal";stop["state"]="disabled"
                if ev[0]=="finished":last[0]=ev[1];prog["value"]=100;status.set("Готово!");log(ev[1])
                elif ev[0]=="cancelled":status.set("Отменено. Исходник сохранён.")
                else:status.set("Ошибка");log(ev[1]);messagebox.showerror("AI Scale",ev[1])
        root.after(100,poll)
    def closing():
        if running[0]:
            if not messagebox.askyesno("AI Scale","Остановить обработку и закрыть?"):return
            running[0].cancel()
            def check():root.destroy() if not running[0] else root.after(100,check)
            check()
        else:root.destroy()
    root.protocol("WM_DELETE_WINDOW",closing);root.after(100,poll)
    if len(sys.argv)>1 and not sys.argv[1].startswith("--") and pathlib.Path(sys.argv[1]).is_file():
        p=pathlib.Path(sys.argv[1]);src.set(str(p));dest.set(str(unique(p.with_name(p.stem+"_AI.mp4"))));refresh()
    root.mainloop()

if __name__=="__main__":
    if "--check-updates" in sys.argv:
        from scale_ui import APP_VERSION,check_latest_release
        report=pathlib.Path(sys.argv[sys.argv.index("--check-updates")+1])
        state,newest=check_latest_release()
        report.write_text(json.dumps({"version":APP_VERSION,"latest":newest,"status":state}),encoding="utf-8")
    elif "--smoke-test" in sys.argv:
        report=pathlib.Path(sys.argv[sys.argv.index("--smoke-test")+1])
        try:
            from scale_ui import App
            os.environ["XRESORA_HEADLESS_TEST"]="1"
            app=App(sys.modules[__name__])
            app.root.withdraw()
            app.root.update_idletasks()
            report.write_text(json.dumps({"gpu":GPU_NAME,"cpu":CPU_NAME,"ffmpeg":FFMPEG,"engine":str(ENGINE),"ffprobe":FFPROBE,"files":[pathlib.Path(x).is_file() for x in (FFMPEG,FFPROBE,ENGINE)]}),encoding="utf-8")
            app.root.destroy()
        except Exception as e:
            report.write_text("ERROR: "+repr(e),encoding="utf-8")
            raise
    elif "--cli" in sys.argv:
        if hasattr(sys.stdout,"reconfigure"): sys.stdout.reconfigure(encoding="utf-8",errors="replace")
        ap=argparse.ArgumentParser();ap.add_argument("--cli",action="store_true");ap.add_argument("input");ap.add_argument("output");ap.add_argument("--mode",choices=["neural","gentle","fast","ai-fast"],default="neural");ap.add_argument("--size",choices=["same","2x","1080","1440","4k"],default="2x");ap.add_argument("--sample",type=float,default=0);ap.add_argument("--cpu",action="store_true");ap.add_argument("--sharp",type=int,default=0);ap.add_argument("--denoise",type=int,default=0);ap.add_argument("--grain",type=int,default=0);ap.add_argument("--fps",choices=["same","30","60","120","2x"],default="same");ap.add_argument("--log-file",type=pathlib.Path,default=None);a=ap.parse_args()
        mode=MODES[["neural","gentle","fast","ai-fast"].index(a.mode)];size=SIZES[["same","2x","1080","1440","4k"].index(a.size)]
        log_file=a.log_file.open("x",encoding="utf-8") if a.log_file else None
        def emit(message):
            if sys.stdout is not None:print(message,flush=True)
            if log_file is not None:log_file.write(str(message)+"\n");log_file.flush()
        try:
            Job(emit,lambda f,s:emit(f"{f*100:.1f}% {s}")).process(a.input,a.output,mode,size,"H.264 CPU (совместимый)" if a.cpu else "H.264 NVIDIA",a.sample,sharp=a.sharp,denoise=a.denoise,grain=a.grain,fps_choice={"same":FPS_OPTIONS[0],"30":"30 FPS","60":"60 FPS","120":"120 FPS","2x":"x2"}[a.fps])
        except BaseException as exc:
            emit(f"ERROR: {type(exc).__name__}: {exc}");raise
        finally:
            if log_file is not None:log_file.close()
    else:
        from scale_ui import gui as queue_gui
        queue_gui(sys.modules[__name__])
