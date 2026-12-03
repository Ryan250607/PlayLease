import { Badge } from "./components/ui/badge";
import { Card } from "./components/ui/card";
import { Button } from "./components/ui/button";
import { Input } from "./components/ui/input";
import {
  NativeSelect,
  NativeSelectOption,
} from "./components/ui/native-select";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "./components/ui/tabs";
import React, { useState } from "react";
import { money, occupied } from "./forms";
import { readDraft, clearDraft } from "./drafts";
export const status = (r) =>
  ({
    pending: r.ready_to_deliver ? "已签待交付" : "待签约",
    active: r.days < 0 ? "已逾期" : "出租中",
    returned: "已归还",
    canceled: "已取消",
  })[r.status];
export function Address({ r }) {
  return (
    <>
      {r.address}{" "}
      {r.address && (
        <a
          target="_blank"
          rel="noreferrer"
          href={
            "https://uri.amap.com/search?keyword=" +
            encodeURIComponent(r.address)
          }
        >
          地图
        </a>
      )}{" "}
      {/^[+\d][\d -]{4,20}$/.test(r.contact) && (
        <a href={"tel:" + r.contact}>拨打电话</a>
      )}
    </>
  );
}
function LeaseList({ rows, open }) {
  return rows.length ? (
    rows.map((r) => (
      <article className="entry" key={r.id}>
        <div className="stack">
          <strong>
            {r.snapshot.name} · {r.customer}
          </strong>
          <small>
            <Badge variant="secondary">{status(r)}</Badge> · {r.due} 到期 ·{" "}
            {money(r.fee)}
          </small>
          <small>
            <Address r={r} />
          </small>
        </div>
        <Button onClick={() => open("detail", { r })}>查看</Button>
      </article>
    ))
  ) : (
    <p className="muted">暂无记录</p>
  );
}
function Dashboard({ s, open }) {
  const active = s.leases.filter((r) => r.status === "active"),
    pending = s.leases.filter((r) => r.status === "pending"),
    delivered = s.leases.filter((r) =>
      ["active", "returned"].includes(r.status),
    ),
    total = (rows) => rows.reduce((n, r) => n + r.fee, 0);
  return (
    <>
      <div className="stats">
        {[
          ["出租中", active.length],
          [
            "空闲设备",
            s.devices.filter((d) => !occupied(s.leases, d.id)).length,
          ],
          ["待处理提醒", active.filter((r) => r.alert).length],
        ].map(([k, n]) => (
          <Card className="stat" key={k}>
            {k}
            <div className="metric">{n}</div>
          </Card>
        ))}
      </div>
      {pending.length > 0 && (
        <Card className="panel">
          <h2>待签约 / 待交付</h2>
          <LeaseList rows={pending} open={open} />
        </Card>
      )}
      <Card className="panel">
        <h2>租金概览</h2>
        <dl className="rent-metrics">
          {[
            ["累计租金", total(delivered)],
            [
              "本月起租金额",
              total(
                delivered.filter(
                  (r) => r.start.slice(0, 7) === s.today.slice(0, 7),
                ),
              ),
            ],
            [
              "平均每单租金",
              delivered.length
                ? Math.round(total(delivered) / delivered.length)
                : 0,
            ],
          ].map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{money(v)}</dd>
            </div>
          ))}
        </dl>
      </Card>
      <div className="layout">
        {[
          ["当前出租", active],
          ["到期提醒", active.filter((r) => r.alert)],
        ].map(([k, rows]) => (
          <Card className="panel" key={k}>
            <h2>{k}</h2>
            <LeaseList rows={rows} open={open} />
          </Card>
        ))}
      </div>
    </>
  );
}
export function Workspace({ s, open }) {
  const [tab, setTab] = useState("工作台"),
    [query, search] = useState(""),
    [filter, setFilter] = useState("全部"),
    [draft, setDraft] = useState(!!readDraft("lease:new"));
  const devices = tab === "设备档案",
    matches = (...v) =>
      v.join(" ").toLowerCase().includes(query.trim().toLowerCase());
  return (
    <main className="shell">
      <Tabs
        value={tab}
        onValueChange={(t) => {
          setTab(t);
          search("");
          setFilter("全部");
        }}
      >
        <TabsList variant="line" className="my-3" aria-label="主导航">
          {["工作台", "设备档案", "租赁记录"].map((t) => (
            <TabsTrigger key={t} value={t}>
              {t}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value={tab}>
          {s.lan_url && (
            <aside className="lan-access">
              <strong>同 Wi-Fi 手机调试</strong>
              <a href={s.lan_url}>{s.lan_url}</a>
            </aside>
          )}
          {(draft || readDraft("lease:new")) && readDraft("lease:new") && (
            <aside className="resume-draft">
              未完成的客户登记
              <Button onClick={() => open("lease")}>继续填写</Button>
              <Button
                onClick={() => {
                  clearDraft("lease:new");
                  setDraft(false);
                }}
              >
                丢弃草稿
              </Button>
            </aside>
          )}
          <header className="line-head">
            <h1>{tab}</h1>
            <div className="actions">
              <Button onClick={() => open("device")}>添加设备</Button>
              <Button variant="default" onClick={() => open("lease")}>
                登记出租
              </Button>
            </div>
          </header>
          {tab === "工作台" ? (
            <Dashboard s={s} open={open} />
          ) : (
            <Card className="panel">
              <div className="search-row">
                <Input
                  aria-label="搜索"
                  type="search"
                  value={query}
                  onChange={(e) => search(e.target.value)}
                  placeholder="搜索记录"
                />
                <NativeSelect
                  aria-label="筛选状态"
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                >
                  {(devices
                    ? ["全部", "空闲", "占用"]
                    : [
                        "全部",
                        "待签约",
                        "已签待交付",
                        "出租中",
                        "待提醒",
                        "已归还",
                        "已取消",
                      ]
                  ).map((t) => (
                    <NativeSelectOption key={t}>{t}</NativeSelectOption>
                  ))}
                </NativeSelect>
              </div>
              {devices ? (
                <div className="devices">
                  {s.devices
                    .filter(
                      (d) =>
                        matches(d.name, d.serial, d.model) &&
                        (filter === "全部" ||
                          (filter === "占用") === occupied(s.leases, d.id)),
                    )
                    .map((d) => {
                      const r = s.leases.find(
                        (r) =>
                          r.device === d.id &&
                          ["pending", "active"].includes(r.status),
                      );
                      return (
                        <Card className="device" key={d.id}>
                          <h3>{d.name}</h3>
                          <p>
                            {d.model} · {d.storage} · {d.pads} 个手柄 ·{" "}
                            {r ? status(r) : "空闲"}
                          </p>
                          <div className="actions">
                            <Button onClick={() => open("device", { d })}>
                              编辑
                            </Button>
                            {r ? (
                              <Button onClick={() => open("detail", { r })}>
                                查看
                              </Button>
                            ) : (
                              <>
                                <Button
                                  onClick={() =>
                                    open("lease", { deviceId: d.id })
                                  }
                                >
                                  登记出租
                                </Button>
                                <Button onClick={() => open("delete", { d })}>
                                  删除
                                </Button>
                              </>
                            )}
                          </div>
                        </Card>
                      );
                    })}
                </div>
              ) : (
                <LeaseList
                  open={open}
                  rows={s.leases.filter(
                    (r) =>
                      matches(
                        r.snapshot.name,
                        r.customer,
                        r.contact,
                        r.address,
                      ) &&
                      (filter === "全部" ||
                        filter === status(r) ||
                        (filter === "出租中" && r.status === "active") ||
                        (filter === "待提醒" && r.alert)),
                  )}
                />
              )}
            </Card>
          )}
        </TabsContent>
      </Tabs>
    </main>
  );
}
