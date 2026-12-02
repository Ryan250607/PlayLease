"use strict";
const $ = s => document.querySelector(s);
const app = $("#app"), dlg = $("#dialog");
const escape = v => String(v ?? "").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const label = {home:"工作台",devices:"设备档案",leases:"租赁记录"};
let tab = "home", filter = "all", query = "", state, toastTimer, loading = 0;
const device = id => state.devices.find(d=>d.id===id);
const lease = id => state.leases.find(r=>r.id===id);
const active = () => state.leases.filter(r=>!r.returned);
const busy = id => state.leases.some(r=>r.device===id && !r.returned);
const money = cents => "¥"+(cents/100).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2});
function amapUrl(address){
    const url = new URL("https://uri.amap.com/search");
    url.search = new URLSearchParams({keyword:address,src:"playlog",callnative:"1"}).toString();
    return url.href;
}
function phoneLink(contact){
    const number = (contact || "").trim().replace(/^(?:手机号?|联系电话|电话)\s*[:：]?\s*/, "")
        .replace(/[\s()（）-]/g, "").replace(/^(?:0086|86)(?=1[3-9]\d{9}$)/, "+86");
    if (!/^(?:\+[1-9]\d{7,14}|1[3-9]\d{9}|0[1-9]\d{8,10})$/.test(number)) return "";
    return `<a class="phone-link" href="tel:${number}">拨打电话</a>`;
}
function pickupAddress(address, contact){
    const map = address
        ? `<a class="map-link" href="${escape(amapUrl(address))}" target="_blank" rel="noopener noreferrer">高德地图</a>`
        : "";
    const phone = phoneLink(contact);
    return `<span class="address-text">${escape(address || "地址待补充")}</span>${map || phone ? ` <span class="pickup-links">${map}${phone}</span>` : ""}`;
}
const spec = d => `${d.model} · ${d.drive} · ${d.storage} · ${d.pads} 个手柄`;
const btn = (act,txt,id="",cls="")=>`<button type="button" class="${cls}" data-act="${act}" data-id="${id}">${escape(txt)}</button>`;
const badge = (txt,kind="")=>`<span class="badge ${kind}">${escape(txt)}</span>`;
const dueText = r => r.days < 0 ? `逾期 ${-r.days} 天` : r.days===0 ? "今天到期" : `${r.days} 天后到期`;
const dueBadge = r => r.returned ? badge("已归还") : badge(r.alert?dueText(r):"在租",r.alert?(r.days<0?"late":"warn"):"ok");
const empty = (glyph,title,body,action="") => `<div class="empty"><span class="glyph" aria-hidden="true">${glyph}</span><h3>${title}</h3><p>${body}</p>${action}</div>`;
function notify(text){$("#toast").textContent=text;$("#toast").hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$("#toast").hidden=true,3000);}
async function load(){
    const serial=++loading;
    try {
        const response=await fetch("/api/state",{cache:"no-store"});
        if(!response.ok)throw Error();
        const next=await response.json();
        if(serial!==loading)return;
        state=next;$("#status").textContent="";render();
    } catch {
        if(serial===loading)$("#status").innerHTML=`无法读取容器数据。请确认 Docker 正在运行。 ${btn("reload","重试","","linkbtn")}`;
    }
}
function go(next,mode="all"){tab=next;filter=mode;query="";render();}
function render(){
    $("#nav").className="nav-tabs";
    $("#nav").innerHTML=Object.entries(label).map(([key,value])=>`<button class="${key===tab?"active":""}" aria-current="${key===tab?"page":"false"}" data-act="${key}">${value}</button>`).join("");
    const now=new Date(state.today+"T12:00:00+08:00").toLocaleDateString("zh-CN",{timeZone:"Asia/Shanghai",year:"numeric",month:"long",day:"numeric",weekday:"long"});
    app.innerHTML=`<header class="line-head"><div><h1>${label[tab]}</h1><div class="date">${escape(now)}</div></div><div class="actions">${btn("new-device","添加设备")}${btn("new-lease","＋ 登记出租","","primary")}</div></header>`+(tab==="home"?dashboard():collection());
}
function rentOverview(){
    const month = state.today.slice(0, 7);
    let total = 0;
    let monthTotal = 0;
    let monthCount = 0;
    for (const rental of state.leases) {
        total += rental.fee;
        if (rental.start.startsWith(month)) {
            monthTotal += rental.fee;
            monthCount++;
        }
    }
    const count = state.leases.length;
    const average = count ? Math.round(total / count) : 0;
    return `<section class="panel rent-overview" aria-labelledby="rent-heading">
        <div class="panel-head"><h2 id="rent-heading">租金概览</h2>${btn("leases","查看明细","","linkbtn")}</div>
        <dl class="rent-metrics">
            <div class="rent-total"><dt>累计租金</dt><dd>${money(total)}</dd><small>共 ${count} 笔租单</small></div>
            <div><dt>本月起租金额</dt><dd>${money(monthTotal)}</dd><small>${monthCount} 笔本月起租</small></div>
            <div><dt>平均每单租金</dt><dd>${money(average)}</dd></div>
        </dl>
        <p class="reminder-note">按已登记的租单金额统计，含续租追加租金。月度金额按租单起租日归属。</p>
    </section>`;
}
function dashboard(){
    const running=active(),free=state.devices.length-running.length,alerts=running.filter(r=>r.alert);
    const stat=(name,n,unit,hint,glyph,hero="")=>`<div class="stat ${hero}"><span class="stat-label">${name}</span><span class="symbol" aria-hidden="true">${glyph}</span><div class="metric">${n}<em>${unit}</em></div><small>${hint}</small></div>`;
    const row=r=>`<div class="entry"><div class="stack"><strong>${escape(r.snapshot.name)}</strong><small>${escape(r.customer)} · ${escape(r.due)} 到期</small><small>上门回收：${pickupAddress(r.address,r.contact)}</small></div>${btn("detail","查看",r.id,"linkbtn")}</div>`;
    const main=running.length?running.slice(0,6).map(row).join(""):state.devices.length?
        empty("＋","还没有进行中的租单","交付主机时，登记承租人和到期日。",btn("new-lease","登记第一笔出租")):
        empty("＋","从第一台 PS5 开始","录入主机配置和随附配件，就可以登记出租。",btn("new-device","添加第一台设备","","primary"));
    const reminders=alerts.length?alerts.slice(0,5).map(r=>`<div class="entry"><div class="stack">${btn("detail",r.snapshot.name,r.id,"linkbtn")}<small>${escape(r.customer)} · ${escape(r.due)} 到期</small><small>上门回收：${pickupAddress(r.address,r.contact)}</small></div>${dueBadge(r)}</div>`).join(""):
        empty("✓","目前没有到期提醒","进入提醒期的租单会出现在这里。");
    return `<div class="stats">${stat("出租中",running.length,"台","共管理 "+state.devices.length+" 台主机","▤","hero")}${stat("空闲设备",free,"台","可立即登记出租","＋")}${stat("待处理提醒",alerts.length,"笔","其中 "+alerts.filter(r=>r.days<0).length+" 笔已逾期","◷")}</div>
        ${rentOverview()}
        <div class="layout"><section class="panel"><div class="panel-head"><h2>当前出租</h2>${btn("active-list","查看租单","","linkbtn")}</div>${main}</section><section class="panel"><div class="panel-head"><h2>到期提醒</h2>${alerts.length?btn("alert-list","查看全部","","linkbtn"):""}</div>${reminders}<p class="reminder-note">按每笔租单设置的提前天数提醒，归还后自动移出。</p></section></div>`;
}
function collection(){
    const modes=tab==="devices"?[["all","全部状态"],["free","空闲"],["busy","出租中"]]:[["all","全部租单"],["active","出租中"],["alert","待提醒"],["history","已归还"]];
    return `<section class="panel"><div class="search-row"><input id="search" type="search" aria-label="搜索" placeholder="${tab==="devices"?"搜索设备编号、机型或序列号":"搜索设备、承租人、联系方式或地址"}" value="${escape(query)}"><select id="filter" aria-label="筛选状态">${modes.map(([v,t])=>`<option value="${v}" ${v===filter?"selected":""}>${t}</option>`).join("")}</select></div><div id="results">${results()}</div></section>`;
}
function results(){
    const match=(...values)=>values.join(" ").toLowerCase().includes(query.trim().toLowerCase());
    const nothing=empty("⌕","没有符合条件的记录","可调整筛选条件，或添加新记录。");
    if(tab==="devices"){
        const ds=state.devices.filter(d=>(filter==="all"||(filter==="busy")===busy(d.id))&&match(d.name,d.model,d.serial));
        return ds.length?`<div class="devices">${ds.map(d=>`<article class="device"><div class="panel-head"><h3>${escape(d.name)}</h3>${busy(d.id)?badge("出租中"):badge("空闲","ok")}</div><div class="spec">${escape(spec(d))}</div><div class="entry">${btn("edit-device","查看 / 编辑",d.id,"linkbtn")}${busy(d.id)?btn("detail","当前租单",active().find(r=>r.device===d.id).id,"linkbtn"):btn("new-lease","登记出租",d.id,"linkbtn")}</div></article>`).join("")}</div>`:nothing;
    }
    const rs=state.leases.filter(r=>(filter==="all"||(filter==="active"&&!r.returned)||(filter==="alert"&&r.alert)||(filter==="history"&&r.returned))&&match(r.snapshot.name,r.customer,r.contact,r.address));
    if(!rs.length) return nothing;
    const actions = r => btn("detail","详情",r.id,"linkbtn") +
        (r.returned ? "" : btn("renew","续租",r.id,"linkbtn")+btn("return","归还",r.id,"linkbtn"));
    const table = `<div class="tablewrap lease-table"><table><thead><tr>${["设备 / 承租人","上门回收地址","租期","租金","状态","操作"].map(t=>`<th>${t}</th>`).join("")}</tr></thead><tbody>${rs.map(r=>`<tr><td><strong>${escape(r.snapshot.name)}</strong><br>${escape(r.customer)}</td><td class="pickup-address">${pickupAddress(r.address,r.contact)}</td><td>${escape(r.start)} 至<br>${escape(r.due)}</td><td>${money(r.fee)}</td><td>${dueBadge(r)}</td><td>${actions(r)}</td></tr>`).join("")}</tbody></table></div>`;
    const cards = rs.map(r=>`<article class="lease-card">
        <header class="lease-card-head"><div><h2>${escape(r.snapshot.name)}</h2><p>${escape(r.customer)}</p></div>${dueBadge(r)}</header>
        <dl class="lease-card-facts"><div><dt>起租日</dt><dd>${escape(r.start)}</dd></div><div><dt>约定到期日</dt><dd>${escape(r.due)}</dd></div><div><dt>租金</dt><dd>${money(r.fee)}</dd></div></dl>
        <div class="lease-card-address"><strong>上门回收地址</strong><div>${pickupAddress(r.address,r.contact)}</div></div>
        <footer class="lease-card-actions">${actions(r)}</footer>
    </article>`).join("");
    return table+`<div class="lease-cards">${cards}</div>`;
}
function modal(title,body){
    $("#dialog-title").textContent=title;$("#dialog-body").innerHTML=body;
    if(!dlg.open)dlg.showModal();
    $("#close").focus({preventScroll:true});
    dlg.scrollTop=0;
}
const input=(key,title,value="",type="text",attrs="",wide=false)=>`<label class="${wide?"full":""}">${title}<input name="${key}" type="${type}" value="${escape(value)}" ${attrs}></label>`;
const area=(key,title,value="")=>`<label class="full">${title}<textarea name="${key}" maxlength="1500">${escape(value)}</textarea></label>`;
const select=(key,title,values,current)=>`<label>${title}<select name="${key}" required>${values.map(([v,t])=>`<option value="${escape(v)}" ${String(v)===String(current)?"selected":""}>${escape(t)}</option>`).join("")}</select></label>`;
const options=vals=>vals.map(v=>[v,v]);
const tip=t=>`<p class="note">${escape(t)}</p>`;
function form(title,fields,endpoint,meta={},submit="保存",note=""){
    modal(title,`${note?tip(note):""}<form><div class="form-grid">${fields}</div><div class="form-error" role="alert"></div><div class="form-end">${btn("dismiss","取消")}<button class="primary" type="submit">${submit}</button></div></form>`);
    const f=dlg.querySelector("form");
    f.onsubmit=async e=>{
        e.preventDefault();
        const button=f.querySelector("[type=submit]");button.disabled=true;
        try{
            const res=await fetch(endpoint,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({...Object.fromEntries(new FormData(f)),...meta})});
            const result=await res.json();
            if(!res.ok)throw Error(result.error||"保存失败。");
            dlg.close();await load();notify("已保存");
        }catch(err){f.querySelector(".form-error").textContent=err.message||"保存失败，请重试。";}
        finally{button.disabled=false;}
    };
}
const meta=r=>r?{id:r.id,version:r.version}:{};
function editDevice(d){
    const capacities = ["1TB","800G"];
    const previous = (d?.storage || "1TB").replace(/\s/g,"").toUpperCase().replace(/^800GB$/,"800G");
    const capacityOptions = options(capacities);
    if (!capacities.includes(previous)) capacityOptions.unshift([d.storage,"保留原记录 · "+d.storage]);
    form(d?"设备档案":"添加设备",input("name","设备编号 / 名称 *",d?.name,"text",'required maxlength="80" placeholder="例如 PS5-01"')+
        select("storage","存储容量",capacityOptions,capacities.includes(previous)?previous:d.storage)+
        input("pads","手柄数量",d?.pads??1,"number",'min="0" max="24" required')+input("serial","主机序列号",d?.serial)+area("extras","随附配件 / 设备备注",d?.extras),"/api/device",meta(d));
}
function shiftDate(iso,by){const d=new Date(iso+"T12:00:00Z");d.setUTCDate(d.getUTCDate()+by);return d.toISOString().slice(0,10);}
function monthLater(iso){
    const target = new Date(iso+"T12:00:00Z");
    const day = target.getUTCDate();
    target.setUTCMonth(target.getUTCMonth()+2,0);
    target.setUTCDate(Math.min(day,target.getUTCDate()));
    return target.toISOString().slice(0,10);
}
const currencyAttrs='min="0" step="0.01" max="99999999"';
function editLease(r,id){
    const ds=state.devices.filter(d=>!busy(d.id));
    if(!r&&!ds.length){
        modal("登记出租",tip(state.devices.length?"所有设备都在出租中。归还一台设备或添加新设备后即可出租。":"请先添加一台设备，记录主机配置和随附配件。")+btn("new-device","添加设备","","primary"));return;
    }
    const fields=(r?"":select("device","出租设备 *",ds.map(d=>[d.id,d.name]),id||ds[0].id))+
        input("customer","承租人 / 昵称 *",r?.customer,"text",'required maxlength="100"')+
        input("contact","联系方式",r?.contact,"text",'maxlength="160" placeholder="手机号或微信"')+
        input("address","上门回收地址 *",r?.address,"text",'required maxlength="1500" placeholder="输入城市、小区或详细地址"',true)+
        input("start","起租日 *",r?.start||state.today,"date",`required max="${state.today}"`)+
        input("due","约定到期日 *",r?.due||monthLater(state.today),"date",'required')+
        input("lead","提前提醒（天）",r?.lead??3,"number",'required min="0" max="30"')+
        input("fee","本单总租金（元）",r?r.fee/100:"","number",currencyAttrs)+
        area("notes","交付配件 / 租单备注",r?.notes);
    form(r?"编辑租单":"登记出租",fields,"/api/lease",meta(r),"保存租单",r?r.snapshot.name:"保存时会同时记录主机当时的配置。");
    const {start,due}=dlg.querySelector("form").elements;
    let automatic=!r;
    due.min=start.value;
    due.addEventListener("input",()=>{automatic=!r && (!due.value || (start.value && due.value===monthLater(start.value)));});
    start.addEventListener("change",()=>{
        due.min=start.value;
        if(start.value && automatic) due.value=monthLater(start.value);
    });
}
function renew(r){
    form("办理续租",input("due","新的到期日 *",monthLater(r.days<0?state.today:r.due),"date",`required min="${shiftDate(r.due,1)}"`)+input("extra","追加租金（元）","","number",currencyAttrs),"/api/renew",meta(r),"确认续租",`${r.snapshot.name} · ${r.customer}，原到期日 ${r.due}。追加租金会计入本单总租金。`);
}
function returnLease(r){
    form("登记归还",input("returned","实际归还日 *",state.today,"date",`required min="${r.start}" max="${state.today}"`)+area("return_note","配件检查 / 归还备注"),"/api/return",meta(r),"确认已归还",`${r.snapshot.name} · ${r.customer}。请核对 ${spec(r.snapshot)}，随附配件：${r.snapshot.extras||"未填写"}。上门回收地址：${r.address || "待补充"}。${r.deposit ? "历史押金 "+money(r.deposit)+"。" : ""}`);
}
function detail(r){
    const dl=pairs=>`<dl class="details">${pairs.map(([k,v])=>`<dt>${k}</dt><dd>${escape(v||"—")}</dd>`).join("")}</dl>`;
    modal("租单详情",`<div class="note"><strong>上门回收地址</strong><br>${pickupAddress(r.address,r.contact)}</div>`+dl([["设备",r.snapshot.name],["承租人",r.customer],["联系方式",r.contact],["租期",`${r.start} 至 ${r.due}`],["状态",r.returned?`已于 ${r.returned} 归还`:dueText(r)],["提醒",`提前 ${r.lead} 天`],["总租金",money(r.fee)],...(r.deposit?[["历史押金",money(r.deposit)]]:[]),["租单备注",r.notes]])+
        "<h3>交付时的设备配置</h3>"+dl([["主机配置",spec(r.snapshot)],["序列号",r.snapshot.serial],["随附配件",r.snapshot.extras],...(r.returned?[["归还备注",r.return_note]]:[])])+
        (r.returned?"":`<div class="actions section-actions">${btn("edit-lease","编辑租单",r.id)}${btn("renew","续租",r.id)}${btn("return","登记归还",r.id,"primary")}</div>`));
}
document.addEventListener("click",e=>{
    const b=e.target.closest("[data-act]");if(!b)return;
    const id=Number(b.dataset.id),a=b.dataset.act;
    if(a in label)go(a);
    else if(a==="active-list")go("leases","active");
    else if(a==="alert-list")go("leases","alert");
    else if(a==="reload")load();
    else if(a==="dismiss")dlg.close();
    else if(a==="new-device"||a==="edit-device")editDevice(device(id));
    else if(a==="new-lease")editLease(null,id);
    else if(a==="edit-lease")editLease(lease(id));
    else if(a==="renew")renew(lease(id));
    else if(a==="return")returnLease(lease(id));
    else if(a==="detail")detail(lease(id));
});
$("#close").onclick=()=>dlg.close();
document.addEventListener("input",e=>{if(e.target.id==="search"){query=e.target.value;$("#results").innerHTML=results();}});
document.addEventListener("change",e=>{if(e.target.id==="filter"){filter=e.target.value;$("#results").innerHTML=results();}});
function refreshIdle(){if(!document.hidden&&!dlg.open&&!["search","filter"].includes(document.activeElement?.id))load();}
document.addEventListener("visibilitychange",refreshIdle);setInterval(refreshIdle,60000);load();
