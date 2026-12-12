from functools import lru_cache
import os
import re
from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, ImageStat
from library import comment

LANCZOS = Image.Resampling.LANCZOS

HANGUL = re.compile("[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]")

def text_font(root, bold, text):
    """Use a Korean face for text with Hangul, which Chinese UI fonts lack."""
    if HANGUL.search(text or ""):
        system = Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts"
        for path in (system/("malgunbd.ttf" if bold else "malgun.ttf"), Path("/System/Library/Fonts/AppleSDGothicNeo.ttc"),
                     Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")):
            if path.exists():
                return str(path)
    return font_path(root, bold)

@lru_cache(16)
def font_path(root, bold=False):
    local = sorted(p for p in (root/"字体").iterdir() if p.suffix.lower() in {".otf",".ttf",".ttc"})
    if local:
        return str(next((p for p in local if ("bold" in p.name.lower())==bold),local[0]))
    system = Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts"
    for path in [system/("msyhbd.ttc" if bold else "msyh.ttc"), system/"simhei.ttf",
                 Path("/System/Library/Fonts/PingFang.ttc"),Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")]:
        if path.exists():
            return str(path)
    raise ValueError("缺少中文字体，请把中文 .otf、.ttf 或 .ttc 文件放入「字体」并重启")

@lru_cache(256)
def font(path,size):
    return ImageFont.truetype(path,max(1,round(size)))

def wrap(text,face,width):
    lines = []
    for para in text.split("\n"):
        line = ""
        for ch in para:
            if line and face.getlength(line+ch)>width:
                lines.append(line.rstrip())
                line = ""
            line += ch
        lines.append(line.rstrip())
    return lines

def plan(root,row,body,s,box_bottom):
    fields = [("title",row["song_title"]),("credits",row["artist"]+" · "+row["album"]),("date",row["release_date"])]
    if body:
        fields.append(("body",body))
    start = box_bottom+s["title_gap"]
    width = 1080-2*s["margin"]
    truncated = any(len(value)>3000 for _,value in fields)
    for factor in (1,.92,.84,.76,.68,.6,.52):
        y, runs = start,[]
        for key,value in fields:
            path = text_font(root,key=="title",value)
            px = max(12,round(s[key]*factor))
            face = font(path,px)
            height = max(px,face.getbbox("国Ag")[3]-face.getbbox("国Ag")[1])+2
            if key!="title":
                y+=round(s["body_gap" if key=="body" else "meta_gap"]*factor)
            for line in wrap(value[:3000],face,width):
                if runs and runs[-1][0]==key:
                    y+=round(s["leading"]*factor)
                runs.append((key,line,path,px,y,height))
                y+=height
        if y<=1080-s["bottom"]:
            break
    while runs and runs[-1][4]+runs[-1][5]>1080-s["bottom"]:
        runs.pop()
        truncated = True
    if truncated and runs:
        key,line,path,px,y,h = runs.pop()
        while line and font(path,px).getlength(line+"…")>width:
            line=line[:-1]
        runs.append((key,line+"…",path,px,y,h))
    return runs,truncated

def background(original,s,n):
    # Blur at a proportional working resolution, then interpolate the soft layer.
    work = min(540,n)
    side = max(1,round(min(original.size)/s["zoom"]))
    x,y=(original.width-side)//2,(original.height-side)//2
    bg = original.convert("RGB").crop((x,y,x+side,y+side)).resize((work,work),LANCZOS)
    bg = bg.filter(ImageFilter.GaussianBlur(s["blur"]*work/1080))
    for cls,key in [(ImageEnhance.Color,"saturation"),(ImageEnhance.Brightness,"brightness"),(ImageEnhance.Contrast,"contrast")]:
        bg = cls(bg).enhance(s[key])
    mask = Image.new("L",(1,work))
    mask.putdata([round(255*(1-(1-s["mask"])*(1-s["shade"]*(3*t*t-2*t*t*t)))) for t in (j/(work-1) for j in range(work))])
    bg.paste((9,11,17),(0,0,work,work),mask.resize((work,work)))
    return bg.resize((n,n),Image.Resampling.BICUBIC)

def card(root,key,path,row,s,n=None):
    n = int(n or s["size"])
    scale = n/1080
    with Image.open(path) as raw:
        original = ImageOps.exif_transpose(raw).convert("RGBA")
    bg = background(original,s,n)
    ratio = s["cover"]/max(original.size)
    w,h = original.width*ratio,original.height*ratio
    front = original.resize((max(1,round(w*scale)),max(1,round(h*scale))),LANCZOS)
    y = round(s["top"]*scale)
    bg.paste(front,((n-front.width)//2,y),front)
    body,warning = comment(root,key)
    runs,cut = plan(root,row,body,s,s["top"]+h)
    draw = ImageDraw.Draw(bg)
    for field,line,path,px,y,height in runs:
        face = font(path,round(px*scale))
        color = s[field+"_color"]
        if color=="auto":
            level = ImageStat.Stat(bg.crop((n//8,round(y*scale),7*n//8,max(round(y*scale)+1,round((y+height)*scale)))).convert("L")).mean[0]
            color = "#ffffff" if level>85 or field=="title" else {"credits":"#f6f5f3","date":"#e4e4e4","body":"#faf9f6"}[field]
        if line:
            pos=(n/2,(y+height/2)*scale)
            # Translucent shadow keeps light lettering legible on pale artwork.
            layer = Image.new("RGBA",(n,max(8,round((height+16)*scale))))
            ld = ImageDraw.Draw(layer)
            ld.text((n/2,layer.height/2+scale),line,font=face,anchor="mm",fill=(0,0,0,155),stroke_width=max(1,round(scale)),stroke_fill=(0,0,0,95))
            layer = layer.filter(ImageFilter.GaussianBlur(max(.6,1.6*scale)))
            bg.paste(layer,(0,round(pos[1]-layer.height/2)),layer)
            draw.text(pos,line,font=face,anchor="mm",fill=color)
    return bg,[m for m in (warning,"文字超出版面，末尾已省略；请调整封面、字号或评语" if cut else "") if m]

def grid(tiles,cell=900):
    gap=max(3,round(cell*.024))
    n=cell*3+gap*4
    out=Image.new("RGB",(n,n),"#f4f3f0")
    draw=ImageDraw.Draw(out)
    for i,tile in enumerate(tiles):
        x,y=gap+(i%3)*(cell+gap),gap+(i//3)*(cell+gap)
        if tile is None:
            draw.rectangle((x,y,x+cell-1,y+cell-1),fill="#e6e5e0")
        else:
            out.paste(tile.resize((cell,cell),LANCZOS),(x,y))
    return out
