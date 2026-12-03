"""HTTP integration checks, using an isolated SQLite database and ephemeral port."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter
import server
import access


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original_db=server.DB
        cls.http=ThreadingHTTPServer(("127.0.0.1",0),server.Handler)
        cls.thread=Thread(target=cls.http.serve_forever,daemon=True);cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.http.server_close();cls.thread.join()
        server.DB=cls.original_db

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        server.DB=Path(self.temp.name)/"rentals.sqlite3"
        server.initialize()
        access.setup(Path(self.temp.name))
        password=(Path(self.temp.name)/"owner-password.txt").read_text().strip()
        self.cookie=self.request("/api/login",{"password":password})[2]["Set-Cookie"].split(";")[0]
        self.today=server.today().isoformat()
        self.lessor={"lessor":"李四","lessor_phone":"13900139000","lessor_id":"310101199001011234","version":0}

    def tearDown(self):
        self.temp.cleanup()

    def request(self,path,data=None,*,raw=None,headers=None):
        body=json.dumps(data,ensure_ascii=False).encode() if data is not None else raw
        default={"Content-Type":"application/json"} if body is not None else {}
        default["Cookie"]=getattr(self,"cookie","")
        with closing(HTTPConnection("127.0.0.1",self.http.server_port,timeout=10)) as conn:
            conn.request("POST" if body is not None else "GET",path,body,{**default,**(headers or {})})
            res=conn.getresponse();content=res.read()
            result=json.loads(content) if res.getheader("Content-Type","").startswith("application/json") else content
            return res.status,result,dict(res.getheaders())

    def post(self,path,data,code=200):
        status,result,_=self.request(path,data)
        self.assertEqual(status,code,result)
        return result

    def state(self):
        status,result,_=self.request("/api/state");self.assertEqual(status,200);return result

    def device(self,name="TEST-01"):
        self.post("/api/device",dict(name=name,storage="1TB",pads=2,serial="CFI-TEST",extras="配件完好"))
        return next(d for d in self.state()["devices"] if d["name"]==name)

    def rental(self,device,pending=False):
        self.post("/api/lease",dict(device=device["id"],customer="张三",contact="13800138000",address="测试地址",start=self.today,due=(server.today()+timedelta(days=30)).isoformat(),lead=3,fee="300",notes="交付完好"))
        rental=self.state()["leases"][0]
        if not pending:
            with server.database(True) as db:db.execute("UPDATE leases SET status='active' WHERE id=?",(rental["id"],))
        return self.state()["leases"][0]

    def draft(self,rental):
        fields=dict(tenant="张三",tenant_phone="13800138000",tenant_id="310101199001011233",serial="CFI-TEST",pads=2,power=1,hdmi=1,usb=1,fee="300",deposit="0",late_daily="20",renew_hours=24,start_at=self.today+"T12",due_at=rental["due"]+"T12",notes="双方现场确认",address="测试地址",extras="配件完好")
        created=self.post("/api/contracts/draft",dict(id=rental["id"],version=rental["version"],fields=fields))
        return self.request("/api/contracts/"+created["id"])[1]

    def test_trusted_phone_requires_pin_after_handoff(self):
        self.post("/api/settings/lessor",self.lessor)
        draft=self.draft(self.rental(self.device(),pending=True))
        password=(Path(self.temp.name)/"owner-password.txt").read_text().strip()
        result=self.request("/api/login",{"password":password,"new_pin":"012345"})
        self.assertEqual(result[0],200)
        device=result[2]["Set-Cookie"].split(";")[0]
        self.assertTrue(device.startswith("aurel_device="))
        self.post("/api/handoff",{"id":draft["id"]})
        headers={"Cookie":device}
        self.assertTrue(self.request("/api/login-options",headers=headers)[1]["trusted"])
        self.assertEqual(self.request("/api/backup",headers=headers)[0],401)
        self.assertEqual(self.request("/api/unlock",{"pin":"012345"},headers={"Cookie":""})[0],400)
        ok=self.request("/api/unlock",{"pin":"012345"},headers=headers)
        self.assertEqual(ok[0],200)
        owner=ok[2]["Set-Cookie"].split(";")[0]
        self.assertEqual(self.request("/api/state",headers={"Cookie":owner})[0],200)
        for _ in range(5):
            self.assertEqual(self.request("/api/unlock",{"pin":"111111"},headers=headers)[0],400)
        self.assertFalse(self.request("/api/login-options",headers=headers)[1]["trusted"])
        self.assertEqual(self.request("/api/unlock",{"pin":"012345"},headers=headers)[0],400)

    def test_guest_handoff_is_bound_to_one_contract(self):
        self.post("/api/settings/lessor",self.lessor)
        first=self.draft(self.rental(self.device(),pending=True))
        second=self.draft(self.rental(self.device("TEST-02"),pending=True))
        token=self.post("/api/handoff",{"id":first["id"]})["link"].split("#")[1]
        guest={"X-Contract-Link":token}
        self.assertEqual(self.request("/api/guest",headers=guest)[1]["contract"]["id"],first["id"])
        for path in ("/api/state","/api/backup","/api/contracts/"+second["id"],"/api/settings/lessor"):
            self.assertEqual(self.request(path,headers=guest)[0],401)
        self.assertEqual(self.request("/api/guest",headers={"X-Contract-Link":second["id"]+token[32:]})[0],403)
        self.assertEqual(self.request("/api/lease/cancel",{},headers=guest)[0],401)
        signature=[[[.1,.7],[.2,.2],[.3,.7],[.5,.3],[.6,.6],[.8,.5]]]
        self.assertEqual(self.request("/api/guest/sign",dict(contract_id=second["id"],pdf_hash=first["pdf_hash"],lessor=signature,tenant=signature,consent=True),headers=guest)[0],200)
        self.assertTrue(self.request("/api/guest",headers=guest)[1]["contract"]["signed_at"])
        with server.database() as db:
            self.assertIsNone(db.execute("SELECT signed_at FROM contracts WHERE id=?",(second["id"],)).fetchone()[0])

    def test_full_rental_contract_renewal_return_delete_and_backup(self):
        self.post("/api/settings/lessor",self.lessor)
        device=self.device();rental=self.rental(device);draft=self.draft(rental)
        signature=[[[.1,.7],[.2,.2],[.3,.7],[.5,.3],[.6,.6],[.8,.5]]]
        self.post("/api/contracts/sign",dict(contract_id=draft["id"],pdf_hash=draft["pdf_hash"],lessor=signature,tenant=signature,consent=True))
        path="/api/contracts/"+draft["id"]
        signed=self.request(path)[1];pdf=self.request(path+"/pdf")[1]
        self.assertEqual(len(PdfReader(BytesIO(pdf)).pages),2)
        self.assertEqual(sha256(pdf).hexdigest(),signed["pdf_hash"])
        rental=self.state()["leases"][0]
        due=(server.today()+timedelta(days=60)).isoformat()
        self.post("/api/renew",dict(id=rental["id"],version=rental["version"],due=due,extra="100"))
        rental=self.state()["leases"][0];self.assertEqual(rental["fee"],40000)
        self.post("/api/return",dict(id=rental["id"],version=rental["version"],returned=self.today,return_note="设备及配件齐全"))
        self.post("/api/device/delete",dict(id=device["id"],version=device["version"]))
        state=self.state();self.assertEqual(state["devices"],[]);self.assertEqual(state["leases"][0]["fee"],40000)
        self.assertEqual(self.request(path+"/pdf")[1],pdf)
        backup_path=Path(self.temp.name)/"backup.sqlite3";backup_path.write_bytes(self.request("/api/backup")[1])
        with sqlite3.connect(backup_path) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertEqual(db.execute("SELECT pdf FROM contracts").fetchone()[0],pdf)
            self.assertIn("李四",db.execute("SELECT value FROM settings WHERE key='lessor'").fetchone()[0])
            self.assertEqual(db.execute("SELECT deleted_at IS NOT NULL FROM devices").fetchone()[0],1)

    def test_delete_empty_device_readd_and_reject_stale_browser(self):
        first=self.device()
        self.post("/api/device/delete",dict(id=first["id"],version=first["version"]))
        second=self.device();self.assertGreater(second["id"],first["id"])
        self.post("/api/device/delete",dict(id=first["id"],version=first["version"]),400)
        self.assertEqual(len(self.state()["devices"]),1)

    def test_cannot_delete_busy_or_rent_deleted_historical_device(self):
        device=self.device();rental=self.rental(device)
        self.post("/api/device/delete",dict(id=device["id"],version=device["version"]),400)
        self.post("/api/return",dict(id=rental["id"],version=rental["version"],returned=self.today,return_note=""))
        self.post("/api/device/delete",dict(id=device["id"],version=device["version"]))
        self.post("/api/lease",dict(device=device["id"],customer="新客户",address="测试",start=self.today,lead=3),400)
        self.assertEqual(len(self.state()["leases"]),1)

    def test_duplicate_devices_double_rental_and_stale_edits(self):
        device=self.device();self.post("/api/device",dict(name=device["name"],storage="1TB",pads=1),409)
        self.post("/api/device",{**device,"pads":1})
        self.post("/api/device",{**device,"pads":2},400)
        rental=self.rental(device)
        self.post("/api/lease",dict(device=device["id"],customer="其他人",address="测试",start=self.today,lead=3),400)
        self.post("/api/renew",dict(id=rental["id"],version=rental["version"],due=rental["due"],extra="0"),400)
        self.assertEqual(rental["snapshot"]["pads"],1)

    def test_invalid_fields_dates_money_and_counts(self):
        for pads in (0,3,-1,"1.5",True):
            self.post("/api/device",dict(name="TEST",storage="1TB",pads=pads),400)
        device=self.device()
        base=dict(device=device["id"],customer="张三",address="测试",start=self.today,lead=3,fee="300")
        for change in ({"customer":" "},{"address":""},{"fee":"NaN"},{"fee":"-1"},{"fee":"1.001"},{"lead":31},{"start":"2026-99-01"},{"start":(server.today()+timedelta(days=1)).isoformat()},{"due":"2020-01-01"}):
            self.post("/api/lease",{**base,**change},400)

    def test_profile_validation_concurrency_and_required_configuration(self):
        self.assertEqual(self.request("/api/settings/lessor")[1]["version"],0)
        rental=self.rental(self.device())
        self.post("/api/contracts/draft",dict(id=rental["id"],version=rental["version"],fields={}),400)
        self.post("/api/settings/lessor",{**self.lessor,"lessor_id":""},400)
        self.post("/api/settings/lessor",self.lessor)
        self.post("/api/settings/lessor",self.lessor,400)
        self.assertEqual(self.request("/api/settings/lessor")[1]["profile"]["lessor"],"李四")

    def test_reminders_include_due_today_and_exclude_returns(self):
        device=self.device();rental=self.rental(device)
        with server.database(True) as db:
            db.execute("UPDATE leases SET due=? WHERE id=?",(self.today,rental["id"]))
        result=self.request("/api/reminders")[1];self.assertEqual(result["items"][0]["days"],0)
        self.post("/api/return",dict(id=rental["id"],version=rental["version"],returned=self.today,return_note=""))
        self.assertEqual(self.request("/api/reminders")[1]["items"],[])

    def test_two_simultaneous_rentals_only_one_succeeds(self):
        device=self.device()
        data=dict(device=device["id"],customer="客户",address="测试",start=self.today,lead=3)
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses=list(pool.map(lambda _:self.request("/api/lease",data)[0],range(2)))
        self.assertEqual(sorted(statuses),[200,400]);self.assertEqual(len(self.state()["leases"]),1)

    def test_routes_bad_json_request_sizes_and_origin_protection(self):
        for path in ("/","/sign","/style.css","/icon.svg","/apple-touch-icon.png","/mobile","/health","/api/contract-template.pdf"):
            self.assertEqual(self.request(path)[0],200,path)
        self.assertEqual(self.request("/missing")[0],404)
        self.assertEqual(self.request("/api/contracts/"+"0"*32)[0],404)
        self.assertEqual(self.request("/api/device",raw=b"{")[0],400)
        self.assertEqual(self.request("/api/device",raw=b"[]")[0],400)
        self.assertEqual(self.request("/api/device",raw=b"{}",headers={"Content-Type":"text/plain"})[0],415)
        self.assertEqual(self.request("/api/device",raw=b"x"*60001)[0],400)
        self.assertEqual(self.request("/api/device",{},headers={"Origin":"https://other.example"})[0],403)
        self.assertEqual(self.request("/api/state",headers={"Host":"other.example"})[0],403)

    def test_initialize_is_idempotent_and_preserves_existing_data(self):
        device=self.device();self.rental(device);self.post("/api/settings/lessor",self.lessor)
        server.initialize();server.initialize()
        self.assertEqual(len(self.state()["devices"]),1)
        self.assertEqual(len(self.state()["leases"]),1)
        self.assertEqual(self.request("/api/settings/lessor")[1]["version"],1)

    def test_original_database_schema_migrates_without_losing_history(self):
        # Simulate the pre-feature database, with no deleted_at / settings / contracts.
        server.DB.unlink()
        with sqlite3.connect(server.DB) as db:
            db.executescript("""CREATE TABLE devices(id INTEGER PRIMARY KEY,name TEXT COLLATE NOCASE UNIQUE NOT NULL,model TEXT NOT NULL,drive TEXT NOT NULL,storage TEXT NOT NULL,pads INTEGER NOT NULL,serial TEXT NOT NULL,extras TEXT NOT NULL,version INTEGER DEFAULT 1 NOT NULL);
            INSERT INTO devices(id,name,model,drive,storage,pads,serial,extras) VALUES(42,'EXISTING','PS5 Slim','光驱版','1TB',2,'OLD-SERIAL','原有配件');""")
        server.initialize()
        existing=self.state()["devices"][0]
        self.assertEqual(existing["serial"],"OLD-SERIAL")
        self.assertEqual(existing["version"],1)
        new=self.device();self.assertGreater(new["id"],42)

    def test_default_month_length_and_leap_year_dates(self):
        for today,expected,name in ((date(2026,1,31),"2026-02-28","JAN"),(date(2024,1,31),"2024-02-29","LEAP")):
            with patch.object(server,"today",return_value=today):
                device=self.device(name)
                self.post("/api/lease",dict(device=device["id"],customer="客户",address="测试",start=today.isoformat(),lead=3))
                rental=next(r for r in self.state()["leases"] if r["device"]==device["id"])
                self.assertEqual(rental["due"],expected)

    def test_legacy_signed_original_preserved_while_exporting_two_page_body(self):
        self.post("/api/settings/lessor",self.lessor)
        rental=self.rental(self.device());draft=self.draft(rental)
        writer=PdfWriter(clone_from=BytesIO(self.request("/api/contracts/"+draft["id"]+"/pdf")[1]))
        writer.add_blank_page(width=595.44,height=842.04)
        out=BytesIO();writer.write(out);original=out.getvalue()
        with server.database(True) as db:
            row=db.execute("SELECT snapshot FROM contracts WHERE id=?",(draft["id"],)).fetchone()
            snapshot=json.loads(row["snapshot"]);snapshot.pop("format_version")
            db.execute("UPDATE contracts SET snapshot=?,signed_at=?,pdf=?,pdf_hash=?,signatures=? WHERE id=?",(json.dumps(snapshot),"2026-12-02T12:00:00+08:00",original,sha256(original).hexdigest(),'{}',draft["id"]))
        path="/api/contracts/"+draft["id"]
        body=self.request(path+"/body")[1]
        self.assertEqual(len(PdfReader(BytesIO(body)).pages),2)
        self.assertEqual(self.request(path+"/pdf")[1],original)
        self.assertEqual(len(PdfReader(BytesIO(original)).pages),3)

    def test_mobile_access_requires_owner_and_same_origin(self):
        from email.message import Message
        from socketserver import ThreadingUnixStreamServer
        with ThreadingUnixStreamServer(str(Path(self.temp.name)/"mobile.sock"),server.Handler) as unix:
            handler=server.Handler.__new__(server.Handler);handler.server=unix;handler.command="POST"
            handler.headers=Message();handler.headers["Host"]="desk.example.ts.net";handler.headers["Origin"]="http://desk.example.ts.net";handler.headers["Tailscale-User-Login"]="owner@example.test"
            status={"BackendState":"Running","Self":{"DNSName":"desk.example.ts.net.","UserID":1},"User":{"1":{"LoginName":"owner@example.test"}}}
            with patch.object(server,"mobile_status",return_value=status):
                self.assertTrue(handler.allowed_request())
                handler.headers.replace_header("Tailscale-User-Login","other@example.test");self.assertFalse(handler.allowed_request())
                handler.headers.replace_header("Tailscale-User-Login","owner@example.test")
                handler.headers.replace_header("Origin","http://other.example");self.assertFalse(handler.allowed_request())

    def test_wifi_ipv4_access_can_read_and_write_with_same_origin(self):
        for ip in ("10.27.10.20","172.16.0.10","192.168.1.20"):
            self.assertEqual(self.request("/health",headers={"Host":ip+":5185"})[0],200)
        headers={"Host":"192.168.1.20:5185","Origin":"http://192.168.1.20:5185"}
        self.assertEqual(self.request("/api/device",dict(name="LAN-DEVICE",storage="1TB",pads=1),headers=headers)[0],200)
        self.assertEqual(len(self.state()["devices"]),1)
        for host in ("8.8.8.8:5185","10.27.10.20.example.test:5185","10.0.0.1@other.example","10.0.0.1:bad"):
            self.assertEqual(self.request("/health",headers={"Host":host})[0],403)
        self.assertEqual(self.request("/api/device",{},headers={**headers,"Origin":"http://other.example"})[0],403)
        self.assertEqual(self.request("/api/device",{},headers={**headers,"Origin":"http://192.168.1.20:9999"})[0],403)

    def test_startup_ipv4_address_is_validated_before_display(self):
        for ip,expected in (("10.27.10.20","http://10.27.10.20:5185/"),("",""),("172.99.1.1",""),("not-an-address","")):
            with patch.dict(server.os.environ,{"PLAYLEASE_LAN_IP":ip}):
                self.assertEqual(self.state()["lan_url"],expected)

    def sign_pending(self,rental):
        draft=self.draft(rental)
        signature=[[[.1,.7],[.2,.2],[.3,.7],[.5,.3],[.6,.6],[.8,.5]]]
        self.post("/api/contracts/sign",dict(contract_id=draft["id"],pdf_hash=draft["pdf_hash"],lessor=signature,tenant=signature,consent=True))
        return draft,self.state()["leases"][0]

    def test_pending_reserves_device_without_being_active_or_alerting(self):
        device=self.device();rental=self.rental(device,pending=True)
        self.assertEqual(rental["status"],"pending")
        self.assertFalse(rental["alert"])
        self.assertFalse(rental["ready_to_deliver"])
        self.post("/api/device/delete",dict(id=device["id"],version=device["version"]),400)
        self.post("/api/lease",dict(device=device["id"],customer="其他客户",address="测试",start=self.today,lead=3),400)
        self.post("/api/renew",dict(id=rental["id"],version=rental["version"],due="2099-01-01",extra="1"),400)
        self.post("/api/return",dict(id=rental["id"],version=rental["version"],returned=self.today),400)

    def test_pending_requires_signed_contract_and_payment_confirmation_to_deliver(self):
        self.post("/api/settings/lessor",self.lessor)
        rental=self.rental(self.device(),pending=True)
        payload=dict(id=rental["id"],version=rental["version"],payment_confirmed=True)
        self.post("/api/lease/deliver",payload,400)
        draft,rental=self.sign_pending(rental)
        self.assertEqual(rental["status"],"pending")
        self.assertTrue(rental["ready_to_deliver"])
        self.post("/api/lease/deliver",dict(id=rental["id"],version=rental["version"],payment_confirmed=False),400)
        self.post("/api/lease/deliver",dict(id=rental["id"],version=rental["version"],payment_confirmed=True))
        delivered=self.state()["leases"][0]
        self.assertEqual(delivered["status"],"active")
        self.assertIsNotNone(delivered["delivered_at"])
        self.post("/api/lease/cancel",dict(id=delivered["id"],version=delivered["version"]),400)

    def test_cancel_pending_releases_device_and_blocks_old_draft_signing(self):
        self.post("/api/settings/lessor",self.lessor)
        device=self.device();rental=self.rental(device,pending=True);draft=self.draft(rental)
        self.assertEqual(self.state()["leases"][0]["contract_draft"]["id"],draft["id"])
        self.post("/api/lease/cancel",dict(id=rental["id"],version=rental["version"],cancel_note="客户临时取消"))
        canceled=self.state()["leases"][0]
        self.assertEqual(canceled["status"],"canceled")
        self.assertIsNone(canceled["contract_draft"])
        self.assertIsNone(canceled["returned"])
        self.post("/api/contracts/sign",dict(contract_id=draft["id"],pdf_hash=draft["pdf_hash"],consent=True,lessor=[],tenant=[]),400)
        new=self.rental(device,pending=True)
        self.assertNotEqual(new["id"],rental["id"])

    def test_editing_signed_pending_order_requires_new_signature_before_delivery(self):
        self.post("/api/settings/lessor",self.lessor)
        rental=self.rental(self.device(),pending=True)
        draft,rental=self.sign_pending(rental)
        original=self.request("/api/contracts/"+draft["id"]+"/pdf")[1]
        self.post("/api/lease",{**rental,"fee":"350"})
        updated=self.state()["leases"][0]
        self.assertFalse(updated["ready_to_deliver"])
        self.post("/api/lease/deliver",dict(id=updated["id"],version=updated["version"],payment_confirmed=True),400)
        self.assertEqual(self.request("/api/contracts/"+draft["id"]+"/pdf")[1],original)

    def test_cancel_after_signature_keeps_contract_and_can_rent_device_again(self):
        self.post("/api/settings/lessor",self.lessor)
        device=self.device();draft,rental=self.sign_pending(self.rental(device,pending=True))
        pdf=self.request("/api/contracts/"+draft["id"]+"/pdf")[1]
        self.post("/api/lease/cancel",dict(id=rental["id"],version=rental["version"]))
        self.assertEqual(self.request("/api/contracts/"+draft["id"]+"/pdf")[1],pdf)
        new=self.rental(device,pending=True)
        self.assertEqual(new["status"],"pending")

    def test_free_deposit_and_device_pad_count_are_contract_rules(self):
        self.post("/api/settings/lessor",self.lessor)
        rental=self.rental(self.device(),pending=True);draft=self.draft(rental)
        self.assertEqual(draft["fields"]["deposit"],"0.00")
        self.assertEqual(draft["fields"]["pads"],rental["snapshot"]["pads"])
        for change in ({"deposit":"100"},{"pads":1}):
            self.post("/api/contracts/draft",dict(id=rental["id"],version=rental["version"],fields={**draft["fields"],**change}),400)

    def test_network_retry_reuses_same_registration_even_if_device_selection_changes(self):
        first=self.device("RETRY-1");second=self.device("RETRY-2")
        data=dict(device=first["id"],customer="客户",address="测试",start=self.today,lead=3,client_request_id="a"*32)
        created=self.post("/api/lease",data)
        replay=self.post("/api/lease",{**data,"device":second["id"]})
        self.assertTrue(replay["replayed"])
        self.assertEqual(created["id"],replay["id"])
        self.assertEqual(len(self.state()["leases"]),1)
        self.assertEqual(self.state()["leases"][0]["device"],first["id"])

    def test_concurrent_identical_registration_requests_create_one_order(self):
        device=self.device()
        data=dict(device=device["id"],customer="客户",address="测试",start=self.today,lead=3,client_request_id="b"*32)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.request("/api/lease",data),range(2)))
        self.assertEqual([r[0] for r in results],[200,200])
        self.assertEqual(results[0][1]["id"],results[1][1]["id"])
        self.assertEqual(len(self.state()["leases"]),1)

    def test_existing_active_and_returned_states_survive_status_migration(self):
        first=self.rental(self.device("OLD-ACTIVE"))
        second=self.rental(self.device("OLD-RETURNED"))
        self.post("/api/return",dict(id=second["id"],version=second["version"],returned=self.today))
        with sqlite3.connect(server.DB) as db:
            db.execute("DROP INDEX one_active")
            db.execute("ALTER TABLE leases DROP COLUMN status")
            db.execute("CREATE UNIQUE INDEX one_active ON leases(device) WHERE returned IS NULL")
        server.initialize()
        rows={r["id"]:r for r in self.state()["leases"]}
        self.assertEqual(rows[first["id"]]["status"],"active")
        self.assertEqual(rows[second["id"]]["status"],"returned")
        self.assertEqual(rows[first["id"]]["fee"],30000)


if __name__=="__main__":
    unittest.main()
