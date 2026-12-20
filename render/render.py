import json, subprocess, sys, os
from concurrent.futures import ProcessPoolExecutor
from playwright.sync_api import sync_playwright

CHROME = os.environ.get('CHROME', '/usr/bin/google-chrome')
HERE = os.path.dirname(os.path.abspath(__file__))


def page_of(spec):
    return ('short.html', 1080, 1920) if spec.get('format') == 'short' else ('stage.html', 1920, 1080)


def open_page(p, spec):
    html, w, h = page_of(spec)
    b = p.chromium.launch(executable_path=CHROME, args=['--no-sandbox', '--disable-gpu', '--font-render-hinting=none'])
    pg = b.new_page(viewport={'width': w, 'height': h})
    pg.goto('file://' + HERE + '/' + html)
    pg.evaluate('s=>load(s)', spec)
    return b, pg


def end_of(spec):
    return spec.get('duration') or spec['chapters'][-1]['t1']


def stills(spec, times, prefix):
    with sync_playwright() as p:
        b, pg = open_page(p, spec)
        for t in times:
            pg.evaluate('t=>setT(t)', t)
            pg.screenshot(path='%s_%05.1f.jpg' % (prefix, t), type='jpeg', quality=92)
        b.close()


def _chunk(args):
    spec, t0, t1, fps, out = args
    with sync_playwright() as p:
        b, pg = open_page(p, spec)
        ff = subprocess.Popen(['ffmpeg', '-y', '-v', 'error', '-f', 'image2pipe', '-framerate', str(fps), '-c:v', 'mjpeg',
                               '-i', '-', '-c:v', 'libx264', '-preset', 'medium', '-crf', '17', '-pix_fmt', 'yuv420p',
                               '-r', str(fps), out], stdin=subprocess.PIPE)
        f0, f1 = round(t0 * fps), round(t1 * fps)
        for f in range(f0, f1):
            pg.evaluate('t=>setT(t)', f / fps)
            ff.stdin.write(pg.screenshot(type='jpeg', quality=93))
        ff.stdin.close()
        ff.wait()
        b.close()
    return out


def video(spec, audio, out, fps=None, workers=None):
    fps = fps or spec.get('fps', 30)
    workers = workers or int(os.environ.get('RENDER_WORKERS', os.cpu_count() or 2))
    T = end_of(spec)
    step = T / workers
    parts = [(spec, k * step, (k + 1) * step if k < workers - 1 else T, fps, '%s.part%d.mp4' % (out, k))
             for k in range(workers)]
    with ProcessPoolExecutor(workers) as ex:
        files = list(ex.map(_chunk, parts))
    lst = out + '.txt'
    open(lst, 'w').write(''.join("file '%s'\n" % os.path.abspath(f) for f in files))
    subprocess.check_call(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', lst, '-i', audio,
                           '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
                           '-movflags', '+faststart', '-shortest', out])
    for f in files + [lst]:
        os.remove(f)


if __name__ == '__main__':
    spec = json.load(open(sys.argv[1]))
    if sys.argv[2] == 'stills':
        stills(spec, [float(x) for x in sys.argv[4:]], sys.argv[3])
    else:
        video(spec, sys.argv[3], sys.argv[4])
