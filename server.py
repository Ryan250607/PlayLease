from calendar import monthrange
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from html import escape
from threading import Thread
from socketserver import ThreadingUnixStreamServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import json
import os
import re
import sqlite3
import sys
import tempfile
import secrets
import contract_service
import payments
import access
from ipaddress import IPv4Address, IPv4Network

BASE = Path(__file__).resolve().parent
DB = Path(os.environ.get("RENTAL_DB", "/data/rentals.sqlite3"))
CST = timezone(timedelta(hours=8))
MOBILE = Path("/run/rental-mobile")
MOBILE_SOCKET = Path("/run/rental-proxy/desk.sock")
LAN_NETWORKS = tuple(IPv4Network(value) for value in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))

def private_ipv4(value):
    try:
        ip=IPv4Address(value)
        return any(ip in network for network in LAN_NETWORKS)
    except (ValueError,TypeError):
        return False

def lan_url():
    ip=os.environ.get("PLAYLEASE_LAN_IP","")
    return f"http://{ip}:5185/" if private_ipv4(ip) else ""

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
        return {"url":"http://"+domain+"/"}
    else:
        auth = status.get("AuthURL") or ""
        if not auth:
            try:
                match = re.search(r"https://login\.tailscale\.com/a/[A-Za-z0-9_-]+", (MOBILE / "login").read_text())
                auth = match.group() if match else ""
            except OSError:
                pass
        return {"auth_url":auth if re.fullmatch(r"https://login\.tailscale\.com/a/[A-Za-z0-9_-]+",auth) else None}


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
        # executescript commits its incoming transaction; keep column/index migrations atomic.
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        if "address" not in {row["name"] for row in db.execute("PRAGMA table_info(leases)")}:
            db.execute("ALTER TABLE leases ADD COLUMN address TEXT NOT NULL DEFAULT ''")
        if "status" not in {row["name"] for row in db.execute("PRAGMA table_info(leases)")}:
            db.execute("ALTER TABLE leases ADD COLUMN status TEXT NOT NULL DEFAULT 'active'")
            db.execute("UPDATE leases SET status='returned' WHERE returned IS NOT NULL")
            db.execute("DROP INDEX IF EXISTS one_active")
            db.execute("CREATE UNIQUE INDEX one_active ON leases(device) WHERE status IN ('pending','active')")
        for column in ("canceled_at","cancel_note","delivered_at","client_request_id","payment_claimed_at"):
            if column not in {row["name"] for row in db.execute("PRAGMA table_info(leases)")}:
                db.execute(f"ALTER TABLE leases ADD COLUMN {column} TEXT")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS lease_request_id ON leases(client_request_id) WHERE client_request_id IS NOT NULL")
        if "deleted_at" not in {row["name"] for row in db.execute("PRAGMA table_info(devices)")}:
            db.execute("ALTER TABLE devices ADD COLUMN deleted_at TEXT")
        # Keep issued IDs after deletion so a stale browser cannot target a newly added device.
        db.execute("CREATE TABLE IF NOT EXISTS device_ids (id INTEGER PRIMARY KEY AUTOINCREMENT)")
        db.execute("INSERT OR IGNORE INTO device_ids(id) SELECT MAX(id) FROM devices HAVING COUNT(*) > 0")
        contract_service.initialize(db)
        payments.initialize(db)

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
    if row and row["deleted_at"]:
        raise ValueError("该设备已删除，请刷新设备列表。")
    storage = string(data, "storage", True).replace(" ", "").upper()
    if storage == "800GB":
        storage = "800G"
    if storage not in ("1TB", "800G"):
        if not row or data["storage"] != row["storage"]:
            raise ValueError("存储容量请选择 1TB 或 800G。")
        storage = row["storage"]
    values = (string(data,"name",True), row["model"] if row else "PS5 Slim",
              row["drive"] if row else "光驱版", storage,
              number(data,"pads",1,2), string(data,"serial"), string(data,"extras"))
    if row:
        db.execute("UPDATE devices SET name=?,model=?,drive=?,storage=?,pads=?,serial=?,extras=?,version=version+1 WHERE id=?", (*values,row["id"]))
    else:
        identifier=db.execute("INSERT INTO device_ids DEFAULT VALUES").lastrowid
        db.execute("INSERT INTO devices(id,name,model,drive,storage,pads,serial,extras) VALUES(?,?,?,?,?,?,?,?)", (identifier,*values))

def delete_device(db, data):
    row = existing(db,"devices",data)
    if row["deleted_at"]:
        raise ValueError("该设备已删除，请刷新设备列表。")
    if db.execute("SELECT 1 FROM leases WHERE device=? AND status IN ('pending','active')",(row["id"],)).fetchone():
        raise ValueError("该设备正在出租或待交付，请先归还或取消交付再删除。")
    # Preserve the referenced device for historical leases and signed contracts.
    if db.execute("SELECT 1 FROM leases WHERE device=?",(row["id"],)).fetchone():
        db.execute("UPDATE devices SET deleted_at=?,version=version+1 WHERE id=?",(datetime.now(CST).isoformat(timespec="seconds"),row["id"]))
    else:
        db.execute("DELETE FROM devices WHERE id=?",(row["id"],))

def check_start(db, device, start):
    latest = db.execute("SELECT MAX(returned) FROM leases WHERE device=?", (device,)).fetchone()[0]
    if latest and start < latest:
        raise ValueError("起租日早于该设备上一笔归还日。")
    if start > today().isoformat():
        raise ValueError("请在交付主机后登记，起租日不能晚于今天。")

def save_lease(db, data):
    request_id=data.get("client_request_id") if not data.get("id") else None
    if request_id is not None:
        if not isinstance(request_id,str) or not re.fullmatch(r"[a-f0-9]{32}",request_id):
            raise ValueError("登记请求编号无效，请重新打开表单。")
        saved=db.execute("SELECT id FROM leases WHERE client_request_id=?",(request_id,)).fetchone()
        if saved:
            return {"id":saved["id"],"replayed":True}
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
        if row["status"] not in ("pending","active"):
            raise ValueError("这笔租单已归还或已取消。")
        check_start(db,row["device"],start)
        db.execute("UPDATE leases SET customer=?,contact=?,address=?,start=?,due=?,lead=?,fee=?,notes=?,payment_claimed_at=NULL,version=version+1 WHERE id=?", (*values,row["id"]))
    else:
        device_id = number(data,"device",1,2**31)
        device = db.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
        if not device or device["deleted_at"] or db.execute("SELECT 1 FROM leases WHERE device=? AND status IN ('pending','active')",(device_id,)).fetchone():
            raise ValueError("该设备当前不可出租。")
        check_start(db,device_id,start)
        identifier=db.execute("INSERT INTO leases(device,snapshot,customer,contact,address,start,due,lead,fee,notes,deposit,status,client_request_id) VALUES(?,?,?,?,?,?,?,?,?,?,0,'pending',?)",
                   (device_id,json.dumps(dict(device),ensure_ascii=False),*values,request_id)).lastrowid
    return {"id":row["id"] if data.get("id") else identifier}

def cancel_delivery(db,data):
    row=existing(db,"leases",data)
    if row["status"] != "pending":
        raise ValueError("仅可取消待签约 / 待交付的租单。")
    db.execute("UPDATE leases SET status='canceled',canceled_at=?,cancel_note=?,version=version+1 WHERE id=?",
               (datetime.now(CST).isoformat(timespec="seconds"),string(data,"cancel_note"),row["id"]))

def confirm_delivery(db,data):
    row=existing(db,"leases",data)
    if row["status"] != "pending":
        raise ValueError("这笔租单已交付或已取消，请刷新后重试。")
    if data.get("payment_confirmed") is not True:
        raise ValueError("请先确认已通过实体收款码等线下方式收到租金。")
    signed=db.execute("SELECT fields FROM contracts WHERE lease_id=? AND lease_version=? AND signed_at IS NOT NULL",(row["id"],row["version"]-1)).fetchone()
    if not signed:
        raise ValueError("请先完成当前租单内容的双方签署，再确认交付。")
    if money(json.loads(signed["fields"]),"fee")!=row["fee"]:
        raise ValueError("合同租金与订单金额不一致，请核对并重新签约后再交付。")
    db.execute("UPDATE leases SET status='active',delivered_at=?,version=version+1 WHERE id=?",
               (datetime.now(CST).isoformat(timespec="seconds"),row["id"]))

def renew_lease(db, data):
    row = existing(db, "leases", data)
    due = day(data, "due")
    if row["status"] != "active" or due <= row["due"]:
        raise ValueError("仅可续租进行中的租单，新到期日须晚于原到期日。")
    fee = row["fee"] + money(data, "extra")
    if fee > 9999999900:
        raise ValueError("续租后的总租金超出上限。")
    db.execute("UPDATE leases SET due=?,fee=?,version=version+1 WHERE id=?", (due,fee,row["id"]))

def finish_lease(db, data):
    row = existing(db,"leases",data)
    returned = day(data,"returned")
    if row["status"] != "active" or not row["start"] <= returned <= today().isoformat():
        raise ValueError("请检查归还状态和日期，归还日须介于起租日和今天之间。")
    db.execute("UPDATE leases SET status='returned',returned=?,return_note=?,version=version+1 WHERE id=?",(returned,string(data,"return_note"),row["id"]))

def state(db):
    leases = [dict(row) for row in db.execute("SELECT * FROM leases ORDER BY (returned IS NOT NULL), due, id DESC")]
    now = today()
    for row in leases:
        row["snapshot"] = json.loads(row["snapshot"])
        row["days"] = (date.fromisoformat(row["due"]) - now).days
        row["alert"] = row["status"] == "active" and row["days"] <= row["lead"]
        row["contracts"] = [dict(c) for c in db.execute("SELECT id, created_at, signed_at, pdf_hash, lease_version, json_extract(snapshot,'$.format_version') AS format_version FROM contracts WHERE lease_id=? AND signed_at IS NOT NULL ORDER BY signed_at DESC, id DESC", (row["id"],))]
        row["ready_to_deliver"] = row["status"] == "pending" and bool(db.execute("SELECT 1 FROM contracts WHERE lease_id=? AND lease_version=? AND signed_at IS NOT NULL",(row["id"],row["version"]-1)).fetchone())
        draft=db.execute("SELECT id,created_at FROM contracts WHERE lease_id=? AND lease_version=? AND signed_at IS NULL AND json_extract(snapshot,'$.lessor_version')=? ORDER BY rowid DESC LIMIT 1",(row["id"],row["version"],contract_service.lessor_settings(db)["version"])).fetchone()
        row["contract_draft"]=dict(draft) if draft and row["status"] in ("pending","active") else None
    return {"today":now.isoformat(),"devices":[dict(r) for r in db.execute("SELECT * FROM devices WHERE deleted_at IS NULL ORDER BY name")],"leases":leases,"lan_url":lan_url()}

class Handler(BaseHTTPRequestHandler):
    def reply(self, code, payload, kind="application/json; charset=utf-8", attachment=None):
        body = payload if isinstance(payload,bytes) else json.dumps(payload,ensure_ascii=False).encode()
        style_policy = "style-src 'self'"
        if kind.startswith("text/html") and b'<div id="__next">' in body:
            nonce = secrets.token_urlsafe(24)
            body = body.replace(b"<head>", f'<head><meta name="style-nonce" content="{nonce}">'.encode(), 1)
            style_policy += f" 'nonce-{nonce}'"
        self.send_response(code)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy",f"default-src 'self'; {style_policy}; img-src 'self' data: blob:; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
        self.send_header("Referrer-Policy","no-referrer")
        if getattr(self,"owner_cookie",None):
            self.send_header("Set-Cookie",self.owner_cookie)
        if getattr(self,"device_cookie",None):
            self.send_header("Set-Cookie",self.device_cookie)
        if attachment:
            self.send_header("Content-Disposition",f'attachment; filename="{attachment}"')
        self.end_headers()
        self.wfile.write(body)

    def allowed_request(self):
        authority=self.headers.get("Host","")
        try:
            parsed=urlsplit("//"+authority)
            host=parsed.hostname or ""
            port=parsed.port
            if parsed.username or parsed.password or parsed.netloc != authority or parsed.path or parsed.query or parsed.fragment:
                return False
        except ValueError:
            return False
        origin = self.headers.get("Origin") if self.command == "POST" else None
        if not isinstance(self.server, ThreadingUnixStreamServer):
            return (host in {"localhost","127.0.0.1"} or private_ipv4(host)) and (not origin or origin == "http://" + authority)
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

    def is_owner(self):
        return access.owner(self)

    def do_GET(self):
        if not self.allowed_request():
            return self.reply(403,{"error":"请在本机或同一 Wi-Fi 的局域网地址访问，或通过绑定账号的 Tailscale 连接。"})
        path = urlsplit(self.path).path
        try:
            if path=="/api/login-options":
                return self.reply(200,{"trusted":access.trusted(access.session(self,"aurel_device"))})
            if path in ("/sign","/sign/"):
                return self.reply(200,(BASE/"web/sign.html").read_bytes(),"text/html; charset=utf-8")
            if path.startswith("/_next/static/"):
                import mimetypes
                root=(BASE/"web/_next/static").resolve()
                asset=(root/path.removeprefix("/_next/static/")).resolve()
                if not asset.is_relative_to(root) or not asset.is_file():
                    return self.reply(404,{"error":"资源不存在"})
                return self.reply(200,asset.read_bytes(),mimetypes.guess_type(asset.name)[0] or "application/octet-stream")
            if path in ("/api/guest","/api/guest/image"):
                try:
                    identifier=access.contract(self.headers.get("X-Contract-Link",""))
                except ValueError as exc:
                    return self.reply(403,{"error":str(exc)})
                with database() as db:
                    row=db.execute("SELECT * FROM contracts WHERE id=?",(identifier,)).fetchone()
                    if not row:return self.reply(404,{"error":"合同不存在"})
                    payment=payments.payment_status(db,identifier) if row["signed_at"] else None
                    code=payment and payment.get("display_code")
                    if path.endswith("/image"):
                        if not code:return self.reply(404,{"error":"未配置收款图"})
                        image=db.execute("SELECT image,mime FROM payment_codes WHERE channel=?",(code["channel"],)).fetchone()
                        return self.reply(200,image["image"],image["mime"])
                    return self.reply(200,{"contract":contract_service.detail(row),"payment":payment and {"can_pay":payment["can_pay"],"amount":payment["amount"],"status":payment["status"],"image":bool(code)}})
            if (path.startswith("/api/") or path=="/mobile") and not self.is_owner():
                return self.reply(401,{"error":"请先登录管理端"})
            if path == "/api/settings/payment-codes":
                with database() as db:
                    return self.reply(200,payments.settings(db))
            code_match=re.fullmatch(r"/api/payment-codes/(wechat|alipay)",path)
            if code_match:
                with database() as db:
                    code=db.execute("SELECT image,mime,image_hash FROM payment_codes WHERE channel=?",(code_match[1],)).fetchone()
                if not code or not code["image"]:
                    return self.reply(404,{"error":"尚未配置该收款码。"})
                requested=parse_qs(urlsplit(self.path).query).get("v",[None])[0]
                if requested and requested!=code["image_hash"]:
                    return self.reply(409,{"error":"收款码已更新，请刷新付款页。"})
                return self.reply(200,code["image"],code["mime"])
            payment_match=re.fullmatch(r"/api/contracts/([a-f0-9]{32})/payment",path)
            if payment_match:
                with database() as db:
                    try:status=payments.payment_status(db,payment_match[1])
                    except ValueError as exc:return self.reply(400,{"error":str(exc)})
                return self.reply(200,status)
            if path == "/api/settings/lessor":
                with database() as db:
                    return self.reply(200,contract_service.lessor_settings(db))
            match = re.fullmatch(r"/api/contracts/([a-f0-9]{32})(/(?:pdf|body))?", path)
            if match:
                with database() as db:
                    row = db.execute("SELECT * FROM contracts WHERE id=?", (match[1],)).fetchone()
                if not row:
                    return self.reply(404,{"error":"合同不存在。"})
                if match[2] == "/body":
                    return self.reply(200,contract_service.body_pdf(row),"application/pdf",f"PS5-contract-{row['id']}-body.pdf")
                if match[2]:
                    return self.reply(200,row["pdf"],"application/pdf",f"PS5-contract-{row['id']}.pdf")
                return self.reply(200,contract_service.detail(row))
            if path == "/api/contract-template.pdf":
                return self.reply(200,contract_service.TEMPLATE.read_bytes(),"application/pdf","PS5-contract-template.pdf")
            if path == "/mobile" and not isinstance(self.server, ThreadingUnixStreamServer):
                return self.reply(200,(BASE/"web/mobile.html").read_bytes(),"text/html; charset=utf-8")
            if path == "/api/mobile-setup" and not isinstance(self.server, ThreadingUnixStreamServer):
                return self.reply(200,mobile_setup())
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
            static = {"/":("index.html","text/html; charset=utf-8"),"/style.css":("style.css","text/css; charset=utf-8"),"/icon.svg":("icon.svg","image/svg+xml")}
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
            return self.reply(403,{"error":"请从 Aurel 页面提交。"})
        public=self.path in ("/api/login","/api/unlock","/api/guest/sign")
        if not public and not self.is_owner():
            return self.reply(401,{"error":"请先登录管理端"})
        action = {"/api/device":save_device,"/api/device/delete":delete_device,"/api/lease":save_lease,"/api/renew":renew_lease,"/api/return":finish_lease,
                  "/api/lease/cancel":cancel_delivery,"/api/lease/deliver":confirm_delivery,
                  "/api/settings/lessor":contract_service.save_lessor,
                  "/api/settings/payment-code":lambda db,data:payments.save_code(db,data,datetime.now(CST).isoformat(timespec="seconds")),
                  "/api/payment/claim":lambda db,data:payments.claim_paid(db,data,datetime.now(CST).isoformat(timespec="seconds")),
                  "/api/contracts/draft":lambda db,data:contract_service.create_draft(db,data,datetime.now(CST).isoformat(timespec="seconds")),
                  "/api/contracts/sign":lambda db,data:contract_service.sign(db,data,datetime.now(CST).isoformat(timespec="seconds"))}.get(self.path)
        if not action and not public and self.path not in ("/api/handoff","/api/logout"):
            return self.reply(404,{"error":"未知操作。"})
        if self.headers.get_content_type() != "application/json":
            return self.reply(415,{"error":"需要 JSON 数据。"})
        try:
            size = int(self.headers.get("Content-Length",0))
            limit=6*1024*1024 if self.path == "/api/settings/payment-code" else 200000 if self.path in ("/api/contracts/sign","/api/guest/sign") else 60000
            if not 0 < size <= limit:
                raise ValueError("提交内容过长或为空。")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data,dict):
                raise ValueError("数据格式有误。")
            device=access.session(self,"aurel_device")
            if self.path in ("/api/login","/api/unlock"):
                if self.path=="/api/unlock":
                    token=access.unlock(device,data.get("pin"))
                else:
                    token=access.login(data.get("password"))
                    if "new_pin" in data:
                        device=access.enroll(device,data["new_pin"])
                        self.device_cookie=f"aurel_device={device}; Path=/; HttpOnly; SameSite=Strict; Max-Age={access.TRUST_SECONDS}"
                self.owner_cookie="aurel_owner="+token+"; Path=/; HttpOnly; SameSite=Strict; Max-Age=43200"
                return self.reply(200,{"ok":True})
            if self.path in ("/api/logout","/api/handoff"):
                result={}
                if self.path=="/api/handoff":
                    with database() as db:
                        row=db.execute("SELECT id FROM contracts WHERE id=?",(data.get("id"),)).fetchone()
                        if not row:raise ValueError("合同不存在")
                    result["link"]="/sign#"+access.link(row["id"])
                if self.path=="/api/logout":
                    access.forget(device)
                    self.device_cookie="aurel_device=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"
                access.logout(self)
                self.owner_cookie="aurel_owner=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"
                return self.reply(200,result)
            if self.path=="/api/guest/sign":
                data["contract_id"]=access.contract(self.headers.get("X-Contract-Link",""))
                action=lambda db,values:contract_service.sign(db,values,datetime.now(CST).isoformat(timespec="seconds"))
            with database(True) as db:
                result = action(db,data)
            self.reply(200,{"ok":True,**(result or {})})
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
    access.setup(DB.parent)
    MOBILE_SOCKET.parent.mkdir(parents=True,exist_ok=True)
    MOBILE_SOCKET.unlink(missing_ok=True)
    mobile_server = ThreadingUnixStreamServer(str(MOBILE_SOCKET),Handler)
    Thread(target=mobile_server.serve_forever, daemon=True).start()
    print("电脑访问：http://127.0.0.1:5185/",flush=True)
    print("同 Wi-Fi 手机访问："+lan_url() if lan_url() else "使用 ./start.sh 启动，可自动识别并显示电脑的 Wi-Fi IPv4 地址。",flush=True)
    ThreadingHTTPServer(("0.0.0.0",8080),Handler).serve_forever()
