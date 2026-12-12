"""Project files, validation, and safe, atomic output."""
import json
import os
import re
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from functools import lru_cache

BASE = Path(__file__).resolve().parent
FORMATS = {".png", ".jpg", ".jpeg", ".webp"}
# Label, default, minimum, maximum, step. Positions use a 1080 px design grid.
FIELDS = {
    "size": ("导出边长", 1080, 480, 3240, 1),
    "blur": ("模糊半径", 108, 0, 180, 1),
    "zoom": ("背景放大", 1.45, 1, 2.5, .01),
    "brightness": ("亮度", 1.08, .4, 2, .01),
    "saturation": ("饱和度", 1.25, 0, 2.5, .01),
    "contrast": ("对比度", 1.04, .5, 2, .01),
    "mask": ("暗色遮罩", .12, 0, .85, .01),
    "shade": ("底部渐暗", .46, 0, .9, .01),
    "cover": ("封面边长", 620, 220, 770, 1),
    "top": ("封面上边距", 56, 12, 150, 1),
    "title_gap": ("封面与歌名间距", 28, 4, 70, 1),
    "title": ("歌名字号", 56, 20, 100, 1),
    "credits": ("歌手与专辑字号", 29, 16, 58, 1),
    "date": ("发行时间字号", 23, 14, 48, 1),
    "body": ("评语字号", 31, 16, 62, 1),
    "leading": ("行间距", 8, 0, 30, 1),
    "margin": ("文字左右边距", 72, 20, 190, 1),
    "bottom": ("文字下边距", 32, 10, 90, 1),
    "meta_gap": ("信息段间距", 10, 0, 36, 1),
    "body_gap": ("评语前间距", 24, 0, 60, 1),
}
COLORS = {"title_color":"歌名", "credits_color":"歌手与专辑", "date_color":"发行时间", "body_color":"评语"}
DEFAULT = {k:v[1] for k,v in FIELDS.items()} | dict.fromkeys(COLORS, "auto")
UNKNOWN = {"artist":"未知歌手", "album":"未知专辑", "release_date":"未知时间"}
# Long-poster settings: label, default, minimum, maximum, step, editor group.
# Page sizes use a 2880 px wide design grid; cell contents use a 1440 px wide cell.
POSTER_FIELDS = {
    "width": ("画布宽度",2880,1080,5760,1,"page"),
    "cols": ("列数",2,1,6,1,"page"), "rows": ("行数",5,1,20,1,"page"),
    "ratio": ("格子宽高比",5/3,.65,3,.01,"page"), "gap": ("格间距",8,0,120,1,"page"),
    "margin": ("外边距",0,0,400,1,"page"), "radius": ("格子圆角",0,0,160,1,"page"),
    "page_ratio": ("自定义整体宽高比",.75,.3,3,.01,"page"),
    "heading_size": ("标题字号",150,40,320,1,"heading"), "subheading_size": ("副标题字号",64,20,180,1,"heading"),
    "heading_pad": ("标题区留白",90,0,400,1,"heading"),
    "heading_width": ("左右标题区宽度（0 为自动）",0,0,1600,1,"heading"),
    "cover": ("封面边长",348,180,600,1,"cell"), "text_gap": ("图文间距",30,8,100,1,"cell"),
    "title": ("歌名字号",92,36,130,1,"cell"), "credits": ("歌手与专辑字号",54,30,80,1,"cell"),
    "date": ("日期字号",48,28,72,1,"cell"), "body": ("评语字号",74,36,100,1,"cell"),
}
POSTER_TEXTS = {"heading":("标题","",60), "subheading":("副标题","",120)}
POSTER_CHOICES = {
    "heading_pos": ("标题位置",{"top":"顶部","bottom":"底部","left":"左侧","right":"右侧"},"top","heading"),
    "heading_align": ("标题对齐（左右时为上 / 中 / 下）",{"left":"左对齐","center":"居中","right":"右对齐"},"center","heading"),
    "heading_dir": ("文字方向",{"horizontal":"横排","vertical":"竖排（标题在左右时）"},"horizontal","heading"),
    "page_shape": ("整体比例",{"free":"自由（由格子宽高比决定）","9:16":"9:16 手机全屏","2:3":"2:3","3:4":"3:4","4:5":"4:5",
                             "1:1":"1:1 正方形","a4":"A4 竖版","custom":"自定义宽高比"},"free","page"),
    "cover_side": ("封面位置",{"left":"封面在左","right":"封面在右"},"left","cell"),
    "valign": ("纵向位置",{"top":"靠上","middle":"居中","bottom":"靠下"},"middle","cell"),
    "align": ("文字对齐",{"left":"左对齐","center":"居中","right":"右对齐"},"left","cell"),
}
POSTER_COLORS = {"bg":("背景色","#e6e3dc","page"), "heading_color":("标题颜色","#26262a","heading"),
                 "text_color":("格内文字颜色","#ffffff","cell")}
POSTER_FONTS = ("title","credits","date","body")

def poster_defaults():
    return ({k:v[1] for k,v in POSTER_FIELDS.items()} | {k:v[1] for k,v in POSTER_TEXTS.items()}
            | {k:v[2] for k,v in POSTER_CHOICES.items()} | {k:v[1] for k,v in POSTER_COLORS.items()}
            | {"mode":"poster","order":[],"songs":{},"auto_add":True})

PAGE_SHAPES = {"9:16":9/16,"2:3":2/3,"3:4":3/4,"4:5":4/5,"1:1":1,"a4":1/2**.5}

def page_aspect(p):
    """Fixed width/height of the whole poster, or None when the cells decide the height."""
    shape=p["page_shape"]
    return None if shape=="free" else p["page_ratio"] if shape=="custom" else PAGE_SHAPES[shape]

def heading_side(p):
    return p["heading_pos"] in ("left","right")

def heading_extent(p):
    """Thickness of the title band in output pixels (height at top/bottom, width at left/right); 0 without a title."""
    s=p["width"]/2880
    has_title,has_sub=bool(p["heading"].strip()),bool(p["subheading"].strip())
    if not (has_title or has_sub):
        return 0
    if not heading_side(p):
        text=(p["heading_size"]*1.2 if has_title else 0)+(p["subheading_size"]*1.4 if has_sub else 0)
        text+=p["heading_size"]*.2 if has_title and has_sub else 0
        return round(s*(2*p["heading_pad"]+text))
    if p["heading_width"]:
        return round(p["heading_width"]*s)
    if p["heading_dir"]=="vertical":
        text=(p["heading_size"] if has_title else 0)+(p["subheading_size"] if has_sub else 0)
        text+=p["heading_size"]*.35 if has_title and has_sub else 0
        return round(s*(2*p["heading_pad"]+text))
    return round(p["width"]*.25)

def poster_frame(p):
    """Outer margin, title band thickness, grid box (x, y, width, height) and total height."""
    s=p["width"]/2880
    m=round(p["margin"]*s)
    band=heading_extent(p)
    side=heading_side(p)
    gw=p["width"]-2*m-(band if side else 0)
    aspect=page_aspect(p)
    if aspect:
        total=round(p["width"]/aspect)
        gh=total-2*m-(0 if side else band)
    else:
        gh=round(gw/p["cols"]/p["ratio"]*p["rows"])
        total=2*m+gh+(0 if side else band)
    gx=m+(band if p["heading_pos"]=="left" else 0)
    gy=m+(band if p["heading_pos"]=="top" else 0)
    return m,band,(gx,gy,gw,gh),total

def poster_size(p):
    return p["width"],poster_frame(p)[3]

def cell_ratio(p):
    """Width/height of one cell as actually drawn."""
    _,_,(_,_,gw,gh),_=poster_frame(p)
    gap=p["gap"]*p["width"]/2880
    w=(gw-(p["cols"]-1)*gap)/p["cols"]
    h=(gh-(p["rows"]-1)*gap)/p["rows"]
    return w/h if h>0 else 0

def check_poster(p):
    for k,v in poster_defaults().items():
        p.setdefault(k,v)
    for k,(label,default,lo,hi,*_) in POSTER_FIELDS.items():
        v=p[k]
        if type(v) not in (int,float) or not lo<=v<=hi or (type(default) is int and type(v) is not int):
            raise ValueError(f"{label} 应在 {lo} 至 {hi} 之间")
    for k,(label,_,limit) in POSTER_TEXTS.items():
        if not isinstance(p[k],str) or len(p[k])>limit or "\n" in p[k]:
            raise ValueError(f"{label}应为一行文字，不超过 {limit} 字")
    for k,(label,options,*_) in POSTER_CHOICES.items():
        if p[k] not in options:
            raise ValueError(f"{label}无效")
    for k,(label,*_) in POSTER_COLORS.items():
        if not re.fullmatch(r"#[0-9a-fA-F]{6}",str(p[k])):
            raise ValueError(f"{label}应为 #RRGGBB")
    songs=p["songs"]
    if not isinstance(songs,dict):
        raise ValueError("长图单曲字号格式无效")
    for name,sizes in songs.items():
        if not isinstance(sizes,dict) or set(sizes)-set(POSTER_FONTS):
            raise ValueError(f"《{name}》的单曲字号名称无效")
        for k,v in sizes.items():
            label,default,lo,hi,*_=POSTER_FIELDS[k]
            if type(v) is not int or not lo<=v<=hi:
                raise ValueError(f"《{name}》{label} 应在 {lo} 至 {hi} 之间")
    if not isinstance(p.get("auto_add",True),bool):
        raise ValueError("auto_add 应为 true 或 false")
    if p["mode"] not in ("grid","poster"):
        raise ValueError("长图版式无效")
    keys=p["order"]
    if not isinstance(keys,list) or any(not isinstance(k,str) or not k for k in keys) or len(set(keys))!=len(keys):
        raise ValueError("长图曲目必须唯一")
    if p["mode"]=="poster" and len(keys)>p["cols"]*p["rows"]:
        raise ValueError(f"当前版面只有 {p['cols']*p['rows']} 格，需要容纳 {len(keys)} 首，请增加行列")
    _,_,(_,_,gw,gh),_=poster_frame(p)
    if gw<200 or gh<200:
        raise ValueError("标题区或外边距太大，放不下歌曲格子")
    if page_aspect(p) and not .3<=cell_ratio(p)<=6:
        raise ValueError(f"按这个整体比例，每格宽高比会变成 {cell_ratio(p):.2f}，请调整行列数或整体比例")
    if poster_size(p)[1]>20000:
        raise ValueError("画布过高，请减少行数、增加列数或降低画布宽度")

def read_json(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, UnicodeError) as exc:
        raise ValueError(f"{path} 格式错误，请修正后重试：{exc}") from exc

@contextmanager
def temporary_target(path):
    fd, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    os.close(fd)
    tmp = Path(name)
    try:
        yield tmp
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)

def write_json(path, data):
    with temporary_target(path) as tmp:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")

def png(path, image):
    with temporary_target(path) as tmp:
        image.save(tmp, "PNG")

@contextmanager
def project_lock(root):
    """OS releases the project writer lock even after an interrupted export."""
    with (root/"缓存"/".lock").open("a+b") as f:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("另一次操作正在使用项目，请稍后重试。") from exc
        yield

def init(root):
    for folder in ["封面","评语","成品/单图","成品/预览","成品/九宫格","成品/长图","成品/对比测试","字体","配置","缓存"]:
        (root/folder).mkdir(parents=True, exist_ok=True)

def covers(root):
    songs, conflicts = {}, set()
    for p in sorted((root/"封面").iterdir()):
        if p.is_file() and p.suffix.lower() in FORMATS:
            if p.stem in songs:
                conflicts.add(p.stem)
            songs[p.stem] = p
    for key in conflicts:
        songs.pop(key)
    return songs, sorted(conflicts)

def read_comment(file):
    data = file.read_bytes()
    for encoding in ("utf-8-sig", "utf-16" if data.startswith((b'\xff\xfe',b'\xfe\xff')) else "gb18030"):
        try:
            value = data.decode(encoding).replace("\r\n","\n").replace("\r","\n").strip()
            return value, "" if value else "评语为空"
        except UnicodeError:
            pass
    return "", "评语编码无法识别，请另存为 UTF-8"

HEADER=r"(?m)^《([^《》\r\n]+)》[ \t]*\r?$"
# Unsaved editor drafts, scoped to one request thread.
COMMENT_DRAFTS=ContextVar("comment_drafts",default={})

@lru_cache(32)
def sections(file,mtime,size):
    value,_=read_comment(file)
    parts=re.split(HEADER,value)
    if len(parts)<3 or parts[0].strip():
        return {}
    return {k.casefold():v.strip() for k,v in zip(parts[1::2],parts[2::2])}

def comment_sections(file):
    stat=file.stat()
    return sections(file,stat.st_mtime_ns,stat.st_size)

def comment_source(root,key):
    direct=root/"评语"/(key+".txt")
    if direct.is_file():
        return direct
    return next((p for p in sorted(direct.parent.glob("*.txt")) if key.casefold() in comment_sections(p)),direct)

def comment(root,key):
    drafts=COMMENT_DRAFTS.get()
    if key in drafts:
        value=drafts[key].replace("\r\n","\n").replace("\r","\n").strip()
        return value,"" if value else "评语为空"
    file=comment_source(root,key)
    if not file.is_file():
        return "", "缺少同名评语"
    if file.stem.casefold()==key.casefold():
        return read_comment(file)
    value=comment_sections(file)[key.casefold()]
    return value,"" if value else "评语为空"

def check_comment(text):
    if not isinstance(text,str) or len(text)>5000:
        raise ValueError("评语应为文字，且不超过 5000 字")
    return text.replace("\r\n","\n").replace("\r","\n").strip()

def write_comment(root,key,text):
    """Write one comment back to where it was read from, keeping encoding and line endings."""
    text=check_comment(text)
    file=comment_source(root,key)
    if file.is_file():
        raw=file.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            encoding="utf-8-sig"
        elif raw.startswith((b"\xff\xfe",b"\xfe\xff")):
            encoding="utf-16"
        else:
            try:
                raw.decode("utf-8"); encoding="utf-8"
            except UnicodeError:
                encoding="gb18030"
        newline="\r\n" if b"\r\n" in raw or b"\r\x00\n" in raw else "\n"
        old,problem=read_comment(file)
        if problem=="评语编码无法识别，请另存为 UTF-8":
            raise ValueError(f"{file.name} 编码无法识别，未写入")
    else:
        encoding,newline,old="utf-8","\r\n",""
    if file.stem.casefold()==key.casefold() or not file.is_file():
        new=text
    else:
        if re.search(HEADER,text):
            raise ValueError(f"《{key}》的评语里不能有单独成行的《歌名》")
        parts=re.split(HEADER,old)
        for i in range(1,len(parts),2):
            if parts[i].casefold()==key.casefold():
                parts[i+1]="\n"+text+("\n\n" if i+2<len(parts) else "")
        new="".join("《"+v+"》" if i%2 else v for i,v in enumerate(parts))
    if new==old:
        return False
    with temporary_target(file) as tmp:
        tmp.write_bytes(new.replace("\n",newline).encode(encoding))
    return True

def check_style(style):
    if not isinstance(style, dict) or set(style)-DEFAULT.keys():
        raise ValueError("版式参数名称无效")
    for key,value in style.items():
        if key in COLORS:
            if value != "auto" and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(value)):
                raise ValueError("文字颜色应为 auto 或 #RRGGBB")
        else:
            label, default, low, high, _ = FIELDS[key]
            if type(value) not in (int,float) or not low <= value <= high or (type(default) is int and int(value)!=value):
                raise ValueError(f"{label} 应在 {low} 至 {high} 之间")

def check_config(cfg):
    if "poster" in cfg:
        check_poster(cfg["poster"])
    check_style(cfg["global"])
    for style in cfg["songs"].values():
        check_style(style)
    groups = cfg["groups"]
    if not isinstance(groups,list) or len(groups)!=2 or any(not isinstance(g,list) or len(g)!=9 for g in groups):
        raise ValueError("九宫格需要两组，每组九个位置，空位填写 null")
    keys = [k for g in groups for k in g if k is not None]
    if any(not isinstance(k,str) for k in keys) or len(keys)!=len(set(keys)):
        raise ValueError("九宫格歌曲无效或重复")

def new_config():
    return {"global":DEFAULT.copy(),"songs":{},"groups":[[None]*9 for _ in range(2)],"auto_fill":False,"poster":poster_defaults()}

def files(root, songs):
    cp, mp = root/"配置"/"layout.json", root/"缓存"/"song_metadata.json"
    cfg = read_json(cp, None) or new_config()
    cfg.setdefault("poster",poster_defaults()|{"mode":"grid","order":[k for k in cfg.get("groups",[[]])[0] if k]})
    check_config(cfg)
    cfg["global"] = DEFAULT | cfg["global"]
    p = cfg["poster"]
    if p.setdefault("auto_add",True):
        # Every cover joins the poster; rows grow to fit. Removing a song in the editor turns this off.
        p["order"] = [k for k in p["order"] if k in songs]+[k for k in songs if k not in p["order"]]
        while len(p["order"])>p["cols"]*p["rows"] and p["rows"]<POSTER_FIELDS["rows"][3]:
            p["rows"] += 1
    if cfg.get("auto_fill",True):
        used = {k for g in cfg["groups"] for k in g}
        used.update(p["order"] if p["mode"]=="poster" else [])
        rest = iter(k for k in songs if k not in used)
        for g in cfg["groups"]:
            for i,k in enumerate(g):
                if k not in songs:
                    g[i] = next(rest,None)
    meta = read_json(mp,{})
    for key,path in songs.items():
        row = meta.setdefault(key, {})
        for field,val in (UNKNOWN | {"song_title":key,"status":"pending"}).items():
            row.setdefault(field,val)
        row.update(cover_filename=path.name, comment_filename=comment_source(root,key).name)
    return cfg,meta

def save(root,cfg,meta):
    check_config(cfg)
    write_json(root/"配置"/"layout.json",cfg)
    write_json(root/"缓存"/"song_metadata.json",meta)
