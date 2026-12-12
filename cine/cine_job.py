# Render job for one cinematic. Runs inside Blender 5.3 (background) with only bpy + numpy.
#   blender -b -P cine_job.py -- --blend X.blend --out DIR [--frames 1,60,216 | --step 1] [--scale 100] [--device GPU] [--stage raw,mask,post,video] [--caps caps.json]
import bpy, sys, os, json, math, time
import numpy as np
A = sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else sys.argv[1:]
def arg(k, d=None): return A[A.index(k)+1] if k in A else d
BLEND = arg('--blend'); OUT = arg('--out'); SCALE = int(arg('--scale', '100')); DEV = arg('--device', 'GPU')
STAGES = arg('--stage', 'raw,mask,post,video').split(','); CAPS = arg('--caps'); CLAIM = '--claim' in A
bpy.ops.wm.open_mainfile(filepath=BLEND)
S = bpy.context.scene
LOOK = arg('--look', S.get('look', 'toon'))     # 'toon': flat comic with halftone; 'max': full path tracing, graded in post
SAMPLES = int(arg('--samples', '160' if LOOK == 'max' else '24'))
FR = [int(x) for x in arg('--frames').split(',')] if arg('--frames') else list(range(S.frame_start, S.frame_end+1, int(arg('--step', '1'))))
for d in ('raw', 'mask', 'final'): os.makedirs(os.path.join(OUT, d), exist_ok=True)
LOG = os.path.join(OUT, 'progress.txt')
def log(msg):
    with open(LOG, 'a') as f: f.write(time.strftime('%H:%M:%S ')+msg+'\n')
    print(msg, flush=True)
def device():
    S.render.engine = 'CYCLES'; S.cycles.samples = SAMPLES
    S.render.threads_mode = 'AUTO'; S.render.use_persistent_data = True
    if DEV == 'GPU':
        p = bpy.context.preferences.addons['cycles'].preferences
        for t in ('OPTIX', 'CUDA'):
            try:
                p.compute_device_type = t; p.get_devices()
                gp = [d for d in p.devices if d.type == t]
                if gp:
                    for d in p.devices: d.use = (d.type == t)
                    S.cycles.device = 'GPU'
                    if LOOK == 'max':
                        S.cycles.use_denoising = True; S.cycles.use_adaptive_sampling = True; S.cycles.adaptive_threshold = .015
                        try: S.cycles.denoiser = 'OPTIX' if t == 'OPTIX' else 'OPENIMAGEDENOISE'
                        except Exception as e: log('denoiser: %s' % e)
                    log('device '+t+' '+gp[0].name+' look '+LOOK+' samples %d' % SAMPLES); return
            except Exception as e: log('device fail '+t+' '+str(e))
    S.cycles.device = 'CPU'; S.render.threads_mode = 'AUTO'; log('device CPU')
def gpumem():
    if DEV != 'GPU': return ''
    try:
        import subprocess
        r = subprocess.run(['nvidia-smi', '--query-gpu=memory.used,memory.total', '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=8, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return ', gpu memory %s MB' % r.stdout.strip().split('\n')[0].replace(', ', ' of ')
    except Exception as e: return ''
def pass_(kind):
    S.render.resolution_percentage = SCALE; S.render.image_settings.file_format = 'PNG'; S.render.image_settings.color_mode = 'RGB'
    t0 = time.time(); n = 0
    for f in FR:
        p = os.path.join(OUT, kind, '%04d.png' % f)
        if os.path.exists(p): continue
        if CLAIM:                      # several workers share one frame list: the first to make the lock file renders the frame
            try: os.close(os.open(p[:-4]+'.lock', os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            except FileExistsError: continue
            except Exception as e: log('claim: %s' % e)
        t1 = time.time(); S.frame_set(f); S.render.filepath = p; bpy.ops.render.render(write_still=True); n += 1
        if kind == 'raw' and (n <= 4 or n % 10 == 0): log('frame %d in %.1fs%s' % (f, time.time()-t1, gpumem()))
        if n % 10 == 0 or f == FR[-1]: log('%s %d/%d %.1fs/frame' % (kind, FR.index(f)+1, len(FR), (time.time()-t0)/max(n, 1)))
def mask_setup():
    white = bpy.data.materials.new('MASKW'); white.use_nodes = True; nt = white.node_tree; nt.nodes.clear()
    t = nt.nodes.new('ShaderNodeBsdfToon'); t.component = 'DIFFUSE'; t.inputs['Size'].default_value = .72; t.inputs['Smooth'].default_value = 0
    t.inputs['Color'].default_value = (1, 1, 1, 1); o = nt.nodes.new('ShaderNodeOutputMaterial'); nt.links.new(t.outputs[0], o.inputs[0])
    emw = bpy.data.materials.new('MASKE'); emw.use_nodes = True; nt = emw.node_tree; nt.nodes.clear()
    e = nt.nodes.new('ShaderNodeEmission'); e.inputs[1].default_value = 1; o = nt.nodes.new('ShaderNodeOutputMaterial'); nt.links.new(e.outputs[0], o.inputs[0])
    for ob in S.objects:
        if ob.type in ('MESH', 'CURVE', 'FONT') and ob.data and hasattr(ob.data, 'materials'):
            mats = ob.data.materials
            for i in range(len(mats)): mats[i] = emw if (mats[i] is not None and mats[i].get('emissive')) else white
            if len(mats) == 0: mats.append(white)
    for n in S.world.node_tree.nodes:
        if n.name == 'ENV': n.inputs[1].default_value = 0
        if n.name == 'CAMBG': n.inputs[0].default_value = (1, 1, 1, 1); n.inputs[1].default_value = 1
    S.render.use_freestyle = False; S.cycles.samples = 8
def load(p):
    im = bpy.data.images.load(p); w, h = im.size; a = np.empty(w*h*4, np.float32); im.pixels.foreach_get(a); bpy.data.images.remove(im)
    return a.reshape(h, w, 4)[::-1, :, :3].copy()
def save(a, p):
    h, w = a.shape[:2]; im = bpy.data.images.new('o', w, h, alpha=False)
    b = np.ones((h, w, 4), np.float32); b[..., :3] = a[::-1]; im.pixels.foreach_set(b.ravel())
    im.file_format = 'PNG'; im.filepath_raw = p; im.save(); bpy.data.images.remove(im)
PAPER = np.array([0xf3, 0xe9, 0xd2], np.float32)/255.
def comic_post(a, m3, f, n0, n1):
    h, w = a.shape[:2]; cell = 5.6*w/720.
    m = m3 @ np.array([.3, .59, .11], np.float32)
    k = np.array([.2, .6, .2], np.float32)
    m = k[0]*np.roll(m, 1, 0)+k[1]*m+k[2]*np.roll(m, -1, 0); m = k[0]*np.roll(m, 1, 1)+k[1]*m+k[2]*np.roll(m, -1, 1)
    lum = a @ np.array([.3, .59, .11], np.float32)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    ang = math.radians(45); u = (xx*math.cos(ang)+yy*math.sin(ang))/cell; v = (-xx*math.sin(ang)+yy*math.cos(ang))/cell
    du = u-np.round(u); dv = v-np.round(v); dist = np.sqrt(du*du+dv*dv)
    shadow = np.clip((.5-m)/.3, 0, 1); fade = np.clip((lum-.08)/.12, 0, 1)
    r = .5*np.sqrt(shadow)*fade; edge = np.clip((r-dist)*cell*1.2+.5, 0, 1)
    g_ = a.mean(axis=2, keepdims=True); a = np.clip(g_+(a-g_)*1.15, 0, 1)
    out = a*(1-.36*edge[..., None]); out = out*(.95+.05*PAPER)
    hi = np.clip((lum-.9)/.1, 0, 1)[..., None]; out = out*(1-hi*.35)+PAPER*hi*.35
    rng = np.random.default_rng(1); out += rng.standard_normal((h, w, 1)).astype(np.float32)*2/255.
    # fade in from black, out to black (frames counted inside the clip)
    k = min(1, (f-n0)/14.0) if f-n0 < 14 else (min(1, (n1-f)/18.0) if n1-f < 18 else 1)
    return np.clip(out, 0, 1)*max(0, k)
def _blur(x, r):
    """box blur by running sums, twice, on a float32 image (H, W, C)"""
    for _ in range(2):
        for ax in (0, 1):
            p = np.concatenate([np.repeat(np.take(x, [0], axis=ax), r+1, axis=ax), x, np.repeat(np.take(x, [-1], axis=ax), r, axis=ax)], axis=ax)
            c = np.cumsum(p, axis=ax, dtype=np.float32); n = x.shape[ax]
            x = (np.take(c, range(2*r+1, 2*r+1+n), axis=ax) - np.take(c, range(0, n), axis=ax))/(2*r+1)
    return x
def grade_max(a, f, n0, n1):
    """the engine's own finishing pass for the path-traced look: bloom, soft contrast, vignette, moving grain, fades"""
    h, w = a.shape[:2]; lum = a @ np.array([.3, .59, .11], np.float32)
    k = 4; hh, ww = h//k*k, w//k*k
    small = a[:hh, :ww].reshape(hh//k, k, ww//k, k, 3).mean(axis=(1, 3)); sl = small @ np.array([.3, .59, .11], np.float32)
    glow = small*np.clip((sl-.72)/.28, 0, 1)[..., None]
    g = _blur(glow, max(2, int(w/k*.018))) * .55 + _blur(glow, max(4, int(w/k*.06))) * .45
    gl = np.repeat(np.repeat(g, k, axis=0), k, axis=1); G = np.zeros_like(a); G[:hh, :ww] = gl
    out = 1 - (1 - a)*(1 - np.clip(G*.5, 0, 1))                    # screen the glow over the picture
    out = out + (out - .5)*.06*(1 - np.abs(out - .5)*2)            # a touch more contrast in the mid tones
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32); r2 = ((xx - w/2)/(w*.62))**2 + ((yy - h/2)/(h*.62))**2
    out = out*(1 - .22*np.clip(r2, 0, 1.6)**1.3)[..., None]
    rng = np.random.default_rng(f); out += rng.standard_normal((h, w, 1)).astype(np.float32)*1.6/255.
    kf = min(1, (f-n0)/14.0) if f-n0 < 14 else (min(1, (n1-f)/18.0) if n1-f < 18 else 1)
    return np.clip(out, 0, 1)*max(0, kf)
def post():
    t0 = time.time(); n0, n1 = (FR[0], FR[-1]) if arg('--frames') else (S.frame_start, S.frame_end)
    if LOOK == 'max':
        for i, f in enumerate(FR):
            p = os.path.join(OUT, 'final', '%04d.png' % f)
            if os.path.exists(p): continue
            save(grade_max(load(os.path.join(OUT, 'raw', '%04d.png' % f)), f, n0, n1), p)
            if i % 20 == 0: log('grade %d/%d' % (i+1, len(FR)))
        log('grade done %.0fs' % (time.time()-t0)); return
    for i, f in enumerate(FR):
        p = os.path.join(OUT, 'final', '%04d.png' % f)
        if os.path.exists(p): continue
        save(comic_post(load(os.path.join(OUT, 'raw', '%04d.png' % f)), load(os.path.join(OUT, 'mask', '%04d.png' % f)), f, n0, n1), p)
        if i % 20 == 0: log('post %d/%d' % (i+1, len(FR)))
    log('post done %.0fs' % (time.time()-t0))
def video():
    fps = S.render.fps; W = S.render.resolution_x*SCALE//100; H = S.render.resolution_y*SCALE//100
    W -= W % 2; H -= H % 2
    V = bpy.data.scenes.new('encode'); V.render.resolution_x = W; V.render.resolution_y = H; V.render.resolution_percentage = int(arg('--vscale', '100')); V.render.fps = fps
    V.frame_start = FR[0]; V.frame_end = FR[-1]
    ed = V.sequence_editor_create()
    files = ['%04d.png' % f for f in FR]
    st = ed.strips.new_image('img', os.path.join(OUT, 'final', files[0]), 1, FR[0])
    for fn in files[1:]: st.elements.append(fn)
    caps = json.load(open(CAPS, encoding='utf-8')) if CAPS and os.path.exists(CAPS) else []
    for i, c in enumerate(caps):
        t = ed.strips.new_effect('cap%d' % i, 'TEXT', 2+i, frame_start=int(c['from']), length=int(c['to'])-int(c['from']))
        t.text = c['text']; t.font_size = c.get('size', 46)*H/1350.; t.color = (.07, .065, .06, 1)
        t.location = (.5, c.get('y', .1)); t.wrap_width = c.get('wrap', .8)
        for k_, v_ in (('alignment_x', 'CENTER'), ('anchor_x', 'CENTER'), ('anchor_y', 'CENTER'), ('use_box', True), ('box_color', (.953, .914, .824, 1)), ('box_margin', .012), ('use_shadow', False), ('use_bold', bool(c.get('bold')))):
            try: setattr(t, k_, v_)
            except Exception as e: log('cap attr %s: %s' % (k_, e))
        try:
            for fr_, al in ((c['from'], 0), (c['from']+8, 1), (c['to']-8, 1), (c['to'], 0)):
                t.blend_alpha = al; t.keyframe_insert('blend_alpha', frame=fr_)
        except Exception as e: log('cap fade: %s' % e)
    r = V.render; im = r.image_settings
    try: im.media_type = 'VIDEO'
    except Exception as e: log('media_type: %s' % e)
    im.file_format = 'FFMPEG'; r.ffmpeg.format = 'MPEG4'; r.ffmpeg.codec = 'H264'; r.ffmpeg.constant_rate_factor = arg('--crf', 'HIGH'); r.ffmpeg.ffmpeg_preset = 'GOOD'; r.ffmpeg.gopsize = fps; r.ffmpeg.audio_codec = 'NONE'
    V.view_settings.view_transform = 'Standard'; V.view_settings.look = 'None'
    r.filepath = os.path.join(OUT, arg('--name', 'clip')+'.mp4'); r.use_file_extension = False
    bpy.ops.render.render(animation=True, scene=V.name)
    log('video done %s %d bytes' % (r.filepath, os.path.getsize(r.filepath)))
try:
    log('start frames=%d scale=%d stages=%s' % (len(FR), SCALE, STAGES)); device()
    if 'raw' in STAGES: pass_('raw')
    if 'mask' in STAGES and LOOK != 'max': mask_setup(); pass_('mask')
    if 'post' in STAGES: post()
    if 'video' in STAGES: video()
    log('ALLDONE')
except Exception as e:
    import traceback; log('ERROR '+traceback.format_exc())
