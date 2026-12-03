"""Run with python -m unittest -v test_contracts (requires requirements.txt)."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest

from pypdf import PdfReader
import contract_service as contracts
import server


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.previous_db = server.DB
        server.DB = Path(self.temp.name) / "rentals.sqlite3"
        server.initialize()
        with server.database(True) as db:
            contracts.save_lessor(db,{"lessor":"李四","lessor_phone":"13900139000","lessor_id":"310101199001011234","version":0})
            server.save_device(db,{"name":"TEST-01","storage":"1TB","pads":2,"serial":"CFI-TEST","extras":"收纳包"})
            server.save_lease(db,{"device":1,"customer":"张三","contact":"13800138000","address":"测试地址","start":server.today().isoformat(),"due":"2027-02-02","lead":3,"fee":"300","notes":"设备完好"})
        with server.database(True) as db:
            db.execute("UPDATE leases SET status='active'")
        self.now = "2026-12-02T12:00:00+08:00"
        self.fields = dict(lessor="李四",lessor_phone="13900139000",tenant="张三",tenant_phone="13800138000",serial="CFI-TEST",pads=2,power=1,hdmi=1,usb=1,fee="300",deposit="0",late_daily="20",renew_hours=24,start_at=server.today().isoformat()+"T12",due_at="2027-02-02T12",notes="现场验机，双方确认。")
        self.signature = [[[.1,.7],[.2,.2],[.3,.8],[.5,.3],[.6,.6],[.8,.5]]]

    def tearDown(self):
        server.DB = self.previous_db
        self.temp.cleanup()

    def draft(self, db, fields=None):
        created = contracts.create_draft(db,{"id":1,"version":1,"fields":fields or self.fields},self.now)
        return db.execute("SELECT * FROM contracts WHERE id=?",(created["id"],)).fetchone()

    def payload(self, row):
        return dict(contract_id=row["id"],pdf_hash=row["pdf_hash"],lessor=self.signature,tenant=self.signature,consent=True)

    def test_signed_pdf_and_backup_preserve_original_record(self):
        with server.database(True) as db:
            row = self.draft(db)
            contracts.sign(db,self.payload(row),self.now)
            signed = db.execute("SELECT * FROM contracts WHERE id=?",(row["id"],)).fetchone()
            self.assertEqual(sha256(signed["pdf"]).hexdigest(),signed["pdf_hash"])
            pdf = PdfReader(BytesIO(signed["pdf"]))
            self.assertEqual(len(pdf.pages),2)
            text = "".join(page.extract_text() for page in pdf.pages)
            for expected in ("第三条", "第十条", "现场签署时间", "0.00", "张三", "李四"):
                self.assertIn(expected,text)
            self.assertEqual(len(server.state(db)["leases"][0]["contracts"]),1)
            server.renew_lease(db,{"id":1,"version":2,"due":"2027-03-02","extra":"100"})
            unchanged=db.execute("SELECT * FROM contracts WHERE id=?",(row["id"],)).fetchone()
            self.assertEqual(unchanged["pdf"],signed["pdf"])
            self.assertEqual(json.loads(unchanged["fields"])["fee"],"300.00")
        import sqlite3
        with sqlite3.connect(server.DB) as source, sqlite3.connect(":memory:") as target:
            source.backup(target)
            self.assertEqual(target.execute("SELECT pdf_hash FROM contracts").fetchone()[0],signed["pdf_hash"])

    def test_rejects_stale_lease_and_duplicate_signatures(self):
        with server.database(True) as db:
            first=self.draft(db); second=self.draft(db)
            contracts.sign(db,self.payload(first),self.now)
            with self.assertRaisesRegex(ValueError,"已签署"):
                contracts.sign(db,self.payload(first),self.now)
            with self.assertRaisesRegex(ValueError,"已更新"):
                contracts.sign(db,self.payload(second),self.now)

    def test_requires_consent_exact_reviewed_hash_and_both_signatures(self):
        with server.database(True) as db:
            row=self.draft(db)
            for changes in ({"consent":False},{"pdf_hash":"changed"},{"tenant":[]},{"lessor":[[[.1,.1]]]}):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    contracts.sign(db,{**self.payload(row),**changes},self.now)
            self.assertIsNone(db.execute("SELECT signed_at FROM contracts").fetchone()[0])

    def test_rejects_bad_fields_and_signature_coordinates(self):
        with server.database(True) as db:
            for changes in ({"fee":"NaN"},{"deposit":"-1"},{"late_daily":"1.001"},{"due_at":self.fields["start_at"]},{"pads":-1},{"start_at":"2026-12-02T12:30"},{"serial":""}):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    self.draft(db,{**self.fields,**changes})
        for value in ([[[float("nan"),.2]]],[[[1.1,.2]]],[[[True,.2]]],[[[.1,.2]]]*101):
            with self.assertRaises(ValueError):
                contracts.validate_signature(value)

    def test_returning_lease_invalidates_pending_contract(self):
        with server.database(True) as db:
            row=self.draft(db)
            server.finish_lease(db,{"id":1,"version":1,"returned":server.today().isoformat(),"return_note":""})
            with self.assertRaisesRegex(ValueError,"已更新或已归还"):
                contracts.sign(db,self.payload(row),self.now)

    def test_two_page_contract_does_not_silently_clip_supplemental_text(self):
        with server.database(True) as db:
            row=self.draft(db,{**self.fields,"address":"详细回收地址"*20,"notes":"测试补充约定。"*20,"extras":"配件确认。"*18})
            pdf=PdfReader(BytesIO(row["pdf"]))
            self.assertEqual(len(pdf.pages),2)
            self.assertIn("补充信息",pdf.pages[1].extract_text())
            with self.assertRaises(ValueError):
                self.draft(db,{**self.fields,"notes":"测试补充约定。"*100})
            with self.assertRaisesRegex(ValueError,"补充信息过长"):
                self.draft(db,{**self.fields,"notes":"首\n"*30})

    def test_fixed_lessor_and_accessories_are_enforced_on_server(self):
        with server.database(True) as db:
            row=self.draft(db,{**self.fields,"lessor":"伪造甲方","lessor_phone":"fake"})
            fields=json.loads(row["fields"])
            self.assertEqual(fields["lessor"],"李四")
            self.assertEqual(fields["lessor_phone"],"13900139000")
            for changes in ({"pads":0},{"pads":1},{"pads":3},{"power":0},{"hdmi":2},{"usb":2}):
                with self.subTest(changes=changes),self.assertRaises(ValueError):
                    self.draft(db,{**self.fields,**changes})

    def test_profile_changes_require_new_review_but_keep_signed_history(self):
        with server.database(True) as db:
            row=self.draft(db)
            contracts.save_lessor(db,{"lessor":"新甲方","lessor_phone":"13900139001","lessor_id":"310101199001011235","version":1})
            with self.assertRaisesRegex(ValueError,"甲方资料已更新"):
                contracts.sign(db,self.payload(row),self.now)

    def test_unsigned_legacy_contract_requires_regeneration(self):
        with server.database(True) as db:
            row=self.draft(db)
            snap=json.loads(row["snapshot"]);snap.pop("format_version")
            db.execute("UPDATE contracts SET snapshot=? WHERE id=?",(json.dumps(snap),row["id"]))
            with self.assertRaisesRegex(ValueError,"格式已更新"):
                contracts.sign(db,self.payload(row),self.now)


if __name__ == "__main__":
    unittest.main()
