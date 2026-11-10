import numpy as np, pandas as pd

df = pd.read_csv("als_lux_1794104161.csv")
t = df["host_ts_s"].values - df["host_ts_s"].values[0]
lux = df["raw_lux"].values
print(f"durée : {t[-1]:.1f} s | fs moyenne : {len(t)/t[-1]:.2f} Hz | pas médian : {np.median(np.diff(t)):.3f} s")

def tone(tt, xx, f):
    A = np.c_[np.sin(2*np.pi*f*tt), np.cos(2*np.pi*f*tt),
              np.ones_like(tt), tt - tt.mean()]      # offset + dérive linéaire retirés
    c = np.linalg.lstsq(A, xx, rcond=None)[0]
    return np.hypot(c[0], c[1])

labels = ["plat", "10 %", "5 %", "2 %", "1 %", "0.5 %", "0.25 %"]
print(f"{'palier':>7} | {'n':>3} | {'amp@2Hz':>8} | {'bruit':>6} | {'SNR':>5}")
for k, lab in enumerate(labels):
    m = (t >= 5*k + 1) & (t < 5*k + 4)               # 3 s au centre de chaque palier de 5 s
    tt, xx = t[m], lux[m]
    a = tone(tt, xx, 2.0)
    # bruit : même estimateur sur des fréquences voisines (hors 2 Hz et son repliement)
    noise = np.median([tone(tt, xx, f) for f in np.arange(0.4, 2.6, 0.1) if abs(f - 2) > 0.4])
    print(f"{lab:>7} | {m.sum():3d} | {a:8.3f} | {noise:6.3f} | {a/noise:5.1f}")