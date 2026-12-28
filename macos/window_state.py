"""Persist normal window position/size and mode; Mac display coordinates via CoreGraphics."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import json, os, sys

@dataclass(frozen=True)
class Display:
    id: str
    x: int
    y: int
    w: int
    h: int

def mac_displays():
    """Return display bounds in macOS global display coordinates (logical points)."""
    if sys.platform!="darwin":return []
    try:
        import ctypes as c
        from ctypes.util import find_library
        cg=c.CDLL(find_library("CoreGraphics") or "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cf=c.CDLL(find_library("CoreFoundation") or "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        class Point(c.Structure):_fields_=[("x",c.c_double),("y",c.c_double)]
        class Size(c.Structure):_fields_=[("width",c.c_double),("height",c.c_double)]
        class Rect(c.Structure):_fields_=[("origin",Point),("size",Size)]
        cg.CGGetActiveDisplayList.argtypes=[c.c_uint32,c.POINTER(c.c_uint32),c.POINTER(c.c_uint32)]
        cg.CGGetActiveDisplayList.restype=c.c_int32
        cg.CGDisplayBounds.argtypes=[c.c_uint32];cg.CGDisplayBounds.restype=Rect
        cg.CGMainDisplayID.restype=c.c_uint32
        cg.CGDisplayCreateUUIDFromDisplayID.argtypes=[c.c_uint32];cg.CGDisplayCreateUUIDFromDisplayID.restype=c.c_void_p
        cf.CFUUIDCreateString.argtypes=[c.c_void_p,c.c_void_p];cf.CFUUIDCreateString.restype=c.c_void_p
        cf.CFStringGetCString.argtypes=[c.c_void_p,c.c_char_p,c.c_long,c.c_uint32];cf.CFStringGetCString.restype=c.c_bool
        cf.CFRelease.argtypes=[c.c_void_p]
        count=c.c_uint32()
        if cg.CGGetActiveDisplayList(0,None,c.byref(count))!=0 or not count.value:return []
        ids=(c.c_uint32*count.value)()
        if cg.CGGetActiveDisplayList(count.value,ids,c.byref(count))!=0:return []
        result=[]
        for display in ids[:count.value]:
            rect=cg.CGDisplayBounds(display)
            ident=str(display);uuid=cg.CGDisplayCreateUUIDFromDisplayID(display)
            if uuid:
                text=cf.CFUUIDCreateString(None,uuid)
                try:
                    if text:
                        buf=c.create_string_buffer(128)
                        if cf.CFStringGetCString(text,buf,128,0x08000100):ident=buf.value.decode("utf8")
                finally:
                    if text:cf.CFRelease(text)
                    cf.CFRelease(uuid)
            x,y,w,h=round(rect.origin.x),round(rect.origin.y),round(rect.size.width),round(rect.size.height)
            if w>0 and h>0:result.append((display,Display(ident,x,y,w,h)))
        main=cg.CGMainDisplayID()
        return [v for _,v in sorted(result,key=lambda pair:pair[0]!=main)]
    except Exception:return []

def displays(root):
    available=mac_displays()
    if available:return available
    return [Display("primary",0,0,max(320,int(root.winfo_screenwidth())),max(240,int(root.winfo_screenheight())))]

def load_settings(path):
    try:
        obj=json.loads(Path(path).read_text(encoding="utf8"))
        return obj if isinstance(obj,dict) else {}
    except (OSError,ValueError,TypeError):return {}

def valid_rect(rect):
    if not isinstance(rect,(list,tuple)) or len(rect)!=4:return None
    if any(type(n) not in (int,float) or not -100000<=n<=100000 for n in rect):return None
    x,y,w,h=map(int,rect)
    if w<100 or h<100:return None
    return x,y,w,h

def overlap(rect,d):
    x,y,w,h=rect
    return max(0,min(x+w,d.x+d.w)-max(x,d.x))*max(0,min(y+h,d.y+d.h)-max(y,d.y))

def choose_display(rect,screens):
    return max(screens,key=lambda d:overlap(rect,d)) if screens else None

def saved_geometry(rect,screens):
    d=choose_display(rect,screens)
    x,y,w,h=rect
    result={"rect":[x,y,w,h]}
    if d:
        result.update({"display":d.id,"display_bounds":[d.x,d.y,d.w,d.h],"offset":[x-d.x,y-d.y]})
    return result

def restore_geometry(settings,screens,default=(1120,780)):
    """Select the original monitor by stable id; clamp to accessible current bounds."""
    if not screens:return (40,40,default[0],default[1])
    raw=settings if isinstance(settings,dict) else {}
    rect=valid_rect(raw.get("rect"))
    if rect:
        d=next((v for v in screens if v.id==raw.get("display")),None)
        if not d:
            old=valid_rect(raw.get("display_bounds"))
            d=next((v for v in screens if old and (v.x,v.y,v.w,v.h)==old),None)
        if not d:
            candidate=choose_display(rect,screens)
            d=candidate if candidate and overlap(rect,candidate)>0 else screens[0]
        x,y,w,h=rect
        offset=raw.get("offset")
        if d.id==raw.get("display") and isinstance(offset,(list,tuple)) and len(offset)==2 and all(type(v) in (int,float) and -100000<=v<=100000 for v in offset):
            x,y=d.x+int(offset[0]),d.y+int(offset[1])
    else:
        d=screens[0];w,h=default;x=d.x+(d.w-w)//2;y=d.y+(d.h-h)//2
    # Reserve room for menu bar/title bar and keep the window on a reachable display.
    top=24 if sys.platform=="darwin" else 0
    bottom=40 if sys.platform=="darwin" else 0
    maxw=max(100,d.w);maxh=max(100,d.h-top-bottom)
    w=max(min(920,maxw),min(int(w),maxw));h=max(min(650,maxh),min(int(h),maxh))
    x=max(d.x,min(int(x),d.x+d.w-w))
    y=max(d.y+top,min(int(y),d.y+d.h-bottom-h))
    return x,y,w,h

def load_window(path):
    value=load_settings(path).get("window")
    return value if isinstance(value,dict) else {}

class WindowMemory:
    def __init__(self,root,path):
        self.root=root;self.path=Path(path);self.pending=None;self.normal=None;self.restoring=True
        saved=load_window(path);screens=displays(root)
        self.normal=restore_geometry(saved,screens)
        x,y,w,h=self.normal
        try:
            root.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            x,y,w,h=restore_geometry({},screens);self.normal=(x,y,w,h)
            root.geometry(f"{w}x{h}+{x}+{y}")
        self.saved_mode=saved.get("mode") if saved.get("mode") in ("maximized","fullscreen") else "normal"
        root.bind("<Configure>",self.on_configure,add="+")
        root.after(100,self.finish_restore)

    def mode(self):
        try:
            if str(self.root.attributes("-fullscreen")).lower() in ("1","true","yes"):return "fullscreen"
        except Exception:pass
        try:
            state=self.root.state()
            if state=="zoomed":return "maximized"
            if state in ("iconic","withdrawn"):return state
        except Exception:pass
        try:
            if str(self.root.attributes("-zoomed")).lower() in ("1","true","yes"):return "maximized"
        except Exception:pass
        return "normal"

    def finish_restore(self):
        if not self.root.winfo_exists():return
        if self.saved_mode=="fullscreen":
            try:self.root.attributes("-fullscreen",True)
            except Exception:pass
        elif self.saved_mode=="maximized":
            try:self.root.state("zoomed")
            except Exception:
                try:self.root.attributes("-zoomed",True)
                except Exception:pass
        self.restoring=False

    def on_configure(self,event):
        if event.widget is not self.root or self.restoring:return
        if self.pending is not None:
            try:self.root.after_cancel(self.pending)
            except Exception:pass
        self.pending=self.root.after(220,self.capture)

    def capture(self):
        self.pending=None
        if self.restoring or self.mode()!="normal":return
        try:
            r=self.root
            rect=valid_rect((r.winfo_x(),r.winfo_y(),r.winfo_width(),r.winfo_height()))
            if rect:self.normal=rect
        except Exception:pass

    def save(self):
        if self.pending is not None:
            try:self.root.after_cancel(self.pending)
            except Exception:pass
            self.pending=None
        if self.mode()=="normal":self.capture()
        if not self.normal:return
        data=load_settings(self.path)
        available=displays(self.root);state=self.mode()
        normal=self.normal
        if state in ("maximized","fullscreen"):
            # A maximized/fullscreen window can be moved to another display by the OS.
            # Keep its last normal dimensions but restore on the display where it closed.
            r=self.root
            current=valid_rect((r.winfo_x(),r.winfo_y(),r.winfo_width(),r.winfo_height()))
            old=choose_display(normal,available)
            actual=choose_display(current,available) if current else None
            if old and actual and old.id!=actual.id:
                shifted=saved_geometry(normal,available)
                shifted["display"]=actual.id
                shifted["display_bounds"]=[actual.x,actual.y,actual.w,actual.h]
                normal=restore_geometry(shifted,available)
        window=saved_geometry(normal,available)
        window["mode"]=state if state in ("maximized","fullscreen") else "normal"
        data["window"]=window
        try:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            tmp=self.path.with_name("."+self.path.name+"."+str(os.getpid())+".tmp")
            tmp.write_text(json.dumps(data,ensure_ascii=False),encoding="utf8")
            tmp.replace(self.path)
        except (OSError,TypeError,ValueError):pass
