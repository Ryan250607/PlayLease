"""Local contract drafts, handwritten strokes and frozen PDF records."""
from datetime import datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import math
import uuid

from pypdf import PdfReader, PdfWriter
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent / "contracts"
TEMPLATE = ROOT / "template.pdf"
CONSENT = "我已阅读本次完整合同及填写内容，确认双方信息、设备配件、租期、费用及约定无误，同意在现场以手写签名签署本合同。"
pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
FONT = "STSong-Light"


def initialize(db):
    db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, version INTEGER NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS contracts (
        id TEXT PRIMARY KEY, lease_id INTEGER NOT NULL REFERENCES leases(id),
        lease_version INTEGER NOT NULL, snapshot TEXT NOT NULL, fields TEXT NOT NULL,
        created_at TEXT NOT NULL, signed_at TEXT, template_hash TEXT NOT NULL,
        draft_hash TEXT NOT NULL, pdf BLOB NOT NULL, pdf_hash TEXT NOT NULL,
        signatures TEXT, consent TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS contracts_lease ON contracts(lease_id, created_at)")


def lessor_settings(db):
    row=db.execute("SELECT value,version FROM settings WHERE key='lessor'").fetchone()
    return {"profile":json.loads(row["value"]) if row else {"lessor":"","lessor_phone":"","lessor_id":""},"version":row["version"] if row else 0}


def save_lessor(db,data):
    current=lessor_settings(db)
    if type(data.get("version")) is not int or data["version"] != current["version"]:
        raise ValueError("甲方资料已更新，请重新打开设置。")
    profile={}
    for key,limit in (("lessor",40),("lessor_phone",32),("lessor_id",32)):
        value=data.get(key)
        if not isinstance(value,str) or not value.strip() or len(value.strip())>limit or any(ord(c)<32 for c in value):
            raise ValueError("请完整填写甲方姓名、电话和身份证，检查文字长度。")
        profile[key]=value.strip()
    db.execute("INSERT INTO settings(key,value,version) VALUES('lessor',?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,version=excluded.version",(json.dumps(profile,ensure_ascii=False),current["version"]+1))
    return {"version":current["version"]+1}


def terms(fields):
    sections = json.loads((ROOT / "terms.json").read_text())
    for section in sections:
        section["text"] = section["text"].replace("____小时", str(fields["renew_hours"]) + "小时").replace("____元/天", fields["late_daily"] + "元/天")
    return sections


def validate_fields(data, rental):
    source = data.get("fields")
    if not isinstance(source, dict):
        raise ValueError("请填写合同信息。")
    fields = {}
    required = {"lessor", "lessor_phone", "tenant", "tenant_phone", "serial"}
    limits = {"lessor":40,"lessor_phone":32,"lessor_id":32,"tenant":40,"tenant_phone":32,"tenant_id":32,"serial":80,"address":150,"extras":100,"notes":200}
    for key, limit in limits.items():
        value = source.get(key, "")
        if not isinstance(value, str) or len(value.strip()) > limit or any(ord(c) < 32 and not (c == "\n" and key in {"extras","notes","address"}) for c in value):
            raise ValueError("合同文字过长或包含无效字符。")
        fields[key] = value.strip()
        if key in required and not fields[key]:
            raise ValueError("请填写双方姓名、联系电话及主机序列号。")
    for key, high in (("pads",2),("power",1),("hdmi",1),("usb",1),("renew_hours",168)):
        value = source.get(key)
        if isinstance(value, bool) or not isinstance(value, (str,int)) or not str(value).isdigit() or not 0 <= int(value) <= high:
            raise ValueError("请检查配件数量和提前续租小时数。")
        fields[key] = int(value)
        if (key == "pads" and fields[key] not in (1,2)) or (key in {"power","hdmi","usb"} and fields[key] != 1):
            raise ValueError("手柄仅可选 1 或 2 个，电源线、HDMI 线和 USB 线固定各 1 根。")
    if fields["pads"] != json.loads(rental["snapshot"])["pads"]:
        raise ValueError("合同手柄数量须与租单的设备配置一致。")
    for key in ("fee","deposit","late_daily"):
        try:
            value = Decimal(str(source.get(key, "0" if key == "deposit" else "")))
            if not value.is_finite() or not 0 <= value <= 99999999 or value != value.quantize(Decimal(".01")):
                raise ValueError()
            fields[key] = format(value, ".2f")
        except (ValueError, InvalidOperation):
            raise ValueError("请填写有效金额，最多保留两位小数。")
    if fields["deposit"] != "0.00":
        raise ValueError("当前采用免押金合同，押金应为 0 元。")
    for key in ("start_at","due_at"):
        try:
            value = source.get(key, "")
            # The source contract specifies whole hours; do not silently discard minutes.
            if not isinstance(value,str) or len(value) != 13:
                raise ValueError()
            fields[key] = datetime.strptime(value, "%Y-%m-%dT%H").strftime("%Y-%m-%dT%H")
        except (TypeError, ValueError):
            raise ValueError("请选择起租、归还日期和小时。")
    start, end = (datetime.fromisoformat(fields[k]) for k in ("start_at","due_at"))
    if end <= start:
        raise ValueError("归还时间须晚于起租时间。")
    fields["days"] = format(Decimal(str((end-start).total_seconds())) / Decimal(86400), ".4f").rstrip("0").rstrip(".")
    fields["device_name"] = json.loads(rental["snapshot"])["name"]
    fields["consoles"] = 1
    return fields


def validate_signature(value):
    if not isinstance(value,list) or not 1 <= len(value) <= 100:
        raise ValueError("请双方分别完成手写签名。")
    total = 0
    distance = 0
    for stroke in value:
        if not isinstance(stroke,list) or not 1 <= len(stroke) <= 2500:
            raise ValueError("签名笔画无效。")
        total += len(stroke)
        if total > 2500:
            raise ValueError("签名笔画过多，请清除后重新签字。")
        for point in stroke:
            if not isinstance(point,list) or len(point) != 2 or any(type(n) not in (int,float) or not math.isfinite(n) or not 0 <= n <= 1 for n in point):
                raise ValueError("签名坐标无效。")
        distance += sum(math.dist(a,b) for a,b in zip(stroke,stroke[1:]))
    if total < 5 or distance < .1:
        raise ValueError("签名内容过少，请完整手写姓名。")
    return value


def overlay_text(c, x, top, width, text, size=9, height=12):
    """Replace only the source's blank field, using top-origin PDF coordinates."""
    text = str(text or "未填写")
    c.setFillColorRGB(1,1,1)
    c.rect(x,842.04-top-height,width,height,stroke=0,fill=1)
    c.setFillColorRGB(0,0,0)
    size = min(size, width / max(pdfmetrics.stringWidth(text,FONT,1),1))
    c.setFont(FONT,size)
    c.drawString(x+1,842.04-top-height+3,text)


def strokes_on_pdf(c, strokes, x, y, width=95, height=30):
    c.setStrokeColorRGB(.06,.12,.22)
    c.setLineWidth(1.3)
    c.setLineCap(1)
    c.setLineJoin(1)
    for stroke in strokes:
        p = c.beginPath()
        p.moveTo(x+stroke[0][0]*width, y+(1-stroke[0][1])*height)
        for px,py in stroke[1:]:
            p.lineTo(x+px*width,y+(1-py)*height)
        c.drawPath(p)


def render_draft(fields, contract_id):
    writer = PdfWriter(clone_from=TEMPLATE)
    for page_no, page in enumerate(writer.pages):
        buffer = BytesIO()
        c = canvas.Canvas(buffer,pagesize=(595.44,842.04))
        if page_no == 0:
            for prefix,top in (("lessor",95),("tenant",120)):
                overlay_text(c,136,top,74,fields[prefix])
                overlay_text(c,265,top,73,fields[prefix+"_phone"])
                overlay_text(c,400,top+2,107,fields[prefix+"_id"] or "未填写",8)
            for x,top,width,key in ((317,220,21,"consoles"),(306,238,21,"pads"),(204,256,21,"power"),(204,274,21,"hdmi"),(204,292,21,"usb"),(156,306,94,"serial")):
                overlay_text(c,x,top,width,fields[key])
            for top,key,label in ((364,"start_at","租赁开始时间"),(376,"due_at","约定归还时间")):
                dt = datetime.fromisoformat(fields[key])
                overlay_text(c,92.5,top,215,f"{label}：{dt:%Y年%m月%d日%H时}。",10)
            overlay_text(c,145,389,38,fields["days"])
            overlay_text(c,192,401,44,fields["fee"])
            overlay_text(c,181.5,413,44,fields["deposit"])
        else:
            overlay_text(c,238.4,67,21,fields["renew_hours"])
            overlay_text(c,260.7,79.3,21.6,fields["late_daily"],9)
        if page_no == 1:
            c.setFont(FONT,10)
            c.drawString(69,266,"补充信息（与本协议一并确认）")
            y=248
            for line in supplemental_lines(fields):
                c.setFont(FONT,9.5)
                c.drawString(69,y,line)
                y-=13
        c.setFont(FONT,7)
        c.drawString(69,18,"合同编号："+contract_id)
        c.save()
        page.merge_page(PdfReader(buffer).pages[0])
    result = BytesIO()
    writer.write(result)
    return result.getvalue()


def supplemental_lines(fields):
    lines=[]
    for key,label in (("address","回收地址"),("extras","其他配件 / 交付情况"),("notes","双方补充约定")):
        value=fields[key] or "无"
        # Wrap by glyph width, including Chinese; never shrink or truncate text.
        for paragraph in (label+"："+value).split("\n"):
            current=""
            for char in paragraph:
                if current and pdfmetrics.stringWidth(current+char,FONT,9.5)>455:
                    lines.append(current);current=""
                current+=char
            lines.append(current)
    if len(lines)>12:
        raise ValueError("补充信息过长，无法在两页合同中清晰显示，请精简回收地址、配件情况或补充约定。")
    return lines


def render_record(draft_pdf, fields, record, signatures=None, signed_at=None):
    """The reviewed two pages are frozen; finalization adds only ink and time."""
    writer = PdfWriter(clone_from=BytesIO(draft_pdf))
    if signed_at:
        b=BytesIO(); c=canvas.Canvas(b,pagesize=(595.44,842.04))
        for name,x in (("lessor",188),("tenant",418)):
            strokes_on_pdf(c,signatures[name],x,318)
        dt=datetime.fromisoformat(signed_at)
        overlay_text(c,100,546,118,f"{dt:%Y年%m月%d日}",11,14)
        c.setFont(FONT,8)
        c.drawString(69,62,f"现场签署时间（北京时间）：{dt:%Y-%m-%d %H:%M:%S}")
        c.save(); writer.pages[1].merge_page(PdfReader(b).pages[0])
    writer.add_metadata({"/Title":"PS5 游戏主机租赁协议", "/Subject":record["id"]})
    output=BytesIO(); writer.write(output); return output.getvalue()


def create_draft(db,data,now):
    lease_id=data.get("id")
    if type(lease_id) is not int:
        raise ValueError("租单编号无效。")
    rental=db.execute("SELECT * FROM leases WHERE id=?",(lease_id,)).fetchone()
    if not rental or rental["version"] != data.get("version") or rental["status"] not in ("pending","active"):
        raise ValueError("租单已更新、已归还或已取消，请刷新后重试。")
    settings=lessor_settings(db)
    if not all(settings["profile"].values()):
        raise ValueError("请先在甲方设置中保存姓名、电话和身份证。")
    source=data.get("fields")
    if not isinstance(source,dict):
        raise ValueError("请填写合同信息。")
    fields=validate_fields({"fields":{**source,**settings["profile"]}},rental)
    supplemental_lines(fields)
    identifier=uuid.uuid4().hex
    body=render_draft(fields,identifier)
    record={"id":identifier,"lease_id":lease_id,"template_hash":sha256(TEMPLATE.read_bytes()).hexdigest(),"draft_hash":sha256(body).hexdigest(),"consent":CONSENT}
    pdf=render_record(body,fields,record)
    # Keep reviewed body separately inside snapshot; finalization never re-reads a changed template.
    import base64
    snapshot={"rental":dict(rental),"body":base64.b64encode(body).decode(),"terms":terms(fields),"format_version":2,"lessor_version":settings["version"]}
    db.execute("INSERT INTO contracts(id,lease_id,lease_version,snapshot,fields,created_at,template_hash,draft_hash,pdf,pdf_hash,consent) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
               (identifier,lease_id,rental["version"],json.dumps(snapshot,ensure_ascii=False),json.dumps(fields,ensure_ascii=False),now,record["template_hash"],record["draft_hash"],pdf,sha256(pdf).hexdigest(),CONSENT))
    return {"id":identifier}


def sign(db,data,now):
    row=db.execute("SELECT * FROM contracts WHERE id=?",(data.get("contract_id"),)).fetchone()
    if not row:
        raise ValueError("合同不存在，请重新填写。")
    # A retry cannot replace an already signed record.
    if row["signed_at"]:
        raise ValueError("合同已签署，请查看已保存的合同。")
    rental=db.execute("SELECT * FROM leases WHERE id=?",(row["lease_id"],)).fetchone()
    if rental["version"] != row["lease_version"] or rental["status"] not in ("pending","active"):
        raise ValueError("租单已更新或已归还 / 取消，请重新核对合同内容再签字。")
    if data.get("consent") is not True or data.get("pdf_hash") != row["pdf_hash"]:
        raise ValueError("请阅读并确认当前合同全部内容。")
    signatures={k:validate_signature(data.get(k)) for k in ("lessor","tenant")}
    import base64
    snapshot=json.loads(row["snapshot"])
    if snapshot.get("format_version") != 2:
        raise ValueError("合同格式已更新，请重新生成两页合同并核对后签字。")
    if snapshot["lessor_version"] != lessor_settings(db)["version"]:
        raise ValueError("甲方资料已更新，请重新生成合同并核对后签字。")
    body=base64.b64decode(snapshot["body"])
    pdf=render_record(body,json.loads(row["fields"]),row,signatures,now)
    db.execute("UPDATE contracts SET signed_at=?,pdf=?,pdf_hash=?,signatures=? WHERE id=? AND signed_at IS NULL",(now,pdf,sha256(pdf).hexdigest(),json.dumps(signatures),row["id"]))
    # Invalidate other pending drafts for this revision of the lease.
    db.execute("UPDATE leases SET payment_claimed_at=NULL,version=version+1 WHERE id=?",(row["lease_id"],))
    return {"id":row["id"],"signed_at":now}


def detail(row):
    fields=json.loads(row["fields"])
    return {"id":row["id"],"lease_id":row["lease_id"],"lease_version":row["lease_version"],"fields":fields,"created_at":row["created_at"],"signed_at":row["signed_at"],"pdf_hash":row["pdf_hash"],"consent":row["consent"],"terms":json.loads(row["snapshot"])["terms"],"signatures":json.loads(row["signatures"]) if row["signed_at"] else None,"format_version":json.loads(row["snapshot"]).get("format_version",1)}


def body_pdf(row):
    """Export a clearly labelled body copy without changing the signed original."""
    writer=PdfWriter()
    for page in PdfReader(BytesIO(row["pdf"])).pages[:2]:
        writer.add_page(page)
    writer.add_metadata({"/Title":"PS5 租赁合同 - 两页正文副本", "/Subject":row["id"]+" / 原始签署版另存"})
    output=BytesIO();writer.write(output);return output.getvalue()
