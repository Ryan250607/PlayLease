import Head from "next/head";
import { useEffect, useState } from "react";
import { Button } from "../src/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../src/components/ui/card";
import { api, FormError } from "../src/shared";

export default function MobileSetup() {
  const [settings,setSettings]=useState(null),[error,setError]=useState("");
  const load=()=>api("/api/mobile-setup").then(value=>{setSettings(value);setError("")}).catch(e=>setError(e.message));
  useEffect(()=>{load()},[]);
  return <main className="shell space-y-4">
    <Head><title>手机访问 · Aurel</title></Head>
    <h1>手机访问</h1><FormError>{error}</FormError>
    <Card><CardHeader><CardTitle>{settings?.url?"手机访问地址":"连接 Aurel"}</CardTitle></CardHeader>
      <CardContent className="space-y-3">{settings?.url?<><p>手机连接同一 Tailscale 账号后，打开并收藏此地址。</p><a href={settings.url}>{settings.url}</a></>:<>
        <p>{settings?.auth_url?"绑定自己的 Tailscale 账号，完成后刷新连接状态。":"正在读取连接状态。"}</p>
        {settings?.auth_url&&<Button asChild><a href={settings.auth_url} target="_blank" rel="noreferrer">连接 Tailscale</a></Button>}
        <Button onClick={load}>刷新状态</Button></>}</CardContent></Card>
    <Card><CardHeader><CardTitle>手机端</CardTitle></CardHeader><CardContent><p>安装 Tailscale，登录同一账号并开启连接。外出访问时，电脑和 Docker 需要保持运行。</p><Button asChild variant="link"><a href="https://tailscale.com/download" target="_blank" rel="noreferrer">下载 Tailscale</a></Button></CardContent></Card>
    <Button asChild><a href="/">返回工作台</a></Button>
  </main>
}
