"""Long poster: optional title band plus equal cells. Preview and export share one layout."""
import colorsys
from functools import lru_cache
from math import cos, sin, tau, dist
import random
import re
from PIL import Image, ImageDraw, ImageOps, ImageStat
from library import cell_ratio, comment, heading_extent, heading_side, poster_frame, poster_size, png
from render import background, text_font, font, LANCZOS

def positions(p):
    _,_,(gx,gy,gw,gh),_=poster_frame(p)
    gap=round(p["gap"]*p["width"]/2880)
    def edges(start,total,count):
        usable=total-(count-1)*gap
        return [(start+round(i*usable/count)+i*gap,start+round((i+1)*usable/count)+i*gap) for i in range(count)]
    return [(x,y,r,b) for y,b in edges(gy,gh,p["rows"]) for x,r in edges(gx,gw,p["cols"])]

def atmosphere(original,style,w,h,side="left"):
    s=dict(style)
    bg=ImageOps.fit(background(original,s,240),(240,max(32,round(240*h/w))),method=LANCZOS)
    # A smooth horizontal scrim starts under the cover. Cap channel peaks in
    # the text column at 115 (white on #737373 exceeds 4.5:1 contrast).
    peak=max(max(ch) for ch in bg.getextrema())
    dim=bg.point(lambda v:round(v*min(1,115/max(1,peak))))
    ramp=Image.new("L",(240,1))
    ramp.putdata([round(255*min(1,x/32)) for x in range(240)])
    ramp=ramp.resize(bg.size)
    return Image.composite(dim,bg,ImageOps.mirror(ramp) if side=="right" else ramp)

def colour_order(songs,cfg):
    p=cfg["poster"]
    keys=p["order"][:]
    if not keys:
        return []
    signals={}
    for k in keys:
        if k not in songs:
            raise ValueError(f"《{k}》缺少封面，无法按色彩排列")
        with Image.open(songs[k]) as im:
            bg=atmosphere(ImageOps.exif_transpose(im),cfg["global"]|cfg["songs"].get(k,{}),1440,round(1440/max(.3,cell_ratio(p))))
        r,g,b=[v/255 for v in ImageStat.Stat(bg).mean]
        hue,light,sat=colorsys.rgb_to_hls(r,g,b)
        signals[k]=(sat*cos(tau*hue),sat*sin(tau*hue),2.5*light,.5*sat)
    cols=p["cols"]
    pairs=[(i,j) for i in range(len(keys)) for j in (i+1,i+cols)
           if j<len(keys) and (j==i+cols or j//cols==i//cols)]
    distances={(a,b):dist(signals[a],signals[b]) for a in keys for b in keys}
    def score(order):
        return sum(distances[order[i],order[j]] for i,j in pairs)
    best=keys[:]
    rng=random.Random(2026)
    for attempt in range(12):
        work=keys[:]
        if attempt:
            rng.shuffle(work)
        cost=score(work)
        while True:
            swap=None
            for i in range(len(work)):
                for j in range(i):
                    work[i],work[j]=work[j],work[i]
                    candidate=score(work)
                    work[i],work[j]=work[j],work[i]
                    if candidate<cost-1e-8:
                        cost,swap=candidate,(i,j)
            if swap is None:
                break
            i,j=swap
            work[i],work[j]=work[j],work[i]
        if cost<score(best):
            best=work
    return best

def lines_for(text,face,width):
    # Keep Latin words intact when possible, and retain explicit paragraph breaks.
    for paragraph in text.splitlines() or [""]:
        line=""
        for token in re.findall(r"(?:[A-Za-z0-9]+(?:['’.\-][A-Za-z0-9]+)*|.)[，。、；：！？）》”’…]*",paragraph):
            if line and face.getlength(line+token)>width:
                yield line.rstrip()
                line=""
            if face.getlength(token)>width:
                for c in token:
                    if line and face.getlength(line+c)>width:
                        yield line
                        line=""
                    line+=c
            else:
                line=(line+token) if line else token.lstrip()
        yield line.rstrip()

def layout(root,key,texts,p,w,h):
    unit=w/1440
    pad=max(8,round(32*unit))
    cover=min(round(p["cover"]*unit),h-2*pad)
    gap=round(p["text_gap"]*unit)
    if p["cover_side"]=="right":
        cover_x,start=w-pad-cover,pad
        width=w-2*pad-cover-gap
    else:
        cover_x,start=pad,pad+cover+gap
        width=w-pad-start
    for percent in range(100,49,-3):
        runs=[]
        y=0
        fits=True
        for field,text in texts:
            if not text:
                continue
            size=max(1,round(p[field]*unit*percent/100))
            face=font(text_font(root,field=="title",text),size)
            if runs:
                y+=round((22 if field=="body" else 8)*unit)
            for line in lines_for(text,face,width-4):
                left,top,right,bottom=face.getbbox(line or "国",anchor="ls")
                # Include actual bearings for accents, descenders and punctuation.
                ink=max(1,bottom-top)
                height=max(ink,round(size*1.03))
                runs.append((line,face,left,right,y-top+(height-ink)//2))
                y+=height+round(size*.11)
                if right-left>width or y>h-2*pad:
                    fits=False
                    break
            if not fits:
                break
        if fits:
            top={"top":pad,"middle":(h-y)//2,"bottom":h-pad-y}[p["valign"]]
            return cover,cover_x,pad,start,width,top,runs
    raise ValueError(f"《{key}》全文放不下，请减小封面或字号，或降低格子宽高比。")

@lru_cache(maxsize=16)
def _cell(root,key,path,stamp,style,options,texts,w,h):
    p=dict(options)
    cover,cover_x,pad,start,width,top,runs=layout(root,key,texts,p,w,h)
    with Image.open(path) as raw:
        original=ImageOps.exif_transpose(raw).convert("RGBA")
    out=atmosphere(original,style,w,h,p["cover_side"]).resize((w,h),Image.Resampling.BICUBIC)
    front=ImageOps.contain(original,(cover,cover),method=LANCZOS)
    y={"top":pad,"middle":(h-front.height)//2,"bottom":h-pad-front.height}[p["valign"]]
    out.paste(front,(cover_x+(cover-front.width)//2,y),front)
    draw=ImageDraw.Draw(out)
    for line,face,left,right,baseline in runs:
        delta=width-(right-left)
        x=start-left+{"left":0,"center":delta//2,"right":delta}[p["align"]]
        draw.text((x,top+baseline),line,font=face,fill=p["text_color"],anchor="ls")
    return out

def tile(root,k,songs,cfg,meta,w,h):
    if k not in songs:
        raise ValueError(f"《{k}》缺少封面")
    p=cfg["poster"]
    path=songs[k]
    row=meta[k]
    texts=(("title",row["song_title"]),("credits",row["artist"]+" · "+row["album"]),
           ("date",row["release_date"]),("body",comment(root,k)[0]))
    style=cfg["global"]|cfg["songs"].get(k,{})
    keys=("blur","zoom","brightness","saturation","contrast","mask","shade")
    opts=("cover","text_gap","title","credits","date","body","align","cover_side","valign","text_color")
    own=p|p.get("songs",{}).get(k,{})
    return _cell(root,k,path,path.stat().st_mtime_ns,tuple((s,style[s]) for s in keys),
                 tuple((o,own[o]) for o in opts),texts,w,h)

def compose(root,songs,cfg,meta,preview=False,local=None):
    p=cfg["poster"]
    boxes=positions(p)
    order=p["order"]
    if not order:
        raise ValueError("还没有歌曲：在「配置/歌单.txt」写下「歌名 - 歌手」，再运行一键生成")
    if len(order)>len(boxes):
        raise ValueError("格数不足以放下全部歌曲，请增加行数或列数")
    if local is not None:
        if local not in order:
            raise ValueError("请选择长图中的一首歌曲")
        x,y,r,b=boxes[order.index(local)]
        im=tile(root,local,songs,cfg,meta,r-x,b-y)
        return ImageOps.contain(im,(1000,1000),method=LANCZOS)
    w,h=poster_size(p)
    scale=min(1,1000/w,1800/h) if preview else 1
    out=Image.new("RGB",(round(w*scale),round(h*scale)),p["bg"])
    radius=round(p["radius"]*p["width"]/2880*scale)
    for k,(x,y,r,b) in zip(order,boxes):
        im=tile(root,k,songs,cfg,meta,r-x,b-y)
        l,t=round(x*scale),round(y*scale)
        size=(round(r*scale)-l,round(b*scale)-t)
        im=im if size==im.size else im.resize(size,LANCZOS)
        mask=None
        if radius:
            mask=Image.new("L",size,0)
            ImageDraw.Draw(mask).rounded_rectangle((0,0,size[0]-1,size[1]-1),radius=radius,fill=255)
        out.paste(im,(l,t),mask)
    draw_heading(root,out,p,scale)
    return out

def fitted(root,text,bold,px,fits):
    """Largest face no bigger than px for which fits(face) holds."""
    face=font(text_font(root,bold,text),px)
    while not fits(face) and px>8:
        px*=.94
        face=font(text_font(root,bold,text),px)
    return face

# Brackets and dashes turn a quarter clockwise in vertical text; other characters stay upright.
TURN=set("「」『』（）()《》〈〉【】[]{}｛｝—–-~～…_＿:：|｜")

def vertical_tokens(text):
    """Short numbers stay upright side by side, Latin words turn sideways, everything else is one character."""
    return re.findall(r"[0-9]{1,4}|[A-Za-z]+(?:['’.\-][A-Za-z]+)*|\S| ",text)

def vertical_column(root,out,text,bold,px,x,top,bottom,align,fill):
    """Stack text top to bottom, centred on x, inside [top, bottom]."""
    room=bottom-top
    tokens=vertical_tokens(text)
    def length(face):
        step=face.size*1.08
        return sum(face.getlength(t)+face.size*.08 if len(t)>1 and t[0].isalpha() else step for t in tokens)
    face=fitted(root,text,bold,px,lambda f:length(f)<=room)
    step=face.size*1.08
    y={"left":top,"center":top+(room-length(face))/2,"right":bottom-length(face)}[align]
    draw=ImageDraw.Draw(out)
    def turned(t,span):
        w,h=round(span),round(step*1.2)
        glyph=Image.new("L",(w,h),0)
        ImageDraw.Draw(glyph).text((w/2,h/2),t,font=face,fill=255,anchor="mm")
        glyph=glyph.rotate(-90,expand=True)
        out.paste(Image.new("RGB",glyph.size,fill),(round(x-glyph.width/2),round(y)),glyph)
    for t in tokens:
        if len(t)>1 and t[0].isalpha():
            span=face.getlength(t)+face.size*.08
            turned(t,span)
            y+=span
            continue
        if t in TURN:
            turned(t,step)
        elif t.isdigit() and len(t)>1:
            small=fitted(root,t,bold,face.size,lambda f:f.getlength(t)<=face.size*1.05)
            draw.text((x,y+step/2),t,font=small,fill=fill,anchor="mm")
        elif not t.isspace():
            draw.text((x,y+step/2),t,font=face,fill=fill,anchor="mm")
        y+=step

def draw_heading(root,out,p,scale):
    band=heading_extent(p)
    if not band:
        return
    s=p["width"]/2880
    m,_,(gx,gy,gw,gh),total=poster_frame(p)
    pad=p["heading_pad"]*s
    title,sub=p["heading"].strip(),p["subheading"].strip()
    fill=p["heading_color"]
    draw=ImageDraw.Draw(out)
    if not heading_side(p):
        y=(m if p["heading_pos"]=="top" else gy+gh)+pad
        side=m if m>=40*s else round(90*s)
        room=(p["width"]-2*side)*scale
        for text,size,bold in ((title,p["heading_size"],True),(sub,p["subheading_size"],False)):
            if not text:
                continue
            face=fitted(root,text,bold,size*s*scale,lambda f:f.getlength(text)<=room)
            x={"left":side*scale,"center":out.width/2,"right":out.width-side*scale}[p["heading_align"]]
            anchor={"left":"lm","center":"mm","right":"rm"}[p["heading_align"]]
            line=size*(1.2 if bold else 1.4)*s
            draw.text((x,(y+line/2)*scale),text,font=face,fill=fill,anchor=anchor)
            y+=line+(size*.2*s if bold else 0)
        return
    left=m if p["heading_pos"]=="left" else gx+gw
    top,bottom=(m+pad)*scale,(total-m-pad)*scale
    inner=max(1,band-2*pad)
    if p["heading_dir"]=="vertical":
        # Columns read right to left: the title sits on the right, the subtitle to its left.
        cols=[(t,size,bold) for t,size,bold in ((title,p["heading_size"],True),(sub,p["subheading_size"],False)) if t]
        widths=[size*s for _,size,_ in cols]
        between=p["heading_size"]*.35*s if len(cols)==2 else 0
        span=sum(widths)+between
        shrink=min(1,inner/span)
        x=left+band/2+span*shrink/2
        for (text,size,bold),w in zip(cols,widths):
            x-=w*shrink/2
            vertical_column(root,out,text,bold,size*s*shrink*scale,x*scale,top,bottom,p["heading_align"],fill)
            x-=w*shrink/2+between*shrink
        return
    room=inner*scale
    blocks=[]
    for text,size,bold in ((title,p["heading_size"],True),(sub,p["subheading_size"],False)):
        if not text:
            continue
        face=font(text_font(root,bold,text),size*s*scale)
        if any(face.getlength(word)>room for word in re.findall(r"[A-Za-z0-9]+",text)):
            face=fitted(root,text,bold,size*s*scale,lambda f:all(f.getlength(w)<=room for w in re.findall(r"[A-Za-z0-9]+",text)))
        lines=list(lines_for(text,face,room))
        blocks.append((lines,face,face.size*(1.25 if bold else 1.4)))
    height=sum(len(l)*step for l,_,step in blocks)+(p["heading_size"]*.3*s*scale if len(blocks)==2 else 0)
    if height>bottom-top:
        k=(bottom-top)/height
        blocks=[(list(lines_for(" ".join(l),font(f.path,f.size*k),room)),font(f.path,f.size*k),st*k) for l,f,st in blocks]
        height=(bottom-top)
    y={"left":top,"center":top+(bottom-top-height)/2,"right":bottom-height}[p["heading_align"]]
    x0,x1=(left+pad)*scale,(left+band-pad)*scale
    for i,(lines,face,step) in enumerate(blocks):
        for line in lines:
            draw.text(((x0+x1)/2,y+step/2),line,font=face,fill=fill,anchor="mm")
            y+=step
        y+=p["heading_size"]*.3*s*scale if i==0 and len(blocks)==2 else 0

def export_poster(root,songs,cfg,meta):
    p=cfg["poster"]
    im=compose(root,songs,cfg,meta)
    dest=root/"成品"/"长图"/"歌单长图.png"
    png(dest,im)
    png(root/"成品"/"预览"/"长图.png",ImageOps.contain(im,(1080,4000),method=LANCZOS))
    png(root/"成品"/"预览"/"长图-手机宽度.png",im.resize((390,round(im.height*390/im.width)),LANCZOS))
    return dest
