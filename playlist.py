"""年度歌单 • batch entry point and shared export operations."""
import argparse
from pathlib import Path
from PIL import Image,ImageDraw
from library import BASE, POSTER_FIELDS, UNKNOWN, comment_sections, read_json, covers, files, init, png, project_lock, save, temporary_target
from poster import export_poster
from music import import_links, import_songlist, parse_songlist, search_title
from render import card, font, font_path, grid, LANCZOS

def style(cfg,k):
    return cfg["global"] | cfg["songs"].get(k,{})

SONGLIST_HELP = """# 每行一首：歌名 - 歌手
# 想指定版本，可在行末加「| 专辑关键词」，例如：歌名 - 歌手 | 专辑关键词
# 第一行如果没有「 - 」，会作为长图标题（只在标题为空时使用，之后可在编辑器里改）。
# 以 # 开头的行会被忽略。
"""

def refresh(root,offline=False,retry=False):
    issues = []
    links = root/"配置"/"QQ音乐链接.txt"
    if not links.exists():
        links.touch()
    listing = root/"配置"/"歌单.txt"
    if not listing.exists():
        listing.write_text(SONGLIST_HELP,encoding="utf-8")
    title,entries = parse_songlist(listing.read_text(encoding="utf-8-sig"))
    listed = []
    if not offline:
        issues += import_links(root,links.read_text(encoding="utf-8-sig"))
        listed,found = import_songlist(root,entries)
        issues += found
    else:
        from music import safe_stem
        listed = [safe_stem(e[0]) for e in entries]
    before = set(read_json(root/"配置"/"layout.json",{}).get("poster",{}).get("order",[]))
    songs,duplicates = covers(root)
    cfg,meta = files(root,songs)
    p = cfg["poster"]
    if title and not p["heading"].strip():
        p["heading"] = title[:60]
    # Songs new to the poster follow the order of 歌单.txt; your own arrangement is kept.
    rank = {k.casefold():i for i,k in enumerate(listed)}
    fresh = sorted((k for k in p["order"] if k not in before), key=lambda k: rank.get(k.casefold(),len(rank)))
    p["order"] = [k for k in p["order"] if k in before]+fresh
    if fresh and p["auto_add"]:
        p["rows"] = max(1,min(POSTER_FIELDS["rows"][3],-(-len(p["order"])//p["cols"])))
    for k in listed:
        if k not in songs and not offline:
            continue
        if k not in songs:
            issues.append(f"《{k}》还没有封面：联网运行一次，或把图片放进「封面」")
    for key,path in songs.items():
        row = meta[key]
        if row.get("qq_mid") or offline or row.get("status") in ("manual","matched","demo","linked"):
            continue
        if row["status"]!="pending" and not retry:
            continue
        try:
            hit = search_title(key,path)
            for field,unknown in UNKNOWN.items():
                if row.get(field) and row[field]!=unknown:
                    hit.pop(field,None)
            row.update(hit)
        except Exception as exc:
            row.update(status="error",note=str(exc))
    save(root,cfg,meta)
    return songs,cfg,meta,issues

def diagnostics(root,songs,meta):
    _,duplicates = covers(root)
    issues=[f"《{k}》有多张同名封面，请保留唯一版本" for k in duplicates]
    for p in (root/"评语").glob("*.txt"):
        if p.stem not in songs and not comment_sections(p):
            issues.append(f"{p.name} 缺少对应的唯一封面")
    for k in songs:
        row=meta[k]
        missing=[UNKNOWN[f] for f in UNKNOWN if not row.get(f) or row[f]==UNKNOWN[f]]
        if missing or row.get("status") in ("ambiguous","error","missing"):
            issues.append(f"《{k}》{'、'.join(missing)} {row.get('note','请确认歌曲资料')}")
    return issues

def make_grids(root,songs,cfg,meta,known=None,second_only=False):
    issues=[]
    for number,group in enumerate(cfg["groups"],1):
        if second_only and number==1:
            continue
        tiles=[]
        for k in group:
            tile=None
            if k in songs:
                try:
                    if known is None:
                        tile,_=card(root,k,songs[k],meta[k],style(cfg,k),900)
                    elif k in known:
                        with Image.open(known[k]) as im:
                            tile=im.resize((900,900),LANCZOS)
                except (ValueError,OSError) as exc:
                    issues.append(f"《{k}》九宫格读取失败：{exc}")
            tiles.append(tile)
        count=sum(t is not None for t in tiles)
        name=f"第{number}组.png"
        if count:
            sheet=grid(tiles)
            png(root/"成品"/"预览"/("九宫格-"+name),sheet.resize((900,900),LANCZOS))
            if count==9:
                png(root/"成品"/"九宫格"/name,sheet)
        if count and count!=9:
            issues.append(f"第{number}组有 {count}/9 首，本次未导出该组高清九宫格")
    return issues

def compare(root,keys,songs,cfg,meta):
    variants=[("模糊半径","blur",[60,108,150]),("暗色遮罩","mask",[.05,.18,.32]),("封面边长","cover",[540,620,700])]
    for key,(label,field,values) in zip(keys,variants):
        sheet=Image.new("RGB",(3*480+4*16,550),"#f4f3ee")
        draw=ImageDraw.Draw(sheet)
        for i,value in enumerate(values):
            tile,_=card(root,key,songs[key],meta[key],style(cfg,key)|{field:value},480)
            x=16+i*496
            sheet.paste(tile,(x,16))
            draw.text((x+240,520),f"{label}  {value}",font=font(font_path(root),21),anchor="mm",fill="#2c302e")
        png(root/"成品"/"对比测试"/(key+"-"+label+".png"),sheet)

def export_one(root,k,songs,cfg,meta):
    im,notes=card(root,k,songs[k],meta[k],style(cfg,k))
    dest=root/"成品"/"单图"/(k+".png")
    png(dest,im)
    png(root/"成品"/"预览"/(k+".png"),im.resize((540,540),LANCZOS))
    return dest,[f"《{k}》{m}" for m in notes]

def export_all(root,songs,cfg,meta,issues=None):
    issues=list(issues or [])+diagnostics(root,songs,meta)
    good={}
    for k in songs:
        try:
            good[k],notes=export_one(root,k,songs,cfg,meta)
            issues+=notes
        except (OSError,ValueError) as exc:
            issues.append(f"《{k}》导出失败：{exc}")
    long_mode=cfg.get("poster",{}).get("mode")=="poster"
    issues+=make_grids(root,songs,cfg,meta,good,second_only=long_mode)
    if long_mode:
        try:
            issues.append("已导出长图 "+str(export_poster(root,songs,cfg,meta)))
        except (OSError,ValueError) as exc:
            issues.append(f"长图导出失败：{exc}")
    missing=[m for m in issues if m.endswith("缺少同名评语")]
    issues=[m for m in issues if m not in missing]
    if missing:
        issues.append(f"{len(missing)} 首歌没有评语（评语可选，留空也能导出）")
    summary=f"本次导出 {len(good)}/{len(songs)} 张单图。"
    report="\n".join([summary,*issues])+"\n"
    with temporary_target(root/"成品"/"生成报告.txt") as tmp:
        tmp.write_text(report,encoding="utf-8-sig")
    return report

def main():
    parser=argparse.ArgumentParser(description="年度歌单图片生成工具")
    parser.add_argument("action",nargs="?",default="generate",choices=["generate","editor"])
    parser.add_argument("--root",type=Path,default=BASE/"我的歌单",help="歌单文件夹，默认是工具里的「我的歌单」")
    parser.add_argument("--offline",action="store_true",help="仅用本地素材和缓存")
    parser.add_argument("--retry",action="store_true",help="重试未匹配的歌名")
    parser.add_argument("--no-browser",action="store_true")
    parser.add_argument("--port",type=int,default=8765)
    args=parser.parse_args()
    root=args.root.resolve()
    init(root)
    with project_lock(root):
        songs,cfg,meta,issues=refresh(root,args.offline,args.retry)
        if args.action=="generate":
            print(export_all(root,songs,cfg,meta,issues))
            return
    from editor import serve
    serve(root,args.port,args.no_browser,issues,args.offline)

if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,KeyError) as exc:
        raise SystemExit(f"操作失败：{exc}")
