"""AI Scale - queue interface; UI independent of the processing core."""
from dataclasses import dataclass, field
from pathlib import Path
import os, threading, queue, tkinter as tk, re, time, math, subprocess, json, locale, sys, urllib.request, webbrowser
from tkinter import ttk, filedialog, messagebox
from tkinter.font import Font
from PIL import Image, ImageDraw, ImageTk

RELEASE_API="https://api.github.com/repos/isaacOXIN/XResora-IO/releases/latest"
RELEASE_PAGE="https://github.com/isaacOXIN/XResora-IO/releases/latest"

def installed_version():
    if getattr(sys,"frozen",False) and os.name=="nt":
        try:
            import ctypes
            from ctypes import wintypes
            dll=ctypes.WinDLL("version",use_last_error=True)
            dll.GetFileVersionInfoSizeW.argtypes=(wintypes.LPCWSTR,ctypes.POINTER(wintypes.DWORD));dll.GetFileVersionInfoSizeW.restype=wintypes.DWORD
            dll.GetFileVersionInfoW.argtypes=(wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p);dll.GetFileVersionInfoW.restype=wintypes.BOOL
            dll.VerQueryValueW.argtypes=(ctypes.c_void_p,wintypes.LPCWSTR,ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(wintypes.UINT));dll.VerQueryValueW.restype=wintypes.BOOL
            handle=wintypes.DWORD();size=dll.GetFileVersionInfoSizeW(sys.executable,ctypes.byref(handle))
            if size:
                data=ctypes.create_string_buffer(size);address=ctypes.c_void_p();length=wintypes.UINT()
                if dll.GetFileVersionInfoW(sys.executable,0,size,data) and dll.VerQueryValueW(data,"\\",ctypes.byref(address),ctypes.byref(length)) and length.value>=52:
                    fixed=ctypes.cast(address,ctypes.POINTER(wintypes.DWORD*13)).contents
                    if fixed[0]==0xFEEF04BD:return (fixed[2]>>16,fixed[2]&65535,fixed[3]>>16)
        except (OSError,ValueError,AttributeError):pass
    return (1,0,1)

APP_VERSION=installed_version()
VERSION_LABEL="v"+".".join(map(str,APP_VERSION))

def parse_release_version(data):
    if not isinstance(data,dict) or data.get("draft") or data.get("prerelease"):return None
    for key in ("tag_name","name"):
        match=re.search(r"(?<![\d.])v?(\d+)\.(\d+)\.(\d+)(?![\d.])",str(data.get(key,"")),re.I)
        if match:return tuple(int(n) for n in match.groups())
    return None

def check_latest_release(version=None,opener=None):
    try:
        request=urllib.request.Request(RELEASE_API,headers={"User-Agent":"XResora-IO-UpdateCheck/"+VERSION_LABEL,"Accept":"application/vnd.github+json"})
        with (opener or urllib.request.urlopen)(request,timeout=5) as response:
            newest=parse_release_version(json.loads(response.read(1024*1024)))
        if newest is None:return "failed",None
        return ("available" if newest>(APP_VERSION if version is None else version) else "current"),newest
    except Exception:return "failed",None

BG="#101217"; CARD="#191d25"; FIELD="#232936"; HOVER="#303b4d"
TEXT="#eef2fa"; MUTED="#a5afc2"; DIM="#768498"; ACC="#7c92ff"
ACC_H="#9eaeff"; DARK="#111726"; GREEN="#69d5b0"; CPU_BLUE="#78baff"; RED="#ffa2a2"
CODECS=("H.264 NVIDIA","H.265 HEVC NVIDIA","H.264 CPU (совместимый)","H.265 HEVC CPU")

@dataclass
class ProgressETA:
    started: float=0.0
    last_change: float=0.0
    last_fraction: float=0.0
    rate: float=0.0
    samples: int=0

    def reset(self,now=None):
        t=time.monotonic() if now is None else float(now)
        self.started=t;self.last_change=t;self.last_fraction=0.0;self.rate=0.0;self.samples=0

    def observe(self,fraction,now=None):
        t=time.monotonic() if now is None else float(now)
        f=max(0.0,min(1.0,float(fraction)))
        if f<=self.last_fraction:return
        elapsed=t-self.last_change
        # Tiny bursts from stage changes are not meaningful throughput samples.
        if elapsed>=.20:
            instant=(f-self.last_fraction)/elapsed
            if self.rate>0:
                instant=max(self.rate*.15,min(self.rate*5,instant))
                self.rate=.72*self.rate+.28*instant
            else:self.rate=instant
            self.samples+=1
            self.last_change=t;self.last_fraction=f
        elif self.samples==0:
            # Accumulate an initial fraction until enough time has passed.
            return

    def seconds(self,fraction,now=None):
        t=time.monotonic() if now is None else float(now)
        f=max(0.0,min(1.0,float(fraction)))
        elapsed=t-self.started
        if self.samples<2 or elapsed<1.0 or self.rate<=0 or f<.015 or f>=1:return None
        overall=f/max(.01,elapsed)
        # Combine a local smoothed rate with the overall throughput; a stalled
        # stage gradually lowers the estimate, rather than counting down to zero.
        speed=.68*self.rate+.32*overall
        return max(1.0,min(7*86400,(1-f)/max(.0000001,speed)))

def frame_counts(text):
    m=re.search(r"Frames:\s*(\d+)\s*/\s*(~?\d+|\?)",str(text),flags=re.I) or re.search(r"(\d+)\s*/\s*(~?\d+|\?)\s+(?:frames|кадр(?:ов|а)?)",str(text),flags=re.I)
    if m:return int(m.group(1)),m.group(2)
    return None

def display_phase(t):
    if t.state=="running":
        if t.phase in ("Остановка…","Отмена…"):return t.phase
        if t.frames_total:
            return f"{t.frames_done} / {t.frames_total} кадров"
        return "Обработка"
    return str(t.phase)[:60]

def eta_text(seconds):
    if seconds is None:return "Оценка…"
    n=max(1,math.ceil(seconds))
    if n>=3600:return f"~{n//3600}ч {(n%3600)//60}м {n%60}с"
    if n>=60:return f"~{n//60}м {n%60}с"
    return f"~{n}с"

def elapsed_text(seconds):
    n=max(0,round(seconds))
    if n>=3600:return f"{n//3600}\u0447 {(n%3600)//60}\u043c {n%60}\u0441"
    if n>=60:return f"{n//60}\u043c {n%60}\u0441"
    return f"{n}\u0441"

@dataclass(eq=False)
class Task:
    src: str
    dst: str
    mode: str
    size: str
    codec: str
    fps: str
    sharp: int=0
    denoise: int=0
    grain: int=0
    device: str="Авто"
    sample: int=0
    state: str="waiting"
    pct: float=0
    phase: str="В очереди"
    result: str=""
    chosen_device: str=""
    assignments: dict=field(default_factory=dict)
    measured_assignments: dict=field(default_factory=dict)
    eta: ProgressETA=field(default_factory=ProgressETA)
    frames_done: int=0
    frames_total: str=""
    render_seconds: float | None=None
    auto_output: bool=False

def dark_title(root):
    """Style the actual native Tk wrapper HWND, never OS-wide settings."""
    try:
        import ctypes
        from ctypes import wintypes
        user=ctypes.windll.user32;dwm=ctypes.windll.dwmapi
        user.GetAncestor.argtypes=(wintypes.HWND,wintypes.UINT)
        user.GetAncestor.restype=wintypes.HWND
        user.GetParent.argtypes=(wintypes.HWND,)
        user.GetParent.restype=wintypes.HWND
        dwm.DwmSetWindowAttribute.argtypes=(wintypes.HWND,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD)
        dwm.DwmSetWindowAttribute.restype=ctypes.c_long
        hwnd=user.GetAncestor(root.winfo_id(),2) or user.GetParent(root.winfo_id()) or root.winfo_id()
        results={}
        for attr,val in ((20,1),(34,0x00171210),(35,0x00171210),(36,0x00faf2ee)):
            v=ctypes.c_int(val)
            results[attr]=dwm.DwmSetWindowAttribute(hwnd,attr,ctypes.byref(v),ctypes.sizeof(v))
        if results.get(20)!=0:
            v=ctypes.c_int(1);results[19]=dwm.DwmSetWindowAttribute(hwnd,19,ctypes.byref(v),ctypes.sizeof(v))
        root._dwm_results=results
        if not getattr(root,"_native_icon_handles",None):set_native_icons(root,hwnd)
    except Exception:
        pass

def set_native_icons(root,hwnd):
    """Install both Windows small and large icon handles from the multi-size ICO."""
    try:
        import ctypes
        from ctypes import wintypes
        user=ctypes.windll.user32
        user.LoadImageW.argtypes=(wintypes.HINSTANCE,wintypes.LPCWSTR,wintypes.UINT,ctypes.c_int,ctypes.c_int,wintypes.UINT)
        user.LoadImageW.restype=wintypes.HANDLE
        user.SendMessageW.argtypes=(wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM)
        user.SendMessageW.restype=ctypes.c_ssize_t
        user.GetSystemMetrics.argtypes=(ctypes.c_int,)
        user.GetSystemMetrics.restype=ctypes.c_int
        icon=str(Path(__file__).with_name("AI Scale.ico"))
        handles={}
        for kind,xmetric,ymetric in ((0,49,50),(1,11,12)):
            w,h=64,64
            handle=user.LoadImageW(None,icon,1,w,h,0x10)
            if handle:
                user.SendMessageW(hwnd,0x80,kind,handle)
                handles[kind]=(int(handle),w,h,int(user.SendMessageW(hwnd,0x7f,kind,0)))
        if handles:root._native_icon_handles=handles
    except Exception:pass

def refresh_title(root,event=None):
    if event is not None and event.widget is not root:return
    if getattr(root,"_title_pending",False):return
    root._title_pending=True
    def apply():
        root._title_pending=False
        if root.winfo_exists():dark_title(root)
    root.after_idle(apply)

def commit_active_number(widget,event=None):
    try:
        root=widget.winfo_toplevel();editor=getattr(root,"_number_editor",None)
        if not editor or not editor.editing:return
        clicked=event.widget if event is not None else widget
        if clicked is editor or str(clicked).startswith(str(editor)+"."):return
        editor.commit()
    except tk.TclError:pass


# UI language is independent from the canonical settings exchanged with the engine.
_TRANSLATIONS = {"ИИ — быстро":"AI - fast","Локальное улучшение видео  /  Real-ESRGAN":"Local video enhancement  /  Real-ESRGAN","Параметры":"Settings","Устройство обработки":"Processing device","Обработка":"Processing","Разрешение":"Resolution","Кодек":"Codec","Частота кадров":"Frame rate","Чёткость":"Sharpness","Шумоподавление":"Denoise","Зерно":"Grain","Результат":"Output","Путь…":"Browse…","Применить к видео":"Apply to video","Очередь":"Queue","+ Добавить видео":"+ Add videos","Проба 1 сек":"1s preview","Кадр":"Frame","Открыть результат":"Open output","Стоп очереди":"Stop queue","▶  Запустить очередь":"▶  Start queue","Настройки для новых видео":"Settings for new videos","Добавьте видео для обработки":"Add videos to process","0 видео":"0 videos","Авто":"Auto","Всё на GPU":"All on GPU","Всё на CPU":"All on CPU","Своё":"Custom","ИИ — чёткие детали":"AI — sharp details","ИИ — бережный":"AI — gentle","Быстро — чёткость (без ИИ)":"Fast — sharpness (no AI)","Быстро — чёткость GPU (без ИИ)":"Fast — GPU sharpness (no AI)","Исходное разрешение":"Original resolution","x2 (до 4K)":"x2 (up to 4K)","Как в исходнике":"Original frame rate","H.264 CPU (совместимый)":"H.264 CPU (compatible)","Распределение по тесту на ролике  •  FPS/зерно CPU":"Balanced by a clip test  •  FPS/grain on CPU","ИИ/масштаб/фильтры GPU  •  FPS/зерно CPU":"AI/scale/filters on GPU  •  FPS/grain on CPU","Масштаб и фильтры CPU  •  нейросеть только GPU":"Scale and filters on CPU  •  AI only on GPU","Нажмите метку GPU/CPU у параметра для переключения":"Click a GPU/CPU label to switch its device","Выбрать видео":"Select videos","Видео":"Videos","Все файлы":"All files","Сохранить результат":"Save output","Настройки задания сохранены":"Job settings saved","Путь результата":"Output path","Проба 1 секунда добавлена в очередь":"1-second preview added to queue","Отмена предпросмотра…":"Cancelling preview…","Предпросмотр кадра…":"Generating frame preview…","Кадр готов":"Frame ready","Предпросмотр отменён":"Preview cancelled","XResora IO • Предпросмотр кадра":"XResora IO • Frame preview","Закрыть":"Close","Открыть файл":"Open file","Файл результата не найден":"Output file not found","Не удалось открыть папку результата":"Could not open output folder","Очередь завершена":"Queue complete","Подготовка":"Preparing","Остановлено":"Stopped","Остановка…":"Stopping…","Отмена…":"Cancelling…","Отменено":"Cancelled","Останавливаю текущую обработку…":"Stopping current job…","Готово":"Done","Очередь остановлена. Можно продолжить.":"Queue stopped. Ready to resume.","Обработка отменена":"Processing cancelled","Ошибка обработки — выберите видео":"Processing error — select the video","Отменить предпросмотр и закрыть приложение?":"Cancel the preview and close the application?","Остановить текущую обработку и закрыть приложение?":"Stop the current job and close the application?","Отменить кадр":"Cancel frame","Добавьте видео. Параметры каждого задания можно изменить отдельно.":"Add videos. Each job's settings can be changed separately.","Добавьте видео через «Добавить видео».\nПараметры каждого задания можно изменить отдельно.":"Add videos using “Add videos”.\nEach job's settings can be changed separately.","Отменить":"Cancel","Оценка…":"Estimating…","В очереди":"Queued","Результат не может совпадать с исходным видео.":"Output must differ from the source video.","В файле нет видео.":"No video stream in the file.","Не удалось определить частоту кадров.":"Could not determine the frame rate.","Не удалось подобрать свободное имя файла.":"Could not find an unused output filename.","Отменено.":"Cancelled.","Исходный видеофайл не найден.":"Source video not found.","Выберите новое имя; исходник не перезаписывается.":"Choose a new output filename; the source will not be overwritten.","Нейросеть x4 на таком исходнике создаёт очень большие кадры. Используйте быстрый GPU-режим или предварительно уменьшите исходник до 1440p.":"4x AI processing produces very large frames at this source resolution. Use fast GPU mode or reduce the source to 1440p first.","Размер результата не совпал с настройкой.":"Output resolution did not match the selected setting.","Не все аудиодорожки сохранены.":"Not all audio tracks were preserved.","Не совпала запрошенная частота кадров.":"Output frame rate did not match the requested value.","Выходной файл уже существует.":"The output file already exists.","Не найден локальный движок Real-ESRGAN.":"The local Real-ESRGAN engine was not found.","Неполный кадр при декодировании.":"Incomplete frame during decoding.","Сохраняю звук и видео…":"Saving audio and video…"}
_TRANSLATIONS.update({
    "\u041f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 \u0432\u0435\u0440\u0441\u0438\u0438":"Checking version",
    "\u0410\u043a\u0442\u0443\u0430\u043b\u044c\u043d\u043e":"Up to date",
    "\u0414\u043e\u0441\u0442\u0443\u043f\u043d\u043e \u043e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u0435":"Update available",
    "\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u043f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c":"Could not check",
    "\u041f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u043e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u044f":"Check for updates",
})

def _config_file():
    override=os.environ.get("XRESORA_CONFIG_DIR")
    home=Path(override) if override else Path(os.environ.get("LOCALAPPDATA") or (Path.home()/".config"))/"XResora IO"
    return home/"settings.json"
def _load_language():
    override=os.environ.get("XRESORA_LANGUAGE","").lower()
    if override in ("en","ru"):return override
    try:
        lang=json.loads(_config_file().read_text(encoding="utf-8")).get("language")
        if lang in ("en","ru"):return lang
    except (OSError,ValueError,TypeError):pass
    try:
        loc=locale.getlocale()[0] or ""
        if os.name=="nt":
            import ctypes
            code=ctypes.windll.kernel32.GetUserDefaultUILanguage()
            if code&0x3ff==0x19:return "ru"
        return "ru" if loc.lower().startswith(("ru","russian")) else "en"
    except Exception:return "ru"
LANGUAGE=_load_language()
def _read_preferences():
    try:
        data=json.loads(_config_file().read_text(encoding="utf-8"))
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError,TypeError):return {}

def _write_preference(key,value):
    tmp=None
    try:
        path=_config_file();path.parent.mkdir(parents=True,exist_ok=True)
        data=_read_preferences()
        if data.get(key)==value:return
        data[key]=value
        tmp=path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
        tmp.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
        tmp.replace(path)
    except (OSError,ValueError,TypeError):pass
    finally:
        if tmp is not None:
            try:tmp.unlink(missing_ok=True)
            except OSError:pass

def _save_language():
    if os.environ.get("XRESORA_LANGUAGE"):return
    _write_preference("language",LANGUAGE)

def _valid_rect(value):
    """Validate a saved screen or work-area rectangle."""
    try:
        if not isinstance(value,(list,tuple)) or len(value)!=4:return None
        rect=tuple(int(n) for n in value)
        if any(abs(n)>1000000 for n in rect) or rect[2]<=rect[0] or rect[3]<=rect[1]:return None
        return rect
    except (ValueError,TypeError,OverflowError):return None

def _fit_window(rect,work,source_work=None,dpi_ratio=1.0):
    """Move a rectangle into a monitor work area using signed screen coordinates."""
    l,t,r,b=work;left,top,right,bottom=rect
    old=source_work or work
    ow,oh=max(1,old[2]-old[0]),max(1,old[3]-old[1])
    width,height=r-l,b-t
    w=min(width,max(1,round((right-left)*dpi_ratio)))
    h=min(height,max(1,round((bottom-top)*dpi_ratio)))
    # Preserve the relative position if monitor geometry changes.
    x=l+round((left-old[0])*width/ow)
    y=t+round((top-old[1])*height/oh)
    x=max(l,min(x,r-w));y=max(t,min(y,b-h))
    return (x,y,x+w,y+h)

class _WinWindow:
    """Native window and monitor geometry in the current Windows DPI context."""
    def __init__(self,root):
        import ctypes
        from ctypes import wintypes as w
        self.ctypes=ctypes;self.w=w;self.root=root
        self.u=ctypes.windll.user32
        self.u.GetAncestor.argtypes=(w.HWND,w.UINT);self.u.GetAncestor.restype=w.HWND
        self.u.GetWindowRect.argtypes=(w.HWND,ctypes.POINTER(w.RECT));self.u.GetWindowRect.restype=w.BOOL
        self.u.IsZoomed.argtypes=(w.HWND,);self.u.IsZoomed.restype=w.BOOL
        self.u.IsIconic.argtypes=(w.HWND,);self.u.IsIconic.restype=w.BOOL
        self.u.ShowWindow.argtypes=(w.HWND,ctypes.c_int);self.u.ShowWindow.restype=w.BOOL
        self.u.SetWindowPos.argtypes=(w.HWND,w.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,w.UINT)
        self.u.SetWindowPos.restype=w.BOOL
        self.u.MonitorFromWindow.argtypes=(w.HWND,w.DWORD);self.u.MonitorFromWindow.restype=w.HANDLE
        class MonitorInfo(ctypes.Structure):
            _fields_=[("cbSize",w.DWORD),("rcMonitor",w.RECT),("rcWork",w.RECT),("dwFlags",w.DWORD),("szDevice",w.WCHAR*32)]
        self.MonitorInfo=MonitorInfo
        self.u.GetMonitorInfoW.argtypes=(w.HANDLE,ctypes.POINTER(MonitorInfo));self.u.GetMonitorInfoW.restype=w.BOOL
        self.proc_type=ctypes.WINFUNCTYPE(w.BOOL,w.HANDLE,w.HDC,ctypes.POINTER(w.RECT),w.LPARAM)
        self.u.EnumDisplayMonitors.argtypes=(w.HDC,ctypes.POINTER(w.RECT),self.proc_type,w.LPARAM)
        self.u.EnumDisplayMonitors.restype=w.BOOL
        self.get_dpi=getattr(self.u,"GetDpiForWindow",None)
        if self.get_dpi:
            self.get_dpi.argtypes=(w.HWND,);self.get_dpi.restype=w.UINT
    def hwnd(self):
        return self.u.GetAncestor(self.root.winfo_id(),2) or self.root.winfo_id()
    @staticmethod
    def rect(r):
        return (int(r.left),int(r.top),int(r.right),int(r.bottom))
    def monitor_info(self,handle):
        m=self.MonitorInfo();m.cbSize=self.ctypes.sizeof(m)
        if not self.u.GetMonitorInfoW(handle,self.ctypes.byref(m)):return None
        return {"name":str(m.szDevice),"work":self.rect(m.rcWork),"bounds":self.rect(m.rcMonitor),"primary":bool(m.dwFlags&1)}
    def monitors(self):
        result=[]
        @self.proc_type
        def add(m,_dc,_rect,_data):
            value=self.monitor_info(m)
            if value:result.append(value)
            return True
        self.u.EnumDisplayMonitors(None,None,add,0)
        return result
    def read(self):
        hwnd=self.hwnd()
        if self.u.IsIconic(hwnd) or self.root.state()=="withdrawn":return None
        r=self.w.RECT()
        if not self.u.GetWindowRect(hwnd,self.ctypes.byref(r)):return None
        monitor=self.monitor_info(self.u.MonitorFromWindow(hwnd,2))
        if not monitor:return None
        return {"rect":self.rect(r),"monitor":monitor,"maximized":bool(self.u.IsZoomed(hwnd)),
                "fullscreen":bool(self.root.tk.getboolean(self.root.attributes("-fullscreen"))),
                "dpi":int(self.get_dpi(hwnd) or 96) if self.get_dpi else 96}
    def maximize(self):
        self.u.ShowWindow(self.hwnd(),3)
    def move(self,rect):
        l,t,r,b=rect
        if not self.u.SetWindowPos(self.hwnd(),None,l,t,r-l,b-t,0x0014):raise OSError("SetWindowPos failed")

class WindowPlacement:
    """Persist the main window's monitor, normal geometry and display state."""
    def __init__(self,root):
        self.root=root;self.native=None;self.normal=None;self.last=None
        self.pending=None;self.restoring=True
        self.restore_after=None;self.finish_after=None
        if os.name!="nt" or os.environ.get("XRESORA_HEADLESS_TEST")=="1":return
        try:self.native=_WinWindow(root)
        except Exception:return
        saved=_read_preferences().get("window")
        self.saved=saved if isinstance(saved,dict) else {}
        self.initial_alpha=None
        if _valid_rect(self.saved.get("rect")):
            try:
                self.initial_alpha=float(root.attributes("-alpha"))
                root.attributes("-alpha",0)
            except (tk.TclError,ValueError,TypeError):self.initial_alpha=None
        root.bind("<Configure>",self.changed,add="+")
        root.bind("<Destroy>",self.destroyed,add="+")
        # Apply native geometry after Tk maps and sizes its wrapper.
        self.restore_after=root.after(100,self.restore)
    def destroyed(self,event):
        if event.widget is not self.root:return
        for timer in (self.pending,self.restore_after,self.finish_after):
            if timer is not None:
                try:self.root.after_cancel(timer)
                except tk.TclError:pass
        self.pending=self.restore_after=self.finish_after=None
        self.native=None
    def restore(self):
        self.restore_after=None
        if not self.native:return
        try:
            self.root.update_idletasks()
            monitors=self.native.monitors()
            saved=self.saved
            rect=_valid_rect(saved.get("rect"))
            if rect and monitors:
                monitor=next((m for m in monitors if m["name"]==saved.get("monitor")),None)
                if monitor is None:monitor=next((m for m in monitors if m["primary"]),monitors[0])
                source=_valid_rect(saved.get("normal_work")) or monitor["work"]
                fitted=_fit_window(rect,monitor["work"],source)
                self.native.move(fitted)
                self.root.update_idletasks()
                current=self.native.read()
                if current:
                    try:
                        old_dpi=int(saved.get("dpi",96))
                        ratio=max(.5,min(2.0,current["dpi"]/max(1,old_dpi)))
                    except (ValueError,TypeError,ZeroDivisionError,OverflowError):ratio=1.0
                    if abs(ratio-1)>.01:
                        self.native.move(_fit_window(rect,monitor["work"],source,ratio))
                        self.root.update_idletasks()
                self.normal=self.native.read()
                if saved.get("maximized") is True:self.native.maximize()
                if saved.get("fullscreen") is True:
                    self.root.attributes("-fullscreen",True)
                    self.root.update_idletasks()
                    self.native.move(monitor["bounds"])
            else:self.normal=self.native.read()
        except (OSError,tk.TclError,ValueError,TypeError,AttributeError):pass
        finally:
            self.finish_after=self.root.after(250,self.finish_restore)
    def finish_restore(self):
        self.finish_after=None
        if self.initial_alpha is not None:
            try:self.root.attributes("-alpha",self.initial_alpha)
            except tk.TclError:pass
        self.restoring=False
        self.capture()
        self.schedule()
    def capture(self):
        if not self.native or self.restoring:return
        try:
            cur=self.native.read()
            if not cur:return
            if not cur["maximized"] and not cur["fullscreen"]:
                if self.last and self.last.get("fullscreen") and self.normal:
                    target=self.normal["rect"]
                    if cur["rect"]!=target:
                        self.native.move(target)
                        cur=self.native.read() or cur
                self.normal=cur
            normal=self.normal or cur
            self.last={"rect":list(normal["rect"]),"normal_work":list(normal["monitor"]["work"]),
                       "monitor":cur["monitor"]["name"],"maximized":cur["maximized"],
                       "fullscreen":cur["fullscreen"],"dpi":normal["dpi"]}
        except (OSError,tk.TclError,ValueError,TypeError):pass
    def changed(self,event):
        if event.widget is not self.root or self.restoring:return
        self.capture();self.schedule()
    def schedule(self):
        if not self.native or self.restoring:return
        if self.pending is not None:
            try:self.root.after_cancel(self.pending)
            except tk.TclError:pass
        self.pending=self.root.after(500,self.save)
    def save(self):
        if self.pending is not None:
            try:self.root.after_cancel(self.pending)
            except tk.TclError:pass
        self.pending=None
        if not self.native or self.restoring:return
        self.capture()
        if self.last:_write_preference("window",self.last)


def tr(text):
    s=str(text)
    if LANGUAGE!="en" or not s:return s
    if s in _TRANSLATIONS:return _TRANSLATIONS[s]
    # Choice checkmarks are decoration, never part of the backend values.
    for prefix in ("✓  ","    "):
        if s.startswith(prefix):return prefix+tr(s[len(prefix):])
    for prefix,english in (
        ("Видео: ","Video: "),("Добавлено: ","Added: "),("Предпросмотр кадра: ","Frame preview: "),
        ("Предпросмотр кадра  •  ","Frame preview  •  "),("Кадр сохранён: ","Frame saved: "),
        ("Ошибка предпросмотра: ","Preview error: "),("Готово: ","Done: "),
        ("Ошибка процесса:\n","Process error:\n"),("Временный файл уже существует: ","A temporary file already exists: "),
        ("Модель не создала кадр: ","Model did not produce a frame: "),("Кодировщик остановился: ","Encoder stopped: "),
        ("Ошибка декодирования/кодирования: ","Decoding/encoding error: ")):
        if s.startswith(prefix):return english+tr(s[len(prefix):])
    m=re.fullmatch(r"(\d+) видео\s*•\s*(\d+) готово",s)
    if m:
        n=int(m.group(1));return f"{n} {'video' if n==1 else 'videos'}   •   {m.group(2)} done"
    if re.fullmatch(r"\d+ / (~?\d+|\?) кадров",s):return s.replace(" кадров"," frames")
    s=s.replace("Оценка…","Estimating…") if s.startswith(tuple(str(x) for x in range(10))) and "%" in s else s
    if re.search(r"(?:~|%.*)\d+[чмс]",s):
        s=re.sub(r"(?<=\d)ч\b","h",s);s=re.sub(r"(?<=\d)м\b","m",s);s=re.sub(r"(?<=\d)с\b","s",s)
    if "  •  " in s:
        parts=s.split("  •  ")
        parts=[_TRANSLATIONS.get(part,part) for part in parts]
        if parts[-1]=="проба":parts[-1]="preview"
        s="  •  ".join(parts).replace("Резк. ","Sharp. ").replace("/шум ","/noise ")
        # Device description may include an arrow and the measured choice.
        for key in ("Авто","Всё на GPU","Всё на CPU","Своё"):
            s=s.replace("  •  "+key+" → ","  •  "+_TRANSLATIONS[key]+" → ")
    return s

class LocalLabel(tk.Label):
    """Keep original text and variables intact while rendering translated text."""
    def __init__(self,master,**kw):
        self._locale_source=kw.get("text","")
        self._locale_var=kw.get("textvariable")
        self._locale_trace=None;self._locale_display=None
        if self._locale_var is not None and hasattr(self._locale_var,"trace_add"):
            self._locale_display=tk.StringVar(master=master,value=tr(self._locale_var.get()))
            kw["textvariable"]=self._locale_display
        if "text" in kw:kw["text"]=tr(kw["text"])
        super().__init__(master,**kw)
        if self._locale_display is not None:
            self._locale_trace=self._locale_var.trace_add("write",lambda *_:self.refresh_translation())
            self.bind("<Destroy>",self._remove_translation,add="+")
    def _remove_translation(self,e):
        if e.widget is self and self._locale_trace:
            try:self._locale_var.trace_remove("write",self._locale_trace)
            except tk.TclError:pass
            self._locale_trace=None
    def refresh_translation(self):
        try:
            if self._locale_display is not None:
                self._locale_display.set(tr(self._locale_var.get()))
            else:
                super().configure(text=tr(self._locale_source))
        except tk.TclError:pass
    def configure(self,cnf=None,**kw):
        if isinstance(cnf,dict):
            kw={**cnf,**kw};cnf=None
        if "text" in kw:
            self._locale_source=kw["text"];kw["text"]=tr(kw["text"])
        return super().configure(cnf,**kw)
    config=configure

class FlatButton(LocalLabel):
    def __init__(self,master,text,command,primary=False,quiet=False,danger=False,**kw):
        self.normal=GREEN if primary else (CARD if quiet else FIELD)
        self.over="#a0e6cf" if primary else HOVER
        self.fg=DARK if primary else TEXT
        self.danger=danger;self.primary=primary
        if danger:self.normal=CPU_BLUE;self.over="#a5d3ff";self.fg=DARK
        self.command=command
        self.enabled=True
        super().__init__(master,text=text,bg=self.normal,fg=self.fg,
                         font=("Segoe UI Semibold",10),padx=14,pady=9,
                         cursor="hand2",takefocus=1,**kw)
        self.bind("<Enter>",lambda e:self.paint(True))
        self.bind("<Leave>",lambda e:self.paint(False))
        self.bind("<Button-1>",lambda e:self.run())
        self.bind("<Return>",lambda e:self.run())
        self.bind("<space>",lambda e:self.run())
    def paint(self,over=False):
        self.configure(bg=(self.over if over else self.normal) if self.enabled else (FIELD if self.danger or self.primary else self.normal),
                       fg=self.fg if self.enabled else DIM)
    def run(self):
        commit_active_number(self)
        if self.enabled:
            self.command()
    def enable(self,on):
        self.enabled=bool(on)
        self.paint()
        self.configure(cursor="hand2" if self.enabled else "arrow")

def label(parent,text="",size=10,fg=TEXT,bg=CARD,bold=False,**kw):
    return LocalLabel(parent,text=text,bg=bg,fg=fg,
                    font=("Segoe UI Semibold" if bold else "Segoe UI",size),**kw)

class Choice(tk.Frame):
    """Flat, focusable dropdown with a custom dark popup."""
    def __init__(self,parent,var,values,change=None):
        super().__init__(parent,bg=FIELD,takefocus=1,cursor="hand2",highlightthickness=0)
        self.var=var; self.values=tuple(values); self.change=change; self.popup=None; self.hovered=False; self.focused=False; self.hover_pending=False
        self.caption=label(self,fg=TEXT,bg=FIELD,textvariable=var,anchor="w")
        self.caption.pack(side="left",fill="x",expand=True,padx=(10,6),pady=9)
        self.arrow=tk.Canvas(self,width=24,height=18,bg=FIELD,bd=0,highlightthickness=0)
        self.arrow.pack(side="right",padx=(0,6))
        self.paint()
        for w in (self,self.caption,self.arrow):
            w.bind("<Button-1>",self.toggle)
            w.bind("<Enter>",self.hover_event)
            w.bind("<Leave>",self.hover_event)
        self.bind("<FocusIn>",lambda e:self.focus_changed(True))
        self.bind("<FocusOut>",lambda e:self.focus_changed(False))
        self.bind("<Return>",self.toggle)
        self.bind("<space>",self.toggle)
        self.bind("<Down>",lambda e:self.step(1))
        self.bind("<Up>",lambda e:self.step(-1))
    def hover_event(self,event=None):
        if not self.hover_pending:
            self.hover_pending=True;self.after_idle(self.check_hover)
    def check_hover(self):
        self.hover_pending=False
        if not self.winfo_exists():return
        x,y=self.winfo_pointerxy();rx,ry=self.winfo_rootx(),self.winfo_rooty()
        hovered=rx<=x<rx+self.winfo_width() and ry<=y<ry+self.winfo_height()
        if hovered!=self.hovered:self.hovered=hovered;self.paint()
    def focus_changed(self,on):
        self.focused=on;self.paint()
    def paint(self,over=False):
        over=over or self.hovered or self.focused
        color=HOVER if over or self.popup else FIELD
        for w in (self,self.caption,self.arrow):w.configure(bg=color)
        self.arrow.delete("all")
        coords=(7,11,12,6,17,11) if self.popup else (7,6,12,11,17,6)
        self.arrow.create_line(*coords,fill=ACC_H if over or self.popup else MUTED,width=2,capstyle=tk.ROUND,joinstyle=tk.ROUND)
    def step(self,delta):
        try:i=self.values.index(self.var.get())
        except ValueError:i=0
        self.pick(self.values[max(0,min(len(self.values)-1,i+delta))])
        return "break"
    def pick(self,val):
        self.var.set(val);self.close()
        if self.change:self.change()
        return "break"
    def close(self,event=None):
        if self.popup:
            try:self.popup.grab_release();self.popup.destroy()
            except tk.TclError:pass
            self.popup=None
            root=self.winfo_toplevel()
            if getattr(root,"_ai_popup",None) is self:root._ai_popup=None
        self.paint()
        return "break"
    def toggle(self,event=None):
        commit_active_number(self,event)
        if self.popup:return self.close()
        self.focus_set()
        root=self.winfo_toplevel()
        previous=getattr(root,"_ai_popup",None)
        if previous and previous is not self:previous.close()
        root._ai_popup=self
        self.popup=tk.Frame(root,bg=FIELD,takefocus=1,highlightthickness=0,bd=0)
        win=self.popup
        self.paint(True)
        width=max(1,self.winfo_width())
        height=len(self.values)*34+8
        x=self.winfo_rootx()-root.winfo_rootx()
        y=self.winfo_rooty()-root.winfo_rooty()+self.winfo_height()+3
        if y+height>root.winfo_height():y=self.winfo_rooty()-root.winfo_rooty()-height-3
        win.place(x=max(0,x),y=max(0,y),width=width,height=height)
        win.lift()
        pane=tk.Frame(win,bg=FIELD);pane.pack(fill="both",expand=True,padx=4,pady=4)
        selected=self.var.get()
        rows=[]
        def paint_rows(idx):
            for i,w in enumerate(rows):w.configure(bg=HOVER if i==idx else FIELD,fg=ACC_H if self.values[i]==selected else TEXT)
        idx=[self.values.index(selected) if selected in self.values else 0]
        def nav(delta):
            idx[0]=(idx[0]+delta)%len(rows);paint_rows(idx[0]);return "break"
        for i,val in enumerate(self.values):
            w=label(pane,("✓  " if val==selected else "    ")+val,10,TEXT,FIELD,anchor="w",cursor="hand2",padx=10,pady=7)
            w.pack(fill="x",expand=True)
            rows.append(w)
            w.bind("<Enter>",lambda e,j=i:(idx.__setitem__(0,j),paint_rows(j)))
            w.bind("<Button-1>",lambda e,v=val:self.pick(v))
        paint_rows(idx[0])
        win.bind("<Down>",lambda e:nav(1))
        win.bind("<Up>",lambda e:nav(-1))
        win.bind("<Return>",lambda e:self.pick(self.values[idx[0]]))
        win.bind("<Escape>",self.close)
        win.bind("<Button-1>",lambda e:self.close() if e.widget is win and not (0<=e.x<width and 0<=e.y<height) else None)
        win.update_idletasks();win.grab_set();win.focus_set()
        return "break"

def choice(parent,var,values,change=None):
    return Choice(parent,var,values,change)

class Slider(tk.Canvas):
    """Filled track and high-contrast visible thumb, including at zero."""
    def __init__(self,parent,var):
        super().__init__(parent,height=26,bg=CARD,highlightthickness=0,bd=0,takefocus=1,cursor="hand2")
        self.var=var;self.focused=False;self.hovered=False
        self.trace=var.trace_add("write",lambda *_:self.draw())
        self.bind("<Configure>",lambda e:self.draw())
        self.bind("<Button-1>",self.slide)
        self.bind("<B1-Motion>",self.slide)
        self.bind("<Left>",lambda e:self.adjust(-1))
        self.bind("<Right>",lambda e:self.adjust(1))
        self.bind("<Home>",lambda e:self.change_value(0))
        self.bind("<End>",lambda e:self.change_value(100))
        self.bind("<FocusIn>",lambda e:self.focus(True))
        self.bind("<FocusOut>",lambda e:self.focus(False))
        self.bind("<Enter>",lambda e:self.hover(True))
        self.bind("<Leave>",lambda e:self.hover(False))
        self.bind("<Destroy>",lambda e:var.trace_remove("write",self.trace))
    def focus(self,on):
        self.focused=on;self.draw()
    def hover(self,on):
        self.hovered=on;self.draw()
    def change_value(self,value):
        self.var.set(max(0,min(100,round(value))));return "break"
    def adjust(self,delta):
        return self.change_value(self.var.get()+delta)
    def slide(self,e):
        commit_active_number(self,e)
        self.focus_set()
        self.change_value((e.x-9)*100/max(1,self.winfo_width()-18))
    def draw(self):
        self.delete("all")
        left=9;right=max(left+1,self.winfo_width()-9);y=13
        x=left+(right-left)*self.var.get()/100
        self.create_rectangle(left,y-2,right,y+2,fill="#394457",outline="")
        if x>left:self.create_rectangle(left,y-2,x,y+2,fill=ACC,outline="")
        self.create_rectangle(x-9,y-5,x+9,y+5,fill=ACC_H if self.hovered or self.focused else "#879bc9",outline="")

class EntryKeys:
    """Layout-independent shortcuts; no native subclass or global keyboard hook."""
    VK={65:"a",67:"c",86:"v",88:"x",90:"z",89:"y"}
    CONTROL={"\x01":"a","\x03":"c","\x16":"v","\x18":"x","\x1a":"z","\x19":"y"}
    KEY={"a":"a","c":"c","v":"v","x":"x","z":"z","y":"y",
         "ф":"a","с":"c","м":"v","ч":"x","я":"z","н":"y",
         "cyrillic_ef":"a","cyrillic_es":"c","cyrillic_em":"v",
         "cyrillic_che":"x","cyrillic_ya":"z","cyrillic_en":"y"}
    def __init__(self,entry):
        self.entry=entry;self.undo=[];self.redo=[];self.expected=entry.get()
        entry.bind("<Control-KeyPress>",self.control,add="+")
        entry.bind("<KeyPress>",self.key,add="+")
    def sync(self):
        current=self.entry.get()
        if current!=self.expected:
            self.undo.clear();self.redo.clear();self.expected=current
        return current
    def snapshot(self,old):
        try:
            now=self.entry.get()
            if now!=old:
                self.undo.append(old);del self.undo[:-50];self.redo.clear()
            self.expected=now
        except tk.TclError:pass
    def replace(self,value):
        self.entry.delete(0,"end");self.entry.insert(0,value)
        self.entry.icursor("end");self.expected=value
    def selected_range(self):
        e=self.entry
        try:
            return (e.index("sel.first"),e.index("sel.last")) if e.selection_present() else None
        except tk.TclError:return None
    def copy(self):
        selected=self.selected_range()
        if not selected:return False
        e=self.entry
        try:
            e.clipboard_clear();e.clipboard_append(e.get()[selected[0]:selected[1]])
            return True
        except tk.TclError:return False
    def cut(self):
        selected=self.selected_range()
        if selected and self.copy():self.entry.delete(*selected)
    def paste(self):
        e=self.entry
        try:text=e.clipboard_get()
        except tk.TclError:return
        selected=self.selected_range()
        if selected:e.delete(*selected)
        e.insert("insert",str(text).replace("\r\n"," ").replace("\n"," ").replace("\r"," "))
    def action(self,k,state=4):
        e=self.entry
        if not e.winfo_exists():return "break"
        current=self.sync();mode=str(e.cget("state"))
        if mode=="disabled":return "break"
        if k=="a":
            e.selection_range(0,"end");e.icursor("end");return "break"
        if k=="c":
            self.copy();return "break"
        if mode=="readonly":return "break"
        if k in ("x","v"):
            self.cut() if k=="x" else self.paste()
            self.snapshot(current);return "break"
        if k=="z" and not state&1:
            if self.undo:
                self.redo.append(current);self.replace(self.undo.pop())
            return "break"
        if k=="y" or (k=="z" and state&1):
            if self.redo:
                self.undo.append(current);self.replace(self.redo.pop())
            return "break"
    def control(self,event):
        char=str(getattr(event,"char",""))
        key=(self.VK.get(getattr(event,"keycode",-1)) or
             self.KEY.get(str(getattr(event,"keysym","")).lower()) or
             self.KEY.get(char.lower()) or self.CONTROL.get(char))
        if key:return self.action(key,int(getattr(event,"state",4)))
        return None
    def key(self,event):
        state=int(getattr(event,"state",0))
        if state&4:
            handled=self.control(event)
            if handled:return handled
        current=self.sync()
        if str(self.entry.cget("state"))=="normal":
            self.entry.after_idle(lambda old=current:self.snapshot(old))
    def test_key(self,keycode,keysym,state=4,char=""):
        from types import SimpleNamespace
        return self.control(SimpleNamespace(keycode=keycode,keysym=keysym,state=state,char=char))

def install_entry_keys(entry):
    entry._layout_keys=EntryKeys(entry)
    return entry

class NumberField(tk.Frame):
    def __init__(self,parent,var):
        super().__init__(parent,bg=CARD,width=44,height=25)
        self.pack_propagate(False);self.var=var;self.editing=False
        self.caption=label(self,fg=MUTED,textvariable=var,anchor="e",cursor="hand2")
        self.caption.pack(fill="both",expand=True)
        self.caption.bind("<Button-1>",self.begin)
    def begin(self,event=None):
        if self.editing:return
        commit_active_number(self)
        self.winfo_toplevel()._number_editor=self
        self.editing=True;self.caption.pack_forget()
        self.entry=tk.Entry(self,bg=FIELD,fg=TEXT,insertbackground=TEXT,highlightthickness=0,bd=0,relief="flat",justify="right",font=("Segoe UI",10))
        self.entry.pack(fill="both",expand=True);self.entry.insert(0,str(self.var.get()))
        install_entry_keys(self.entry)
        self.entry.focus_set();self.entry.selection_range(0,"end")
        self.entry.bind("<Return>",self.commit);self.entry.bind("<FocusOut>",self.commit)
        self.entry.bind("<Escape>",self.cancel)
    def commit(self,event=None):
        if not self.editing:return "break"
        try:self.var.set(max(0,min(100,int(self.entry.get()))))
        except ValueError:pass
        return self.cancel()
    def cancel(self,event=None):
        if self.editing:
            self.editing=False;self.entry.destroy();self.caption.pack(fill="both",expand=True)
            root=self.winfo_toplevel()
            if getattr(root,"_number_editor",None) is self:root._number_editor=None
        return "break"

class DarkScrollbar(tk.Canvas):
    """Dark vertical scrollbar, always has a contrasting thumb."""
    def __init__(self,parent,target):
        super().__init__(parent,width=13,bg=CARD,highlightthickness=0,bd=0,cursor="hand2")
        self.target=target
        self.first=0.0;self.last=1.0;self.drag=None
        self.bind("<Configure>",lambda e:self.draw())
        self.bind("<Button-1>",self.press)
        self.bind("<B1-Motion>",self.motion)
        self.bind("<ButtonRelease-1>",lambda e:setattr(self,"drag",None))
        self.bind("<MouseWheel>",lambda e:self.target.yview_scroll(int(-e.delta/120),"units"))
    def set(self,first,last):
        self.first=float(first);self.last=float(last);self.draw()
    def thumb(self):
        h=max(1,self.winfo_height()-8)
        size=min(h,max(22,(self.last-self.first)*h))
        denom=max(1e-9,1-(self.last-self.first))
        pos=4+(h-size)*min(1,max(0,self.first/denom))
        return pos,size,h
    def draw(self):
        self.delete("all")
        h=max(1,self.winfo_height()-8)
        self.create_line(6,4,6,4+h,fill="#252d3b",width=7,capstyle=tk.ROUND)
        pos,size,_=self.thumb()
        self.create_line(6,pos+3,6,max(pos+3,pos+size-3),fill="#7787ac" if self.last-self.first<.999 else "#3d4a64",width=7,capstyle=tk.ROUND)
    def press(self,e):
        pos,size,h=self.thumb()
        if pos<=e.y<=pos+size:
            self.drag=e.y-pos
        else:
            self.drag=size/2
            self.motion(e)
    def motion(self,e):
        if self.drag is None:return
        _,size,h=self.thumb()
        frac=(e.y-self.drag-4)/max(1,h-size)
        self.target.yview_moveto(max(0,min(1,frac))*(1-(self.last-self.first)))

def result_path(src,mode,size,core,parent=None):
    p=Path(src)
    modes=("AI-Detail","AI-Gentle","Default","AI-Fast")
    sizes=("Original","X2","FHD","QHD","4K")
    mode_tag=modes[core.MODES.index(mode)]
    size_tag=sizes[core.SIZES.index(size)]
    return (Path(parent) if parent is not None else p.parent)/(f"{p.stem}_{mode_tag}_{size_tag}.mp4")

def safe_path(src,desired,reserved):
    p=Path(desired)
    if p.resolve()==Path(src).resolve():
        raise ValueError("Результат не может совпадать с исходным видео.")
    i=1; base=p
    while p.exists() or str(p.resolve()).casefold() in reserved:
        p=base.with_name(f"{base.stem}_{i}{base.suffix}")
        i+=1
    return str(p)

def gui(core):
    App(core).run()

class App:
    def __init__(self,core):
        self.core=core
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AI.Scale.Local.Video")
        except Exception: pass
        self.root=tk.Tk(); r=self.root
        if os.environ.get("XRESORA_HEADLESS_TEST")=="1":r.withdraw()
        r.title("XResora IO")
        try: r.iconbitmap(str(Path(__file__).with_name("AI Scale.ico")))
        except Exception: pass
        r.configure(bg=BG); r.geometry("1120x780"); r.minsize(920,650)
        self.tasks=[]; self.active=None; self.selected=None; self.job=None
        self.running=False; self.frame_job=None; self.frame_busy=False; self.frame_canceling=False; self.pause_task=None; self.events=queue.Queue(); self.rows={}; self.closing=False
        self.defaults={"mode":core.MODES[0] if getattr(core,"GPU_AVAILABLE",True) else core.MODES[2],"size":core.SIZES[1],"codec":CODECS[0],
                      "fps":core.FPS_OPTIONS[0],"sharp":0,"denoise":0,"grain":0,"device":getattr(core,"DEFAULT_DEVICE","Авто")}
        self.defaults["codec"]="H.264 CPU (совместимый)" if getattr(core,"AUTO_ASSIGNMENTS",{}).get("codec","GPU")=="CPU" else CODECS[0]
        self.vars={k:(tk.IntVar(value=v) if isinstance(v,int) else tk.StringVar(value=v))
                   for k,v in self.defaults.items()}
        self.codec_family=tk.StringVar(value="H.265" if "265" in self.vars["codec"].get() else "H.264")
        self.vars["codec"].trace_add("write",lambda *_:self.codec_family.set("H.265" if "265" in self.vars["codec"].get() else "H.264"))
        self.assign_vars={k:tk.StringVar(value=getattr(core,"AUTO_ASSIGNMENTS",{}).get(k,"GPU")) for k in ("scale","sharp","denoise")}
        self.output=tk.StringVar(); self.selection_text=tk.StringVar(value="Настройки для новых видео")
        self.status=tk.StringVar(value="Добавьте видео для обработки")
        self.queue_status=tk.StringVar(value="0 видео")
        self.badges={};self.locks={};self.lock_images={}
        self.update_status="idle";self.update_results=queue.Queue()
        self.build()
        for var in (*self.vars.values(), *self.assign_vars.values(), self.output):
            var.trace_add("write",self.settings_changed)
        r.bind_all("<Button-1>",lambda e:commit_active_number(r,e),add="+")
        r.protocol("WM_DELETE_WINDOW",self.close)
        r.after(100,self.poll)
        r.bind("<Map>",lambda e:refresh_title(r,e),add="+")
        r.bind("<FocusIn>",lambda e:refresh_title(r,e),add="+")
        r.bind("<FocusOut>",lambda e:refresh_title(r,e),add="+")
        refresh_title(r)
        self.placement=WindowPlacement(r)
        if os.environ.get("XRESORA_HEADLESS_TEST")!="1":r.after(200,self.check_update)

    def build(self):
        r=self.root
        r.columnconfigure(0,weight=1)
        r.rowconfigure(2,weight=1)
        header=tk.Frame(r,bg=BG);header.grid(row=0,column=0,sticky="ew",padx=26,pady=(19,13))
        left=tk.Frame(header,bg=BG);left.pack(side="left")
        titlebar=tk.Frame(left,bg=BG);titlebar.pack(anchor="w")
        label(titlebar,"XResora IO",26,ACC,BG,True).pack(side="left")
        label(titlebar,VERSION_LABEL,10,MUTED,BG).pack(side="left",padx=(10,8))
        self.update_button=FlatButton(titlebar,"\u041f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u043e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u044f",self.update_clicked,quiet=True)
        self.update_button.configure(font=("Segoe UI",9),padx=8,pady=4);self.update_button.pack(side="left")
        label(left,"Локальное улучшение видео  /  Real-ESRGAN",10,MUTED,BG).pack(anchor="w")
        hardware=tk.Frame(header,bg=BG);hardware.pack(side="right",anchor="ne",pady=4)
        self.gpu_label=label(hardware,"GPU  •  "+getattr(self.core,"GPU_NAME","GPU"),10,GREEN,BG,True)
        self.gpu_label.pack(anchor="e")
        self.cpu_label=label(hardware,"CPU  •  "+getattr(self.core,"CPU_NAME","CPU"),9,CPU_BLUE,BG)
        self.cpu_label.pack(anchor="e",pady=(4,0))
        self.language_btn=FlatButton(header,"RU / EN",self.switch_language,quiet=True)
        self.language_btn.pack(side="right",anchor="ne",padx=(10,14),pady=4)
        self.update_language_button()

        settings=tk.Frame(r,bg=CARD);settings.grid(row=1,column=0,sticky="ew",padx=26,pady=(0,13))
        top=tk.Frame(settings,bg=CARD);top.pack(fill="x",padx=18,pady=(12,6))
        label(top,"Параметры",14,TEXT,CARD,True).pack(side="left")
        label(top,fg=MUTED,textvariable=self.selection_text).pack(side="right")
        devicebar=tk.Frame(settings,bg=CARD);devicebar.pack(fill="x",padx=18,pady=(2,8))
        label(devicebar,"Устройство обработки",10,MUTED).pack(side="left",padx=(0,12))
        selector=choice(devicebar,self.vars["device"],getattr(self.core,"DEVICE_OPTIONS",("Авто","Всё на GPU","Всё на CPU","Своё")),self.on_device_choice)
        selector.configure(width=148,height=41);selector.pack_propagate(False);selector.pack(side="left",padx=(0,12))
        self.device_selector=selector
        self.device_note=label(devicebar,"",9,MUTED,anchor="w");self.device_note.pack(side="left",fill="x",expand=True)
        grid=tk.Frame(settings,bg=CARD);grid.pack(fill="x",padx=18,pady=(0,6))
        for i in range(4):grid.columnconfigure(i,weight=1,uniform="params")
        specs=[("Обработка","mode",((self.core.MODES[0],self.core.MODES[1],self.core.MODES[3],self.core.MODES[2]) if getattr(self.core,"GPU_AVAILABLE",True) else (self.core.MODES[2],)),"GPU"),("Разрешение","size",self.core.SIZES,"GPU"),
               ("Кодек","codec",("H.264","H.265"),"GPU"),("Частота кадров","fps",self.core.FPS_OPTIONS,"CPU")]
        for i,(title,key,values,badge) in enumerate(specs):
            f=tk.Frame(grid,bg=CARD);f.grid(row=0,column=i,sticky="ew",padx=(0,10 if i<3 else 0))
            b=tk.Frame(f,bg=CARD);b.pack(fill="x",pady=(0,4))
            label(b,title,10).pack(side="left")
            self.badges[key]=label(b,badge,9,GREEN if badge=="GPU" else CPU_BLUE,CARD,True)
            self.badges[key].pack(side="right")
            self.add_lock(b,key)
            if key in ("size","codec"):self.badges[key].bind("<Button-1>",lambda e,k=key:self.toggle_assignment(k))
            widget=choice(f,self.codec_family if key=="codec" else self.vars[key],values,self.on_codec_choice if key=="codec" else self.update_badges)
            if key=="codec":self.codec_selector=widget
            widget.pack(fill="x")
        sliders=tk.Frame(settings,bg=CARD);sliders.pack(fill="x",padx=18,pady=(4,4))
        for i in range(3):sliders.columnconfigure(i,weight=1,uniform="sliders")
        for i,(title,key) in enumerate((("Чёткость","sharp"),("Шумоподавление","denoise"),("Зерно","grain"))):
            f=tk.Frame(sliders,bg=CARD);f.grid(row=0,column=i,sticky="ew",padx=(0,18 if i<2 else 0))
            b=tk.Frame(f,bg=CARD);b.pack(fill="x")
            label(b,title,10).pack(side="left")
            self.badges[key]=label(b,"CPU",9,CPU_BLUE,CARD,True)
            self.badges[key].pack(side="right")
            self.add_lock(b,key)
            if key in ("sharp","denoise"):self.badges[key].bind("<Button-1>",lambda e,k=key:self.toggle_assignment(k))
            NumberField(b,self.vars[key]).pack(side="right",padx=10)
            scale=Slider(f,self.vars[key])
            scale.pack(fill="x")
        output_bar=tk.Frame(settings,bg=CARD);output_bar.pack(fill="x",padx=18,pady=(2,13))
        label(output_bar,"Результат",10,MUTED).pack(side="left",padx=(0,12))
        out_field=tk.Frame(output_bar,bg=FIELD)
        out_field.pack(side="left",fill="x",expand=True,padx=(0,8))
        self.output_entry=tk.Entry(out_field,textvariable=self.output,bg=FIELD,fg=TEXT,
                    insertbackground=TEXT,relief="flat",bd=0,highlightthickness=0,font=("Segoe UI",10))
        self.output_entry.pack(fill="x",expand=True,ipady=9,padx=10)
        install_entry_keys(self.output_entry)
        self.path_btn=FlatButton(output_bar,"Путь…",self.browse_path);self.path_btn.pack(side="left",padx=(0,8))
        self.apply_btn=FlatButton(output_bar,"Применить к видео",self.apply);self.apply_btn.pack(side="left")
        self.update_badges()

        q=tk.Frame(r,bg=CARD);q.grid(row=2,column=0,sticky="nsew",padx=26,pady=(0,13))
        bar=tk.Frame(q,bg=CARD);bar.pack(fill="x",padx=18,pady=(12,10))
        label(bar,"Очередь",14,TEXT,CARD,True).pack(side="left")
        label(bar,fg=MUTED,textvariable=self.queue_status).pack(side="left",padx=12)
        FlatButton(bar,"+ Добавить видео",self.add).pack(side="right")
        self.preview_btn=FlatButton(bar,"Проба 1 сек",self.preview,quiet=True);self.preview_btn.pack(side="right",padx=6)
        self.frame_btn=FlatButton(bar,"Кадр",self.preview_frame,quiet=True);self.frame_btn.pack(side="right",padx=6)
        self.canvas=tk.Canvas(q,bg=CARD,highlightthickness=0,bd=0,height=90)
        scrollbar=DarkScrollbar(q,self.canvas)
        self.scrollbar=scrollbar
        scrollbar.pack(side="right",fill="y",padx=(0,8),pady=(0,8))
        self.canvas.pack(fill="both",expand=True,padx=(18,8),pady=(0,12))
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.inner=tk.Frame(self.canvas,bg=CARD);self.win=self.canvas.create_window((0,0),window=self.inner,anchor="nw")
        self.inner.bind("<Configure>",lambda e:self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",lambda e:self.canvas.itemconfigure(self.win,width=e.width))
        self.canvas.bind("<MouseWheel>",self.wheel)
        self.inner.bind("<MouseWheel>",self.wheel)
        self.empty=label(self.inner,"Добавьте видео через «Добавить видео».\nПараметры каждого задания можно изменить отдельно.",11,MUTED,justify="left")
        self.empty.pack(anchor="w",pady=16)
        bottom=tk.Frame(r,bg=BG);bottom.grid(row=3,column=0,sticky="ew",padx=26,pady=(0,18))
        self.footer=bottom
        self.status_label=label(bottom,fg=MUTED,bg=BG,textvariable=self.status);self.status_label.pack(side="left")
        self.open_btn=FlatButton(bottom,"Открыть результат",self.open_output);self.open_btn.pack(side="right")
        self.stop_btn=FlatButton(bottom,"Стоп очереди",self.stop,danger=True);self.stop_btn.pack(side="right",padx=8)
        self.start_btn=FlatButton(bottom,"▶  Запустить очередь",self.start,primary=True);self.start_btn.pack(side="right")
        self.buttons()

    def update_clicked(self):
        if self.update_status=="available":webbrowser.open(RELEASE_PAGE)
        elif self.update_status!="checking":self.check_update()
    def check_update(self):
        if self.update_status=="checking":return
        self.update_status="checking";self.update_button.configure(text="\u041f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 \u0432\u0435\u0440\u0441\u0438\u0438");self.update_button.enable(False)
        threading.Thread(target=lambda:self.update_results.put(check_latest_release()),daemon=True).start()
        self.root.after(100,self.poll_update)
    def poll_update(self):
        try:state,newest=self.update_results.get_nowait()
        except queue.Empty:
            self.root.after(100,self.poll_update);return
        self.update_status=state
        labels={"current":"\u0410\u043a\u0442\u0443\u0430\u043b\u044c\u043d\u043e","available":"\u0414\u043e\u0441\u0442\u0443\u043f\u043d\u043e \u043e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u0435","failed":"\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u043f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c"}
        self.update_button.fg=GREEN if state=="available" else MUTED
        self.update_button.configure(text=labels[state]);self.update_button.enable(True)

    def update_language_button(self):
        if LANGUAGE=="ru":self.language_btn.configure(text="RU  →  EN")
        else:self.language_btn.configure(text="EN  →  RU")
    def switch_language(self):
        global LANGUAGE
        commit_active_number(self.root)
        previous=getattr(self.root,"_ai_popup",None)
        if previous:previous.close()
        LANGUAGE="en" if LANGUAGE=="ru" else "ru"
        _save_language()
        def visit(w):
            if isinstance(w,LocalLabel):w.refresh_translation()
            if isinstance(w,tk.Toplevel) and hasattr(w,"_frame_path"):
                w.title(tr("XResora IO • Предпросмотр кадра"))
            for child in w.winfo_children():visit(child)
        visit(self.root)
        self.update_language_button()
        self.buttons()
        for t in self.tasks:self.refresh(t)
    def run(self):
        self.root.mainloop()
    def wheel(self,event):
        self.canvas.yview_scroll(int(-event.delta/120),"units")
    def add_lock(self,parent,key):
        if key not in ("mode","size","fps","grain","codec"):return
        icon=tk.Canvas(parent,width=18,height=18,bg=CARD,highlightthickness=0,bd=0,cursor="arrow")
        icon.pack(side="right",padx=(0,3))
        self.locks[key]=icon
    def paint_lock(self,key,locked,color):
        w=self.locks.get(key)
        if not w:return
        w.delete("all")
        if locked:
            if color not in self.lock_images:
                ss=8;im=Image.new("RGBA",(16*ss,16*ss),(0,0,0,0))
                d=ImageDraw.Draw(im)
                d.arc((4*ss,1.5*ss,12*ss,10*ss),180,360,fill=color,width=round(1.6*ss))
                d.line((4*ss,5*ss,4*ss,8*ss),fill=color,width=round(1.6*ss))
                d.line((12*ss,5*ss,12*ss,8*ss),fill=color,width=round(1.6*ss))
                d.rounded_rectangle((2.5*ss,7*ss,13.5*ss,14.5*ss),radius=1.7*ss,fill=color)
                d.ellipse((7.1*ss,9*ss,8.9*ss,10.8*ss),fill=CARD)
                d.rounded_rectangle((7.5*ss,10*ss,8.5*ss,12.6*ss),radius=.5*ss,fill=CARD)
                self.lock_images[color]=ImageTk.PhotoImage(im.resize((16,16),Image.Resampling.LANCZOS),master=self.root)
            w.create_image(9,9,image=self.lock_images[color])
    def resolved_assignments(self):
        if not getattr(self.core,"GPU_AVAILABLE",True):return {k:"CPU" for k in self.assign_vars}
        preset=self.vars["device"].get()
        if preset=="Авто":
            return {k:getattr(self.core,"AUTO_ASSIGNMENTS",{}).get(k,"GPU") for k in self.assign_vars}
        if preset in ("Всё на GPU","GPU"):
            return {k:"GPU" for k in self.assign_vars}
        if preset in ("Всё на CPU","CPU"):
            return {k:"CPU" for k in self.assign_vars}
        return {k:v.get() for k,v in self.assign_vars.items()}
    def codec_to(self,target,family=None):
        if not getattr(self.core,"NVENC_AVAILABLE",True):target="CPU"
        hevc="265" in (family or self.vars["codec"].get())
        self.vars["codec"].set(("H.265 HEVC NVIDIA" if hevc else "H.264 NVIDIA") if target=="GPU" else ("H.265 HEVC CPU" if hevc else "H.264 CPU (совместимый)"))
    def on_device_choice(self):
        preset=self.vars["device"].get()
        if preset!="Своё":
            for k,v in self.resolved_assignments().items():self.assign_vars[k].set(v)
            if preset in ("Всё на GPU","GPU"):self.codec_to("GPU")
            elif preset in ("Всё на CPU","CPU"):self.codec_to("CPU")
            elif preset=="Авто":self.codec_to(getattr(self.core,"AUTO_ASSIGNMENTS",{}).get("codec","GPU"))
        self.update_badges()
    def make_manual(self):
        assignments=self.resolved_assignments()
        for k,v in assignments.items():self.assign_vars[k].set(v)
        self.vars["device"].set("Своё")
    def on_codec_choice(self):
        self.codec_to("CPU" if "CPU" in self.vars["codec"].get() else "GPU",self.codec_family.get())
        self.update_badges()
    def editable(self,t):
        return bool(t and (t.state in ("waiting","done") or (t.state in ("cancelled","error","stopped") and Path(t.src).is_file())))
    def toggle_assignment(self,key):
        if key=="codec" and not getattr(self.core,"NVENC_AVAILABLE",True):return
        if key!="codec" and not getattr(self.core,"GPU_AVAILABLE",True):return
        commit_active_number(self.root)
        if self.selected and not self.editable(self.selected):return
        if key=="size" and self.vars["mode"].get()!=self.core.MODES[2]:return
        if key=="size" and self.vars["size"].get()==self.core.SIZES[0]:return
        if key=="codec":
            target="GPU" if "CPU" in self.vars["codec"].get() else "CPU"
            self.make_manual();self.codec_to(target)
        else:
            key="scale" if key=="size" else key
            target="CPU" if self.resolved_assignments()[key]=="GPU" else "GPU"
            self.make_manual();self.assign_vars[key].set(target)
        self.update_badges()
    def update_badges(self):
        preset=self.vars["device"].get()
        assigns=self.resolved_assignments()
        ai=self.vars["mode"].get()!=self.core.MODES[2]
        if self.selected and self.selected.state!="waiting":
            if preset=="Авто" and self.selected.chosen_device:
                assigns.update({"sharp":self.selected.chosen_device,"denoise":self.selected.chosen_device})
            assigns.update(self.selected.measured_assignments)
        if hasattr(self,"device_note"):
            notes={"Авто":"Распределение по тесту на ролике  •  FPS/зерно CPU",
                   "Всё на GPU":"ИИ/масштаб/фильтры GPU  •  FPS/зерно CPU",
                   "Всё на CPU":"Масштаб и фильтры CPU  •  нейросеть только GPU",
                   "Своё":"Нажмите метку GPU/CPU у параметра для переключения"}
            self.device_note.configure(text=notes.get(preset,""))
        actual={"mode":"GPU" if ai else assigns["scale"],"size":"GPU" if ai else assigns["scale"],
                "sharp":assigns["sharp"],"denoise":assigns["denoise"],"grain":"CPU",
                "codec":"CPU" if "CPU" in self.vars["codec"].get() else "GPU","fps":"CPU"}
        for key,w in self.badges.items():
            kind=actual.get(key,"CPU")
            editable=key in ("codec","sharp","denoise") or (key=="size" and not ai and self.vars["size"].get()!=self.core.SIZES[0])
            editable=editable and (not self.selected or self.editable(self.selected)) and (key!="codec" or getattr(self.core,"NVENC_AVAILABLE",True))
            w.configure(text=kind,fg=GREEN if kind=="GPU" else CPU_BLUE,cursor="hand2" if editable else "arrow")
            self.paint_lock(key,key in ("fps","grain") or (ai and key in ("mode","size")) or (key=="codec" and not getattr(self.core,"NVENC_AVAILABLE",True)),GREEN if kind=="GPU" else CPU_BLUE)
    def values(self):
        v={k:x.get() for k,x in self.vars.items()}
        v["assignments"]=self.resolved_assignments()
        return v
    def reserved(self,except_task=None):
        return {str(Path(t.dst).resolve()).casefold() for t in self.tasks if t is not except_task}
    def add(self):
        files=filedialog.askopenfilenames(parent=self.root,title=tr("Выбрать видео"),
                        filetypes=[(tr("Видео"),"*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.ts"),(tr("Все файлы"),"*.*")])
        for src in files:
            settings=self.values()
            dst=safe_path(src,result_path(src,settings["mode"],settings["size"],self.core),self.reserved())
            self.tasks.append(Task(src,dst,**settings,auto_output=True))
        if files:
            self.rebuild();self.select(self.tasks[-len(files)])
            self.status.set(f"Добавлено: {len(files)}")
    def select(self,t):
        commit_active_number(self.root)
        self.selected=t
        if t:
            self.selection_text.set("Видео: "+Path(t.src).name[:40])
            for key in self.vars:self.vars[key].set(getattr(t,key))
            for key in self.assign_vars:self.assign_vars[key].set(t.assignments.get(key,"GPU"))
            self.output.set(t.dst)
        else:
            self.selection_text.set("Настройки для новых видео")
            self.output.set("")
        self.update_badges()
        self.highlight()
        self.buttons()
    def browse_path(self):
        t=self.selected
        if not self.editable(t):return
        p=Path(self.output.get() or t.dst)
        path=filedialog.asksaveasfilename(parent=self.root,title=tr("Сохранить результат"),initialdir=str(p.parent),
                    initialfile=p.name,defaultextension=".mp4",filetypes=[("MP4","*.mp4")])
        if path:self.output.set(path)
    def apply(self,silent=False):
        t=self.selected
        if not self.editable(t):return True
        if t.state!="waiting" and (silent or not self.dirty()):return True
        try:
            was_done=t.state!="waiting"
            reserved=self.reserved(t)
            if t.state=="done":
                reserved.add(str(Path(t.result or t.dst).resolve()).casefold())
            settings=self.values();desired=Path(self.output.get() or t.dst)
            if t.auto_output and desired.name!=Path(t.dst).name:
                t.auto_output=False
            if t.auto_output and (was_done or settings["mode"]!=t.mode or settings["size"]!=t.size or desired.parent!=Path(t.dst).parent):
                desired=result_path(t.src,settings["mode"],settings["size"],self.core,desired.parent)
            t.dst=safe_path(t.src,desired,reserved)
            for k,v in settings.items():setattr(t,k,v)
            if was_done:
                t.state="waiting";t.pct=0;t.phase="В очереди";t.result="";t.render_seconds=None
                t.chosen_device="";t.measured_assignments.clear();t.eta.reset();t.frames_done=0;t.frames_total=""
            self.output.set(t.dst)
            self.refresh(t)
            self.buttons()
            if not silent:self.status.set("Настройки задания сохранены")
            return True
        except Exception as e:
            messagebox.showerror(tr("Путь результата"),tr(str(e)),parent=self.root)
            return False
    def preview(self):
        t=self.selected
        if not t:return
        if t.state=="waiting" and not self.apply(True):return
        p=Path(t.dst)
        dst=safe_path(t.src,p.with_name(p.stem+"_preview1s"+p.suffix),self.reserved())
        item=Task(t.src,dst,**{k:getattr(t,k) for k in self.vars},assignments=t.assignments.copy(),sample=1)
        self.tasks.insert(0,item)
        self.rebuild();self.select(item)
        self.status.set("Проба 1 секунда добавлена в очередь")
        if not self.running:self.start()
    def remove(self):
        self.remove_task(self.selected)
    def remove_task(self,t):
        if t and t is not self.active and t in self.tasks:
            self.tasks.remove(t)
            if self.selected is t:
                self.selected=None
                self.rebuild();self.select(self.tasks[0] if self.tasks else None)
            else:self.rebuild()
    def open_output(self):
        t=self.selected
        if t and t.result and Path(t.result).exists():os.startfile(t.result)
    def preview_frame(self):
        if self.frame_busy:
            if self.frame_job and not self.frame_canceling:
                self.frame_canceling=True;self.frame_job.cancel();self.status.set("Отмена предпросмотра…");self.buttons()
            return
        t=self.selected
        if self.active or self.running or not t or not Path(t.src).is_file():return
        values=self.values();src=t.src
        self.frame_busy=True;self.frame_canceling=False
        self.status.set("Предпросмотр кадра…")
        job=self.core.Job(log=lambda log:self.events.put((None,"frame_log",str(log))),
                          progress=lambda f,stage:self.events.put((None,"frame_progress",(f,str(stage)))))
        self.frame_job=job;self.buttons()
        def work():
            try:
                path=job.preview_frame(src,values["mode"],values["size"],sharp=values["sharp"],
                       denoise=values["denoise"],grain=values["grain"],device=values["device"],
                       assignments=values["assignments"],at=None)
                self.events.put((None,"frame_done",str(path)))
            except self.core.Cancelled:
                self.events.put((None,"frame_cancel",""))
            except Exception as e:
                self.events.put((None,"frame_error",str(e)))
        threading.Thread(target=work,daemon=True).start()
    def frame_event(self,kind,value):
        if kind=="frame_progress":
            f,stage=value
            if not self.frame_canceling:self.status.set(f"Предпросмотр кадра: {max(0,min(100,int(float(f)*100)))}%")
        elif kind in ("frame_done","frame_cancel","frame_error"):
            self.frame_job=None;self.frame_busy=False;self.frame_canceling=False
            if self.closing:self.root.destroy();return False
            if kind=="frame_done":
                self.status.set("Кадр готов")
                try:
                    if Path(value).is_file():self.show_frame_window(value)
                except (OSError,tk.TclError):
                    self.status.set("Кадр сохранён: "+value)
            elif kind=="frame_cancel":self.status.set("Предпросмотр отменён")
            else:self.status.set("Ошибка предпросмотра: "+value)
            self.buttons()
        return True
    def show_frame_window(self,path):
        path=Path(path)
        with Image.open(path) as source:
            full=source.convert("RGB").copy()
        w,h=full.size
        popup=tk.Toplevel(self.root)
        popup.title(tr("XResora IO • Предпросмотр кадра"))
        popup.configure(bg=BG);popup.transient(self.root)
        popup.minsize(320,220)
        try:popup.iconbitmap(str(Path(__file__).with_name("AI Scale.ico")))
        except tk.TclError:pass
        sw,sh=popup.winfo_screenwidth(),popup.winfo_screenheight()
        maxw=max(320,min(1100,int(sw*.84)));maxh=max(180,min(760,int(sh*.78))-94)
        scale=min(maxw/w,maxh/h,1.0)
        ww=max(360,round(w*scale)+32);hh=max(260,round(h*scale)+100)
        popup.geometry(f"{ww}x{hh}")
        popup.columnconfigure(0,weight=1);popup.rowconfigure(1,weight=1)
        header=tk.Frame(popup,bg=BG);header.grid(row=0,column=0,sticky="ew",padx=16,pady=(10,8))
        label(header,f"Предпросмотр кадра  •  {w} × {h}",12,TEXT,BG,True).pack(side="left")
        canvas=tk.Canvas(popup,bg=CARD,highlightthickness=0,bd=0)
        canvas.grid(row=1,column=0,sticky="nsew",padx=16,pady=0)
        footer=tk.Frame(popup,bg=BG);footer.grid(row=2,column=0,sticky="ew",padx=16,pady=10)
        FlatButton(footer,"Закрыть",lambda:close_preview()).pack(side="right")
        FlatButton(footer,"Открыть файл",lambda:os.startfile(str(path)),quiet=True).pack(side="right",padx=8)
        popup._frame_source=full;popup._frame_path=path;popup._frame_canvas=canvas
        pending=[None]
        def render():
            pending[0]=None
            if not canvas.winfo_exists():return
            cw,ch=max(1,canvas.winfo_width()-12),max(1,canvas.winfo_height()-12)
            factor=min(cw/w,ch/h,1.0)
            size=(max(1,round(w*factor)),max(1,round(h*factor)))
            if getattr(popup,"_render_size",None)==size:return
            shown=full if size==(w,h) else full.resize(size,Image.Resampling.LANCZOS)
            popup._render_size=size
            popup._frame_image=ImageTk.PhotoImage(shown,master=popup)
            canvas.delete("all");canvas.create_image(canvas.winfo_width()/2,canvas.winfo_height()/2,image=popup._frame_image)
        def resize(event=None):
            if pending[0] is not None:
                try:popup.after_cancel(pending[0])
                except tk.TclError:pass
            pending[0]=popup.after(45,render)
        canvas.bind("<Configure>",resize)
        def close_preview():
            if pending[0] is not None:
                try:popup.after_cancel(pending[0])
                except tk.TclError:pass
            popup.destroy()
        popup.protocol("WM_DELETE_WINDOW",close_preview)
        popup.bind("<Map>",lambda e:refresh_title(popup,e),add="+")
        resize()
        return popup
    def open_folder(self,t):
        if not t:return
        path=Path(t.result or t.dst)
        if not path.is_file():
            self.status.set("Файл результата не найден")
            return
        try:os.startfile(str(path.resolve().parent))
        except OSError:self.status.set("Не удалось открыть папку результата")
    def row_action(self,t):
        if t.state=="done":self.open_folder(t)
        elif t is self.active:self.cancel_task(t)
    def retryable(self,t):
        return t.state in ("cancelled","stopped","error") and Path(t.src).is_file()
    def reset_for_retry(self,t):
        t.state="waiting";t.pct=0;t.phase="В очереди";t.result="";t.render_seconds=None
        t.chosen_device="";t.measured_assignments.clear();t.eta.reset();t.frames_done=0;t.frames_total=""
        self.refresh(t)
    def start(self):
        if self.active or self.running or self.frame_busy:return
        if not self.apply(True):return
        for t in self.tasks:
            if self.retryable(t):self.reset_for_retry(t)
        self.running=True;self.next_task()
    def next_task(self):
        if not self.running or self.active:return
        t=next((i for i in self.tasks if i.state=="waiting"),None)
        if not t:
            self.running=False;self.status.set("Очередь завершена");self.buttons();return
        try:
            t.dst=safe_path(t.src,t.dst,self.reserved(t))
        except Exception as e:
            t.state="error";t.phase=str(e);self.refresh(t);self.root.after(1,self.next_task);return
        self.active=t;self.pause_task=None;t.render_seconds=None;t.state="running";t.phase="Подготовка";t.pct=0;t.eta.reset();t.frames_done=0;t.frames_total=""
        job=self.core.Job(log=lambda s:self.events.put((t,"log",str(s))),
                    progress=lambda f,s:self.events.put((t,"progress",(f,s))))
        self.job=job
        self.refresh(t);self.buttons()
        def work():
            started=time.monotonic()
            try:
                result=job.process(t.src,t.dst,t.mode,t.size,t.codec,sample=t.sample,sharp=t.sharp,
                                    denoise=t.denoise,grain=t.grain,fps_choice=t.fps,device=t.device,assignments=t.assignments)
                self.events.put((t,"done",(str(result or t.dst),time.monotonic()-started)))
            except self.core.Cancelled:
                self.events.put((t,"cancel","Остановлено"))
            except Exception as e:
                self.events.put((t,"cancel" if getattr(getattr(job,"cancelled",None),"is_set",lambda:False)() else "error",str(e)))
        threading.Thread(target=work,daemon=True).start()
    def cancel_selected(self):
        self.cancel_task(self.selected)
    def cancel_task(self,t):
        if not t or t.phase in ("Остановка…","Отмена…"):return
        if t.state=="waiting":
            t.state="cancelled";t.phase="Отменено"
            self.refresh(t);self.buttons()
        elif t is self.active and self.job:
            t.phase="Отмена…"; self.job.cancel()
            self.refresh(t);self.buttons()
            # Leave self.running true, so poll starts the next waiting task.
    def stop(self):
        self.running=False
        if self.job:
            self.pause_task=self.active
            self.active.phase="Остановка…";self.job.cancel()
            self.refresh(self.active);self.status.set("Останавливаю текущую обработку…")
        self.buttons()
    def poll(self):
        try:
            while True:
                t,kind,v=self.events.get_nowait()
                if kind.startswith("frame_"):
                    if not self.frame_event(kind,v):return
                    continue
                if kind=="progress":
                    f,s=v
                    if str(s).startswith("DirectML fallback:"):
                        t.pct=0;t.eta.reset();t.frames_done=0;t.frames_total=""
                    t.pct=max(t.pct,min(100,max(0,float(f)*100)));t.phase=str(s)
                    # Sample finished Vulkan batches or encoded DirectML frames,
                    # not pre-encoder pilot progress.
                    if "preparing encoder" not in str(s) and (not str(s).startswith("Real-ESRGAN:") or "batch complete" in str(s)):
                        t.eta.observe(float(f))
                    frames=frame_counts(s)
                    if frames:t.frames_done,t.frames_total=frames
                elif kind=="log":
                    if v.startswith("Assignment:"):
                        measured=dict(re.findall(r"(scale|sharp|denoise|fps|grain)=(GPU|CPU)",v))
                        if measured:
                            t.measured_assignments.update(measured)
                            if t is self.selected:self.update_badges()
                    if v.startswith("Auto test:") and "filters -> " in v:
                        chosen=v.rsplit("filters -> ",1)[1].strip().upper()
                        if chosen in ("CPU","GPU"):
                            t.chosen_device=chosen
                            if t is self.selected:self.update_badges()
                    if len(v)<140 and not v.startswith(("AI model:","Actual encoder:","Timing (seconds")):t.phase=v
                elif kind in ("done","cancel","error"):
                    paused=kind!="done" and t is self.pause_task
                    t.state="waiting" if paused else {"done":"done","cancel":"cancelled","error":"error"}[kind]
                    if kind=="done":t.result,t.render_seconds=v;t.pct=100;t.phase="Готово"
                    elif paused:
                        t.pct=0;t.phase="В очереди";t.chosen_device="";t.measured_assignments.clear();t.eta.reset();t.frames_done=0;t.frames_total=""
                    else:t.phase=v
                    self.pause_task=None;self.job=None;self.active=None
                    self.status.set("Очередь остановлена. Можно продолжить." if paused else "Готово: "+Path(t.src).name if kind=="done" else "Обработка отменена" if kind=="cancel" else "Ошибка обработки — выберите видео")
                    if self.closing:self.root.destroy();return
                    if self.running:self.root.after(40,self.next_task)
                self.refresh(t);self.buttons()
        except queue.Empty:pass
        if self.active:self.refresh_eta(self.active)
        self.root.after(100,self.poll)
    def close(self):
        if self.frame_busy:
            if not messagebox.askyesno("XResora IO",tr("Отменить предпросмотр и закрыть приложение?"),parent=self.root):return
            self.placement.save()
            self.closing=True
            self.frame_job.cancel();return
        if self.active:
            if not messagebox.askyesno("XResora IO",tr("Остановить текущую обработку и закрыть приложение?"),parent=self.root):return
            self.placement.save()
            self.closing=True;self.stop();return
        self.placement.save()
        self.root.destroy()
    def settings_changed(self,*_):
        self.update_badges()
        self.apply_btn.enable(self.dirty())
    def dirty(self):
        t=self.selected
        if not self.editable(t):
            return False
        return self.output.get()!=t.dst or any(v!=getattr(t,k) for k,v in self.values().items())
    def buttons(self):
        t=self.selected
        self.apply_btn.enable(self.dirty())
        self.path_btn.enable(self.editable(t))
        self.preview_btn.enable(bool(t and not self.frame_busy))
        self.frame_btn.configure(text="Отменить кадр" if self.frame_busy else "Кадр")
        self.frame_btn.enable(not self.frame_canceling and (self.frame_busy or bool(t and Path(t.src).is_file() and not self.running and not self.active)))
        self.open_btn.enable(bool(t and t.result and Path(t.result).exists()))
        self.stop_btn.enable(bool(self.running or self.active))
        self.start_btn.enable(not self.running and not self.active and not self.frame_busy and any(x.state=="waiting" or self.retryable(x) for x in self.tasks))
        self.update_badges()
        total=len(self.tasks);done=sum(x.state=="done" for x in self.tasks)
        self.queue_status.set(f"{total} видео   •   {done} готово")
    def rebuild(self):
        for w in self.inner.winfo_children():w.destroy()
        self.rows={}
        if not self.tasks:
            label(self.inner,"Добавьте видео. Параметры каждого задания можно изменить отдельно.",11,MUTED).pack(anchor="w",pady=18)
        for t in self.tasks:
            row=tk.Frame(self.inner,bg=FIELD,padx=12,pady=8,cursor="hand2");row.pack(fill="x",pady=3)
            idx=label(row,f"{self.tasks.index(t)+1:02d}",10,DIM,FIELD,True);idx.pack(side="left",padx=(0,12))
            info=tk.Frame(row,bg=FIELD)
            title=label(info,Path(t.src).name+("  •  проба" if t.sample else ""),11,TEXT,FIELD,True,anchor="w")
            title.pack(fill="x")
            desc=label(info,"",9,MUTED,FIELD,anchor="w");desc.pack(fill="x")
            cancel=label(row,"×",17,RED,FIELD,True,width=2,cursor="hand2")
            cancel.pack(side="right",padx=(10,0))
            cancel.bind("<Button-1>",lambda e,x=t:(self.remove_task(x),"break")[1])
            cancel.bind("<Enter>",lambda e,x=t,w=cancel:w.configure(fg=CPU_BLUE) if x is not self.active else None)
            cancel.bind("<Leave>",lambda e,x=t,w=cancel:w.configure(fg=MUTED if x is not self.active else DIM))
            right=tk.Frame(row,bg=FIELD);right.pack(side="right",padx=(14,0))
            pct=label(right,"0%",10,TEXT,FIELD,True,width=23,anchor="e");pct.grid(row=0,column=2)
            phase=label(right,"В очереди",9,MUTED,FIELD,width=22,anchor="w",bd=0,padx=0)
            phase.grid(row=0,column=1,sticky="w",padx=(4,0))
            track=tk.Canvas(right,width=324,height=7,bg=FIELD,highlightthickness=0,bd=0)
            track.grid(row=1,column=1,columnspan=2,sticky="ew",pady=(6,1))
            stop_row=label(right,"Отменить",9,TEXT,HOVER,True,cursor="hand2",padx=10,pady=3)
            stop_row.grid(row=1,column=0,padx=(0,9))
            stop_row.bind("<Button-1>",lambda e,x=t:(self.row_action(x),"break")[1])
            stop_row.bind("<Enter>",lambda e,w=stop_row:w.configure(bg=CPU_BLUE,fg=DARK))
            stop_row.bind("<Leave>",lambda e,w=stop_row:w.configure(bg=HOVER,fg=TEXT))
            info.pack(side="left",fill="x",expand=True)
            self.rows[id(t)]=(row,idx,info,title,desc,right,pct,phase,track,cancel,stop_row)
            for w in self.rows[id(t)][:-2]:
                w.bind("<Button-1>",lambda e,x=t:self.select(x))
                w.bind("<MouseWheel>",self.wheel)
            track.bind("<Configure>",lambda e,x=t:self.draw_track(x))
            self.refresh(t)
        self.highlight();self.buttons()
    def refresh_eta(self,t):
        nodes=self.rows.get(id(t))
        if not nodes:return
        pct=nodes[6]
        text=f"{t.pct:.0f}%"
        if t.state=="running" and t.phase not in ("Остановка…","Отмена…"):
            text+="  ·  "+eta_text(t.eta.seconds(t.pct/100))
        if t.state=="done" and t.render_seconds is not None:
            text+="  \u2022  "+elapsed_text(t.render_seconds)
        if pct.cget("text")!=tr(text):pct.configure(text=text)
    def refresh(self,t):
        nodes=self.rows.get(id(t))
        if not nodes:return
        row,idx,info,title,desc,right,pct,phase,track,cancel,stop_row=nodes
        can_remove=t is not self.active
        cancel.configure(text="×",fg=MUTED if can_remove else DIM,cursor="hand2" if can_remove else "arrow")
        can_cancel=t is self.active and t.phase not in ("Остановка…","Отмена…")
        if can_cancel:
            stop_row.configure(text="Отменить");stop_row.grid()
        elif t.state=="done" and t.result:
            stop_row.configure(text="📁");stop_row.grid()
        else:stop_row.grid_remove()
        measured=t.measured_assignments
        details=("  •  Резк. "+measured.get("sharp","?")+"/шум "+measured.get("denoise","?")) if measured else ((" → "+t.chosen_device) if t.chosen_device else "")
        desc.configure(text=f"{t.size}  •  {t.fps}  •  {t.mode}  •  {t.device}{details}")
        color=GREEN if t.state=="done" else RED if t.state=="error" else ACC if t.state=="running" else MUTED
        self.refresh_eta(t)
        pct.configure(fg=color)
        phase.configure(text=display_phase(t),fg=color)
        self.draw_track(t)
    def draw_track(self,t):
        nodes=self.rows.get(id(t))
        if not nodes:return
        track=nodes[8]
        track.delete("all")
        right=max(5,track.winfo_width()-4)
        if track.winfo_width()<10:right=track.winfo_reqwidth()-4
        track.create_rectangle(4,2,right,7,fill=BG,outline="")
        if t.pct>0:
            end=4+(right-4)*min(100,max(0,t.pct))/100
            track.create_rectangle(4,2,max(4.2,end),7,fill=GREEN if t.state=="done" else ACC,outline="")
    def highlight(self):
        for t in self.tasks:
            nodes=self.rows.get(id(t),())
            for w in nodes[:-1]:
                w.configure(bg=HOVER if t is self.selected else FIELD)

