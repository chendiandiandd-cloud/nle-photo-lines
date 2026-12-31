"""Single offline entry point. All paths belong to the current job."""
import sys
sys.dont_write_bytecode=True
import argparse
import json
import math
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from functools import lru_cache
from PIL import Image, ImageOps
import effect
import re
from check_font_glyphs import check_text_coverage

ASSETS=Path(__file__).resolve().parents[1]/'assets'
RULES=json.loads((ASSETS/'config.json').read_text(encoding='utf-8'))
BASE=Path.cwd().resolve()
class Problem(Exception):
    def __init__(self,code,message,remedy,**details):
        self.data=dict(code=code,message=message,remedy=remedy,details=details)

def ensure(ok,msg,fix='核对参数及输入文件。',**data):
    if not ok: raise Problem('bad_request',msg,fix,**data)

def local(v,write=False):
    ensure(isinstance(v,str) and v.strip() and '\\' not in v,'请提供工作区相对路径。')
    p=Path(v)
    ensure(not p.is_absolute() and '..' not in p.parts and ':' not in v,'仅接受工作区内的相对路径。')
    p=(BASE/p).resolve()
    ensure(p!=BASE and BASE in p.parents,'文件不在本次工作区内。')
    if write:
        ensure(ASSETS.parent not in p.parents and p!=ASSETS.parent,'请选择独立的输出目录。')
        p.mkdir(exist_ok=True,parents=True)
    else:ensure(p.is_file(),'缺少输入。','请重新投放素材后再运行。')
    return p

def decoded_photo(p):
    with Image.open(p) as im:
        ensure(im.width*im.height<60000000,'输入图片过大。','请使用不超过六千万像素的照片。')
        im.draft('RGB',(1920,1920))
        im=ImageOps.exif_transpose(im)
        im.thumbnail((2400,2400),Image.Resampling.LANCZOS)
        return im.convert('RGB')

def render(out,cfg,tmp):
    s=RULES
    ensure(isinstance(cfg,dict),'配置必须是 JSON 对象。')
    ensure(set(cfg)<=set(s['keys']),'存在未定义的选项。','按输入说明删除不支持的字段。')
    raw=cfg.get('inputs')
    ensure(isinstance(raw,list) and 0<len(raw)<=s['slots'],'输入数量不正确。','请按模板槽位数量传入素材。',slots=s['slots'])
    fmt=cfg.get('format','png' if len(raw)==1 and cfg.get('cycle') is not True else 'mp4')
    page=cfg.get('page',1)
    ensure(fmt in ('png','mp4') and type(page) is int and 1<=page<=4,'页码应为 1 至 4，输出格式应为 png 或 mp4。')
    ensure(fmt=='png' or 'page' not in cfg,'单页参数只能用于静态图。')
    ensure(fmt=='mp4' or len(raw) in (1,4),'单图模式请传一张，或从四张中指定页码。')
    ensure(fmt=='mp4' or not cfg.get('audio'),'静态图无法添加音轨。')
    cfg.update(page=page,format=fmt)
    colors=cfg.get('colors',[])
    ensure(isinstance(colors,list) and len(colors)<=4 and all(isinstance(c,str) and (c in ('auto','') or re.fullmatch(r'#[0-9a-fA-F]{6}',c)) for c in colors),'颜色应使用十六进制色值或 auto。')
    if fmt=='png' and len(colors)==1:cfg['colors']=['']*(page-1)+colors
    ensure(fmt=='png' or len(raw)==s['slots'] or cfg.get('cycle') is True,'素材数不足。','补齐素材，或在允许复用时设置 cycle 为 true。',slots=s['slots'])
    paths=[local(p) for p in raw]
    custom=cfg.get('words',[])
    ensure(isinstance(custom,list) and len(custom)<=len(s['words']) and all(isinstance(t,str) and len(t)<=240 for t in custom),'请按顺序传入短文案数组。')
    words=custom+s['words'][len(custom):]
    if fmt=='png' and len(custom)==1:
        words=s['words'].copy();words[page-1]=custom[0]
    for line in words:
        fields=line.split('|')
        ensure(len(fields)==3 and fields[0].strip() and len(fields[0])<=95 and all(len(v)<=14 and not ('\\n' in v or '\\r' in v) for v in fields[1:]),'文案须包含标题和两句中文。','使用两根竖线分隔，标题最多 95 字符，中文每句最多 14 字。')
        ensure(len(effect.lines(fields[0]))<=18 and all(len(row)<=16 for row in effect.lines(fields[0])),'标题过长或换行过多。','请缩短标题、单词或行数。')
    if words:
        missing=check_text_coverage(''.join(words),[ASSETS/'font.ttf'])
        if missing:raise Problem('glyph_missing','字体缺少部分字符。','将缺字替换为形近常用字。',missing=missing)
        cfg['words']=words
    audio=local(cfg['audio']) if cfg.get('audio') else None
    if audio:ensure(audio.suffix.lower() in {'.aac','.mp3','.m4a','.wav','.flac','.ogg','.mp4','.mov'},'不支持的音轨格式。')
    images=[];cache={};looped=[]
    for i in range(s['slots']):
        p=paths[i%len(paths)]
        if p not in cache:
            ensure(p.suffix.lower() in ['.jpg','.jpeg','.png','.webp','.bmp','.tif','.tiff'],'不支持这种输入格式。')
            cache[p]=decoded_photo(p)
        images.append(cache[p])
    w,h=s['size'];fps=s['fps'];n=s['frames']
    if fmt=='png':
        out_image=effect.render(0,images,cfg,ASSETS)
        final=out/'result.png'
        ensure(out_image.size==(w,h),'画布尺寸异常。')
        out_image.save(tmp/'still.png')
        (tmp/'still.png').replace(final)
        location=str(final.relative_to(BASE))
        return dict(status='success',artifact=dict(relative_path=location,mime_type='image/png'),qa=dict(preview_relative_path=location),
            checks=dict(glyph_coverage='ok',external_network_urls=0,size=[w,h],inputs=len(raw),page=page),visual_review='not_performed')
    qa=out/'qa_keyframes.png' ;mp4=out/'result.mp4'
    final=tmp/'result.mp4'
    cmd=['ffmpeg','-loglevel','error','-nostdin','-f','rawvideo','-pix_fmt','rgb24','-s',f'{w}x{h}','-r',str(fps),'-i','pipe:0']
    if audio:cmd+=['-protocol_whitelist','file,pipe','-i',str(audio),'-map','0:v:0','-map','1:a:0','-af','apad','-c:a','aac','-b:a','192k']
    else:cmd+=['-an']
    cmd+=['-t',str(n/fps),'-c:v','libx264','-pix_fmt','yuv420p','-threads','2','-preset','veryfast','-crf','18','-movflags','+faststart',str(final)]
    key=s['qa'];bw,bh=(300,math.ceil(300*h/w)) if w>=h else (math.ceil(300*w/h),300)
    sheet=Image.new('RGB',(bw*3,bh*2),'#191919')
    with (tmp/'encode.log').open('wb') as log:
        proc=subprocess.Popen(cmd,shell=False,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=log)
        try:
            for f in range(n):
                im=effect.render(f,images,cfg,ASSETS)
                ensure(im.size==(w,h),'画布尺寸异常。')
                if im.mode!='RGB':im=im.convert('RGB')
                if f in key:
                    i=key.index(f);sheet.paste(im.resize((bw,bh),Image.Resampling.LANCZOS),((i%3)*bw,(i//3)*bh))
                proc.stdin.write(im.tobytes())
            proc.stdin.close()
            if proc.wait()!=0:raise RuntimeError('encode')
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
    ensure(final.stat().st_size>500,'导出失败。')
    sheet.save(tmp/'qa.png')
    (tmp/'qa.png').replace(qa)
    final.replace(mp4)
    return dict(status='success',artifact=dict(relative_path=str(mp4.relative_to(BASE)),mime_type='video/mp4'),qa=dict(keyframes_relative_path=str(qa.relative_to(BASE))),
        checks=dict(glyph_coverage='ok',external_network_urls=0,frames=n,fps=fps,size=[w,h],audio=bool(audio),inputs=len(raw),slots=s['slots'],cycled=len(raw)<s['slots'],looped_video_slots=looped),visual_review='not_performed')

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--out',required=True);p.add_argument('--config-json',required=True)
    try:
        opts=p.parse_args();cfg=json.loads(opts.config_json);out=local(opts.out,True)
        with TemporaryDirectory(dir=out) as t:report=render(out,cfg,Path(t))
    except Problem as e:report=dict(status='failed',error=e.data)
    except (json.JSONDecodeError,SystemExit):
        report=dict(status='failed',error=dict(code='config',message='命令或 JSON 格式错误。',remedy='检查引号和字段。',details={}))
    except Exception as e:
        report=dict(status='failed',error=dict(code='render',message='无法解码或完成合成。',remedy='核对本地素材可读性、音轨和编码环境。',details={'type':type(e).__name__}))
    print(json.dumps(report,ensure_ascii=False))
    return 0 if report['status']=='success' else 1
if __name__=='__main__':sys.exit(main())
