# Render runner v7. Runs on the desktop inside a background Blender:  blender -b -P runner.py
# It reads cine/manifest.json on the cinematics branch before every clip, keeps its own code and the asset
# library in step with that manifest, renders one clip at a time on the graphics card, and serves the results
# on 127.0.0.1:8765 so they can be collected.
import bpy, subprocess, os, sys, time, json, hashlib, threading, urllib.request, shutil
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
VERSION = 7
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
            mk = os.path.join(p, a.get('mark', '.md5'))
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
def gpu():
    """graphics memory in MB as (used, total), or None when it cannot be read"""
    try:
        r = subprocess.run(['nvidia-smi', '--query-gpu=memory.used,memory.total', '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=8, creationflags=NOWIN)
        u, t = [int(x) for x in r.stdout.strip().split('\n')[0].split(',')]; return u, t
    except Exception: return None
def ps(cmd):
    return subprocess.run(['powershell', '-NoProfile', '-Command', cmd], capture_output=True, text=True, timeout=60, creationflags=NOWIN).stdout.strip()
def close_apps(man):
    """apps the user asked to have closed while rendering (once per request id, so reopening them later is left alone)"""
    req = man.get('close_apps')
    if not req or not req.get('id'): return
    tag = os.path.join(d, 'closed_apps.json'); done = json.load(open(tag)) if os.path.exists(tag) else []
    if req['id'] in done: return
    names = [x.replace("'", '') for x in req.get('names', [])]; cmds = [x.replace("'", '') for x in req.get('cmdline', [])]
    cond = ' -or '.join(["$_.Name -like '%s'" % x for x in names] + ["$_.CommandLine -like '%s'" % x for x in cmds])
    if cond:
        try:
            out = ps("$p = Get-CimInstance Win32_Process | Where-Object { %s }; $p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $_.Name } | Sort-Object -Unique" % cond)
            st('closed apps (%s): %s' % (req['id'], ', '.join(out.split()) or 'none were running'))
        except Exception as e: st('close apps: %r' % e)
    done.append(req['id']); json.dump(done, open(tag, 'w'))
def clear_strays():
    """render jobs left from an earlier runner hold graphics memory and slow everything down"""
    try:
        out = ps("$p = Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'blender.exe' -and $_.CommandLine -like '*cine_job.py*' }; $p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $_.ProcessId }")
        if out: st('stopped %d leftover render job(s)' % len(out.split()))
    except Exception as e: st('clear strays: %r' % e)
def workers(name, frames, n, look, samples):
    """render workers share one frame list and claim frames one at a time. The first worker starts alone; once it has
    rendered two frames its graphics memory is measured and only as many more workers start as fit in what is free,
    because workers that do not fit make every frame many times slower."""
    out = os.path.join(d, name)
    for k in ('raw', 'mask'):
        q = os.path.join(out, k)
        if os.path.isdir(q):
            for f in os.listdir(q):
                if f.endswith('.lock'): os.remove(os.path.join(q, f))
    def launch(i): return run(['--blend', os.path.join(d, name + '.blend'), '--out', out, '--device', 'GPU', '--look', look, '--samples', str(samples), '--stage', 'raw,mask', '--claim', '--frames', ','.join(str(f) for f in frames)], '%s_w%d_log.txt' % (name, i))
    g0 = gpu(); ws = [launch(0)]; extra = max(0, min(n, len(frames)) - 1)
    try:
        if extra and g0 and look == 'max':
            h0 = count(name, 'raw'); t = time.time()
            while ws[0].poll() is None and count(name, 'raw') < h0 + 2 and time.time() - t < 1200: time.sleep(2)
            g1 = gpu()
            if g1:
                foot = max(400, g1[0] - g0[0]); free = g1[1] - g1[0] - 500; extra = max(0, min(extra, int(free // foot)))
                st('%s: a worker holds %d MB of graphics memory, %d MB are free: %d more worker(s)' % (name, foot, free, extra))
    except Exception as e: st('%s worker sizing: %r' % (name, e))
    for i in range(extra):
        if ws[0].poll() is None: ws.append(launch(i + 1)); time.sleep(20)
    foot = locals().get('foot', 1700)
    while any(w.poll() is None for w in ws):      # if graphics memory frees up later (another app closed), more workers join
        time.sleep(30)
        if len(ws) >= n or ws[0].poll() is not None or look != 'max': continue
        g = gpu()
        if g and g[1] - g[0] - 500 > foot and count(name, 'raw') < len(FR) - 6:
            ws.append(launch(len(ws))); st('%s: graphics memory freed up, worker %d joins' % (name, len(ws)))
            time.sleep(60)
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
    return not (done.get('md5') == c['md5'] and done.get('caps') == ch and done.get('rev', 0) == c.get('rev', 0) and size(os.path.join(d, name, name + '_review.mp4')))
def clip(c, man):
    global FR
    FR = list(range(1, int(c.get('frames', 216)) + 1))      # clips can be shorter than nine seconds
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
    if old != c['md5'] or done.get('rev', 0) != c.get('rev', 0): clear(name, ('raw', 'mask', 'final'))
    for p in (mp, rv):
        if os.path.exists(p): os.remove(p)
    if os.path.exists(tag): os.remove(tag)
    open(src, 'w').write(c['md5']); json.dump(c.get('caps', []), open(caps, 'w', encoding='utf-8'))
    CUR['stage'] = 'frames'; m = missing(name, look)
    if m: workers(name, m, n, look, samples)
    m = missing(name, look)
    if m: st('%s retry %d frames' % (name, len(m))); workers(name, m, max(1, n-1), look, samples); m = missing(name, look)
    if m: st('%s FAILED, %d frames missing' % (name, len(m))); return False
    CUR['stage'] = 'video'; common = ['--blend', blend, '--out', out, '--device', 'GPU', '--look', look, '--caps', caps, '--frames', ','.join(str(f) for f in FR)]
    run(common + ['--stage', 'post,video', '--name', name, '--crf', 'HIGH'], name + '_video_log.txt').wait()
    run(common + ['--stage', 'video', '--name', name + '_review', '--vscale', '60', '--crf', 'MEDIUM'], name + '_review_log.txt').wait()
    if size(mp) and size(rv):
        if count(name, 'final') == len(FR): clear(name, ('raw', 'mask'))
        json.dump({'md5': c['md5'], 'caps': ch, 'rev': c.get('rev', 0), 'look': look, 'secs': int(time.time() - t0), 'time': time.strftime('%m-%d %H:%M:%S')}, open(tag, 'w'))
        st('%s done in %.0fs (%s, %d samples, %d workers): %d bytes, review %d bytes' % (name, time.time() - t0, look, samples, n, size(mp), size(rv))); return True
    st('%s FAILED at the video step' % name); return False
try:
    st('RUNNER v%d START' % VERSION); t_start = time.time(); failed = {}; clear_strays()
    while time.time() - t_start < 7 * 24 * 3600:
        CUR['clip'] = None; CUR['stage'] = 'idle'
        try: man = json.loads(fetch(BASE + 'manifest.json').decode('utf-8')); CUR['manifest'] = len(man.get('clips', [])); CUR['note'] = ''
        except Exception as e: man = None; CUR['note'] = 'manifest: %r' % e
        if man:
            if man.get('stop'): st('STOP requested'); break
            try: sync_code(man); close_apps(man); sync_assets(man)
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
