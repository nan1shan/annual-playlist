"""Loopback-only editor. Draft previews never write project files."""
import hashlib
import html
import io
import json
import secrets
import socket
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Timer
from urllib.parse import urlsplit
class Server(ThreadingHTTPServer):
    # Without this, Windows lets a second editor bind the same port and requests
    # land on whichever editor answers first, which then rejects the other's key.
    allow_reuse_address=False
    def server_bind(self):
        if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()

def open_server(port,handler):
    """Bind the requested port, or the next free one when another editor already holds it."""
    for candidate in range(port,port+20):
        try:
            return Server(("127.0.0.1",candidate),handler)
        except OSError:
            continue
    return Server(("127.0.0.1",0),handler)

from library import BASE,COLORS,POSTER_TEXTS,POSTER_CHOICES,POSTER_COLORS,COMMENT_DRAFTS,check_comment,write_comment,FIELDS,POSTER_FIELDS,UNKNOWN,check_config,comment,covers,files,project_lock,save
from poster import colour_order,compose,export_poster
from music import import_links
from playlist import export_all,export_one,make_grids,style
from render import card,grid

def revision(root):
    h=hashlib.sha256()
    for p in (root/"配置"/"layout.json",root/"缓存"/"song_metadata.json"):
        h.update(p.read_bytes())
    return h.hexdigest()

def serve(root,port,no_browser,initial_issues,offline):
    token=secrets.token_hex(24)
    mutex=Lock()
    class Handler(BaseHTTPRequestHandler):
        def reply(self,data,mime="application/json; charset=utf-8",code=200):
            if isinstance(data,(dict,list)):
                data=json.dumps(data,ensure_ascii=False)
            if isinstance(data,str):
                data=data.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type",mime)
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Length",str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def local(self):
            return self.headers.get("Host")==f"127.0.0.1:{self.server.server_port}"

        def do_GET(self):
            if not self.local():
                return self.reply("仅限本机","text/plain",403)
            path=urlsplit(self.path).path
            if path in ("/","/editor.css","/editor.js"):
                filename={"/":"editor.html","/editor.css":"editor.css","/editor.js":"editor.js"}[path]
                data=(BASE/"web"/filename).read_text(encoding="utf-8").replace("{{TOKEN}}",token)
                return self.reply(data,{"editor.html":"text/html","editor.css":"text/css","editor.js":"text/javascript"}[filename]+"; charset=utf-8")
            if path=="/guide":
                guide=html.escape((BASE/"README.md").read_text(encoding="utf-8"))
                return self.reply('<meta charset=utf-8><meta name=viewport content="width=device-width"><title>使用指南</title><link rel=stylesheet href=/editor.css><main class=guide><a href="/">返回编辑器</a><pre>'+guide+'</pre></main>',"text/html; charset=utf-8")
            return self.reply("无此页面","text/plain",404)

        def do_POST(self):
            if not self.local() or self.headers.get("X-Editor-Key")!=token:
                return self.reply({"error":"请从本地编辑器操作"},code=403)
            try:
                size=int(self.headers.get("Content-Length",0))
                if not 0<size<=2_000_000:
                    raise ValueError("请求大小无效")
                data=json.loads(self.rfile.read(size))
                with mutex,project_lock(root):
                    drafts=data.get("comment_edits") or {}
                    if not isinstance(drafts,dict):
                        raise ValueError("评语草稿无效")
                    marker=COMMENT_DRAFTS.set({k:check_comment(v) for k,v in drafts.items()})
                    try:
                        result=self.action(self.path,data)
                    finally:
                        COMMENT_DRAFTS.reset(marker)
                if isinstance(result,bytes):
                    self.reply(result,"image/png")
                else:
                    self.reply(result)
            except (ConnectionAbortedError,ConnectionResetError,BrokenPipeError):
                pass
            except Exception as exc:
                self.reply({"error":str(exc)},code=400)

        def action(self,path,data):
            songs,conflicts=covers(root)
            cfg,meta=files(root,songs)
            if path=="/state":
                return {"keys":list(songs),"cfg":cfg,"meta":{k:meta[k] for k in songs},"fields":FIELDS,"colors":COLORS,
                        "issues":initial_issues+[f"{k} 有多张同名封面" for k in conflicts],"rev":revision(root),"offline":offline,
                        "poster_fields":POSTER_FIELDS,"poster_texts":POSTER_TEXTS,"poster_choices":POSTER_CHOICES,"poster_colors":POSTER_COLORS,"comments":{k:comment(root,k)[1] for k in songs},
                        "comment_texts":{k:comment(root,k)[0] for k in songs}}
            if data.get("rev")!=revision(root):
                raise ValueError("磁盘上的配置已更新。请先读取配置，再重新应用修改")
            if path=="/import":
                if offline:
                    raise ValueError("当前为离线模式")
                if not data.get("links","").strip():
                    raise ValueError("请先粘贴歌曲分享链接")
                issues=import_links(root,data["links"])
                songs,_=covers(root)
                cfg,meta=files(root,songs)
                save(root,cfg,meta)
                initial_issues[:]=issues
                return {"message":"\n".join(issues) or "链接导入完成。"}
            cfg=data["cfg"]
            check_config(cfg)
            for k,changes in data.get("edits",{}).items():
                if k not in songs or set(changes)-{"song_title",*UNKNOWN}:
                    raise ValueError("歌曲资料无效")
                for field,value in changes.items():
                    if not isinstance(value,str) or not value.strip() or len(value)>600:
                        raise ValueError("资料不能为空或超过 600 字")
                meta[k].update(changes,status="manual",note="")
            key=data.get("key")
            if path=="/sort-poster":
                return {"order":colour_order(songs,cfg)}
            if path=="/preview":
                if data.get("poster"):
                    im=compose(root,songs,cfg,meta,preview=True,local=data.get("local"))
                elif data.get("group") is None:
                    if key not in songs:
                        raise ValueError("请先选择歌曲")
                    im,_=card(root,key,songs[key],meta[key],style(cfg,key),540)
                else:
                    group=cfg["groups"][int(data["group"])]
                    tiles=[card(root,k,songs[k],meta[k],style(cfg,k),240)[0] if k in songs else None for k in group]
                    im=grid(tiles,240)
                buf=io.BytesIO()
                im.save(buf,"PNG")
                return buf.getvalue()
            if path not in ("/save","/single","/all","/grids","/poster"):
                raise ValueError("未知操作")
            for k in COMMENT_DRAFTS.get():
                if k not in songs:
                    raise ValueError("评语对应的歌曲不存在")
            save(root,cfg,meta)
            for k,text in COMMENT_DRAFTS.get().items():
                write_comment(root,k,text)
            if path=="/poster":
                message="已导出 "+str(export_poster(root,songs,cfg,meta))
            elif path=="/single":
                dest,notes=export_one(root,key,songs,cfg,meta)
                message="已导出 "+str(dest)+"\n"+"\n".join(notes)
            elif path=="/all":
                message=export_all(root,songs,cfg,meta,initial_issues)
            elif path=="/grids":
                notes=make_grids(root,songs,cfg,meta)
                message="\n".join(notes) if notes else "已导出两张高清九宫格。"
            else:
                message="配置和歌曲资料已保存。"
            return {"message":message,"rev":revision(root)}
    with open_server(port,Handler) as server:
        url=f"http://127.0.0.1:{server.server_port}/"
        print(f"本地编辑器 {url}   按 Ctrl+C 退出",flush=True)
        if not no_browser:
            Timer(.5,webbrowser.open,args=(url,)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
