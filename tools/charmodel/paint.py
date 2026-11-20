"""Paint-over: turn model renders into painted art with the local ComfyUI.

The 3D model fixes proportions, pose and camera; the image model only paints.
Each job sends ComfyUI two images made from the model:
  render  -> img2img start point (keeps costume, colours, silhouette)
  pose    -> OpenPose skeleton projected from the model's own joints
             (ControlNet keeps the pose when the painter wanders)

  .venv/bin/python paint.py prep [char ...]     # WSL: write inputs + jobs.json into ComfyUI/input
  python.exe -I paint.py run [--seed N]         # Windows, ComfyUI's python_embeded: queue jobs
  .venv/bin/python paint.py sheets              # WSL: one sheet per angle, model above painting

`run` uses the standard library only so ComfyUI's embedded Python can execute it
against 127.0.0.1 without exposing the server on the network.
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import uuid

COMFY = os.environ.get("COMFY_DIR", "/mnt/c/AI/ComfyUI_windows_portable/ComfyUI")
WIN_COMFY = r"C:\AI\ComfyUI_windows_portable\ComfyUI"
PREFIX = "cm_"
W, H = 832, 1216            # an SDXL-native portrait bucket; other sizes degrade SDXL composition
VIEWS = [("front", 0, 5), ("three-quarter", 40, 8), ("side", 90, 5)]
VIEW_WORDS = {"front": "front view, facing the viewer",
              "three-quarter": "three-quarter view",
              "side": "side view, full profile"}
CKPT = "DreamShaperXL_Lightning.safetensors"
CNET = "xinsir_openpose_sdxl.safetensors"
# Tuned on the first test image: higher denoise invents new costumes, lower keeps the toy look.
DENOISE = 0.62
CN_STRENGTH = 0.7
STYLE = ("painterly oil and gouache illustration, confident brushwork, warm golden-hour key light, "
         "cool teal shadows, rich texture, golden age of sail, 18th century caribbean, masterpiece, highly detailed")
NEGATIVE = ("photo, photorealistic, 3d render, cgi, plastic, toy, doll, anime, pixel art, text, letters, watermark, "
            "signature, frame, border, blurry, lowres, deformed, disfigured, extra fingers, extra limbs, bad anatomy, "
            "multiple people, cropped, out of frame, cut off feet, modern clothing")


# ---------------------------------------------------------------- prep (WSL)
def openpose_image(kp, size):
    """Draw COCO-18 keypoints the way the ControlNet OpenPose annotator does."""
    from PIL import Image, ImageDraw
    import math
    limbs = [(1, 2), (1, 5), (2, 3), (3, 4), (5, 6), (6, 7), (1, 8), (8, 9), (9, 10), (1, 11), (11, 12),
             (12, 13), (1, 0), (0, 14), (14, 16), (0, 15), (15, 17)]
    colors = [(255, 0, 0), (255, 85, 0), (255, 170, 0), (255, 255, 0), (170, 255, 0), (85, 255, 0), (0, 255, 0),
              (0, 255, 85), (0, 255, 170), (0, 255, 255), (0, 170, 255), (0, 85, 255), (0, 0, 255), (85, 0, 255),
              (170, 0, 255), (255, 0, 255), (255, 0, 170), (255, 0, 85)]
    img = Image.new("RGB", size, (0, 0, 0))
    over = Image.new("RGB", size, (0, 0, 0))
    d = ImageDraw.Draw(over)
    sw = max(4, size[1] // 128)
    for i, (a, b) in enumerate(limbs):
        if kp[a] is None or kp[b] is None:
            continue
        (x0, y0), (x1, y1) = kp[a], kp[b]
        L = math.hypot(x1 - x0, y1 - y0); ang = math.atan2(y1 - y0, x1 - x0)
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        pts = [(mx + math.cos(t) * L / 2 * math.cos(ang) - math.sin(t) * sw * math.sin(ang),
                my + math.cos(t) * L / 2 * math.sin(ang) + math.sin(t) * sw * math.cos(ang))
               for t in [k * math.pi / 18 for k in range(36)]]
        d.polygon(pts, fill=colors[i])
    img = Image.blend(img, over, 0.6)
    d = ImageDraw.Draw(img)
    for i, p in enumerate(kp):
        if p is not None:
            d.ellipse([p[0] - sw, p[1] - sw, p[0] + sw, p[1] + sw], fill=colors[i])
    return img


def prep(chars):
    import numpy as np
    from PIL import Image
    import kit
    import render
    jobs = []
    for char in chars:
        spec = kit.load(char)
        parts, p, a = kit.build(spec)
        Hm = p["height"]
        tris, cols = render.tessellate(parts, Hm, (0.002, 0.3))
        up = np.array([0, 0, a["floor_shift"]])
        P = lambda v: np.array([v.X, v.Y, v.Z]) + up
        L, R = 1, -1        # X+ is the character's left
        arm, leg = a["arms"], a["legs"]
        neck = (P(arm[L]["S"]) + P(arm[R]["S"])) / 2
        pts = [P(a["nose"]), neck, P(arm[R]["S"]), P(arm[R]["E"]), P(arm[R]["W"]), P(arm[L]["S"]), P(arm[L]["E"]),
               P(arm[L]["W"]), P(leg[R]["Hp"]), P(leg[R]["K"]), P(leg[R]["A"]), P(leg[L]["Hp"]), P(leg[L]["K"]),
               P(leg[L]["A"]), P(a["eyes"][R]), P(a["eyes"][L]), P(a["ears"][R]), P(a["ears"][L])]
        head_c = np.array([0, 0, a["hz"]]) + up
        for view, az, el in VIEWS:
            Rm = render.camera(az, el)
            img, _, project = render.raster(tris, cols, Rm, Hm, W, H, bg=(0.82, 0.76, 0.64), fill=0.88)
            q = project(np.array(pts))
            hc = project(head_c[None])[0]
            kp = []
            for i, (x, y, depth) in enumerate(q):
                # Face points on the far side of the head are hidden, as a pose detector would report.
                hidden = i in (0, 14, 15, 16, 17) and depth < hc[2] - (0.0 if i in (16, 17) else a["rx"] * 0.2)
                kp.append(None if hidden else (float(x), float(y)))
            base = f"{PREFIX}{char.replace(':', '_')}_{view}"
            Image.fromarray(img).save(f"{COMFY}/input/{base}_render.png")
            openpose_image(kp, (W, H)).save(f"{COMFY}/input/{base}_pose.png")
            jobs.append(dict(name=base, render=f"{base}_render.png", pose=f"{base}_pose.png",
                             prompt=f"full body painting of {spec['paint_prompt']}, standing, {VIEW_WORDS[view]}, "
                                    f"plain warm parchment background, {STYLE}"))
    with open(f"{COMFY}/input/{PREFIX}jobs.json", "w") as f:
        json.dump(jobs, f, indent=1)
    print(f"{len(jobs)} jobs written to {COMFY}/input")


# ---------------------------------------------------------------- run (Windows, stdlib)
def graph(job, seed):
    return {
        "ckpt": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": CKPT}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["ckpt", 1], "text": job["prompt"]}},
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["ckpt", 1], "text": NEGATIVE}},
        "img": {"class_type": "LoadImage", "inputs": {"image": job["render"]}},
        "pose": {"class_type": "LoadImage", "inputs": {"image": job["pose"]}},
        "enc": {"class_type": "VAEEncode", "inputs": {"pixels": ["img", 0], "vae": ["ckpt", 2]}},
        "cnl": {"class_type": "ControlNetLoader", "inputs": {"control_net_name": CNET}},
        "cn": {"class_type": "ControlNetApplyAdvanced", "inputs": {
            "positive": ["pos", 0], "negative": ["neg", 0], "control_net": ["cnl", 0], "image": ["pose", 0],
            "strength": CN_STRENGTH, "start_percent": 0.0, "end_percent": 0.85}},
        "ks": {"class_type": "KSampler", "inputs": {
            "model": ["ckpt", 0], "positive": ["cn", 0], "negative": ["cn", 1], "latent_image": ["enc", 0],
            "seed": seed, "steps": 10, "cfg": 2.0, "sampler_name": "dpmpp_sde", "scheduler": "karras",
            "denoise": DENOISE}},
        "dec": {"class_type": "VAEDecode", "inputs": {"samples": ["ks", 0], "vae": ["ckpt", 2]}},
        "save": {"class_type": "SaveImage", "inputs": {"images": ["dec", 0], "filename_prefix": "charmodel/" + job["name"]}},
    }


def run(seed, only):
    host = "http://127.0.0.1:8188"
    jobs = json.load(open(os.path.join(WIN_COMFY, "input", PREFIX + "jobs.json")))
    if only:
        jobs = [j for j in jobs if any(o in j["name"] for o in only)]
    cid = uuid.uuid4().hex
    for job in jobs:
        body = json.dumps({"prompt": graph(job, seed), "client_id": cid}).encode()
        req = urllib.request.Request(host + "/prompt", body, {"Content-Type": "application/json"})
        try:
            pid = json.loads(urllib.request.urlopen(req, timeout=60).read())["prompt_id"]
        except urllib.error.HTTPError as e:
            sys.exit(e.read().decode()[:2000])
        t0 = time.time()
        while True:
            h = json.loads(urllib.request.urlopen(f"{host}/history/{pid}", timeout=60).read())
            if pid in h:
                st = h[pid].get("status", {})
                if st.get("status_str") == "error":
                    sys.exit(json.dumps(st.get("messages"))[:2000])
                outs = [im["filename"] for o in h[pid]["outputs"].values() for im in o.get("images", [])]
                print(job["name"], outs, f"{time.time() - t0:.1f}s", flush=True)
                break
            time.sleep(0.5)


# ---------------------------------------------------------------- sheets (WSL)
def sheets(chars):
    import glob
    from PIL import Image, ImageDraw
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "paint")
    os.makedirs(out, exist_ok=True)
    tw, th = W // 2, H // 2
    for view, _, _ in VIEWS:
        sheet = Image.new("RGB", (tw * len(chars), th * 2 + 30), "white")
        d = ImageDraw.Draw(sheet)
        d.text((8, 8), f"{view} view  -  top: build123d model   bottom: ComfyUI paint-over", fill=(0, 0, 0))
        for i, char in enumerate(chars):
            base = f"{PREFIX}{char.replace(':', '_')}_{view}"
            sheet.paste(Image.open(f"{COMFY}/input/{base}_render.png").resize((tw, th)), (i * tw, 30))
            painted = sorted(glob.glob(f"{COMFY}/output/charmodel/{base}_*.png"), key=os.path.getmtime)
            if painted:
                Image.open(painted[-1]).convert("RGB").save(f"{out}/{base}_painted.png")
                sheet.paste(Image.open(painted[-1]).convert("RGB").resize((tw, th)), (i * tw, 30 + th))
        sheet.save(f"{out}/sheet_{view}.png")
        print(f"{out}/sheet_{view}.png")


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    chars = [a for a in args if not a.startswith("--")] or ["wren", "calder", "bale"]
    if cmd == "prep":
        prep(chars)
    elif cmd == "run":
        seed = int(args[args.index("--seed") + 1]) if "--seed" in args else 1234
        run(seed, [a for a in args if not a.startswith("--") and not a.isdigit()])
    elif cmd == "sheets":
        sheets(chars)
