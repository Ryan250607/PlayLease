import { Button } from "./components/ui/button";
import { Checkbox } from "./components/ui/checkbox";
import { Label } from "./components/ui/label";
import { Card } from "./components/ui/card";
import { ActionBar, Action } from "./ContractActions";
import React, { useState, useEffect, useRef } from "react";
import { FormError, api, Agreement } from "./shared";
import { signaturePad } from "./ink";
import { readDraft, writeDraft, clearDraft } from "./drafts";
function guestHeaders() {
  return { "X-Contract-Link": window.location.hash.slice(1) };
}
function Signing({ c, onSigned }) {
  const form = useRef(null),
    pens = useRef({}),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const key = "signature:" + c.id + ":" + c.pdf_hash;
  const [consent, setConsent] = useState(
    () => !!readDraft(key)?.fields?.consent,
  );
  const consentRef = useRef(consent);
  useEffect(() => {
    const el = form.current,
      saved = readDraft(key)?.fields || {};
    function save() {
      const p = pens.current;
      if (p.tenant && p.lessor)
        writeDraft(
          key,
          {
            tenant: p.tenant.value(),
            lessor: p.lessor.value(),
            consent: consentRef.current,
          },
          { leaseId: c.lease_id },
        );
    }
    for (const role of ["tenant", "lessor"]) {
      const pen = signaturePad(el.querySelector("#" + role), save);
      pens.current[role] = pen;
      pen.restore(saved[role] || []);
    }

    el.addEventListener("change", save);
    return () => {
      el.removeEventListener("change", save);
      Object.values(pens.current).forEach((p) => p.destroy());
      pens.current = {};
    };
  }, [key]);
  async function submit(e) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      const { tenant, lessor } = pens.current;
      if (!consent) throw Error("请先勾选合同确认");
      if (!tenant.valid() || !lessor.valid()) throw Error("请双方完整签名");
      await api(
        "/api/guest/sign",
        {
          tenant: tenant.value(),
          lessor: lessor.value(),
          pdf_hash: c.pdf_hash,
          consent: true,
        },
        guestHeaders(),
      );
      clearDraft(key);
      await onSigned();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form ref={form} className="signing-dialog" onSubmit={submit}>
      <fieldset disabled={busy}>
        {[
          ["tenant", "乙方", c.fields.tenant],
          ["lessor", "甲方", c.fields.lessor],
        ].map(([role, title, name]) => (
          <Card className="signature-box" key={role}>
            <div className="panel-head">
              <h3>
                {title} · {name}
              </h3>
              <Button type="button" onClick={() => pens.current[role].clear()}>
                重签
              </Button>
            </div>
            <canvas
              id={role}
              width="900"
              height="300"
              aria-label={title + "签名"}
            />
          </Card>
        ))}
        <Label className="contract-consent">
          <Checkbox
            name="consent"
            required
            checked={consent}
            onCheckedChange={(v) => {
              consentRef.current = v === true;
              setConsent(v === true);
              const p = pens.current;
              if (p.tenant && p.lessor)
                writeDraft(
                  key,
                  {
                    consent: v === true,
                    tenant: p.tenant.value(),
                    lessor: p.lessor.value(),
                  },
                  { leaseId: c.lease_id },
                );
            }}
          />
          {c.consent}
        </Label>
        <FormError>{error}</FormError>
        <ActionBar>
          <Action type="submit" disabled={busy}>
            确认签署
          </Action>
        </ActionBar>
      </fieldset>
    </form>
  );
}
function Payment({ payment: p }) {
  const [url, setUrl] = useState(""),
    [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!p?.image) return;
    let active = true,
      object;
    fetch("/api/guest/image", { headers: guestHeaders() })
      .then((r) => {
        if (!r.ok) throw Error();
        return r.blob();
      })
      .then((b) => {
        if (active) {
          object = URL.createObjectURL(b);
          setUrl(object);
        }
      })
      .catch(() => setFailed(true));
    return () => {
      active = false;
      if (object) URL.revokeObjectURL(object);
    };
  }, [p]);
  return (
    <Card className="panel">
      <h2>办理进度</h2>
      <ol className="rental-progress">
        <li>✓ 已签约</li>
        <li>
          {p?.can_pay
            ? "待收款"
            : { active: "已交付", returned: "已归还", canceled: "已取消" }[
                p?.status
              ] || "请联系出租方核对"}
        </li>
        {p?.can_pay && <li>待交付</li>}
      </ol>
      {p?.can_pay && (
        <>
          <p className="payment-amount">
            应付租金<strong>¥{p.amount}</strong>
          </p>
          {url ? (
            <img className="collection-image" src={url} alt="收款图" />
          ) : (
            <p>
              {failed ? "收款图加载失败" : p.image ? "正在加载…" : "现场收款"}
            </p>
          )}
        </>
      )}
    </Card>
  );
}
export default function Guest() {
  const [data, setData] = useState(null),
    [step, setStep] = useState("review"),
    [error, setError] = useState("");
  async function load() {
    const d = await api("/api/guest", null, guestHeaders());
    setData(d);
    setStep(d.contract.signed_at ? "done" : "review");
  }
  useEffect(() => {
    load().catch((e) => setError(e.message));
  }, []);
  return (
    <>
      <main className="shell guest-page">
        {step !== "review" && (
          <Button
            type="button"
            className="contract-back"
            aria-label="返回合同"
            onClick={() => setStep("review")}
          >
            ←
          </Button>
        )}
        {error && <FormError>{error}</FormError>}
        {!data && !error && "正在读取合同…"}
        {data &&
          (step === "done" ? (
            <Payment payment={data.payment} />
          ) : step === "sign" ? (
            <Signing c={data.contract} onSigned={load} />
          ) : (
            <>
              <Agreement contract={data.contract} />
              <ActionBar>
                <Action
                  onClick={() =>
                    setStep(data.contract.signed_at ? "done" : "sign")
                  }
                >
                  {data.contract.signed_at
                    ? "查看办理进度"
                    : "我已阅读，去签字"}
                </Action>
              </ActionBar>
            </>
          ))}
      </main>
    </>
  );
}
