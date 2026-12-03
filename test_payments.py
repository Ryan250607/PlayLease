"""Collection-code and post-signing payment checks with isolated test data."""
import base64
from io import BytesIO
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from PIL import Image
import payments
import test_app


class PaymentTests(unittest.TestCase):
    setUpClass=classmethod(test_app.AppTests.setUpClass.__func__)
    tearDownClass=classmethod(test_app.AppTests.tearDownClass.__func__)
    setUp=test_app.AppTests.setUp
    tearDown=test_app.AppTests.tearDown
    request=test_app.AppTests.request
    post=test_app.AppTests.post
    state=test_app.AppTests.state
    device=test_app.AppTests.device
    rental=test_app.AppTests.rental
    draft=test_app.AppTests.draft
    sign_pending=test_app.AppTests.sign_pending

    def image(self,color="white",format="PNG"):
        output=BytesIO();Image.new("RGB",(180,180),color).save(output,format=format)
        mime={"PNG":"image/png","JPEG":"image/jpeg","GIF":"image/gif"}[format]
        raw=output.getvalue()
        return raw,"data:"+mime+";base64,"+base64.b64encode(raw).decode()

    def upload(self,channel="wechat",version=0,color="white"):
        raw,encoded=self.image(color)
        self.post("/api/settings/payment-code",dict(channel=channel,version=version,label="测试收款人",image=encoded))
        return raw

    def pending_signed(self):
        self.post("/api/settings/lessor",self.lessor)
        return self.sign_pending(self.rental(self.device(),pending=True))

    def test_upload_preview_and_database_backup_preserve_exact_image(self):
        config=self.request("/api/settings/payment-codes")[1]
        self.assertEqual([code["configured"] for code in config["codes"]],[False,False])
        raw=self.upload()
        code=self.request("/api/settings/payment-codes")[1]["codes"][0]
        self.assertTrue(code["configured"])
        self.assertEqual(code["label"],"测试收款人")
        status,image,headers=self.request(code["image_url"])
        self.assertEqual(status,200);self.assertEqual(image,raw)
        self.assertEqual(headers["Content-Type"],"image/png")
        target=Path(self.temp.name)/"backup.sqlite3";target.write_bytes(self.request("/api/backup")[1])
        with sqlite3.connect(target) as db:
            self.assertEqual(db.execute("SELECT image FROM payment_codes WHERE channel='wechat'").fetchone()[0],raw)

    def test_upload_rejects_scripts_fake_images_bad_labels_and_oversized_files(self):
        _,valid=self.image()
        for image in ("https://example.invalid/image.png","data:image/svg+xml;base64,PHN2Zz4=","data:image/png;base64,YmFk",valid.replace("image/png","image/jpeg")):
            self.post("/api/settings/payment-code",dict(channel="wechat",version=0,image=image),400)
        _,gif=self.image(format="GIF")
        self.post("/api/settings/payment-code",dict(channel="wechat",version=0,image=gif),400)
        self.post("/api/settings/payment-code",dict(channel="invalid",version=0,image=valid),400)
        self.post("/api/settings/payment-code",dict(channel="wechat",version=0,image=valid,label="第一行\n第二行"),400)
        with patch.object(payments,"MAX_IMAGE_BYTES",10):
            self.post("/api/settings/payment-code",dict(channel="wechat",version=0,image=valid),400)
        self.assertEqual(self.request("/api/payment-codes/wechat")[0],404)

    def test_versioning_removal_and_stale_image_urls(self):
        self.upload()
        old=self.request("/api/settings/payment-codes")[1]["codes"][0]
        _,encoded=self.image("black")
        self.post("/api/settings/payment-code",dict(channel="wechat",version=0,image=encoded),400)
        self.upload(version=1,color="black")
        self.assertEqual(self.request(old["image_url"])[0],409)
        self.post("/api/settings/payment-code",dict(channel="wechat",version=2,remove=True))
        self.assertEqual(self.request("/api/payment-codes/wechat")[0],404)
        removed=self.request("/api/settings/payment-codes")[1]["codes"][0]
        self.assertEqual(removed["version"],3);self.assertFalse(removed["configured"])
        self.post("/api/settings/payment-code",dict(channel="wechat",version=2,image=encoded),400)
        self.upload(version=3)

    def test_unsigned_contract_cannot_pay_or_report_payment(self):
        self.post("/api/settings/lessor",self.lessor)
        draft=self.draft(self.rental(self.device(),pending=True))
        self.assertEqual(self.request("/api/contracts/"+draft["id"]+"/payment")[0],400)
        self.post("/api/payment/claim",dict(contract_id=draft["id"]),400)

    def test_customer_paid_claim_is_not_owner_confirmation_or_delivery(self):
        draft,rental=self.pending_signed();self.upload();self.upload("alipay")
        path="/api/contracts/"+draft["id"]+"/payment"
        status=self.request(path)[1]
        self.assertTrue(status["can_pay"]);self.assertEqual(status["amount"],"300.00")
        self.assertEqual(len(status["codes"]),2)
        first=self.post("/api/payment/claim",dict(contract_id=draft["id"]))
        repeat=self.post("/api/payment/claim",dict(contract_id=draft["id"]))
        self.assertEqual(first["claimed_at"],repeat["claimed_at"])
        after=self.state()["leases"][0]
        self.assertEqual(after["status"],"pending");self.assertEqual(after["version"],rental["version"])
        self.assertIsNone(after["delivered_at"])
        self.post("/api/lease/deliver",dict(id=after["id"],version=after["version"],payment_confirmed=False),400)
        self.post("/api/lease/deliver",dict(id=after["id"],version=after["version"],payment_confirmed=True))
        done=self.request(path)[1]
        self.assertEqual(done["status"],"active");self.assertFalse(done["can_pay"]);self.assertEqual(done["codes"],[])
        self.post("/api/payment/claim",dict(contract_id=draft["id"]),400)

    def test_no_image_falls_back_to_existing_physical_code(self):
        draft,_=self.pending_signed()
        payment=self.request("/api/contracts/"+draft["id"]+"/payment")[1]
        self.assertTrue(payment["can_pay"]);self.assertEqual(payment["codes"],[])
        self.post("/api/payment/claim",dict(contract_id=draft["id"]))

    def test_canceled_or_changed_order_hides_codes_and_blocks_old_payment_page(self):
        draft,rental=self.pending_signed();self.upload()
        self.post("/api/payment/claim",dict(contract_id=draft["id"]))
        self.post("/api/lease",{**rental,"fee":"350"})
        payment=self.request("/api/contracts/"+draft["id"]+"/payment")[1]
        self.assertFalse(payment["can_pay"]);self.assertEqual(payment["codes"],[])
        self.assertIsNone(self.state()["leases"][0]["payment_claimed_at"])
        self.post("/api/payment/claim",dict(contract_id=draft["id"]),400)
        updated=self.state()["leases"][0]
        self.post("/api/lease/cancel",dict(id=updated["id"],version=updated["version"]))
        self.assertFalse(self.request("/api/contracts/"+draft["id"]+"/payment")[1]["can_pay"])

    def test_signed_amount_mismatch_blocks_payment_and_delivery(self):
        self.post("/api/settings/lessor",self.lessor)
        rental=self.rental(self.device(),pending=True);base=self.draft(rental)
        created=self.post("/api/contracts/draft",dict(id=rental["id"],version=rental["version"],fields={**base["fields"],"fee":"500"}))
        draft=self.request("/api/contracts/"+created["id"])[1]
        signature=[[[.1,.7],[.2,.2],[.3,.7],[.5,.3],[.6,.6],[.8,.5]]]
        self.post("/api/contracts/sign",dict(contract_id=draft["id"],pdf_hash=draft["pdf_hash"],lessor=signature,tenant=signature,consent=True))
        payment=self.request("/api/contracts/"+draft["id"]+"/payment")[1]
        self.assertFalse(payment["can_pay"]);self.assertFalse(payment["amount_matches"])
        self.post("/api/payment/claim",dict(contract_id=draft["id"]),400)
        row=self.state()["leases"][0]
        self.post("/api/lease/deliver",dict(id=row["id"],version=row["version"],payment_confirmed=True),400)


if __name__=="__main__":
    unittest.main()
