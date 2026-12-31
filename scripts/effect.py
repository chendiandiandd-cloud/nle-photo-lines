"""Four bilingual layouts on a portrait canvas. Motion is timed in 30 fps ticks."""
import json, math
from functools import lru_cache
from PIL import Image, ImageOps, ImageDraw, ImageFont, ImageChops, ImageColor
import numpy as np

SIZE=(1080,1440)
CUTS=(0,46,91,142)
SIN=math.sin
COS=math.cos
_cache={}

@lru_cache(maxsize=1)
def design(assets):
    return json.loads((assets/'design.json').read_text(encoding='utf-8'))

@lru_cache(maxsize=1)
def atlas(assets):
    with Image.open(assets/'letters.png') as im:return im.convert('L')

@lru_cache(maxsize=1)
def shade():
    a=np.interp(np.arange(1440)/1440,(0,.45,1),(.23,.18,.28))
    return Image.fromarray(np.repeat((a*255).round().astype('uint8')[:,None],1080,axis=1))

def lines(title):
    if '\n' in title:
        return [t for v in title.splitlines() for t in ([v.strip().upper()] if 0<len(v.strip())<=9 else lines(v))]
    pieces=title.strip().upper().split()
    limit=6 if len(' '.join(pieces))<26 else 8
    dp=[(float('inf'),[])]*len(pieces)+[(0,[])]
    for i in range(len(pieces)-1,-1,-1):
        for j in range(i+1,len(pieces)+1):
            seg=' '.join(pieces[i:j])
            if j>i+1 and len(seg)>limit:break
            cost=dp[j][0]+max(0,limit-len(seg))**2+7*(len(seg)==1)
            if cost<dp[i][0]:dp[i]=(cost,[seg]+dp[j][1])
    return dp[0][1]

@lru_cache(maxsize=64)
def font(assets,n):
    return ImageFont.truetype(str(assets/'font.ttf'),n)

def letter(assets,ch,n):
    ft=font(assets,n)
    l,t,r,b=ft.getbbox(ch)
    a=Image.new('L',(max(1,r-l),max(1,b-t)))
    ImageDraw.Draw(a).text((-l,-t),ch,fill=255,font=ft)
    return a

def place(img,im,x,y,angle=0):
    if angle:im=im.rotate(angle,Image.Resampling.BICUBIC,expand=True)
    l,t=round(x-im.width/2),round(y-im.height/2)
    box=(l,t,l+im.width,t+im.height)
    img.paste(ImageChops.lighter(img.crop(box),im),(l,t))

def type_mask(assets,o,title,a,b):
    out=Image.new('L',SIZE)
    plane=Image.new('L',(510,1000))
    rows=lines(title)
    height=min(106,786/max(1,len(rows)))
    idx=design(assets)['letters']
    for j,row in enumerate(rows):
        units=[{' ':16,'I':10,'W':45,'M':45,'T':33,'R':33}.get(c,30) for c in row]
        s=min(1.45,346/sum(units),height/64)
        x=255-s*sum(units)/2+6*SIN(j*2.3)
        y=500+(j-(len(rows)-1)/2)*height
        for k,(ch,unit) in enumerate(zip(row,units)):
            w=unit*s;hh=height*(.81+.12*COS(3.8*k+2.27*j))
            if len(rows)<6:hh=min(hh,88)
            if not ch.isspace():
                if ch in idx:
                    g=atlas(assets).crop(idx[ch]).resize((max(1,round(w*.92)),round(hh)),Image.Resampling.LANCZOS)
                else:
                    g=letter(assets,ch,96);g.thumbnail((max(1,round(w*.93)),max(1,round(hh*.94))),Image.Resampling.LANCZOS)
                place(plane,g,x+w/2,y+COS(k*2.3+j*2.9)*height*.043,-math.degrees(.082*SIN((j*7+k)*2.81)))
            x+=w
    plane=plane.resize(tuple(round(v*o['scale']) for v in plane.size),Image.Resampling.LANCZOS)
    place(out,plane,1080*o['x'],1440*o['y'],o['angle'])
    for j,row in enumerate((a,b)):
        step=min(42,(335 if o['split'] else 412)/max(1,len(row)))
        x=(212,868)[j] if o['split'] else o['cx']+(-21,21)[j]
        y=1160 if o['split'] else o['cy']+58*j
        tilt=o['tilt']
        for k,ch in enumerate(row):
            if ch.isspace():continue
            u=(k-(len(row)-1)/2)*step;v=(0,-12,11,19,8,22,36,45,31,11)[k%10]*.71
            g=letter(assets,ch,int(2*min(41,.95*step)))
            g=g.resize(tuple(max(1,round(n/2)) for n in g.size),Image.Resampling.LANCZOS)
            place(out,g,x+u*COS(tilt)-v*SIN(tilt),y+u*SIN(tilt)+v*COS(tilt),-math.degrees(tilt+.07*SIN(k*4.7)))
    return out

def pick_color(img,alpha,base):
    area=np.asarray(alpha.resize((90,120),Image.Resampling.BILINEAR))>8
    grey=np.asarray(img.convert('L').resize((90,120)),dtype=float)[area]
    def loss(ink):
        rgb=ImageColor.getrgb(ink)
        gap=np.abs(grey-np.dot(rgb,[.299,.587,.114]))
        return float(np.mean(np.maximum(0,122-gap)**2))+(480 if ink!=base else 0)
    return min((base,'#fff6ed','#142135','#ffb280','#ffe815','#75f7ef','#183dfc'),key=loss) if len(grey) else base

def page(i,images,cfg,assets):
    if i in _cache:return _cache[i]
    o=design(assets)['pages'][i]
    photo=ImageOps.fit(images[i],SIZE,Image.Resampling.LANCZOS)
    out=photo.copy()
    if o['wash']:out.paste('#041014',(0,0,1080,1440),shade())
    default=(o['title'],o['a'],o['b'])
    vals=tuple(cfg['words'][i].split('|'))
    with Image.open(assets/('ink%d.png'%i)) as im:alpha=im.convert('L')
    if vals!=default:
        dynamic=type_mask(assets,o,*vals)
        alpha.paste(dynamic.crop((0,70,1080,1370)),(0,70))
    colors=cfg.get('colors',[])
    ink=colors[i] if i<len(colors) and colors[i] else o['color']
    if ink=='auto':ink=pick_color(out,alpha,o['color'])
    out.paste(ink,(0,0,1080,1440),alpha)
    _cache[i]=(photo,out)
    return photo,out

def render(f,images,cfg,assets):
    if cfg.get('format')=='png':return page(cfg['page']-1,images,cfg,assets)[1]
    i=max(j for j,t in enumerate(CUTS) if t<=f)
    photo,ink=page(i,images,cfg,assets)
    t=min(1,(f-CUTS[i])/(7 if i else 10.8))
    if t>=1:return ink
    ease=t**3*(t*(6*t-15)+10)
    if i==0:
        out=ink.copy();y=round(1440*ease)
        if y<1440:out.paste(Image.blend(photo,ink,.25*ease).crop((0,y,1080,1440)),(0,y))
        return out
    prev=page(i-1,images,cfg,assets)[1]
    x=round(1080*ease);out=Image.new('RGB',SIZE)
    out.paste(prev,(-x,0));out.paste(ink,(1080-x,0))
    return out
