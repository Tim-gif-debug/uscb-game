# Runs on the desktop inside a background Blender:  blender -b -P runner.py
# Watches cine/manifest.json on the cinematics branch, downloads new scene files, renders them on the
# graphics card, and serves the finished videos on 127.0.0.1:8765 so they can be collected.
import bpy, subprocess, os, sys, time, json, hashlib, threading, urllib.request
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
d = os.path.dirname(os.path.abspath(__file__)); B = bpy.app.binary_path; job = os.path.join(d, 'cine_job.py')
BASE = 'https://raw.githubusercontent.com/Tim-gif-debug/uscb-game/cinematics/cine/'
N = 3; FR = list(range(1, 217)); NOWIN = 0x08000000; CUR = {'clip': None, 'stage': None, 'manifest': 0, 'started': time.strftime('%H:%M:%S')}
def st(m):
    with open(os.path.join(d, 'runner_status.txt'), 'a') as f: f.write(time.strftime('%m-%d %H:%M:%S ') + m + '\n')
def md5(p): return hashlib.md5(open(p, 'rb').read()).hexdigest()
def count(name, k):
    q = os.path.join(d, name, k); return len([f for f in os.listdir(q) if f.endswith('.png')]) if os.path.isdir(q) else 0
def size(p): return os.path.getsize(p) if os.path.exists(p) else 0
def state():
    names = sorted(n for n in os.listdir(d) if os.path.isdir(os.path.join(d, n)) and os.path.isdir(os.path.join(d, n, 'final')))
    return {'now': time.strftime('%H:%M:%S'), 'cur': CUR, 'clips': {n: {'raw': count(n, 'raw'), 'mask': count(n, 'mask'), 'final': count(n, 'final'), 'mp4': size(os.path.join(d, n, n + '.mp4')), 'review': size(os.path.join(d, n, n + '_review.mp4')), 'done': os.path.exists(os.path.join(d, n, 'done.json'))} for n in names}}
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
def serve():
    try: ThreadingHTTPServer(('127.0.0.1', 8765), H).serve_forever()
    except Exception as e: st('server error %r' % e)
threading.Thread(target=serve, daemon=True).start()
def fetch(name):
    return urllib.request.urlopen(BASE + name + '?t=%d' % time.time(), timeout=120).read()
def missing(name):
    out = os.path.join(d, name)
    return [f for f in FR if not (os.path.exists(os.path.join(out, 'final', '%04d.png' % f)) or (os.path.exists(os.path.join(out, 'raw', '%04d.png' % f)) and os.path.exists(os.path.join(out, 'mask', '%04d.png' % f))))]
def run(args, log):
    with open(os.path.join(d, log), 'w') as lf:
        return subprocess.Popen([B, '-b', '-P', job, '--'] + args, stdout=lf, stderr=subprocess.STDOUT, creationflags=NOWIN)
def workers(name, frames, n):
    out = os.path.join(d, name); ws = []
    for i in range(n):
        fr = frames[i::n]
        if fr: ws.append(run(['--blend', os.path.join(d, name + '.blend'), '--out', out, '--device', 'GPU', '--samples', '24', '--stage', 'raw,mask', '--frames', ','.join(str(f) for f in fr)], '%s_w%d_log.txt' % (name, i)))
    for w in ws: w.wait()
def clear(name, kinds):
    for k in kinds:
        q = os.path.join(d, name, k)
        if os.path.isdir(q):
            for f in os.listdir(q):
                if f.endswith('.png'): os.remove(os.path.join(q, f))
def clip(c):
    name = c['name']; out = os.path.join(d, name); blend = os.path.join(d, name + '.blend'); caps = os.path.join(d, 'caps_' + name + '.json')
    ch = hashlib.md5(json.dumps(c.get('caps', []), sort_keys=True).encode()).hexdigest()
    tag = os.path.join(out, 'done.json'); mp = os.path.join(out, name + '.mp4'); rv = os.path.join(out, name + '_review.mp4')
    done = json.load(open(tag)) if os.path.exists(tag) else {}
    if done.get('md5') == c['md5'] and done.get('caps') == ch and size(rv): return False
    CUR['clip'] = name; CUR['stage'] = 'download'; os.makedirs(out, exist_ok=True); t0 = time.time()
    if not os.path.exists(blend) or md5(blend) != c['md5']:
        data = fetch(name + '.blend')
        if hashlib.md5(data).hexdigest() != c['md5']: st('%s: file on GitHub does not match the manifest yet' % name); CUR['clip'] = None; return False
        open(blend, 'wb').write(data)
    src = os.path.join(out, 'src.md5'); old = open(src).read().strip() if os.path.exists(src) else None
    if old and old != c['md5']: clear(name, ('raw', 'mask', 'final'))
    if (old and old != c['md5']) or done.get('caps') != ch or done.get('md5') != c['md5']:
        for p in (mp, rv):
            if os.path.exists(p): os.remove(p)
    open(src, 'w').write(c['md5']); json.dump(c.get('caps', []), open(caps, 'w', encoding='utf-8'))
    CUR['stage'] = 'frames'; m = missing(name)
    if m: workers(name, m, N)
    m = missing(name)
    if m: st('%s retry %d frames' % (name, len(m))); workers(name, m, 2); m = missing(name)
    if m: st('%s FAILED, %d frames missing' % (name, len(m))); CUR['clip'] = None; return False
    CUR['stage'] = 'video'; common = ['--blend', blend, '--out', out, '--device', 'GPU', '--caps', caps]
    run(common + ['--stage', 'post,video', '--name', name], name + '_video_log.txt').wait()
    run(common + ['--stage', 'video', '--name', name + '_review', '--vscale', '60', '--crf', 'MEDIUM'], name + '_review_log.txt').wait()
    if size(mp) and size(rv):
        if count(name, 'final') == len(FR): clear(name, ('raw', 'mask'))
        json.dump({'md5': c['md5'], 'caps': ch, 'time': time.strftime('%m-%d %H:%M:%S')}, open(tag, 'w'))
        st('%s done in %.0fs: %d bytes, review %d bytes' % (name, time.time() - t0, size(mp), size(rv)))
    else: st('%s FAILED at the video step' % name)
    CUR['clip'] = None; CUR['stage'] = None; return True
try:
    st('RUNNER START'); t_start = time.time(); CUR['stage'] = 'waiting for the first two clips'
    old = os.path.join(d, 'status.txt')   # let the first render job (1969, 1954) finish before starting more
    while os.path.exists(old) and not any(k in open(old).read() for k in ('ALLDONE', 'ERROR')) and time.time() - t_start < 3600: time.sleep(15)
    CUR['stage'] = None; failed = {}
    while time.time() - t_start < 24 * 3600:
        try: man = json.loads(fetch('manifest.json').decode('utf-8')); CUR['manifest'] = len(man.get('clips', []))
        except Exception as e: man = None
        if man:
            if man.get('stop'): st('STOP requested'); break
            for c in man.get('clips', []):
                key = c['name'] + c['md5']
                if failed.get(key, 0) >= 2: continue
                try:
                    if clip(c) is True and not size(os.path.join(d, c['name'], c['name'] + '_review.mp4')): failed[key] = failed.get(key, 0) + 1
                except Exception as e:
                    import traceback; st('%s ERROR %s' % (c['name'], traceback.format_exc()[-600:])); failed[key] = failed.get(key, 0) + 1; CUR['clip'] = None
        time.sleep(60)
    st('RUNNER EXIT')
except Exception as e:
    import traceback; st('RUNNER ERROR ' + traceback.format_exc())
