import { Button } from "./components/ui/button";
import { Input } from "./components/ui/input";
import { Label } from "./components/ui/label";
import { Checkbox } from "./components/ui/checkbox";
import { Card } from "./components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "./components/ui/dialog";

import { Settings } from "lucide-react";
import { ActionBar, Action, LeaseActions } from "./ContractActions";
import React, { useState, useEffect, useRef } from "react";
import { FormError, api, Brand, Agreement, Facts } from "./shared";
import { RentalForm, model, money } from "./forms";
import { Workspace, Address, status } from "./Workspace";
import { clearLeaseDrafts, readDraft, clearDraft } from "./drafts";
function Login({ done }) {
  const [quick, setQuick] = useState(false),
    [remember, setRemember] = useState(false);
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    api("/api/login-options")
      .then((result) => setQuick(result.trusted))
      .catch(() => {});
  }, []);
  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    setBusy(true);
    setError("");
    try {
      if (quick) await api("/api/unlock", { pin: fields.get("pin") });
      else
        await api("/api/login", {
          password: fields.get("password"),
          ...(remember ? { new_pin: fields.get("pin") } : {}),
        });
      const focused = document.activeElement;
      if (focused instanceof HTMLInputElement && form.contains(focused))
        focused.blur();
      await done();
    } catch (err) {
      setError(err.message);
      if (quick) {
        const options = await api("/api/login-options").catch(() => null);
        if (options && !options.trusted) setQuick(false);
      }
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="shell">
      <Card className="panel login-panel">
        <form onSubmit={submit}>
          <h1>{quick ? "解锁管理端" : "管理端登录"}</h1>
          {!quick && (
            <>
              <Label>
                管理口令
                <Input
                  required
                  type="password"
                  name="password"
                  autoComplete="current-password"
                />
              </Label>
              <Label className="contract-consent">
                <Checkbox
                  checked={remember}
                  onCheckedChange={(value) => setRemember(value === true)}
                />
                信任这部手机，使用 PIN 快捷登录
              </Label>
            </>
          )}
          {(quick || remember) && (
            <Label>
              {quick ? "手机 PIN" : "设置 6 位 PIN"}
              <Input
                key={quick ? "unlock" : "enroll"}
                type="password"
                name="pin"
                inputMode="numeric"
                pattern="[0-9]{6}"
                maxLength={6}
                minLength={6}
                autoComplete="off"
                required
              />
            </Label>
          )}
          <FormError>{error}</FormError>
          <Button variant="default" disabled={busy} className="primary">
            {quick ? "解锁" : "登录"}
          </Button>
          {quick && (
            <Button
              type="button"
              onClick={() => {
                setQuick(false);
                setError("");
              }}
            >
              使用管理口令
            </Button>
          )}
        </form>
      </Card>
    </main>
  );
}
function Modal({ title, children, close }) {
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <DialogContent className="contract-dialog" aria-describedby={undefined}>
        <DialogHeader className="dialog-head">
          <DialogTitle>{title}</DialogTitle>
        </DialogHeader>
        <div id="dialog-body">{children}</div>
      </DialogContent>
    </Dialog>
  );
}
function ImageSettings({ code, close }) {
  const [file, setFile] = useState(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function save(remove) {
    setBusy(true);
    try {
      if (!remove && (!file || file.size > 4 * 1024 * 1024))
        throw Error("请选择 4 MB 以内的图片");
      const image = remove
        ? null
        : await new Promise((ok, fail) => {
            const reader = new FileReader();
            reader.onload = () => ok(reader.result);
            reader.onerror = fail;
            reader.readAsDataURL(file);
          });
      await api("/api/settings/payment-code", {
        channel: code.channel,
        version: code.version,
        image,
        remove,
      });
      close();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Label>
        收款图片
        <Input
          type="file"
          accept="image/png,image/jpeg,image/webp"
          onChange={(e) => setFile(e.target.files[0])}
        />
      </Label>
      {code.configured && (
        <img
          className="collection-image"
          src={code.image_url}
          alt="当前收款图"
        />
      )}
      <FormError>{error}</FormError>
      <Button disabled={busy} onClick={() => save(false)}>
        保存
      </Button>
      {code.configured && (
        <Button disabled={busy} onClick={() => save(true)}>
          删除图片
        </Button>
      )}
    </>
  );
}
export default function Admin() {
  const [state, setState] = useState(null),
    [login, setLogin] = useState(false),
    [screen, setScreen] = useState(null),
    [error, setError] = useState("");
  const latest = useRef(0);
  async function refresh() {
    const n = ++latest.current;
    try {
      const s = await api("/api/state");
      if (n === latest.current) {
        setState(s);
        setLogin(false);
        setError("");
      }
      return s;
    } catch (e) {
      if (n === latest.current) {
        if (e.status === 401) {
          setLogin(true);
          setState(null);
          setScreen(null);
        } else setError(e.message);
      }
      return null;
    }
  }
  useEffect(() => {
    const lock = (e) => {
      if (e.key === "aurel:locked") location.reload();
    };
    window.addEventListener("storage", lock);
    refresh();
    const restore = (e) => {
      if (e.persisted) location.reload();
    };
    window.addEventListener("pageshow", restore);
    return () => {
      window.removeEventListener("pageshow", restore);
      window.removeEventListener("storage", lock);
    };
  }, []);
  useEffect(() => {
    if (screen || login) return;
    const id = setInterval(() => {
      if (!document.hidden) refresh();
    }, 60000);
    return () => clearInterval(id);
  }, [screen, login]);
  async function open(action, params = {}) {
    try {
      if (action === "lease" && !params.r) {
        const saved = readDraft("lease:new")?.fields?.client_request_id;
        const existing =
          saved && state.leases.find((r) => r.client_request_id === saved);
        if (existing) {
          clearDraft("lease:new");
          return open("detail", { r: existing });
        }
      }
      if (action === "lessor" || action === "draft") {
        params.settings = await api("/api/settings/lessor");
        if (
          action === "draft" &&
          !Object.values(params.settings.profile).every(Boolean)
        )
          action = "lessor";
      }
      if (action === "image")
        params.code = (await api("/api/settings/payment-codes")).display_code;
      if (action === "review")
        params.contract = await api("/api/contracts/" + params.id);
      setScreen({ action, ...params });
      setError("");
    } catch (e) {
      setError(e.message);
      if (e.status === 401) refresh();
    }
  }
  async function handoff(id) {
    try {
      const result = await api("/api/handoff", { id });
      localStorage.setItem("aurel:locked", String(Date.now()));
      setState(null);
      setScreen(null);
      location.replace(result.link);
    } catch (e) {
      setError(e.message);
    }
  }
  const close = () => setScreen(null),
    a = screen?.action,
    r = screen?.r,
    c = screen?.contract;
  let title, body;
  if (a === "settings") {
    title = "设置";
    body = (
      <div className="settings-options">
        <Button onClick={() => open("lessor")}>甲方资料</Button>
        <Button onClick={() => open("image")}>收款图</Button>
        <Button
          onClick={async () => {
            await api("/api/logout", {});
            await refresh();
          }}
        >
          退出并忘记此设备
        </Button>
      </div>
    );
  } else if (a === "image") {
    title = "收款图";
    body = <ImageSettings code={screen.code} close={close} />;
  } else if (a === "detail") {
    title = "租单详情";

    body = (
      <>
        <Facts
          rows={Object.entries({
            设备: r.snapshot.name,
            承租人: r.customer,
            联系方式: r.contact,
            回收地址: <Address r={r} />,
            租期: r.start + " 至 " + r.due,
            状态: status(r),
            总租金: money(r.fee),
            押金: r.deposit ? money(r.deposit) : "免押金",
            配置: [
              r.snapshot.model,
              r.snapshot.drive,
              r.snapshot.storage,
              r.snapshot.pads + " 个手柄",
            ].join(" · "),
            序列号: r.snapshot.serial,
            随附配件: r.snapshot.extras,
            订单备注: r.notes,
            提醒: r.lead + " 天",
            ...(r.returned
              ? { 归还日: r.returned, 归还备注: r.return_note }
              : {}),
            ...(r.status === "canceled" ? { 取消原因: r.cancel_note } : {}),
          })}
        />
        <h3>电子合同</h3>
        {r.contracts.map((c) => (
          <div className="entry contract-history-actions" key={c.id}>
            <Button onClick={() => open("review", { r, id: c.id })}>
              查看
            </Button>
            <Button asChild variant="link">
              <a href={"/api/contracts/" + c.id + "/pdf"} download>
                下载 PDF
              </a>
            </Button>
            {c.format_version !== 2 && (
              <Button asChild variant="link">
                <a href={"/api/contracts/" + c.id + "/body"} download>
                  下载两页正文
                </a>
              </Button>
            )}
          </div>
        ))}
        <LeaseActions rental={r} open={open} handoff={handoff} />
      </>
    );
  } else if (a === "review") {
    title = "合同核对";
    body = (
      <>
        <Agreement contract={c} />
        <Button asChild variant="link">
          <a href={"/api/contracts/" + c.id + "/pdf"} download>
            下载合同 PDF
          </a>
        </Button>
        {!c.signed_at && (
          <ActionBar>
            <Action onClick={() => handoff(c.id)}>开始签约</Action>
            <Action
              secondary
              onClick={() => open("draft", { r, previous: c.fields })}
            >
              修改
            </Action>
          </ActionBar>
        )}
      </>
    );
  } else if (a) {
    const spec = model(a, { state, ...screen });
    title = spec.title;
    body = (
      <RentalForm
        key={a + ":" + (r?.id || screen.d?.id || "")}
        spec={spec}
        onClose={close}
        onSaved={async (result) => {
          const s = await refresh();
          if (!s) {
            close();
            return;
          }
          const current = s.leases.find(
            (x) => x.id === (a === "lease" ? result.id : r?.id),
          );
          if (["cancel", "deliver"].includes(a))
            clearLeaseDrafts(r.id, r.client_request_id);
          if (a === "draft")
            await open("review", { r: current, id: result.id });
          else if (a === "lessor" && r) await open("draft", { r });
          else if (current) await open("detail", { r: current });
          else close();
        }}
      />
    );
  }
  return (
    <>
      <header className="top">
        <div className="shell top-inner">
          <Brand />
          {state && (
            <div className="header-tools">
              <Button
                variant="ghost"
                size="icon"
                aria-label="设置"
                title="设置"
                onClick={() => open("settings")}
              >
                <Settings size={22} strokeWidth={1.75} aria-hidden="true" />
              </Button>
            </div>
          )}
        </div>
      </header>
      {login ? (
        <Login done={refresh} />
      ) : state ? (
        <Workspace s={state} open={open} />
      ) : (
        <p>正在读取…</p>
      )}
      {screen && state && (
        <Modal title={title} close={close}>
          {body}
          {error && <FormError>{error}</FormError>}
        </Modal>
      )}
      {error && !screen && (
        <p role="alert">
          {error}
          <Button onClick={refresh}>重试</Button>
        </p>
      )}
    </>
  );
}
