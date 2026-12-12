"""Create a separate, clearly labeled typesetting sample with original test patterns."""
import math
from PIL import Image,ImageDraw
from library import BASE,init,new_config,write_json
from render import font,font_path

TITLES="潮汐来信 渡口 玻璃海 午后的唱片 落日慢车 微光 山间回声 长夏 电台夜曲 海岸公路 春日航线 雨落之前 晴窗 深蓝时刻 回到山谷 月光来客 流动的地平线 最后一班渡轮".split()
PALETTES=[
    ("#15343d","#f38265","#f6d6a2"),("#773d46","#f0ad69","#ffe3b8"),("#165461","#6fc2b5","#dbeacf"),
    ("#345d49","#d3b968","#f6e2b5"),("#994c36","#ffb384","#412e38"),("#36445e","#a1bfd0","#eee9c8"),
    ("#385046","#94b88a","#e5d8ab"),("#ac5547","#ffbd88","#f5d8b7"),("#353552","#a9a1d0","#e6b4ad")]
COMMENTS=["前奏响起，像海风推开了窗。\n我把这一刻留在今年的歌单里。","回家的路上又听了一遍。最后一个音落下，街上的灯刚好亮了。","喜欢声音之间留出的空隙，\n也喜欢旋律慢慢靠近的样子。"]

def main():
    root=BASE/"示例项目"
    init(root)
    meta={}
    for i,title in enumerate(TITLES):
        base,ink,light=PALETTES[i%9]
        im=Image.new("RGB",(720,720),base); d=ImageDraw.Draw(im)
        mode=(i//3+i)%4
        if mode==0:
            d.ellipse((305,135,595,425),fill=light)
            for j in range(24):
                pts=[(x,310+j*12+38*math.sin(x/105+j*.08+i)) for x in range(-5,730,4)]
                d.line(pts,fill=ink,width=6)
        elif mode==1:
            for j in range(15):
                x=70+j*17; y=190-j*6
                d.arc((x,y,x+350,y+360),20,322,fill=ink if j<11 else light,width=8)
        elif mode==2:
            for j in range(8):
                x=50+j*74; y=210+int(60*math.sin(j*.75))
                d.polygon([(x,y),(x+58,y-58),(x+58,505),(x,563)],fill=ink if j%3 else light)
        else:
            for j in range(13):
                r=200-j*13
                d.ellipse((370-r,345-r,370+r,345+r),outline=ink if j%4 else light,width=5)
            d.polygon([(350,344),(706,233),(706,446)],fill=base)
        d.text((40,39),"COLOUR STUDIES",font=font(font_path(root,True),24),fill=light)
        d.text((680,40),f"{i+1:02d} / 18",anchor="rt",font=font(font_path(root),20),fill=light)
        d.line((40,584,680,584),fill=light,width=1)
        d.text((40,606),title,font=font(font_path(root,True),46),fill=light)
        d.text((680,667),"排版样张",anchor="rs",font=font(font_path(root),18),fill=light)
        p=root/"封面"/(title+".png")
        if not p.exists(): im.save(p)
        p=root/"评语"/(title+".txt")
        if not p.exists(): p.write_text(COMMENTS[i%3],encoding="utf-8")
        meta[title]={"song_title":title,"artist":"示例乐团","album":"色彩习作","release_date":"2026","cover_filename":title+".png","comment_filename":title+".txt","status":"demo","source":"虚构排版示例"}
    cache=root/"缓存"/"song_metadata.json"
    if not cache.exists(): write_json(cache,meta)
    layout=root/"配置"/"layout.json"
    if not layout.exists():
        cfg=new_config()
        cfg["poster"].update(cols=3,rows=6,ratio=1.35,gap=14,margin=60,radius=28,cover=430,text_gap=40,
                             title=104,credits=60,date=54,body=62,bg="#1b1c22",heading_color="#f4efe6",
                             heading="我的年度歌单 · 示例",subheading="18 首虚构歌曲 · 几何图案封面 · 仅用于展示排版",
                             heading_align="left")
        write_json(layout,cfg)
    from playlist import refresh,export_all
    from library import project_lock
    with project_lock(root):
        songs,cfg,meta,issues=refresh(root,offline=True)
        print(export_all(root,songs,cfg,meta,issues))

if __name__=="__main__":
    main()
