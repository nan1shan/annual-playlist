"""Read public catalogue metadata. A QQ import always stays tied to its track ID."""
import html
import io
import json
import os
import re
import tempfile
import unicodedata
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from PIL import Image, ImageOps, ImageStat, ImageChops, ImageFilter
from library import FORMATS, UNKNOWN, read_json, write_json

QQ = {"y.qq.com","i.y.qq.com","c.y.qq.com","u.y.qq.com","c6.y.qq.com","c7.y.qq.com","c8.y.qq.com","y.gtimg.cn","y.qqmusic.qq.com","c6.y.qqmusic.qq.com"}
def allowed(url, mode):
    p = urlsplit(url)
    host = p.hostname or ""
    valid = host in QQ or host.endswith(".y.qq.com") or host.endswith(".y.qqmusic.qq.com")
    if mode == "apple":
        valid = host == "itunes.apple.com" or host.endswith(".mzstatic.com")
    if not valid or p.scheme not in ("http","https") or p.username or p.password or p.port not in (None,80,443):
        raise ValueError("无法识别的音乐平台地址")

def fetch(url, mode="qq", limit=3_000_000):
    allowed(url,mode)
    class Redirects(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            allowed(newurl, mode)
            return super().redirect_request(req,fp,code,msg,headers,newurl)
    req = Request(url,headers={"User-Agent":"Mozilla/5.0", "Referer":"https://y.qq.com/" if mode=="qq" else "https://itunes.apple.com/"})
    with build_opener(Redirects()).open(req, timeout=10) as resp:
        data = resp.read(limit+1)
        if len(data)>limit:
            raise ValueError("平台响应过大")
        return resp.geturl(), data

def identity(url):
    p = urlsplit(url)
    # Only interpret IDs on song routes. Album and playlist IDs are unrelated.
    match = re.search(r"/(?:songDetail|song)/(\w+)(?:\.html)?/?$",p.path,re.I)
    if match:
        value = match[1]
        return ("song_id",int(value)) if value.isdigit() else ("song_mid",value)
    if not re.search(r"song|playsong",p.path,re.I):
        return None
    query = parse_qs(p.query)
    for key in ("songmid","songMid","mid","songid","songId","id"):
        value = query.get(key,[""])[0]
        if re.fullmatch(r"[A-Za-z0-9]+",value):
            return ("song_id",int(value)) if value.isdigit() else ("song_mid",value)
    return None

def resolve(url):
    allowed(url,"qq")
    ident = identity(url)
    if ident:
        return ident
    for _ in range(3):
        final, body = fetch(url)
        ident = identity(final)
        if ident:
            return ident
        # Follow only explicit navigation, never pick an ID from recommended songs.
        page = html.unescape(body.decode("utf-8","replace"))
        candidates = re.findall(r'<(?:link|meta)\b[^>]*(?:rel=["\']canonical["\']|property=["\']og:url["\'])[^>]*(?:href|content)=["\']([^"\']+)',page,re.I)
        candidates += re.findall(r'(?:window\.)?location\.replace\(\s*["\']([^"\']+)["\']\s*\)',page)
        if not candidates:
            break
        target = urljoin(final,candidates[0])
        allowed(target,"qq")
        if identity(target):
            return identity(target)
        if target in (final,url):
            break
        url = target
    raise ValueError("分享页未给出明确歌曲 ID。请复制浏览器中打开后的歌曲详情链接")

def qq_track(url):
    field, ident = resolve(url)
    packet = {"songinfo":{"module":"music.pf_song_detail_svr","method":"get_song_detail_yqq","param":{"song_type":0,field:ident}}}
    endpoint = "https://u.y.qq.com/cgi-bin/musicu.fcg?"+urlencode({"format":"json","data":json.dumps(packet,separators=(",",":"))})
    response = json.loads(fetch(endpoint)[1])
    track = response.get("songinfo",{}).get("data",{}).get("track_info",{})
    actual = track.get("mid" if field=="song_mid" else "id")
    if str(actual)!=str(ident) or not track.get("mid") or not track.get("title"):
        raise ValueError("QQ 音乐没有返回与链接 ID 一致的歌曲详情")
    album = track.get("album") or {}
    return {"song_title":track["title"],"artist":" / ".join(s["name"] for s in track.get("singer",[]) if s.get("name")) or UNKNOWN["artist"],
            "album":album.get("title") or album.get("name") or UNKNOWN["album"],"release_date":track.get("time_public") or UNKNOWN["release_date"],
            "source":"QQ 音乐","source_url":url,"qq_mid":track["mid"],"album_mid":album.get("mid",""),"status":"linked"}

def safe_stem(title):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]',"＿",title).strip().rstrip(". ")[:120].rstrip(". ")
    if not stem:
        raise ValueError("歌名不能用作文件名")
    if stem.split(".")[0].upper() in {"CON","PRN","AUX","NUL",*(f"{s}{i}" for s in ("COM","LPT") for i in range(1,10))}:
        stem = "_"+stem
    return stem

def download_cover(root,key,row):
    folder = root/"封面"
    existing = [p for p in folder.iterdir() if p.is_file() and p.stem.casefold()==key.casefold() and p.suffix.lower() in FORMATS]
    if len(existing)>1:
        raise ValueError("存在多张同名本地封面，请先确认")
    if existing:
        return existing[0].name
    mid = row.get("album_mid","")
    if row.get("artwork_url"):
        art = row["artwork_url"]
        tries = [(art.replace("100x100bb",f"{n}x{n}bb"),n,"apple") for n in (1000,600,300)]
    elif re.fullmatch(r"[A-Za-z0-9]+",mid):
        tries = [(f"https://y.gtimg.cn/music/photo_new/T002R{n}x{n}M000{mid}.jpg",n,"qq") for n in (800,500,300,150)]
    else:
        raise ValueError("此版本缺少专辑 ID，请手动提供封面")
    error = ""
    for url,size,mode in tries:
        try:
            _, raw = fetch(url,mode,limit=16_000_000)
            with Image.open(io.BytesIO(raw)) as im:
                ext = {"JPEG":".jpg","PNG":".png","WEBP":".webp"}[im.format]
                width,height = im.size
                if min(width,height)<min(size,300):
                    raise ValueError("平台缩略图尺寸不足")
                im.verify()
        except Exception as exc:
            error = str(exc)
            continue
        target = folder/(key+ext)
        # Publish only complete bytes, with exclusive creation and no overwrite.
        with tempfile.NamedTemporaryFile(dir=folder,delete=False) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(raw)
        try:
            try:
                os.link(tmp_path,target)
            except FileExistsError:
                return target.name
        finally:
            tmp_path.unlink(missing_ok=True)
        row.update(cover_url=url, cover_resolution=[width,height])
        return target.name
    raise ValueError(f"此版本的封面下载失败：{error}")

def import_links(root, text):
    path = root/"缓存"/"song_metadata.json"
    meta = read_json(path,{})
    issues = []
    urls = dict.fromkeys(re.findall(r"https?://[^\s<>【】「」《》，。；）)]+",text))
    if text.strip() and not urls:
        issues.append("链接列表中没有找到网址")
    for url in urls:
        try:
            cached = next(((k,v) for k,v in meta.items() if v.get("source_url")==url and v.get("qq_mid")),None)
            if cached:
                key,row = cached
            else:
                row = qq_track(url)
                key = safe_stem(row["song_title"])
                prev = meta.get(key,{})
                if prev.get("qq_mid") and prev["qq_mid"]!=row["qq_mid"]:
                    raise ValueError(f"《{key}》已有另一个版本，同名文件不能代表两首歌。请为另一版本使用独立项目")
                if prev.get("qq_mid")==row["qq_mid"]:
                    row = prev | {"source_url":url}
            meta[key] = row
            row["comment_filename"] = key+".txt"
            row["cover_filename"] = download_cover(root,key,row)
        except Exception as exc:
            issues.append(f"{url}  导入失败：{exc}")
        write_json(path,meta)
    return issues

def norm(s):
    return "".join(unicodedata.normalize("NFKC",s).casefold().split())

def search_title(key,cover):
    matches = {}
    for region in ("CN","TW"):
        query = urlencode({"term":key,"country":region,"entity":"song","lang":"zh_cn","limit":30})
        results = json.loads(fetch("https://itunes.apple.com/search?"+query,"apple")[1]).get("results",[])
        for hit in results:
            if norm(hit.get("trackName","")) == norm(key):
                matches.setdefault((hit.get("artistName"),hit.get("collectionName"),hit.get("releaseDate")),hit)
        if matches:
            break
    if not matches:
        return {"status":"missing","note":"目录未找到精确歌名"}
    hits = list(matches.values())
    if len(hits)>1:
        # Compare only locally, using low-resolution colour/layout signatures.
        def signature(im):
            return ImageOps.fit(im.convert("RGB"),(24,24)).filter(ImageFilter.GaussianBlur(1))
        with Image.open(cover) as im:
            local = signature(ImageOps.exif_transpose(im))
        ranked = []
        for hit in hits[:6]:
            try:
                with Image.open(io.BytesIO(fetch(hit["artworkUrl100"],"apple")[1])) as im:
                    score = sum(ImageStat.Stat(ImageChops.difference(local,signature(im))).mean)/3
                ranked.append((score,hit))
            except (OSError,ValueError,KeyError):
                continue
        ranked.sort(key=lambda pair:pair[0])
        if len(ranked)!=len(hits) or ranked[0][0]>22 or ranked[1][0]-ranked[0][0]<8:
            return {"status":"ambiguous","note":"存在同名发行，请提供 QQ 歌曲链接或手动确认","candidates":[{"artist":h.get("artistName"),"album":h.get("collectionName"),"release_date":h.get("releaseDate","")[:10]} for h in hits]}
        hit = ranked[0][1]
    else:
        hit = hits[0]
    return {"artist":hit.get("artistName") or UNKNOWN["artist"], "album":hit.get("collectionName") or UNKNOWN["album"],
            "release_date":hit.get("releaseDate","")[:10] or UNKNOWN["release_date"],"source":"iTunes "+region,
            "source_url":hit.get("trackViewUrl",""),"status":"matched"}

# ---------------------------------------------------------------- song list
SEPARATOR = re.compile(r"\s+[-–—]\s*|\s*[-–—]\s+")
VARIANT = re.compile(r"live|dj|伴奏|instrumental|remix|铃声|鈴聲|demo|karaoke|ktv|现场|現場|演唱会|演唱會|acoustic|version|ver\.|cover|翻唱|加速|降调|片段|好声音|好聲音", re.I)
TRAILER = re.compile(r"\s*[（(\[【][^（）()\[\]【】]*[）)\]】]\s*$")

def parse_songlist(text):
    """Read 配置/歌单.txt. Returns (title, [(song, artist, album_hint), ...]).

    Lines are 「歌名 - 歌手」, optionally followed by 「| 专辑关键词」. A first line
    without a separator becomes the poster title. # starts a comment line."""
    title, entries = None, []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line, _, hint = line.partition("|")
        parts = SEPARATOR.split(line.strip())
        if len(parts) < 2:
            if title is None and not entries:
                title = line.strip()
            else:
                entries.append((line.strip(), "", hint.strip()))
            continue
        song, artist = "-".join(parts[:-1]).strip(), parts[-1].strip()
        entries.append((song, artist, hint.strip()))
    return title, entries

def base_title(title):
    while TRAILER.search(title):
        title = TRAILER.sub("", title)
    return norm(title)

def qq_search(query, count=20):
    packet = {"req":{"module":"music.search.SearchCgiService","method":"DoSearchForQQMusicDesktop",
                     "param":{"query":query,"num_per_page":count,"page_num":1,"search_type":0}}}
    url = "https://u.y.qq.com/cgi-bin/musicu.fcg?"+urlencode({"format":"json","data":json.dumps(packet)})
    for attempt in range(2):
        req = json.loads(fetch(url)[1]).get("req",{})
        if req.get("code")==0:
            return req.get("data",{}).get("body",{}).get("song",{}).get("list",[]) or []
    raise ValueError(f"QQ 音乐搜索暂不可用（代码 {req.get('code')}），请稍后重试")

def similar(a, b):
    """Equal after normalising, or the same length where only CJK characters differ.

    Catalogues may list simplified names in traditional characters (时间/時間)."""
    a, b = norm(a), norm(b)
    if a==b:
        return True
    cjk = lambda c: "\u3400"<=c<="\u9fff" or "\uf900"<=c<="\ufaff"
    return len(a)==len(b) and any(cjk(c) for c in a) and all(x==y or (cjk(x) and cjk(y)) for x,y in zip(a,b))

def same_title(found, wanted):
    return similar(TRAILER.sub("",found) if TRAILER.search(found) else found, TRAILER.sub("",wanted) if TRAILER.search(wanted) else wanted) or similar(found,wanted)

def variant(title, album):
    extra = title[len(TRAILER.sub("",title)):] if TRAILER.search(title) else ""
    return bool(VARIANT.search(extra) or VARIANT.search(album or ""))

def artist_ok(names, artist):
    if not artist:
        return True
    return any(similar(n,artist) or norm(artist) in norm(n) or (norm(n) and norm(n) in norm(artist)) for n in names)

def plain(title):
    return norm(TRAILER.sub("",title) if TRAILER.search(title) else title)

def matches(found_title, found_artists, song, artist):
    """Title and artist must both be similar, and the pair must not rely on loose CJK matching alone."""
    if not same_title(found_title,song) or not artist_ok(found_artists,artist):
        return False
    a, b = plain(found_title), plain(song)
    if a==b or norm(found_title)==norm(song) or not artist or any(norm(n)==norm(artist) or norm(artist) in norm(n) for n in found_artists):
        return True
    names = [norm(n) for n in found_artists if len(norm(n))==len(norm(artist))] or [""]
    shared = sum(x==y for x,y in zip(a,b)) + max(sum(x==y for x,y in zip(n,norm(artist))) for n in names)
    return shared >= .2*(len(b)+len(norm(artist)))

def tidy_album(name):
    """QQ appends Chinese translations to Korean/Japanese titles: 정규 2집 (正规2辑)."""
    name = (name or "").replace("`","'").strip()
    if re.search("[\uac00-\ud7af\u3040-\u30ff]", TRAILER.sub("",name)):
        while TRAILER.search(name) and re.search("[\u4e00-\u9fff]", TRAILER.search(name).group()):
            name = TRAILER.sub("",name).strip()
    return name

def qq_pick(song, artist, hint):
    picks = []
    for hit in qq_search(f"{song} {artist}".strip()):
        album = hit.get("album") or {}
        singers = [s.get("name","") for s in hit.get("singer",[])]
        if not matches(hit.get("title",""),singers,song,artist) or not album.get("mid"):
            continue
        if variant(hit.get("title",""),album.get("title","")) and not (hint and norm(hint) in norm(album.get("title",""))):
            continue
        picks.append(hit)
    if hint:
        picks.sort(key=lambda h: norm(hint) not in norm((h.get("album") or {}).get("title","")))
    if not picks:
        return None
    hit, album = picks[0], picks[0]["album"]
    return {"album":tidy_album(album.get("title")) or UNKNOWN["album"], "release_date":hit.get("time_public") or UNKNOWN["release_date"],
            "source":"QQ 音乐搜索", "source_url":f"https://y.qq.com/n/ryqq/songDetail/{hit['mid']}", "qq_mid":hit["mid"],
            "album_mid":album["mid"], "singers":" / ".join(singers_of(hit)), "found_as":hit.get("title","")}

def singers_of(hit):
    return [s["name"] for s in hit.get("singer",[]) if s.get("name")]

def apple_pick(song, artist, hint):
    """Public iTunes catalogue. The China store is often empty, so Taiwan and others follow."""
    stores = ("KR","JP","TW","HK","US") if re.search("[\uac00-\ud7af\u3040-\u30ff]",song) else ("CN","TW","HK","US","JP","KR")
    for store in stores:
        query = urlencode({"term":f"{song} {artist}".strip(),"country":store,"entity":"song","limit":25})
        results = json.loads(fetch("https://itunes.apple.com/search?"+query,"apple")[1]).get("results",[])
        picks = [h for h in results if matches(h.get("trackName",""),[h.get("artistName","")],song,artist)
                 and h.get("artworkUrl100") and (not variant(h.get("trackName",""),h.get("collectionName",""))
                 or (hint and norm(hint) in norm(h.get("collectionName",""))))]
        if hint:
            picks.sort(key=lambda h: norm(hint) not in norm(h.get("collectionName","")))
        if picks:
            hit = picks[0]
            return {"album":hit.get("collectionName") or UNKNOWN["album"], "release_date":(hit.get("releaseDate") or "")[:10] or UNKNOWN["release_date"],
                    "source":f"iTunes {store}", "source_url":hit.get("trackViewUrl",""), "artwork_url":hit["artworkUrl100"],
                    "singers":hit.get("artistName",""), "found_as":hit.get("trackName","")}
    return None

def find_song(song, artist="", hint=""):
    """Find the studio recording: QQ Music first, then the public iTunes catalogue.

    Live, DJ, karaoke and other variants are skipped unless the album hint asks for them.
    The title and artist stay as the user wrote them; album, date and cover come from the hit."""
    errors, hit = [], None
    for pick in (qq_pick, apple_pick):
        try:
            hit = pick(song, artist, hint)
        except Exception as exc:
            errors.append(str(exc))
        if hit:
            break
    if not hit:
        raise ValueError(f"没有找到《{song}》{' - '+artist if artist else ''} 的录音室版本"+(f"（{'；'.join(errors)}）" if errors else ""))
    singers = hit.pop("singers")
    return hit | {"song_title":song, "artist":artist or singers or UNKNOWN["artist"],
                  "found_as":f"{singers} - {hit['found_as']}", "status":"linked"}

def import_songlist(root, entries):
    """Search and download covers for list entries that have no cover yet. Returns issues."""
    path = root/"缓存"/"song_metadata.json"
    meta = read_json(path,{})
    issues, keys = [], []
    for song, artist, hint in entries:
        try:
            key = safe_stem(song)
        except ValueError as exc:
            issues.append(f"{song}：{exc}")
            continue
        keys.append(key)
        have = [p for p in (root/"封面").iterdir() if p.is_file() and p.stem.casefold()==key.casefold() and p.suffix.lower() in FORMATS]
        row = meta.get(key,{})
        if have and row.get("status") not in (None,"pending","missing","error","ambiguous"):
            continue
        try:
            found = find_song(song, artist, hint)
            for field in ("artist","album","release_date","song_title"):
                if row.get("status")=="manual" and row.get(field):
                    found.pop(field,None)
            row.update(found)
            meta[key] = row
            row["comment_filename"] = key+".txt"
            try:
                row["cover_filename"] = download_cover(root,key,row)
            except ValueError:
                # QQ sometimes serves a placeholder; take the cover from iTunes instead.
                apple = apple_pick(song, artist, hint)
                if not apple or row.get("artwork_url"):
                    raise
                row["artwork_url"] = apple["artwork_url"]
                row["cover_filename"] = download_cover(root,key,row)
        except Exception as exc:
            issues.append(f"《{song}》自动查找失败：{exc}。可在歌单行末加「| 专辑关键词」，或改用 QQ 音乐歌曲链接")
        write_json(path,meta)
    return keys, issues
