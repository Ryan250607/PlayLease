import { Button } from "./components/ui/button";
import { Input } from "./components/ui/input";
import { Textarea } from "./components/ui/textarea";
import { Label } from "./components/ui/label";
import {
  NativeSelect,
  NativeSelectOption,
} from "./components/ui/native-select";
import { Checkbox } from "./components/ui/checkbox";
import React, { useState } from "react";
import { FormError, api } from "./shared";
import { readDraft, writeDraft, clearDraft, draftRequestId } from "./drafts";
export const money = (c) => "¥" + (c / 100).toFixed(2);
export const meta = (r) => (r ? { id: r.id, version: r.version } : {});
export const occupied = (leases, id) =>
  leases.some(
    (r) => r.device === id && ["active", "pending"].includes(r.status),
  );
function nextMonth(date) {
  const d = new Date(date + "T12:00:00Z"),
    day = d.getUTCDate();
  d.setUTCMonth(d.getUTCMonth() + 2, 0);
  d.setUTCDate(Math.min(day, d.getUTCDate()));
  return d.toISOString().slice(0, 10);
}
// Each field describes its submitted name, label, initial value and native input constraints.
const field = (name, label, value = "", props = {}) => ({
  name,
  label,
  value: value ?? "",
  ...props,
});
const amount = (n, l, v, required = false) =>
  field(n, l, v, {
    required,
    inputMode: "decimal",
    pattern: "[0-9]{1,8}([.][0-9]{1,2})?",
  });
const required = { required: true };
export function model(
  action,
  { r, d, state, settings, previous = {}, deviceId },
) {
  const today = state.today;
  switch (action) {
    case "device":
      return {
        title: d ? "编辑设备" : "添加设备",
        url: "/api/device",
        extra: meta(d),
        fields: [
          field("name", "设备编号 / 名称", d?.name, required),
          field("storage", "存储容量", d?.storage || "1TB", {
            choices: [...new Set([d?.storage || "1TB", "1TB", "800G"])],
          }),
          field("pads", "手柄数量", d?.pads || 1, { choices: [1, 2] }),
          field("serial", "序列号", d?.serial),
          field("extras", "随附配件 / 备注", d?.extras, { area: true }),
        ],
      };
    case "delete":
      return {
        title: "删除设备",
        note: d.name + " · 删除后保留历史租单",
        url: "/api/device/delete",
        extra: meta(d),
        fields: [],
      };
    case "lease": {
      const free = state.devices.filter((d) => !occupied(state.leases, d.id));
      if (!r && !free.length)
        return {
          title: "登记出租",
          note: "暂无空闲设备，请先添加设备或办理归还。",
        };
      return {
        title: r ? "编辑租单" : "登记客户 · 待签约",
        url: "/api/lease",
        draft: r ? `lease:edit:${r.id}:${r.version}` : "lease:new",
        extra: meta(r),
        fields: [
          ...(!r
            ? [
                field("client_request_id", "", draftRequestId(), {
                  type: "hidden",
                }),
                field("device", "出租设备", deviceId || free[0].id, {
                  choices: free.map((d) => [d.id, d.name]),
                }),
              ]
            : []),
          field("customer", "承租人 / 昵称", r?.customer, required),
          field("contact", "联系方式", r?.contact),
          field("address", "上门回收地址", r?.address, required),
          field("start", "起租日", r?.start || today, {
            type: "date",
            max: today,
            ...required,
          }),
          field("due", "到期日", r?.due || nextMonth(today), {
            type: "date",
            ...required,
          }),
          field("lead", "提前提醒（天）", r?.lead ?? 3, {
            type: "number",
            min: 0,
            max: 30,
            ...required,
          }),
          amount("fee", "本单租金（元）", r ? r.fee / 100 : ""),
          field("notes", "交付配件 / 备注", r?.notes, { area: true }),
        ],
      };
    }
    case "renew":
      return {
        title: "办理续租",
        url: "/api/renew",
        extra: meta(r),
        fields: [
          field("due", "新的到期日", nextMonth(r.due < today ? today : r.due), {
            type: "date",
            ...required,
          }),
          amount("extra", "追加租金（元）", ""),
        ],
      };
    case "return":
      return {
        title: "登记归还",
        note: r.snapshot.name + " · " + (r.snapshot.extras || "核对主机与配件"),
        url: "/api/return",
        extra: meta(r),
        fields: [
          field("returned", "实际归还日", today, {
            type: "date",
            min: r.start,
            max: today,
            ...required,
          }),
          field("return_note", "归还情况", "", { area: true }),
        ],
      };
    case "cancel":
      return {
        title: "取消交付",
        url: "/api/lease/cancel",
        extra: meta(r),
        fields: [field("cancel_note", "取消原因（选填）", "", { area: true })],
      };
    case "deliver":
      return {
        title: "确认收款并交付",
        note: r.customer + " · " + money(r.fee),
        url: "/api/lease/deliver",
        extra: meta(r),
        fields: [
          field(
            "payment_confirmed",
            "已核对租金实际到账并交付主机和配件",
            false,
            { type: "checkbox", ...required },
          ),
        ],
      };
    case "lessor":
      return {
        title: "甲方资料",
        url: "/api/settings/lessor",
        extra: { version: settings.version },
        fields: [
          ["lessor", "姓名"],
          ["lessor_phone", "电话"],
          ["lessor_id", "身份证"],
        ].map(([k, t]) => field(k, t, settings.profile[k], required)),
      };
    case "draft": {
      const f = {
        tenant: r.customer,
        tenant_phone: r.contact,
        serial: r.snapshot.serial,
        extras: r.snapshot.extras,
        address: r.address,
        notes: r.notes,
        fee: r.fee / 100,
        start_at: r.start + "T12",
        due_at: r.due + "T12",
        renew_hours: 24,
        ...previous,
      };
      const time = (k, t) => [
        field(k + "_date", t + "日期", f[k].slice(0, 10), {
          type: "date",
          ...required,
        }),
        field(k + "_hour", t + "时间", f[k].slice(11, 13), {
          choices: Array.from({ length: 24 }, (_, i) => [
            String(i).padStart(2, "0"),
            i + ":00",
          ]),
        }),
      ];
      return {
        title: "填写租赁合同",
        note: `甲方 ${settings.profile.lessor} · ${r.snapshot.name} · 手柄 ${r.snapshot.pads} 个，三种线材各 1 根 · 免押金`,
        url: "/api/contracts/draft",
        draft: `contract:form:${r.id}:${r.version}`,
        payload: (v) => ({
          ...meta(r),
          fields: {
            ...v,
            start_at: v.start_at_date + "T" + v.start_at_hour,
            due_at: v.due_at_date + "T" + v.due_at_hour,
            pads: r.snapshot.pads,
            power: 1,
            usb: 1,
            hdmi: 1,
            deposit: "0",
          },
        }),
        fields: [
          field("tenant", "乙方姓名", f.tenant, required),
          field("tenant_phone", "乙方电话", f.tenant_phone, required),
          field("tenant_id", "乙方身份证（选填）", f.tenant_id),
          field("serial", "主机序列号", f.serial, required),
          field("extras", "配件情况", f.extras, { area: true, maxLength: 100 }),
          ...time("start_at", "起租"),
          ...time("due_at", "归还"),
          amount("fee", "租金（元）", f.fee, true),
          field("renew_hours", "提前续租（小时）", f.renew_hours, {
            choices: [0, 1, 2, 3, 6, 12, 24, 48, 72, 168],
          }),
          amount("late_daily", "逾期日租金（元）", f.late_daily, true),
          field("address", "回收地址", f.address, { maxLength: 150 }),
          field("notes", "补充约定", f.notes, { area: true, maxLength: 200 }),
        ],
      };
    }
  }
}
export function RentalForm({ spec, onSaved, onClose }) {
  const [values, setValues] = useState(() => ({
    ...Object.fromEntries((spec.fields || []).map((f) => [f.name, f.value])),
    ...(spec.draft && readDraft(spec.draft)?.fields),
  }));
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  function change(k, v) {
    const next = { ...values, [k]: v };
    if (
      k === "start" &&
      v &&
      values.start &&
      values.due === nextMonth(values.start)
    )
      next.due = nextMonth(v);
    setValues(next);
    if (spec.draft) writeDraft(spec.draft, next, { leaseId: spec.extra?.id });
  }
  async function submit(e) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      const result = await api(
        spec.url,
        spec.payload ? spec.payload(values) : { ...values, ...spec.extra },
      );
      if (spec.draft) clearDraft(spec.draft);
      await onSaved(result);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={submit}>
      {spec.note && <p className="note">{spec.note}</p>}
      <fieldset disabled={busy} className="form-grid">
        {spec.fields?.map(
          ({ name, label, value, choices, area, type = "text", ...attrs }) => {
            const props = {
              name,
              value: values[name],
              onChange: (e) =>
                change(
                  name,
                  type === "checkbox" ? e.target.checked : e.target.value,
                ),
              ...attrs,
            };
            return type === "hidden" ? (
              <input key={name} {...props} type="hidden" />
            ) : (
              <Label className={area ? "full" : ""} key={name}>
                {label}
                {choices ? (
                  <NativeSelect {...props}>
                    {choices.map((c) => {
                      const [v, l] = Array.isArray(c) ? c : [c, c];
                      return (
                        <NativeSelectOption key={v} value={v}>
                          {l}
                        </NativeSelectOption>
                      );
                    })}
                  </NativeSelect>
                ) : type === "checkbox" ? (
                  <Checkbox
                    name={name}
                    checked={!!values[name]}
                    required={attrs.required}
                    onCheckedChange={(v) => change(name, v === true)}
                  />
                ) : area ? (
                  <Textarea {...props} />
                ) : (
                  <Input
                    type={type}
                    {...props}
                    {...(type === "checkbox"
                      ? { checked: !!values[name] }
                      : {})}
                  />
                )}
              </Label>
            );
          },
        )}
      </fieldset>
      <FormError>{error}</FormError>
      <div className="form-end">
        <Button type="button" onClick={onClose}>
          返回
        </Button>
        {spec.url && (
          <Button variant="default" className="primary" disabled={busy}>
            {spec.url === "/api/contracts/draft"
              ? "生成合同"
              : spec.url === "/api/lease" && !spec.extra?.id
                ? "保存为待签约"
                : "确认保存"}
          </Button>
        )}
      </div>
    </form>
  );
}
