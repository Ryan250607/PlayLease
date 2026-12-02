from calendar import monthrange
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from html import escape
from threading import Thread
from socketserver import ThreadingUnixStreamServer
from pathlib import Path
from urllib.parse import urlsplit
import json
import os
import re
import sqlite3
import sys
import tempfile

BASE = Path(__file__).resolve().parent
DB = Path(os.environ.get("RENTAL_DB", "/data/rentals.sqlite3"))
CST = timezone(timedelta(hours=8))
MOBILE = Path("/run/rental-mobile")
MOBILE_SOCKET = Path("/run/rental-proxy/desk.sock")

def mobile_status():
    try:
        return json.loads((MOBILE / "status.json").read_text())
    except (OSError, ValueError):
        return {}

def mobile_name(status):
    return (status.get("Self") or {}).get("DNSName", "").rstrip(".").lower()

def mobile_setup():
    status = mobile_status()
    domain = mobile_name(status)
    if status.get("BackendState") == "Running" and domain and (MOBILE / "ready").exists():
        url = escape("http://" + domain + "/", quote=True)
        instruction = f'<h2>手机访问地址</h2><p>手机连接到同一 Tailscale 账号后，在手机浏览器打开并收藏：</p><p><a href="{url}">{url}</a></p>'
    else:
        auth = status.get("AuthURL") or ""
        if not auth:
            try:
                match = re.search(r"https://login\.tailscale\.com/a/[A-Za-z0-9_-]+", (MOBILE / "login").read_text())
                auth = match.group() if match else ""
            except OSError:
                pass
        action = ""
        if re.fullmatch(r"https://login\.tailscale\.com/a/[A-Za-z0-9_-]+", auth):
            action = f'<p><a class="backup" href="{escape(auth, quote=True)}" target="_blank" rel="noreferrer">连接我的 Tailscale 账号</a></p>'
        instruction = '<h2>连接租赁管家</h2><p>请使用自己的 Tailscale 账号绑定这台电脑。完成后返回此页刷新，即可查看手机访问地址。</p>' + (action or '<p>正在连接 Tailscale，请稍后刷新。</p>')
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>手机访问 · PS5 租赁管家</title><link rel="stylesheet" href="/style.css"><main class="shell"><header class="line-head"><h1>手机访问</h1></header><section class="panel">' + instruction + '</section><section class="panel"><h2>手机端</h2><p>安装 Tailscale，登录同一账号并开启连接。使用移动数据时，电脑和 Docker 需要保持运行。</p><a href="https://tailscale.com/download" target="_blank" rel="noreferrer">下载 Tailscale</a></section><p><a href="/">返回工作台</a></p></main></html>').encode()

def today():
    return datetime.now(CST).date()

@contextmanager
def database(write=False):
    with closing(sqlite3.connect(DB, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

def initialize():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with database(True) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS devices(
          id INTEGER PRIMARY KEY, name TEXT COLLATE NOCASE UNIQUE NOT NULL, model TEXT NOT NULL,
          drive TEXT NOT NULL, storage TEXT NOT NULL, pads INTEGER NOT NULL,
          serial TEXT NOT NULL, extras TEXT NOT NULL, version INTEGER DEFAULT 1 NOT NULL);
        CREATE TABLE IF NOT EXISTS leases(
          id INTEGER PRIMARY KEY, device INTEGER NOT NULL REFERENCES devices(id),
          snapshot TEXT NOT NULL, customer TEXT NOT NULL, contact TEXT NOT NULL,
          start TEXT NOT NULL, due TEXT NOT NULL, lead INTEGER NOT NULL, fee INTEGER NOT NULL,
          deposit INTEGER NOT NULL, notes TEXT NOT NULL, returned TEXT, return_note TEXT NOT NULL DEFAULT '',
          version INTEGER DEFAULT 1 NOT NULL);
        CREATE UNIQUE INDEX IF NOT EXISTS one_active ON leases(device) WHERE returned IS NULL;
        """)
        if "address" not in {row["name"] for row in db.execute("PRAGMA table_info(leases)")}:
            db.execute("ALTER TABLE leases ADD COLUMN address TEXT NOT NULL DEFAULT ''")

def string(data, key, required=False):
    val = data.get(key, "")
    if not isinstance(val, str) or len(val) > 1500 or (required and not val.strip()):
        raise ValueError("请检查必填内容和文字长度。")
    return val.strip()

def number(data, key, low, high):
    try:
        value = int(str(data[key]))
    except (TypeError, KeyError, ValueError):
        raise ValueError("请输入有效整数。")
    if not low <= value <= high:
        raise ValueError(f"数值应在 {low} 到 {high} 之间。")
    return value

def money(data, key):
    try:
        val = Decimal(str(data.get(key) or 0))
        if not val.is_finite() or not 0 <= val <= 99999999 or val != val.quantize(Decimal(".01")):
            raise ValueError()
        return int(val * 100)
    except (InvalidOperation, ValueError):
        raise ValueError("金额须为非负数，最多保留两位小数。")

def day(data, key):
    try:
        return date.fromisoformat(string(data, key, True)).isoformat()
    except ValueError:
        raise ValueError("请填写有效日期。")

def existing(db, table, data):
    row = db.execute("SELECT * FROM " + table + " WHERE id=?", (number(data, "id", 1, 2**31),)).fetchone()
    if not row or row["version"] != data.get("version"):
        raise ValueError("记录已更新，请关闭表单并刷新后重试。")
    return row

def save_device(db, data):
    row = existing(db, "devices", data) if data.get("id") else None
    storage = string(data, "storage", True).replace(" ", "").upper()
    if storage == "800GB":
        storage = "800G"
    if storage not in ("1TB", "800G"):
        if not row or data["storage"] != row["storage"]:
            raise ValueError("存储容量请选择 1TB 或 800G。")
        storage = row["storage"]
    values = (string(data,"name",True), row["model"] if row else "PS5 Slim",
              row["drive"] if row else "光驱版", storage,
              number(data,"pads",0,24), string(data,"serial"), string(data,"extras"))
    if row:
        db.execute("UPDATE devices SET name=?,model=?,drive=?,storage=?,pads=?,serial=?,extras=?,version=version+1 WHERE id=?", (*values,row["id"]))
    else:
        db.execute("INSERT INTO devices(name,model,drive,storage,pads,serial,extras) VALUES(?,?,?,?,?,?,?)", values)

def check_start(db, device, start):
    latest = db.execute("SELECT MAX(returned) FROM leases WHERE device=?", (device,)).fetchone()[0]
    if latest and start < latest:
        raise ValueError("起租日早于该设备上一笔归还日。")
    if start > today().isoformat():
        raise ValueError("请在交付主机后登记，起租日不能晚于今天。")

def save_lease(db, data):
    start = day(data,"start")
    if data.get("id") or "due" in data:
        due = day(data,"due")
    else:
        start_date = date.fromisoformat(start)
        next_month = (start_date.replace(day=28) + timedelta(days=4)).replace(day=1)
        last_day = monthrange(next_month.year, next_month.month)[1]
        due = next_month.replace(day=min(start_date.day, last_day)).isoformat()
    if due < start:
        raise ValueError("到期日不能早于起租日。")
    address = string(data, "address")
    if not address:
        raise ValueError("请填写承租人的上门回收地址。")
    values = (string(data,"customer",True),string(data,"contact"),address,start,due,number(data,"lead",0,30),
              money(data,"fee"),string(data,"notes"))
    if data.get("id"):
        row = existing(db, "leases", data)
        if row["returned"]:
            raise ValueError("这笔租单已归还。")
        check_start(db,row["device"],start)
        db.execute("UPDATE leases SET customer=?,contact=?,address=?,start=?,due=?,lead=?,fee=?,notes=?,version=version+1 WHERE id=?", (*values,row["id"]))
    else:
        device_id = number(data,"device",1,2**31)
        device = db.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
        if not device or db.execute("SELECT 1 FROM leases WHERE device=? AND returned IS NULL",(device_id,)).fetchone():
            raise ValueError("该设备当前不可出租。")
        check_start(db,device_id,start)
        db.execute("INSERT INTO leases(device,snapshot,customer,contact,address,start,due,lead,fee,notes,deposit) VALUES(?,?,?,?,?,?,?,?,?,?,0)",
                   (device_id,json.dumps(dict(device),ensure_ascii=False),*values))

def renew_lease(db, data):
    row = existing(db, "leases", data)
    due = day(data, "due")
    if row["returned"] or due <= row["due"]:
        raise ValueError("仅可续租进行中的租单，新到期日须晚于原到期日。")
    fee = row["fee"] + money(data, "extra")
    if fee > 9999999900:
        raise ValueError("续租后的总租金超出上限。")
    db.execute("UPDATE leases SET due=?,fee=?,version=version+1 WHERE id=?", (due,fee,row["id"]))

def finish_lease(db, data):
    row = existing(db,"leases",data)
    returned = day(data,"returned")
    if row["returned"] or not row["start"] <= returned <= today().isoformat():
        raise ValueError("请检查归还状态和日期，归还日须介于起租日和今天之间。")
    db.execute("UPDATE leases SET returned=?,return_note=?,version=version+1 WHERE id=?",(returned,string(data,"return_note"),row["id"]))

def state(db):
    leases = [dict(row) for row in db.execute("SELECT * FROM leases ORDER BY (returned IS NOT NULL), due, id DESC")]
    now = today()
    for row in leases:
        row["snapshot"] = json.loads(row["snapshot"])
        row["days"] = (date.fromisoformat(row["due"]) - now).days
        row["alert"] = row["returned"] is None and row["days"] <= row["lead"]
    return {"today":now.isoformat(),"devices":[dict(r) for r in db.execute("SELECT * FROM devices ORDER BY name")],"leases":leases}

class Handler(BaseHTTPRequestHandler):
    def reply(self, code, payload, kind="application/json; charset=utf-8", attachment=None):
        body = payload if isinstance(payload,bytes) else json.dumps(payload,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
        if attachment:
            self.send_header("Content-Disposition",f'attachment; filename="{attachment}"')
        self.end_headers()
        self.wfile.write(body)

    def allowed_request(self):
        host = self.headers.get("Host","").split(":")[0].lower()
        origin = self.headers.get("Origin") if self.command == "POST" else None
        if not isinstance(self.server, ThreadingUnixStreamServer):
            return host in {"localhost","127.0.0.1"} and (not origin or origin == "http://" + self.headers.get("Host",""))
        status = mobile_status()
        profile = status.get("Self") or {}
        users = status.get("User") or {}
        owner = (users.get(str(profile.get("UserID"))) or {}).get("LoginName")
        domain = mobile_name(status)
        if not owner or not domain or status.get("BackendState") != "Running":
            return False
        # Only Serve shares the Unix socket. It replaces identity headers with the authenticated user's login.
        return (self.headers.get("Tailscale-User-Login") == owner
                and host in {domain,"127.0.0.1","localhost"}
                and (not origin or origin in {"http://" + domain, "http://" + domain + ":80"}))

    def do_GET(self):
        if not self.allowed_request():
            return self.reply(403,{"error":"请在本机访问，或通过绑定账号的 Tailscale 连接。"})
        path = urlsplit(self.path).path
        try:
            if path == "/mobile" and not isinstance(self.server, ThreadingUnixStreamServer):
                return self.reply(200,mobile_setup(),"text/html; charset=utf-8")
            if path in ("/health","/api/state","/api/reminders"):
                with database() as db:
                    if path == "/health":
                        db.execute("SELECT id FROM devices LIMIT 1")
                        result = {"status":"ok"}
                    else:
                        result = state(db)
                        if path.endswith("reminders"):
                            result = {"today": result["today"], "items":[{"id":r["id"],"device":r["snapshot"]["name"],"due":r["due"],"days":r["days"]} for r in result["leases"] if r["alert"]]}
                return self.reply(200,result)
            if path == "/api/backup":
                with tempfile.TemporaryDirectory() as folder:
                    temp = Path(folder)/"backup.sqlite3"
                    with closing(sqlite3.connect(DB)) as src, closing(sqlite3.connect(temp)) as dest:
                        src.backup(dest)
                    return self.reply(200,temp.read_bytes(),"application/octet-stream",f"ps5-rentals-{today()}.sqlite3")
            static = {"/":("index.html","text/html; charset=utf-8"),"/app.js":("app.js","text/javascript; charset=utf-8"),"/style.css":("style.css","text/css; charset=utf-8"),"/icon.svg":("icon.svg","image/svg+xml")}
            static["/apple-touch-icon.png"] = ("apple-touch-icon.png", "image/png")
            if path in static:
                name,kind = static[path]
                return self.reply(200,(BASE/"web"/name).read_bytes(),kind)
            self.reply(404,{"error":"未找到内容。"})
        except (OSError,sqlite3.Error) as exc:
            print(type(exc).__name__, file=sys.stderr)
            self.reply(500,{"error":"无法读取本机数据，请检查数据目录。"})

    def do_POST(self):
        if not self.allowed_request():
            return self.reply(403,{"error":"请从租赁管家页面提交。"})
        action = {"/api/device":save_device,"/api/lease":save_lease,"/api/renew":renew_lease,"/api/return":finish_lease}.get(self.path)
        if not action:
            return self.reply(404,{"error":"未知操作。"})
        if self.headers.get_content_type() != "application/json":
            return self.reply(415,{"error":"需要 JSON 数据。"})
        try:
            size = int(self.headers.get("Content-Length",0))
            if not 0 < size <= 60000:
                raise ValueError("提交内容过长或为空。")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data,dict):
                raise ValueError("数据格式有误。")
            with database(True) as db:
                action(db,data)
            self.reply(200,{"ok":True})
        except sqlite3.IntegrityError:
            self.reply(409,{"error":"设备编号重复，或该设备已有进行中的租单。"})
        except (ValueError,TypeError) as exc:
            self.reply(400,{"error":str(exc)})
        except sqlite3.Error:
            self.reply(500,{"error":"保存失败，请检查磁盘空间和数据目录。"})

    def log_message(self, format, *args):
        if self.path != "/health":
            super().log_message(format, *args)

    def address_string(self):
        if isinstance(self.server, ThreadingUnixStreamServer):
            return "mobile"
        return super().address_string()

if __name__ == "__main__":
    initialize()
    MOBILE_SOCKET.parent.mkdir(parents=True,exist_ok=True)
    MOBILE_SOCKET.unlink(missing_ok=True)
    mobile_server = ThreadingUnixStreamServer(str(MOBILE_SOCKET),Handler)
    Thread(target=mobile_server.serve_forever, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0",8080),Handler).serve_forever()
