"""Synthetic video test for local builds and GitHub-hosted macOS runners."""
import platform
import subprocess
import tempfile
from pathlib import Path
from PIL import Image
import XResora as core

def main():
    print("Platform:", platform.platform(), "Architecture:", platform.machine())
    print("AI:", core.AI_AVAILABLE, "Encoder choices:", core.CODECS)
    with tempfile.TemporaryDirectory(prefix="xresora-smoke-") as td:
        root=Path(td);src=root/"input.mp4";dst=root/"output.mp4"
        subprocess.run([core.FFMPEG,"-y","-v","error","-f","lavfi","-i","testsrc2=size=160x90:rate=24:duration=2","-f","lavfi","-i","sine=frequency=440:duration=2","-c:v","libx264","-c:a","aac","-shortest",str(src)],check=True)
        result=core.Job().process(src,dst,core.MODES[2],core.SIZES[1],core.CPU_H264,sample=1,sharp=20,denoise=10,grain=5,fps_choice="60 FPS",device=core.CPU_PRESET)
        meta=core.info(result)
        assert (meta["w"],meta["h"])==(320,180)
        assert abs(float(meta["fps"])-60)<.1
        assert len(meta["audio"])==1
        assert abs(meta["duration"]-1)<.1
        frame=core.Job().preview_frame(src,core.MODES[2],core.SIZES[1],sharp=10,device=core.CPU_PRESET)
        try:
            with Image.open(frame) as image:assert image.size==(320,180)
        finally:
            # Only remove the generated test output, not user data.
            if frame.is_file():frame.unlink()
    print("CPU smoke test passed; AI/VideoToolbox probes are reported independently.")

if __name__=="__main__":main()
