"""Record the built public examples. Requires Playwright, Pillow and ffmpeg with x264."""
from pathlib import Path
import io
import shutil
import subprocess
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
WIDTH,HEIGHT=1280,720
FPS=15


def film(browser,name,steps):
    page=browser.new_page(viewport=dict(width=WIDTH,height=HEIGHT))
    page.goto((ROOT/"site"/(name+".html")).as_uri())
    page.add_style_tag(content="""body{padding-bottom:140px}#demoCaption{position:fixed;left:0;bottom:0;z-index:999;
    width:100%;height:104px;padding:16px 52px;background:#0d2937;color:#f7fffd;box-sizing:border-box;
    box-shadow:0 -8px 32px #0d293715;font:600 23px/1.45 system-ui;letter-spacing:-.3px}
    #demoCaption b{font:600 13px/1.9 monospace;letter-spacing:1.8px;color:#73eace;display:block}
    .demoFocus{outline:3px solid #059a82!important;outline-offset:4px}""")
    page.evaluate("""()=>{const el=document.createElement('div');el.id='demoCaption';document.body.append(el)}""")
    out=ROOT/"docs"/"films"/(name+".mp4")
    out.parent.mkdir(exist_ok=True)
    proc=subprocess.Popen(["ffmpeg","-loglevel","error","-y","-f","rawvideo","-pix_fmt","rgb24",
        "-s","1280x720","-r",str(FPS),"-i","-","-an","-c:v","libx264","-pix_fmt","yuv420p",
        "-preset","fast","-threads","3","-crf","21","-movflags","+faststart",str(out)],stdin=subprocess.PIPE)
    old=(100,205)
    for index,(action,target,scroll,caption) in enumerate(steps,1):
        page.evaluate("document.querySelectorAll('.demoFocus').forEach(x=>x.classList.remove('demoFocus'))")
        action(page)
        page.evaluate("y=>window.scrollTo(0,y)",scroll)
        page.evaluate("""([i,total,name,caption])=>{
        const box=document.querySelector('#demoCaption'),head=document.createElement('b');
        head.textContent='AGENTNET    /    '+name+'    /    0'+i+' OF 0'+total;
        box.replaceChildren(head,document.createTextNode(caption))}""",
                      [index,len(steps),"EVIDENCE GRAPH" if name=="graph" else "BEHAVIOR DIFF",caption])
        item=page.locator(target).first
        item.evaluate("e=>e.classList.add('demoFocus')")
        pos=item.bounding_box()
        assert 0<pos["y"]<590,pos
        dest=(int(pos["x"]+pos["width"]*.84),int(pos["y"]+min(32,pos["height"]*.65)))
        frame=Image.open(io.BytesIO(page.screenshot())).convert("RGB")
        duration=FPS*5
        for i in range(duration):
            t=min(i/11,1)
            t=t*t*(3-2*t)
            x,y=(round(o+(n-o)*t) for o,n in zip(old,dest))
            shot=frame.copy()
            draw=ImageDraw.Draw(shot)
            draw.rectangle((0,HEIGHT-4,WIDTH*((index-1)+i/duration)/len(steps),HEIGHT),fill="#63ebc8")
            if 10<i<20:
                r=6+(i-10)*3
                draw.ellipse((x-r,y-r,x+r,y+r),outline="#00a68e",width=3)
            draw.polygon([(x,y),(x+5,y+25),(x+11,y+18),(x+22,y+18)],fill="#103043",outline="white",width=2)
            proc.stdin.write(shot.tobytes())
        old=dest
    proc.stdin.close()
    assert proc.wait()==0
    page.close()
    print(out,out.stat().st_size)


def focus(name):
    return lambda p:p.locator("button.node",has_text=name).first.click()


if __name__=="__main__":
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=shutil.which("google-chrome"))
        film(browser,"graph",[
            (lambda p:None,".node.focus",0,"Start at OPS-12. Which rule governs delayed express orders?"),
            (focus("SLA-3"),"#body",0,"SLA-3 requires an alert at 45 minutes and prohibits duplicate messages."),
            (lambda p:p.click("#reset"),".node[data-kind=symbol]",0,"Return to the ticket and follow its reference to signal_delay."),
            (focus("signal_delay"),"#body",0,"The dispatcher waits 60 minutes. Express orders can miss the deadline."),
            (focus("register_alerts"),"#body",0,"Check the subscribing service before changing when the event is sent.")])
        film(browser,"changes",[
            (lambda p:None,"#verdict",0,"A pilot extends returns for North members. One of nine checks fails."),
            (lambda p:p.select_option("#caseFilter","problem"),"#results tr",310,"Filter to cases needing attention. A South member is affected on day 15."),
            (lambda p:p.locator("#results button").first.click(),"#caseFocus",275,"The rule requires rejection. The patch allows the return."),
            (lambda p:p.locator("#compare summary").click(),"#prBody",300,"Preview the review summary. It counts failures without listing customer inputs."),
            (lambda p:None,"#prSave",300,"Download the Markdown for review. Keep the full evidence dashboard private.")])
        browser.close()
