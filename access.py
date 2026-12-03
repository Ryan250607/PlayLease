"""Owner sessions and expiring, single-contract handoff links."""
import hashlib
import hmac
import os
from pathlib import Path
import secrets
import sqlite3
import re
from contextlib import closing
import threading
import time
from http.cookies import SimpleCookie, CookieError

_lock = threading.Lock()
_sessions = {}
_key = None

def setup(folder):
    global _key, _device_db
    path = Path(folder) / "owner-password.txt"
    if not path.exists():
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
            out.write(secrets.token_urlsafe(18) + "\n")
    _key = path.read_bytes().strip()
    if len(_key) < 16:
        raise RuntimeError("管理员口令至少需要 16 个字符")

    _device_db = Path(folder) / "trusted-devices.sqlite3"
    with closing(sqlite3.connect(_device_db)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS devices (id TEXT PRIMARY KEY, verifier TEXT NOT NULL, expires INTEGER NOT NULL, failures INTEGER NOT NULL DEFAULT 0)")

def login(password):
    if not isinstance(password,str) or not hmac.compare_digest(password.encode(),_key):
        raise ValueError("管理口令不正确")
    return new_session()

def new_session():
    token = secrets.token_urlsafe(32)
    with _lock:
        for key in list(_sessions):
            if _sessions[key] <= time.time():
                del _sessions[key]
        _sessions[token] = time.time() + 12*3600
    return token

def session(handler,name="aurel_owner"):
    cookies = SimpleCookie()
    try:
        cookies.load(handler.headers.get("Cookie",""))
    except CookieError:
        return ""
    item = cookies.get(name)
    return item.value if item else ""

def owner(handler):
    with _lock:
        return _sessions.get(session(handler),0) > time.time()

def logout(handler):
    with _lock:
        _sessions.pop(session(handler),None)

def link(identifier):
    expiry = str(int(time.time()) + 24*3600)
    payload = identifier + "." + expiry
    digest = hmac.new(_key,b"contract:"+payload.encode(),hashlib.sha256).hexdigest()
    return payload+"."+digest

def contract(token):
    pieces = token.split(".")
    if len(pieces)!=3 or not pieces[1].isascii() or not pieces[1].isdigit() or len(pieces[1])>12:
        raise ValueError("签约链接无效")
    identifier,expiry,digest=pieces
    expected=hmac.new(_key,("contract:"+identifier+"."+expiry).encode(),hashlib.sha256).hexdigest()
    if not digest.isascii() or not hmac.compare_digest(expected,digest) or int(expiry)<time.time():
        raise ValueError("签约链接无效或已过期")
    return identifier

TRUST_SECONDS = 90 * 86400

def valid_pin(pin):
    return isinstance(pin,str) and re.fullmatch(r"[0-9]{6}",pin) is not None

def device_id(token):
    return hashlib.sha256(token.encode()).hexdigest()

def pin_verifier(token,pin):
    return hmac.new(_key,("device-pin:"+token+":"+pin).encode(),hashlib.sha256).hexdigest()

def enroll(token_to_replace,pin):
    if not valid_pin(pin):
        raise ValueError("请输入 6 位数字 PIN")
    token=secrets.token_urlsafe(32)
    with closing(sqlite3.connect(_device_db)) as db, db:
        db.execute("DELETE FROM devices WHERE id=? OR expires<=?",(device_id(token_to_replace),time.time()))
        db.execute("INSERT INTO devices (id,verifier,expires) VALUES (?,?,?)",
                   (device_id(token),pin_verifier(token,pin),int(time.time())+TRUST_SECONDS))
    return token

def trusted(token):
    if not token:return False
    with closing(sqlite3.connect(_device_db)) as db:
        return bool(db.execute("SELECT 1 FROM devices WHERE id=? AND expires>?",(device_id(token),time.time())).fetchone())

def forget(token):
    with closing(sqlite3.connect(_device_db)) as db, db:
        db.execute("DELETE FROM devices WHERE id=?",(device_id(token),))

def unlock(token,pin):
    identifier=device_id(token)
    with closing(sqlite3.connect(_device_db)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT verifier,failures FROM devices WHERE id=? AND expires>?",(identifier,time.time())).fetchone()
        if not row:raise ValueError("请使用管理口令登录")
        ok=valid_pin(pin) and hmac.compare_digest(row[0],pin_verifier(token,pin))
        if ok:
            db.execute("UPDATE devices SET failures=0 WHERE id=?",(identifier,))
        elif row[1]>=4:
            db.execute("DELETE FROM devices WHERE id=?",(identifier,))
        else:
            db.execute("UPDATE devices SET failures=failures+1 WHERE id=?",(identifier,))
    if not ok:raise ValueError("PIN 不正确" if row[1]<4 else "请使用管理口令重新启用快捷登录")
    return new_session()
