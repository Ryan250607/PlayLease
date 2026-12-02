import { Alert, AlertDescription } from "./components/ui/alert";
import { Card } from "./components/ui/card";
import React from "react";
export async function api(path, data, headers = {}) {
  const res = await fetch(path, {
    method: data ? "POST" : "GET",
    cache: "no-store",
    headers: {
      ...(data ? { "Content-Type": "application/json" } : {}),
      ...headers,
    },
    body: data ? JSON.stringify(data) : undefined,
  });
  const result = await res.json();
  if (!res.ok) {
    const err = new Error(result.error || "请求失败");
    err.status = res.status;
    throw err;
  }
  return result;
}
export function Brand() {
  return (
    <div className="brand">
      <img src="/icon.svg" alt="" width="44" height="44" />
      <div className="brand-type">
        <b>Aurel</b>
      </div>
    </div>
  );
}
export function Facts({ rows }) {
  return (
    <dl className="details">
      {rows.map(([label, value]) => (
        <React.Fragment key={label}>
          <dt>{label}</dt>
          <dd>{value || "—"}</dd>
        </React.Fragment>
      ))}
    </dl>
  );
}
export function Agreement({ contract: c }) {
  const f = c.fields;
  return (
    <Card className="contract-paper">
      <h2>PS5 游戏主机租赁协议</h2>
      <small>合同编号 {c.id}</small>
      <Facts
        rows={[
          ["甲方", f.lessor],
          ["甲方电话", f.lessor_phone],
          ["甲方身份证", f.lessor_id],
          ["乙方", f.tenant],
          ["乙方电话", f.tenant_phone],
          ["乙方身份证", f.tenant_id],
          ["主机", f.device_name],
          ["序列号", f.serial],
          [
            "配件",
            `手柄 ${f.pads} 个，电源线 ${f.power} 根，HDMI ${f.hdmi} 根，USB ${f.usb} 根`,
          ],
          ["其他配件", f.extras],
          ["开始时间", f.start_at],
          ["归还时间", f.due_at],
          ["租期", f.days + " 天"],
          ["租金", f.fee + " 元"],
          ["押金", f.deposit + " 元"],
          ["提前续租", f.renew_hours + " 小时"],
          ["逾期租金", f.late_daily + " 元/天"],
          ["回收地址", f.address],
          ["补充约定", f.notes],
        ]}
      />
      {c.terms.map((t, i) => (
        <section key={i}>
          <h3>{t.title}</h3>
          <p>{t.text}</p>
        </section>
      ))}
      {c.signatures && (
        <section className="saved-signatures">
          {[
            ["lessor", "甲方"],
            ["tenant", "乙方"],
          ].map(([role, label]) => (
            <div key={role}>
              <h3>{label}签名</h3>
              <svg viewBox="0 0 900 300" role="img" aria-label={label + "签名"}>
                {c.signatures[role].map((stroke, i) => (
                  <path
                    key={i}
                    d={stroke
                      .map(
                        ([x, y], j) =>
                          (j ? "L" : "M") + x * 900 + "," + y * 300,
                      )
                      .join(" ")}
                  />
                ))}
              </svg>
            </div>
          ))}
        </section>
      )}
    </Card>
  );
}

export function FormError({ children }) {
  if (!children) return null;
  return (
    <Alert variant="destructive">
      <AlertDescription>{children}</AlertDescription>
    </Alert>
  );
}
