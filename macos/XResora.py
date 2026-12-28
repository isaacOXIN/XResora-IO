# -*- coding: utf-8 -*-
"""AI Scale — локальное улучшение видео, Real-ESRGAN + FFmpeg."""
from __future__ import annotations
import argparse, json, math, os, pathlib, queue, re, shutil, subprocess, sys, tempfile, threading, time
from fractions import Fraction
from PIL import Image

ROOT=pathlib.Path(getattr(sys,"_MEIPASS",pathlib.Path(__file__).resolve().parent))
APP_SUPPORT=pathlib.Path.home()/"Library"/"Application Support"/"XResora IO"
ENGINE_DIR=pathlib.Path(os.environ.get("XRESORA_ENGINE_DIR",str(APP_SUPPORT/"engine")))
ENGINE=ENGINE_DIR/"realesrgan-ncnn-vulkan"
MODELS=ENGINE_DIR/"models"
TMP=pathlib.Path(tempfile.gettempdir())/"XResora IO"
def find_tool(name):
    override=os.environ.get("XRESORA_"+name.upper())
    if override:return override
    for path in (shutil.which(name),f"/opt/homebrew/bin/{name}",f"/usr/local/bin/{name}"):
        if path and pathlib.Path(path).is_file():return str(path)
    return name
FFMPEG=find_tool("ffmpeg")
FFPROBE=find_tool("ffprobe")
HIDE=0
MODES = ("ИИ — чёткие детали", "ИИ — бережный", "Быстро — чёткость (без ИИ)")
DEFAULT_DEVICE = "\u0410\u0432\u0442\u043e"
GPU_PRESET="\u0412\u0441\u0451 \u043d\u0430 GPU"
CPU_PRESET="\u0412\u0441\u0451 \u043d\u0430 CPU"
CUSTOM_PRESET="\u0421\u0432\u043e\u0451"
DEVICE_OPTIONS=(DEFAULT_DEVICE,GPU_PRESET,CPU_PRESET,CUSTOM_PRESET)
def detect_hardware():
    import platform
    cpu=platform.processor() or platform.machine() or "CPU"
    gpu="macOS GPU"
    if sys.platform=="darwin":
        try:
            chip=subprocess.check_output(["/usr/sbin/sysctl","-n","machdep.cpu.brand_string"],text=True,timeout=5).strip()
            if chip:cpu=chip
        except (OSError,subprocess.SubprocessError):pass
        try:
            display=subprocess.run(["/usr/sbin/system_profiler","SPDisplaysDataType","-json"],capture_output=True,text=True,timeout=12)
            if display.returncode==0:
                items=json.loads(display.stdout).get("SPDisplaysDataType",[])
                names=[x.get("sppci_model") or x.get("_name") for x in items]
                gpu=" / ".join(x for x in names if x) or gpu
        except Exception:pass
    # Standard macOS Homebrew FFmpeg is not assumed to have Vulkan/libplacebo.
    # Real-ESRGAN has its own separately probed MoltenVK runtime.
    return cpu,gpu,False

CPU_NAME,GPU_NAME,GPU_AVAILABLE=detect_hardware()
def probe_ai():
    if sys.platform!="darwin":return False,"macOS runtime required"
    if not ENGINE.is_file() or not (MODELS/"realesrgan-x4plus.bin").is_file():
        return False,"Install official Real-ESRGAN runtime with Setup.command"
    try:
        with tempfile.TemporaryDirectory(prefix="xresora-ai-probe-") as td:
            p=pathlib.Path(td);src=p/"input.png";dst=p/"result.png"
            Image.new("RGB",(32,32),(85,130,190)).save(src)
            result=subprocess.run([str(ENGINE),"-i",str(src),"-o",str(dst),"-n","realesrgan-x4plus","-s","4","-t","32","-m",str(MODELS),"-g","0","-j","1:1:1","-f","png"],cwd=ENGINE_DIR,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=45)
            if result.returncode or not dst.is_file():return False,result.stdout.decode("utf8","replace")[-1200:]
            with Image.open(dst) as im:
                if im.size!=(128,128):return False,"Unexpected neural result dimensions"
                im.verify()
        return True,"Official Real-ESRGAN runtime passed an actual image probe"
    except Exception as e:return False,str(e)
AI_AVAILABLE,AI_STATUS=probe_ai()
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

def unique(path):
    path=pathlib.Path(path)
    for n in range(10000):
        p=path if n==0 else path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not p.exists():return p
    raise RuntimeError("Не удалось подобрать свободное имя файла.")

CPU_H264="H.264 CPU (совместимый)"
CPU_HEVC="H.265 HEVC CPU"
VT_H264="H.264 VideoToolbox"
VT_HEVC="H.265 HEVC VideoToolbox"
def encoder_args(codec):
    if codec==CPU_HEVC:return ["-c:v","libx265","-preset","fast","-crf","18","-pix_fmt","yuv420p"]
    if codec==VT_HEVC:return ["-c:v","hevc_videotoolbox","-q:v","75","-allow_sw","0","-tag:v","hvc1","-pix_fmt","yuv420p"]
    if codec==VT_H264:return ["-c:v","h264_videotoolbox","-q:v","75","-allow_sw","0","-pix_fmt","yuv420p"]
    if codec==CPU_H264:return ["-c:v","libx264","-preset","fast","-crf","16","-pix_fmt","yuv420p"]
    raise RuntimeError("Unsupported macOS codec: "+str(codec))

def available_codecs():
    available=[CPU_H264,CPU_HEVC]
    if sys.platform!="darwin":return tuple(available)
    for codec in (VT_H264,VT_HEVC):
        try:
            probe=subprocess.run([FFMPEG,"-hide_banner","-loglevel","error","-f","lavfi","-i","testsrc2=size=640x360:rate=24:duration=0.25","-an"]+encoder_args(codec)+["-f","null","-"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
            if probe.returncode==0:available.append(codec)
        except (OSError,subprocess.SubprocessError):pass
    return tuple(available)
CODECS=available_codecs()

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
    # FFmpeg CPU filter chain is portable; VideoToolbox is exposed only after a successful encoder test.
    return {"scale":"CPU","sharp":"CPU","denoise":"CPU","codec":"GPU" if VT_H264 in CODECS else "CPU"}
AUTO_ASSIGNMENTS=calibrate_defaults()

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
    def run_capture(self,cmd,cwd=None):
        p=self.launch(cmd,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        output=p.communicate()[0].decode("utf-8","replace")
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
    def preview_frame(self,src,mode,size,sharp=0,denoise=0,grain=0,device=DEFAULT_DEVICE,assignments=None,at=None):
        src=pathlib.Path(src).resolve()
        if not src.is_file():raise RuntimeError("Source file missing.")
        meta=info(src);w,h=meta["w"],meta["h"];ow,oh=dims(w,h,size)
        seek=max(0,meta["duration"]/2 if at is None else float(at))
        if meta["duration"]>0:seek=min(seek,max(0,meta["duration"]-1/float(meta["fps"])))
        plan=stage_plan(device,assignments)
        neural=mode!=MODES[2]
        if neural:
            if not AI_AVAILABLE:raise RuntimeError("Real-ESRGAN macOS runtime unavailable. "+AI_STATUS)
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
                    self.run_capture([ENGINE,"-i",raw,"-o",model,"-n","realesrgan-x4plus","-s","4","-t","256","-m","models","-g","0","-j","1:1:1","-f","png"],cwd=ENGINE.parent)
                    self.check()
                    with Image.open(model) as im:enhanced=im.convert("RGB").resize((ow,oh),Image.Resampling.LANCZOS)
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
        if mode!=MODES[2] and not AI_AVAILABLE:raise RuntimeError("Real-ESRGAN macOS runtime unavailable. Select fast CPU mode. "+AI_STATUS)
        if mode!=MODES[2]:plan["scale"]="GPU"
        post,gpu_post=stage_filters(plan,sharp,denoise,grain,ow,oh,False)
        self.log("Assignment: "+ " ".join(f"{k}={v}" for k,v in plan.items())+" fps=CPU grain=CPU")
        self.log(f"Hardware: {GPU_NAME if plan['scale']=='GPU' else CPU_NAME}; FPS interpolation / grain: CPU")
        self.log(f"Чёткость {sharp}%, шумоподавление {denoise}%, зерно {grain}%; FPS {float(target_fps):.3f}")
        if target_fps>meta["fps"]:self.log("Интерполяция движения: CPU → GPU. Это не дублирование кадров; на склейках возможны артефакты.")
        self.log(f"Исходник {w}×{h}, {float(meta['fps']):.3f} FPS → {ow}×{oh}")
        if sample:self.log(f"Проба: {duration:.1f} сек. со времени {seek:.1f} сек.")
        if mode.startswith("ИИ") and max(w,h)>2560:
            raise RuntimeError("Нейросеть x4 на таком исходнике создаёт очень большие кадры. Используйте быстрый GPU-режим или предварительно уменьшите исходник до 1440p.")
        TMP.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="job-",dir=TMP) as temp_name:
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
                    self.neural(src,video,meta,(ow,oh),codec,seek,duration if sample else 0,mode==MODES[1],temp,target_fps,pre,post,gpu_post,(sharp,denoise,grain) if auto_balance else None)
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
    def neural(self,src,video,meta,target,codec,seek,duration,gentle,temp,target_fps,pre,post,gpu_post=False,auto_config=None):
        if not ENGINE.is_file() or not (MODELS/"realesrgan-x4plus.bin").is_file():raise RuntimeError("Не найден локальный движок Real-ESRGAN.")
        w,h=meta["w"],meta["h"];ow,oh=target;fps=str(target_fps)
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
            with Image.open(out/name) as im:enhanced=im.convert("RGB").resize((ow,oh),Image.Resampling.LANCZOS)
            if gentle:
                with Image.open(inp/name) as original:base=original.convert("RGB").resize((ow,oh),Image.Resampling.LANCZOS)
                enhanced=Image.blend(base,enhanced,.72)
            return enhanced.tobytes()
        with open(temp/"decode.log","wb") as dl,open(temp/"encode.log","wb") as el:
            dec=self.launch(dcmd,stdout=subprocess.PIPE,stderr=dl,bufsize=0)
            enc=None if auto_config else start_encoder(post,gpu_post,el)
            count=0;started=time.monotonic();frame_bytes=w*h*3
            batch=max(2,min(12, int(750_000_000/(w*h*16*3))))
            try:
                while True:
                    self.check();names=[]
                    for k in range(batch):
                        buf=bytearray()
                        while len(buf)<frame_bytes:
                            data=dec.stdout.read(frame_bytes-len(buf))
                            if not data:break
                            buf.extend(data)
                        if not buf:break
                        if len(buf)!=frame_bytes:raise RuntimeError("Неполный кадр при декодировании.")
                        name=f"{k:06d}.png";Image.frombytes("RGB",(w,h),bytes(buf)).save(inp/name,compress_level=1);names.append(name)
                    if not names:break
                    cmd=[ENGINE,"-i",inp,"-o",out,"-n","realesrgan-x4plus","-s","4","-t","256","-m","models","-g","0","-j","1:1:1","-f","png"]
                    self.progress(min(.98,count/total) if total else 0,f"Real-ESRGAN: {count}/{total or '?'} frames; processing batch {len(names)}...")
                    batch_start=time.monotonic();result=self.run_capture(cmd,cwd=ENGINE.parent)
                    batch_seconds=time.monotonic()-batch_start
                    if enc is None:
                        n=max(1,min(8,len(names),48*1024*1024//(ow*oh*3)))
                        data=b"".join(enhanced_frame(name) for name in names[:n])
                        post,gpu_post=self.balance_neural(data,n,ow,oh,fps,codec,*auto_config,batch_seconds/len(names))
                        del data
                        enc=start_encoder(post,gpu_post,el)
                    for name in names:
                        self.check();p=out/name
                        if not p.exists():raise RuntimeError("Модель не создала кадр: "+name+"\n"+result[-800:])
                        try:enc.stdin.write(enhanced_frame(name))
                        except BrokenPipeError:raise RuntimeError("Кодировщик остановился: "+(temp/"encode.log").read_text(errors="replace")[-1500:])
                        count+=1;(inp/name).unlink();p.unlink()
                    elapsed=max(.001,time.monotonic()-started);speed=count/elapsed
                    self.progress(min(.98,count/total) if total else 0,f"Real-ESRGAN: {count}/{total or '?'} кадров · {speed:.1f} кадр/с")
                dec.wait();self.check()
                if enc is None:raise RuntimeError("No video frames decoded.")
                enc.stdin.close();enc.wait();self.check()
                if dec.returncode or enc.returncode or not count:
                    raise RuntimeError("Ошибка декодирования/кодирования: "+(temp/"decode.log").read_text(errors="replace")[-1200:]+"\n"+(temp/"encode.log").read_text(errors="replace")[-1200:])
                self.log(f"Нейросеть обработала {count} кадров за {time.monotonic()-started:.1f} сек.")
            finally:
                if dec.stdout:dec.stdout.close()
                if enc is not None and enc.stdin and not enc.stdin.closed:
                    try:enc.stdin.close()
                    except OSError:pass

if __name__=="__main__":
    if "--cli" in sys.argv:
        if hasattr(sys.stdout,"reconfigure"): sys.stdout.reconfigure(encoding="utf-8",errors="replace")
        ap=argparse.ArgumentParser();ap.add_argument("--cli",action="store_true");ap.add_argument("input");ap.add_argument("output");ap.add_argument("--mode",choices=["neural","gentle","fast"],default="neural");ap.add_argument("--size",choices=["same","2x","1080","1440","4k"],default="2x");ap.add_argument("--sample",type=float,default=0);ap.add_argument("--cpu",action="store_true");ap.add_argument("--sharp",type=int,default=0);ap.add_argument("--denoise",type=int,default=0);ap.add_argument("--grain",type=int,default=0);ap.add_argument("--fps",choices=["same","30","60","120","2x"],default="same");a=ap.parse_args()
        mode=MODES[["neural","gentle","fast"].index(a.mode)];size=SIZES[["same","2x","1080","1440","4k"].index(a.size)]
        Job(print,lambda f,s:print(f"{f*100:.1f}% {s}",flush=True)).process(a.input,a.output,mode,size,CPU_H264,a.sample,sharp=a.sharp,denoise=a.denoise,grain=a.grain,fps_choice={"same":FPS_OPTIONS[0],"30":"30 FPS","60":"60 FPS","120":"120 FPS","2x":"x2"}[a.fps])
    else:
        from scale_ui import gui as queue_gui
        queue_gui(sys.modules[__name__])
