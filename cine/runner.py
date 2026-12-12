# Render runner v2. Runs on the desktop inside a background Blender:  blender -b -P runner.py
# It reads cine/manifest.json on the cinematics branch before every clip, keeps its own code and the asset
# library in step with that manifest, renders one clip at a time on the graphics card, and serves the results
# on 127.0.0.1:8765 so they can be collected.
import bpy, subprocess, os, sys, time, json, hashlib, threading, urllib.request, shutil
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
VERSION = 3
d = os.path.dirname(os.path.abspath(__file__)); B = bpy.app.binary_path; job = os.path.join(d, 'cine_job.py')
BASE = 'https://raw.githubusercontent.com/Tim-gif-debug/uscb-game/cinematics/cine/'
FR = list(range(1, 217)); NOWIN = 0x08000000
CUR = {'clip': None, 'stage': 'starting', 'manifest': 0, 'started': time.strftime('%m-%d %H:%M:%S'), 'version': VERSION, 'assets': '', 'note': ''}
def st(m):
    with open(os.path.join(d, 'runner_status.txt'), 'a') as f: f.write(time.strftime('%m-%d %H:%M:%S ') + m + '\n')
def md5(p): return hashlib.md5(open(p, 'rb').read()).hexdigest()
def count(name, k):
    q = os.path.join(d, name, k); return len([f for f in os.listdir(q) if f.endswith('.png')]) if os.path.isdir(q) else 0
def size(p): return os.path.getsize(p) if os.path.exists(p) else 0
def state():
    names = sorted(n for n in os.listdir(d) if os.path.isdir(os.path.join(d, n)) and os.path.exists(os.path.join(d, n, 'src.md5')))
    out = {}
    for n in names:
        tag = os.path.join(d, n, 'done.json'); dn = json.load(open(tag)) if os.path.exists(tag) else {}
        out[n] = {'raw': count(n, 'raw'), 'mask': count(n, 'mask'), 'final': count(n, 'final'), 'mp4': size(os.path.join(d, n, n + '.mp4')), 'review': size(os.path.join(d, n, n + '_review.mp4')), 'done': dn.get('md5', ''), 'look': dn.get('look', ''), 'secs': dn.get('secs', 0)}
    tail = ''
    try: tail = open(os.path.join(d, 'runner_status.txt')).read()[-700:]
    except Exception: pass
    return {'now': time.strftime('%m-%d %H:%M:%S'), 'cur': CUR, 'clips': out, 'tail': tail}
class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=d, **k)
    def end_headers(self):
        self.send_header('Access-Control-Allow-Origin', 'https://github.com'); self.send_header('Access-Control-Allow-Private-Network', 'true'); self.send_header('Cache-Control', 'no-store'); super().end_headers()
    def do_OPTIONS(self):
        self.send_response(204); self.send_header('Access-Control-Allow-Methods', 'GET, OPTIONS'); self.send_header('Access-Control-Allow-Headers', '*'); self.end_headers()
    def do_GET(self):
        if self.path.startswith('/state'):
            b = json.dumps(state()).encode(); self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b); return
        return super().do_GET()
    def list_directory(self, path): self.send_error(403); return None
    def log_message(self, *a): pass
SRV = [None]
def serve():
    for i in range(40):                       # the port may still be held by the runner this one replaces
        try: SRV[0] = ThreadingHTTPServer(('127.0.0.1', 8765), H); break
        except Exception as e: time.sleep(3)
    if SRV[0]: SRV[0].serve_forever()
    else: st('could not open the local port')
threading.Thread(target=serve, daemon=True).start()
def fetch(url, tries=3):
    for i in range(tries):
        try: return urllib.request.urlopen(url + ('&' if '?' in url else '?') + 't=%d' % time.time(), timeout=180).read()
        except Exception as e:
            if i == tries-1: raise
            time.sleep(5)
def sync_code(man):
    """keep cine_job.py and this file equal to the versions the manifest names; restart when this file changed"""
    restart = False
    for fn, md in (man.get('code') or {}).items():
        if fn not in ('runner.py', 'cine_job.py'): continue
        p = os.path.join(d, fn)
        if os.path.exists(p) and md5(p) == md: continue
        data = fetch(BASE + fn)
        if hashlib.md5(data).hexdigest() != md: st('%s on GitHub does not match the manifest yet' % fn); continue
        open(p + '.new', 'wb').write(data); os.replace(p + '.new', p); st('updated ' + fn)
        if fn == 'runner.py': restart = True
    if restart:
        st('restarting with the new runner')
        if SRV[0]:
            try: SRV[0].shutdown(); SRV[0].server_close()
            except Exception: pass
        lf = open(os.path.join(d, 'runner_log.txt'), 'a')
        subprocess.Popen([B, '-b', '-P', os.path.join(d, 'runner.py')], cwd=d, stdout=lf, stderr=subprocess.STDOUT, creationflags=0x00000008 | 0x00000200, close_fds=True)
        os._exit(0)
ASSETS = {'md5': None}
def sync_assets(man):
    md = man.get('assets')
    if not md or ASSETS['md5'] == md: return
    data = fetch(BASE + 'assets.json')
    if hashlib.md5(data).hexdigest() != md: st('assets.json on GitHub does not match the manifest yet'); return
    lst = json.loads(data.decode('utf-8')); got = 0; bad = 0; CUR['stage'] = 'assets'
    try: sysdata = bpy.utils.system_resource('DATAFILES')
    except Exception: sysdata = os.path.join(os.path.dirname(B), '%d.%d' % bpy.app.version[:2], 'datafiles')
    for i, a in enumerate(lst):
        p = os.path.join(d, 'assets', *a['p'].split('/')); CUR['assets'] = '%d/%d' % (i+1, len(lst))
        if 'zip' in a:                         # a folder of small files delivered as one archive
            mk = os.path.join(p, '.md5')
            if os.path.exists(mk) and open(mk).read().strip() == a['m']: continue
            try:
                b = fetch(a['zip'])
                if hashlib.md5(b).hexdigest() != a['m']: bad += 1; continue
                import zipfile, io
                os.makedirs(p, exist_ok=True); z = zipfile.ZipFile(io.BytesIO(b))
                for zn in z.namelist():
                    if zn.endswith('/') or '..' in zn or zn.startswith('/'): continue
                    open(os.path.join(p, os.path.basename(zn)), 'wb').write(z.read(zn))
                open(mk, 'w').write(a['m']); got += 1
            except Exception as e: bad += 1
            continue
        if os.path.exists(p) and ('s' in a or ('m' not in a) or md5(p) == a['m']): continue
        os.makedirs(os.path.dirname(p), exist_ok=True)
        try:
            if 'local' in a: shutil.copyfile(os.path.join(sysdata, *a['local'].split('/')), p); got += 1; continue
            b = fetch(a['u'])
            if 's' in a:                         # a big library texture, checked by sha256 and kept as a reduced copy
                if hashlib.sha256(b).hexdigest() != a['s']: bad += 1; continue
                tmp = p + '.orig' + os.path.splitext(a['u'])[1]; open(tmp, 'wb').write(b)
                im = bpy.data.images.load(tmp); w_, h_ = im.size; mx = int(a.get('scale', 1024))
                if max(w_, h_) > mx: im.scale(max(1, mx*w_//max(w_, h_)), max(1, mx*h_//max(w_, h_)))
                im.filepath_raw = p; im.file_format = 'JPEG' if p.lower().endswith(('.jpg', '.jpeg')) else 'PNG'; im.save(); bpy.data.images.remove(im); os.remove(tmp); got += 1; continue
            if hashlib.md5(b).hexdigest() != a['m']: bad += 1; continue
            open(p, 'wb').write(b); got += 1
        except Exception as e: bad += 1
    st('assets: %d fetched, %d failed, %d listed' % (got, bad, len(lst))); CUR['stage'] = None
    if not bad: ASSETS['md5'] = md
def missing(name, look):
    out = os.path.join(d, name)
    def have(f):
        if os.path.exists(os.path.join(out, 'final', '%04d.png' % f)): return True
        if not os.path.exists(os.path.join(out, 'raw', '%04d.png' % f)): return False
        return look == 'max' or os.path.exists(os.path.join(out, 'mask', '%04d.png' % f))
    return [f for f in FR if not have(f)]
def run(args, log):
    lf = open(os.path.join(d, log), 'w')
    return subprocess.Popen([B, '-b', '-P', job, '--'] + args, stdout=lf, stderr=subprocess.STDOUT, creationflags=NOWIN)
def workers(name, frames, n, look, samples):
    out = os.path.join(d, name); ws = []
    for i in range(n):
        fr = frames[i::n]
        if fr: ws.append(run(['--blend', os.path.join(d, name + '.blend'), '--out', out, '--device', 'GPU', '--look', look, '--samples', str(samples), '--stage', 'raw,mask', '--frames', ','.join(str(f) for f in fr)], '%s_w%d_log.txt' % (name, i)))
    for w in ws: w.wait()
def clear(name, kinds):
    for k in kinds:
        q = os.path.join(d, name, k)
        if os.path.isdir(q):
            for f in os.listdir(q):
                if f.endswith('.png'): os.remove(os.path.join(q, f))
def needs(c):
    name = c['name']; tag = os.path.join(d, name, 'done.json'); ch = hashlib.md5(json.dumps(c.get('caps', []), sort_keys=True).encode()).hexdigest()
    done = json.load(open(tag)) if os.path.exists(tag) else {}
    return not (done.get('md5') == c['md5'] and done.get('caps') == ch and size(os.path.join(d, name, name + '_review.mp4')))
def clip(c, man):
    name = c['name']; out = os.path.join(d, name); blend = os.path.join(d, name + '.blend'); caps = os.path.join(d, 'caps_' + name + '.json')
    look = c.get('look', 'toon'); samples = int(c.get('samples', 160 if look == 'max' else 24)); n = int(c.get('workers', man.get('workers', 3)))
    ch = hashlib.md5(json.dumps(c.get('caps', []), sort_keys=True).encode()).hexdigest()
    tag = os.path.join(out, 'done.json'); mp = os.path.join(out, name + '.mp4'); rv = os.path.join(out, name + '_review.mp4')
    done = json.load(open(tag)) if os.path.exists(tag) else {}
    CUR['clip'] = name; CUR['stage'] = 'download'; os.makedirs(out, exist_ok=True); t0 = time.time()
    if not os.path.exists(blend) or md5(blend) != c['md5']:
        np_ = int(c.get('parts', 0))
        data = b''.join(fetch(BASE + '%s.blend.p%02d' % (name, k)) for k in range(np_)) if np_ else fetch(BASE + name + '.blend')
        if hashlib.md5(data).hexdigest() != c['md5']: st('%s: file on GitHub does not match the manifest yet' % name); return False
        open(blend, 'wb').write(data)
    src = os.path.join(out, 'src.md5'); old = open(src).read().strip() if os.path.exists(src) else None
    if old != c['md5']: clear(name, ('raw', 'mask', 'final'))
    for p in (mp, rv):
        if os.path.exists(p): os.remove(p)
    if os.path.exists(tag): os.remove(tag)
    open(src, 'w').write(c['md5']); json.dump(c.get('caps', []), open(caps, 'w', encoding='utf-8'))
    CUR['stage'] = 'frames'; m = missing(name, look)
    if m: workers(name, m, n, look, samples)
    m = missing(name, look)
    if m: st('%s retry %d frames' % (name, len(m))); workers(name, m, max(1, n-1), look, samples); m = missing(name, look)
    if m: st('%s FAILED, %d frames missing' % (name, len(m))); return False
    CUR['stage'] = 'video'; common = ['--blend', blend, '--out', out, '--device', 'GPU', '--look', look, '--caps', caps]
    run(common + ['--stage', 'post,video', '--name', name, '--crf', 'HIGH'], name + '_video_log.txt').wait()
    run(common + ['--stage', 'video', '--name', name + '_review', '--vscale', '60', '--crf', 'MEDIUM'], name + '_review_log.txt').wait()
    if size(mp) and size(rv):
        if count(name, 'final') == len(FR): clear(name, ('raw', 'mask'))
        json.dump({'md5': c['md5'], 'caps': ch, 'look': look, 'secs': int(time.time() - t0), 'time': time.strftime('%m-%d %H:%M:%S')}, open(tag, 'w'))
        st('%s done in %.0fs (%s, %d samples, %d workers): %d bytes, review %d bytes' % (name, time.time() - t0, look, samples, n, size(mp), size(rv))); return True
    st('%s FAILED at the video step' % name); return False
try:
    st('RUNNER v%d START' % VERSION); t_start = time.time(); failed = {}
    while time.time() - t_start < 7 * 24 * 3600:
        CUR['clip'] = None; CUR['stage'] = 'idle'
        try: man = json.loads(fetch(BASE + 'manifest.json').decode('utf-8')); CUR['manifest'] = len(man.get('clips', [])); CUR['note'] = ''
        except Exception as e: man = None; CUR['note'] = 'manifest: %r' % e
        if man:
            if man.get('stop'): st('STOP requested'); break
            try: sync_code(man); sync_assets(man)
            except Exception as e:
                import traceback; st('sync ERROR ' + traceback.format_exc()[-500:])
            todo = [c for c in man.get('clips', []) if needs(c) and failed.get(c['name'] + c['md5'], 0) < 2]
            if todo:
                c = todo[0]; key = c['name'] + c['md5']
                try:
                    if not clip(c, man): failed[key] = failed.get(key, 0) + 1
                except Exception as e:
                    import traceback; st('%s ERROR %s' % (c['name'], traceback.format_exc()[-600:])); failed[key] = failed.get(key, 0) + 1
                continue                      # read the manifest again before the next clip
        time.sleep(45)
    st('RUNNER EXIT')
except Exception as e:
    import traceback; st('RUNNER ERROR ' + traceback.format_exc())
