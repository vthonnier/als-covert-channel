# decode_id.py  —  python3 decode_id.py capture.csv
import numpy as np, pandas as pd, sys
F = [0.5, 0.8, 1.1, 1.4]; T = 20; T0 = 5

df = pd.read_csv(sys.argv[1])
t = df["host_ts_s"].values - df["host_ts_s"].values[0]; lux = df["raw_lux"].values

def tone(tt, xx, f):
    A = np.c_[np.sin(2*np.pi*f*tt), np.cos(2*np.pi*f*tt), np.ones_like(tt), tt - tt.mean()]
    c = np.linalg.lstsq(A, xx, rcond=None)[0]
    return np.hypot(c[0], c[1])

val, ok = 0, True
for k in range(4):
    m = (t >= T0 + k*T + 1) & (t < T0 + (k+1)*T - 1)       # marge de 1 s de chaque côté
    amps = np.array([tone(t[m], lux[m], f) for f in F])
    s = int(np.argmax(amps)); second = np.sort(amps)[-2]
    ratio = amps[s] / second
    ok &= ratio > 2
    print(f"symbole {k}: amps={np.round(amps,2)} -> {s:02b}  (rapport au 2e : {ratio:.1f})")
    val = (val << 2) | s
print(f"ID décodé : {val}  | {'fiable' if ok else 'DOUTEUX (rapport < 2 sur au moins un symbole)'}")