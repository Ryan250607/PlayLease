"""Configured static collection codes; receipt is always confirmed by the owner."""
import base64
import binascii
from hashlib import sha256
from io import BytesIO
import json
import re

from PIL import Image, UnidentifiedImageError

CHANNELS=("wechat","alipay")
MAX_IMAGE_BYTES=4*1024*1024


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS payment_codes(
        channel TEXT PRIMARY KEY CHECK(channel IN ('wechat','alipay')),
        image BLOB, mime TEXT, image_hash TEXT, label TEXT NOT NULL DEFAULT '',
        version INTEGER NOT NULL, updated_at TEXT NOT NULL)""")


def settings(db):
    codes=[]
    for channel in CHANNELS:
        row=db.execute("SELECT label,version,image_hash,image IS NOT NULL AS configured FROM payment_codes WHERE channel=?",(channel,)).fetchone()
        configured=bool(row and row["configured"])
        codes.append({"channel":channel,"label":row["label"] if row else "","version":row["version"] if row else 0,
                      "configured":configured,"image_url":f"/api/payment-codes/{channel}?v={row['image_hash']}" if configured else None})
    display_code=next((code for code in codes if code["version"]),codes[0])
    return {"codes":codes,"display_code":display_code}


def decode_image(value):
    if not isinstance(value,str):
        raise ValueError("请选择收款码图片。")
    match=re.fullmatch(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)",value)
    if not match:
        raise ValueError("请上传 PNG、JPG 或 WebP 图片。")
    try:
        data=base64.b64decode(match[2],validate=True)
        if not 0<len(data)<=MAX_IMAGE_BYTES:
            raise ValueError("收款码图片不能超过 4 MB。")
        with Image.open(BytesIO(data)) as img:
            mime={"PNG":"image/png","JPEG":"image/jpeg","WEBP":"image/webp"}.get(img.format)
            if not mime or mime!="image/"+match[1] or img.width*img.height>16000000 or getattr(img,"is_animated",False):
                raise ValueError("请使用不超过 1600 万像素的静态 PNG、JPG 或 WebP 图片。")
            img.load()
    except (binascii.Error,UnidentifiedImageError,OSError,Image.DecompressionBombError) as exc:
        raise ValueError("无法读取收款码图片，请重新选择。") from exc
    return data,mime


def save_code(db,data,now):
    channel=data.get("channel")
    if channel not in CHANNELS:
        raise ValueError("请选择微信或支付宝。")
    current=db.execute("SELECT * FROM payment_codes WHERE channel=?",(channel,)).fetchone()
    version=current["version"] if current else 0
    if type(data.get("version")) is not int or data["version"]!=version:
        raise ValueError("收款码设置已更新，请重新打开设置。")
    label=data.get("label","")
    if not isinstance(label,str) or len(label.strip())>60 or any(ord(c)<32 for c in label):
        raise ValueError("收款人名称最多 60 个字，请勿换行。")
    if data.get("remove") is True:
        image=mime=digest=None;label=""
    elif data.get("image"):
        image,mime=decode_image(data["image"]);digest=sha256(image).hexdigest()
    elif current and current["image"]:
        image,mime,digest=current["image"],current["mime"],current["image_hash"]
    else:
        raise ValueError("请先选择收款码图片。")
    db.execute("INSERT INTO payment_codes(channel,image,mime,image_hash,label,version,updated_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(channel) DO UPDATE SET image=excluded.image,mime=excluded.mime,image_hash=excluded.image_hash,label=excluded.label,version=excluded.version,updated_at=excluded.updated_at",
               (channel,image,mime,digest,label.strip(),version+1,now))
    return {"version":version+1}


def payment_status(db,identifier):
    contract=db.execute("SELECT * FROM contracts WHERE id=?",(identifier,)).fetchone()
    if not contract or not contract["signed_at"]:
        raise ValueError("请先完成双方签约，再进行付款。")
    rental=db.execute("SELECT * FROM leases WHERE id=?",(contract["lease_id"],)).fetchone()
    fields=json.loads(contract["fields"])
    current=(rental["status"]=="pending" and rental["version"]==contract["lease_version"]+1)
    # The collection amount is the signed agreement; stop if the working order disagrees.
    from decimal import Decimal
    amount_matches=Decimal(fields["fee"])*100==rental["fee"]
    payable=current and amount_matches
    display=settings(db)["display_code"] if payable else None
    return {"display_code":display if display and display["configured"] else None,"contract_id":identifier,"lease_id":rental["id"],"lease_version":rental["version"],"status":rental["status"],
            "amount":fields["fee"],"can_pay":payable,"amount_matches":amount_matches,
            "claimed_at":rental["payment_claimed_at"] if payable else None,"delivered_at":rental["delivered_at"],
            "codes":[code for code in settings(db)["codes"] if code["configured"]] if payable else []}


def claim_paid(db,data,now):
    identifier=data.get("contract_id")
    if not isinstance(identifier,str) or not re.fullmatch(r"[a-f0-9]{32}",identifier):
        raise ValueError("合同编号无效。")
    status=payment_status(db,identifier)
    if not status["can_pay"]:
        raise ValueError("订单已变更或结束，请交还手机，由出租方核对。")
    db.execute("UPDATE leases SET payment_claimed_at=COALESCE(payment_claimed_at,?) WHERE id=?",(now,status["lease_id"]))
    # No lifecycle/version change: this is a customer statement, never proof of receipt.
    return {"claimed_at":db.execute("SELECT payment_claimed_at FROM leases WHERE id=?",(status["lease_id"],)).fetchone()[0]}
