# PlayLease · PS5 租赁管家

用来登记 PS5 设备和租单、跟踪到期与续租、安排上门回收的自托管网页应用。

- 记录设备配置、配件和交付时的配置快照。
- 在工作台查看到期提醒、累计租金、本月起租金额和平均每单租金。
- 从租单直接打开高德地图或在手机上拨打联系电话。
- 通过 Tailscale 私人网络从手机访问电脑上的账本。
- 下载 SQLite 数据库备份。

## 本地启动

安装 Docker Desktop 并使用 Linux 容器，然后在项目目录运行：

```sh
docker compose up -d --build --wait
```

电脑访问 [本机工作台](http://127.0.0.1:5185/)。Windows 也可以双击「打开租赁管家.cmd」。

手机访问可在电脑上打开[手机访问设置](http://127.0.0.1:5185/mobile)完成绑定，再用登录同一 Tailscale 账号的手机打开设置页显示的地址。

数据库写入本地的 `data/` 目录。租金概览按租单登记的金额统计，包含续租追加金额，月份按起租日归属。备份与恢复步骤见[使用说明](使用说明.md)。

iPhone 主屏幕图标使用了 [PlayStation 官网的白色 DualSense 产品图](https://www.playstation.com/en-us/accessories/dualsense-wireless-controller/)。
