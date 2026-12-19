import json,subprocess,sys,os
from playwright.sync_api import sync_playwright
CHROME=os.environ.get('CHROME','/usr/bin/google-chrome')
HERE=os.path.dirname(os.path.abspath(__file__))
def open_page(p,spec):
    b=p.chromium.launch(executable_path=CHROME,args=['--no-sandbox','--disable-gpu','--font-render-hinting=none'])
    pg=b.new_page(viewport={'width':1920,'height':1080})
    pg.goto('file://'+HERE+'/stage.html')
    pg.evaluate('s=>load(s)',spec)
    return b,pg
def stills(spec,times,prefix):
    with sync_playwright() as p:
        b,pg=open_page(p,spec)
        for t in times:
            pg.evaluate('t=>setT(t)',t)
            pg.screenshot(path='%s_%05.1f.jpg'%(prefix,t),type='jpeg',quality=90)
        b.close()
def video(spec,audio,out,t0=0,t1=None,fps=30):
    t1=t1 or spec['chapters'][-1]['t1']
    with sync_playwright() as p:
        b,pg=open_page(p,spec)
        ff=subprocess.Popen(['ffmpeg','-y','-v','error','-f','image2pipe','-framerate',str(fps),'-c:v','mjpeg','-i','-','-ss',str(t0),'-t',str(t1-t0),'-i',audio,
          '-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p','-r',str(fps),'-c:a','aac','-b:a','192k','-shortest',out],stdin=subprocess.PIPE)
        n=int((t1-t0)*fps)
        for f in range(n):
            pg.evaluate('t=>setT(t)',t0+f/fps)
            ff.stdin.write(pg.screenshot(type='jpeg',quality=92))
        ff.stdin.close();ff.wait();b.close()
if __name__=='__main__':
    spec=json.load(open(sys.argv[1]))
    if sys.argv[2]=='stills':
        stills(spec,[float(x) for x in sys.argv[4:]],sys.argv[3])
    else:
        video(spec,sys.argv[3],sys.argv[4],float(sys.argv[5]) if len(sys.argv)>5 else 0,float(sys.argv[6]) if len(sys.argv)>6 else None)
