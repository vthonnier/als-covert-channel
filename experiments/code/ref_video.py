# ref_video.py : luminance moyenne par frame de la vidéo ORIGINALE (même scale/fps que l'embed)
import subprocess, numpy as np

def luma_ref(src, dur=85, fps=30, patch=None):
    raw = subprocess.check_output(["ffmpeg","-v","error","-stream_loop","-1","-i",src,"-t",str(dur),
          "-vf",f"scale=160:90,fps={fps},format=gray","-f","rawvideo","-"])
    y = np.frombuffer(raw, np.uint8).reshape(-1, 90, 160).astype(float)
    if patch: y0,y1,x0,x1 = patch; y = y[:, y0:y1, x0:x1]   # zone en face du capteur
    lin = (y/255.0)**2.2                                      # lumière linéaire
    return np.arange(len(y))/fps, lin.mean((1, 2))
