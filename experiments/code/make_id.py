# make_id.py  —  python3 make_id.py 173 beacon_173.mp4 [amp]
import subprocess, sys
F = [0.5, 0.8, 1.1, 1.4]; T = 20; T0 = 5

def make(id_, out, amp=0.03):
    syms = [(id_ >> (6 - 2*k)) & 3 for k in range(4)]     # 4 symboles de 2 bits, MSB d'abord
    expr = "0"
    for k in reversed(range(4)):
        t0 = T0 + k*T
        expr = f"if(lt(t,{t0+T}),{amp}*sin(2*PI*{F[syms[k]]}*(t-{t0})),{expr})"
    expr = f"if(lt(t,{T0}),0,{expr})"
    subprocess.run(["ffmpeg","-y","-f","lavfi","-i",
        f"color=c=0xA0A0A0:s=1280x720:r=30:d={T0+4*T}",
        "-vf",f"eq=eval=frame:brightness='{expr}'",
        "-c:v","libx264","-crf","12","-pix_fmt","yuv420p",out], check=True)
    print("symboles :", syms)

if __name__ == "__main__":
    make(int(sys.argv[1]), sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 0.03)