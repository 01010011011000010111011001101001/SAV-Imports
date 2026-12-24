"""Bootloader splash uses actual extracted sizes of the bundled payload."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps

SPLASH_SIZE=(1024,512)
BAR=(52,464,972,478)
PURPLE='#a855dc'

def _font(name,size):
    return ImageFont.truetype(str(Path(r'C:\Windows\Fonts')/name),size)

def compose_artwork(background,brand,target):
    """Prepare a single static art layer; all loading text/fill stays live."""
    if background and Path(background).is_file():
        im=ImageOps.fit(Image.open(background).convert('RGB'),SPLASH_SIZE,Image.Resampling.LANCZOS)
    else:
        im=Image.new('RGB',SPLASH_SIZE,'#15111d'); d=ImageDraw.Draw(im)
        for x in range(SPLASH_SIZE[0]):
            f=x/(SPLASH_SIZE[0]-1)
            d.line((x,0,x,SPLASH_SIZE[1]-1),fill=(int(29-15*f),int(20-8*f),int(45-23*f)))
    fade=Image.new('RGBA',SPLASH_SIZE)
    fd=ImageDraw.Draw(fade)
    for y in range(352,512):
        fd.line((0,y,1023,y),fill=(9,6,15,min(206,round((y-352)*1.3))))
    im=Image.alpha_composite(im.convert('RGBA'),fade)
    d=ImageDraw.Draw(im)
    mark=Image.open(brand).convert('RGBA');mark.thumbnail((112,112),Image.Resampling.LANCZOS)
    im.alpha_composite(mark,(52,62))
    d.rounded_rectangle((54,187,130,191),radius=2,fill='#ed55bc')
    d.text((50,202),'SAV IMPORTS',font=_font('segoeuib.ttf',45),fill='#f7f2fd')
    d.text((54,266),'Your models. Your cars.',font=_font('seguisb.ttf',22),fill='#e6c3f5')
    d.text((55,306),'VEHICLE IMPORT STUDIO',font=_font('seguisb.ttf',13),fill='#b8a0ce')
    d.rectangle((0,0,1023,2),fill='#a855dc')
    d.rounded_rectangle(BAR,radius=5,fill='#30213b')
    im.convert('RGB').save(target)
    return Path(target)

def compose_preview(art,target,fraction=.58):
    """Illustrative preview only: the executable uses real extraction bytes."""
    im=Image.open(art).convert('RGB');d=ImageDraw.Draw(im)
    d.text((52,398),'Unpacking bundled resources...',font=_font('seguisb.ttf',20),fill='#f0e7f8')
    d.text((53,432),'Startup progress preview',font=_font('segoeui.ttf',14),fill='#b8a6ca')
    d.rectangle((BAR[0],BAR[1],round(BAR[0]+(BAR[2]-BAR[0])*max(0,min(1,fraction))),BAR[3]),fill=PURPLE)
    im.save(target);return Path(target)

def install(root,brand):
    from PyInstaller.building.splash import Splash
    root=Path(root); image=root/'boot-splash.png'
    art=root/'source'/'assets'/'branding'/'sav-imports-splash.png'
    if art.is_file():
        im=Image.open(art).convert('RGB')
        if im.size!=SPLASH_SIZE:raise ValueError('Prepared splash artwork must be 1024 x 512.')
        im.save(image)
    else:
        compose_artwork(None,brand,image)
    original_init=Splash.__init__; original_generate=Splash.generate_script
    def init(self,image_file,binaries,datas,**kwargs):
        # Sizes are taken from the actual build inputs; smaller files and splash
        # runtime dependencies aren't counted, not extrapolated from the timer.
        rows={}
        for name,source,kind in list(binaries)+list(datas):
            try:
                size=Path(source).stat().st_size
                if size>=1048576 and Path(source).is_file():
                    rows[name.replace('\\','/')]=size
            except OSError:pass
        self.sav_progress_rows=rows
        kwargs.update(text_pos=None,minify_script=False,always_on_top=True,center='active')
        original_init(self,image_file,binaries,datas,**kwargs)
    def generate(self):
        base=original_generate(self)
        rows=self.sav_progress_rows
        assert rows
        entries=' '.join('{'+name+'} '+str(size) for name,size in rows.items())
        script=base+'\nset sav_sizes {'+entries+'}\nset sav_total '+str(sum(rows.values()))+'\n'+(root/'boot-progress.tcl').read_text(encoding='utf-8')
        Path(self.script_name).write_text(script,encoding='utf-8')
        return script
    Splash.__init__=init;Splash.generate_script=generate
    return image
