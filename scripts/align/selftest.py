"""Proves the aligner on real Warren County imagery, with a known right answer.

Takes a real 2004 NAIP photo of Bowling Green, distorts it the way an old film
frame is distorted (rotation, tilt, lens distortion, contrast, blur, grain,
some changed blocks), gives the aligner deliberately wrong starting corners,
and aligns it against the 1990s black-and-white reference. Because we made the
distortion ourselves, we know exactly where every pixel belongs, so the error
is measured, not estimated.

Usage: python3 selftest.py <out dir>   (needs network; runs in GitHub Actions)
"""
import json, math, os, sys, time
import numpy as np
import cv2

sys.path.insert(0, os.path.dirname(__file__))
import aligner
from refs import chip

OUT = sys.argv[1] if len(sys.argv) > 1 else 'align-test'
os.makedirs(OUT, exist_ok=True)


def run(name, cx, cy, rot_deg, start_err_m, start_rot_deg, src='naip2004', ref='doq', lens=0.015, flip90=0):
    rng = np.random.default_rng(sum(map(ord, name)))
    fw = fh = 2400
    gsd = 1.9
    th = math.radians(rot_deg)
    half = fw / 2 * gsd * 1.6
    S, sgeo = chip(src, cx - half, cy - half, cx + half, cy + half, 1.0)

    def frame_to_world(q):
        u = (q - fw / 2) / (fw / 2)
        r2 = (u ** 2).sum(-1, keepdims=True)
        u = u * (1 + lens * r2) + 0.01 * u * u[..., ::-1]
        v = u * (fw / 2) * gsd
        X = cx + v[..., 0] * math.cos(th) - v[..., 1] * math.sin(th)
        Y = cy - (v[..., 0] * math.sin(th) + v[..., 1] * math.cos(th))
        return np.stack([X, Y], -1)

    qq = np.stack(np.meshgrid(np.arange(fw), np.arange(fh)), -1).astype(np.float32)
    wp = frame_to_world(qq)
    x0, y1, res = sgeo
    frame = cv2.remap(S, ((wp[..., 0] - x0) / res).astype(np.float32), ((y1 - wp[..., 1]) / res).astype(np.float32), cv2.INTER_LINEAR)
    # old-film look
    frame = (255 * (frame / 255.0) ** 1.3).astype(np.uint8)
    yy, xx = np.mgrid[0:fh, 0:fw]
    vign = 1 - 0.25 * (((xx - fw / 2) / (fw / 2)) ** 2 + ((yy - fh / 2) / (fh / 2)) ** 2) / 2
    frame = (frame * vign).astype(np.uint8)
    for _ in range(60):
        x, y = rng.integers(0, fw, 2)
        cv2.rectangle(frame, (int(x), int(y)), (int(x + 50), int(y + 50)), int(rng.integers(60, 200)), -1)
    frame = cv2.GaussianBlur(frame, (5, 5), 0)
    frame = np.clip(frame + rng.normal(0, 9, frame.shape), 0, 255).astype(np.uint8)
    frame[:40] = 20; frame[-40:] = 20; frame[:, :40] = 20; frame[:, -40:] = 20   # film border
    if flip90:
        frame = np.ascontiguousarray(np.rot90(frame, flip90))

    C = frame_to_world(np.float32([[0, 0], [fw, 0], [fw, fh], [0, fh]]))
    c0 = C.mean(0)
    a = math.radians(start_rot_deg)
    Rm = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    ang = rng.uniform(0, 2 * math.pi)
    Crough = (C - c0) @ Rm.T * 1.04 + c0 + start_err_m * np.array([math.cos(ang), math.sin(ang)])
    H0 = aligner.corners_to_H(Crough, fw, fh)

    t = time.time()
    lines = []
    fit, rep = aligner.align(frame, H0, ref=ref, log=lambda *m: (print(*m, flush=True), lines.append(' '.join(map(str, m)))))
    secs = time.time() - t

    test = np.stack(np.meshgrid(np.linspace(.05, .95, 40) * fw, np.linspace(.05, .95, 40) * fh), -1).reshape(-1, 2)
    truth_q = test
    if flip90:  # frame pixels were rotated; map test points back to the unrotated frame
        k = flip90 % 4
        for _ in range(k):
            truth_q = np.c_[fw - 1 - truth_q[:, 1], truth_q[:, 0]]
    truth = frame_to_world(truth_q.astype(np.float32))
    res_ = {}
    for label, pred in [('start', aligner.apply(H0, test)), ('aligned', fit.fwd(test))]:
        e = np.hypot(*(pred - truth).T)
        res_[label] = dict(median=round(float(np.median(e)), 1), p90=round(float(np.percentile(e, 90)), 1), max=round(float(e.max()), 1))
    out = dict(name=name, seconds=round(secs), control_points=rep['control_points'], cv=rep['cv'], error_m=res_)
    print(json.dumps(out), flush=True)

    # picture: aligned frame (red) over reference (cyan) for a 1.5 km window at the center
    win = 750
    R, rgeo = chip(ref, cx - win, cy - win, cx + win, cy + win, 1.0)
    F = aligner.warp_to_grid(frame, fit, rgeo, R.shape[0])
    cv2.imwrite(os.path.join(OUT, f'{name}_overlay.jpg'), np.dstack([R, R, F]), [cv2.IMWRITE_JPEG_QUALITY, 85])
    with open(os.path.join(OUT, f'{name}.log'), 'w') as f:
        f.write('\n'.join(lines))
    return out


if __name__ == '__main__':
    # UTM 16N coordinates of Warren County test sites
    cases = [
        ('downtown', 549521, 4094096, 23, 350, 4, 0),    # Bowling Green center
        ('farmland', 564927, 4098449, -61, 500, 6, 0),   # east of town: few buildings, hardest
        ('rotated', 546740, 4090009, 8, 300, 3, 1),      # frame stored 90 degrees off from its corners
    ]
    results = [run(*c[:6], flip90=c[6]) for c in cases]
    with open(os.path.join(OUT, 'results.json'), 'w') as f:
        json.dump(results, f, indent=1)
    print('\nSUMMARY')
    for r in results:
        print(f"{r['name']:10s} start median {r['error_m']['start']['median']:6.0f} m  ->  aligned median {r['error_m']['aligned']['median']:5.1f} m, "
              f"90% {r['error_m']['aligned']['p90']:5.1f} m, max {r['error_m']['aligned']['max']:6.1f} m  "
              f"({r['control_points']} control points, {r['seconds']} s)")
