# OpenVPN Web Manager

[English](README.en.md) | **简体中文** | [繁體中文](README.zh-TW.md)

一个给 OpenVPN 用的轻量 Web 管理面板：**账号密码认证 + 账号/分组管理 + 在线状态 + 服务端配置 + 客户端配置一键下发**。

后端只依赖 Python 3 标准库（零第三方依赖），前端原生 HTML/CSS/JS，单文件后端 + 静态页面，适合跑在 NAS、软路由、小主机上的 Docker 里。

> 最初为群晖 NAS 上的 OpenVPN 容器编写，已在 Docker 24.0.2 环境实际运行验证。

## 致谢 / Credits

本项目的 VPN 服务端能力来自以下开源项目，本项目**只新增了 Web 管理面板与账号认证逻辑**，没有重新实现 VPN：

- **[hwdsl2/docker-openvpn](https://github.com/hwdsl2/docker-openvpn)** —— 本项目使用的基础镜像
  `hwdsl2/openvpn-server`（Alpine + OpenVPN + EasyRSA，自动 PKI 初始化）由 **HWDSL2** 开发维护。
  感谢作者及所有贡献者。本项目与 hwdsl2 无隶属关系，仅使用其公开发布的镜像。
- **[OpenVPN](https://openvpn.net/community/)** —— 实际的 VPN 服务端与客户端实现。
- **[EasyRSA](https://github.com/OpenVPN/easy-rsa)** —— 证书签发工具（由上游镜像内置）。
- **[python:3.11-alpine](https://hub.docker.com/_/python)** —— 管理面板的基础镜像，由 Docker 官方维护。

如果这些上游项目对你有帮助，请也给它们点个 Star ⭐。

---

## 功能

- **用户名密码认证**：客户端不需要个人证书，账号即凭证（`verify-client-cert none` + `auth-user-pass-verify`）。
- **仪表盘**：服务状态、启动时间、VPN 网关/网段、上下行总流量、当前在线客户端（实时速率、连接时长、客户端 IP、VPN IP）。
- **在线操作**：断开连接（management 接口 `kill`）、禁网（容器内 iptables DROP）、限速（容器内 tc）。
- **账号管理**：
  - 姓名、账号、密码（可随机生成）、有效期（按天数或指定到期日）
  - 分组（树形结构，带默认分组）、固定 IP、同账号在线数上限
  - 启用/停用、手机号、多行备注
  - 搜索、分页、一键下载 `.ovpn`
  - 编辑弹窗显示当前密码；可按当前筛选与分页导出本页账号为 CSV（含密码）
- **分组管理**：树形分组、排序、改名、删除（默认分组不可删）。
- **服务端配置**：端口、协议、VPN 网段、最大连接数、keepalive、推送路由等在线修改；也可直接编辑 `server.conf`。
- **客户端配置**：统一维护 `remote` 地址，按当前 `server.conf` 的端口/协议实时生成 `.ovpn`（内含 CA 与 tls-crypt 密钥）。
- **连接历史 / 操作审计**：SQLite 记录连接流水与所有管理操作。
- **证书备份**：一键打包 CA、服务端证书、密钥、账号库、配置（下载后请妥善保管）。
- **管理员**：默认账号 + 登录后修改密码；登录页内置「忘记密码？」提示与容器内重置命令。

---

## 架构

```
                    ┌─────────────────────────────┐
  浏览器 ──HTTP──▶  │  openvpn-manager            │
                    │  python:3.11-alpine         │
                    │  app.py + static/           │
                    │  :8089                      │
                    └───────┬──────────┬──────────┘
                            │          │ /var/run/docker.sock
                 共享数据卷 │          │ (restart / exec iptables、tc)
                            ▼          ▼
                    ┌─────────────────────────────┐
                    │  openvpn                    │
                    │  hwdsl2/openvpn-server      │
                    │  UDP 1194 / tun             │
                    │  /etc/openvpn               │
                    └─────────────────────────────┘
```

- 两个容器使用 **host 网络**（管理端口与 VPN 端口直接监听宿主机）。
- `openvpn` 与 `openvpn-manager` **共享同一个 `/etc/openvpn` 数据卷**。
- `openvpn-manager` 挂载 `docker.sock`，用于重启 VPN 容器、在容器内执行 `iptables`/`tc`。
- manager 重启不影响 VPN；重启 `openvpn` 容器会断开所有客户端。

---

## 目录结构

```
.
├── app/
│   ├── app.py                 # 后端（HTTP API + 监控 + Docker 控制）
│   ├── verify.sh              # OpenVPN auth-user-pass-verify 脚本
│   ├── reset-pass.sh          # 在容器内重置管理员密码的脚本
│   └── static/
│       ├── index.html
│       └── app.js
├── config/
│   └── server.conf.example    # 服务端配置模板（密码认证）
├── tools/
│   └── dds.py                 # 无 docker CLI 时通过 docker.sock 操作容器的小工具
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── README.md                 # 简体中文（默认）
├── README.en.md              # English
└── README.zh-TW.md
```

---

## 快速开始

### 1. 准备目录

```bash
git clone <this-repo> openvpn-web-manager
cd openvpn-web-manager
mkdir -p data
```

### 2. 启动 OpenVPN 容器，生成证书

```bash
docker compose up -d openvpn
docker compose logs -f openvpn     # 等待 CA / 服务端证书生成完成
```

首次启动后，`data/` 下应出现 `server/ca.crt`、`server/server.crt`、`server/server.key`、`server/dh.pem`、`server/tc.key` 等文件。

> 不同版本的 `hwdsl2/openvpn-server` 初始化方式可能略有差异，若目录结构不同，请以镜像文档为准，并相应调整 `server.conf` 中的路径。

### 3. 写入密码认证配置

```bash
# 服务端配置：端口 / 网段 / 认证脚本等
cp config/server.conf.example data/server/server.conf

# 认证脚本必须可执行
cp app/verify.sh data/verify.sh
chmod 755 data/verify.sh

# 空账号库（也可以在面板里直接新建第一个账号）
touch data/accounts.tsv
```

### 4. 启动管理面板

```bash
cp .env.example .env
# 编辑 .env：至少修改 OVPN_ADMIN_PASS 和 OVPN_PUBLIC_ADDR
docker compose up -d --build manager
```

已发布预构建镜像：`chenchenxixi/openvpn-web-manager:latest`（Docker Hub）。不想本地构建可以直接用：

```bash
docker pull chenchenxixi/openvpn-web-manager:latest
OVPN_MANAGER_IMAGE=chenchenxixi/openvpn-web-manager:latest docker compose up -d --no-build manager
```

打开 `http://<宿主机IP>:8089`，用 `.env` 里的管理员账号登录。

### 5. 新建账号并下发配置

1. 在「账号管理」新建账号（密码可留空自动随机生成，创建后会显示一次）。
2. 在「客户端配置」填写客户端要连接的地址（局域网 IP / 公网 IP / DDNS 域名）。
3. 点账号行的「.ovpn」下载配置，导入 OpenVPN 客户端即可。

> 外网访问需要在路由器/防火墙上把 **UDP 1194** 转发到宿主机；改端口后客户端配置里的端口会自动跟随 `server.conf`。

---

## 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `OVPN_DATA_DIR` | `/etc/openvpn` | 数据目录（与 openvpn 容器共享） |
| `OVPN_WEB_PORT` | `8089` | 管理面板监听端口 |
| `OVPN_ADMIN_USER` | `admin` | 首次初始化时创建的管理员账号 |
| `OVPN_ADMIN_PASS` | `admin123` | 首次初始化时的管理员密码（**务必修改**） |
| `OVPN_PUBLIC_ADDR` | 空 | 客户端 `.ovpn` 的默认 `remote` 地址 |
| `OVPN_CONTAINER` | `openvpn` | VPN 容器名（用于重启/exec） |
| `OVPN_MGMT_HOST` | `127.0.0.1` | OpenVPN management 接口地址 |
| `OVPN_MGMT_PORT` | `7505` | OpenVPN management 接口端口 |
| `DOCKER_HOST` / socket | `/var/run/docker.sock` | 代码内固定使用该 socket |

管理员账号/密码只在**数据库首次初始化**时写入；之后修改请用面板右上角「修改密码」。

如果忘记了管理员密码，在 `openvpn-manager` 容器内执行下面命令即可重置（把 `新密码` 换成至少 6 位的新密码）：

```sh
sh /etc/openvpn/reset-pass.sh 新密码
```

等价于 `python3 /app/app.py reset-password 新密码`。

---

## 账号与认证

`accounts.tsv` 为制表符分隔，共 11 列：

```
username  pass_hash  expire_ts  group  fixed_ip  max_online  name  enabled  phone  remark  password
```

| 列 | 说明 |
|---|---|
| 1 | 账号 |
| 2 | 密码 SHA-256（hex） |
| 3 | 到期时间戳（秒），`0` 表示永不过期 |
| 4 | 分组 id |
| 5 | 固定 VPN IP（可空） |
| 6 | 同账号在线数上限 |
| 7 | 姓名 |
| 8 | 是否启用（`1`/`0`） |
| 9 | 手机号 |
| 10 | 备注（JSON 编码，支持多行） |
| 11 | 明文密码（供管理页查看/导出；该列出现前创建的旧账号为空） |

`app/verify.sh` 在 OpenVPN 认证阶段读取该文件：校验账号存在、已启用、密码哈希、是否过期。第 11 列仅用于管理页查看与导出密码，`verify.sh` 仍只校验第 2 列哈希；旧账号该列为空，需在编辑弹窗重设一次密码后才能查看。固定 IP 由 `ccd/<username>` 下发（`ifconfig-push`）。

> 注意：固定 IP 使用 `topology subnet`，`ifconfig-push` 的掩码需与 VPN 网段一致；修改 VPN 网段后要同步更新所有固定 IP 账号。

---

## 服务端配置

`server.conf` 中由面板管理的常用项：

- `port` / `proto`
- `server <network> <netmask>`（支持 CIDR 输入，保存时自动转换）
- `max-clients`
- `keepalive <interval> <retry>`
- `push "route ..."`（推送路由，支持 CIDR）
- `push "redirect-gateway def1 bypass-dhcp"`（全局代理开关）

说明：

- `topology subnet` 模式下，VPN 网关恒为网段第一个地址（如 `10.8.0.0/24` → `10.8.0.1`），没有独立可配指令，面板会自动推导。
- 保存配置后需重启 VPN 服务生效；重启会断开在线客户端。
- 认证相关行（`auth-user-pass-verify`、`verify-client-cert none`、`username-as-common-name`、`client-config-dir`、`status`、`management`）不建议删除，面板会做校验。

---

## API 概览

除 `/api/login` 外均需要 `Authorization: Bearer <token>`。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/login` | 登录，返回 token |
| POST | `/api/logout` | 退出 |
| GET | `/api/overview` | 仪表盘数据 |
| GET | `/api/clients` | 在线客户端 |
| POST | `/api/client/<cn>/<action>` | `kill` / `block` / `unblock` / `limit` |
| GET/POST | `/api/accounts` | 账号列表 / 新建 |
| GET | `/api/accounts/export` | 按当前筛选与分页导出本页账号 CSV（含密码） |
| GET | `/api/accounts/<username>` | 账号详情（含密码） |
| PUT/DELETE | `/api/accounts/<username>` | 修改 / 删除 |
| GET | `/api/accounts/<username>/ovpn` | 下载该账号 `.ovpn` |
| GET/POST | `/api/groups` | 分组列表 / 新建 |
| PUT/DELETE | `/api/groups/<gid>` | 修改 / 删除分组 |
| POST | `/api/groups/sort` | 分组排序 |
| GET/POST | `/api/config` | 读取 / 保存 server.conf 结构化配置 |
| POST | `/api/service/restart` | 重启 VPN 容器 |
| GET | `/api/history` | 连接历史 |
| GET | `/api/logs` | 操作审计 |
| GET/POST | `/api/settings` | 系统设置 |
| GET/POST | `/api/clientcfg` | 客户端统一 remote 地址 |
| GET | `/api/clientcfg/ovpn` | 下载通用 `client.ovpn` |
| POST | `/api/change_pass` | 修改管理员密码 |
| GET | `/api/cert/backup` | 下载证书/账号库备份 tar.gz |

---

## 安全须知

这是一个**内网管理工具**，请务必注意：

1. **不要直接暴露到公网**。如确需远程管理，请放在 HTTPS 反向代理之后，并加访问控制（VPN、IP 白名单、Basic Auth 等）。
2. **立即修改默认管理员密码**（`admin123`），建议通过 `OVPN_ADMIN_PASS` 指定强密码。
3. 挂载 `docker.sock` 等价于宿主机 root 权限，请限制容器与面板的访问范围。
4. 证书备份包内含 **CA 私钥、服务端私钥、账号库**，下载后请离线妥善保管，不要提交到代码仓库。
5. `.ovpn` 内含 CA 证书与 tls-crypt 密钥，等同于服务端信任凭证，不要公开分享。
6. 账号密码第 2 列使用 SHA-256 存储（与 OpenVPN `verify.sh` 校验方式一致），未加盐；第 11 列另存明文密码供管理页查看与导出，请相应限制数据目录与备份的访问权限。本项目的定位是轻量内网工具，不建议用于高安全要求场景。

仓库的 `.gitignore` 已排除证书、密钥、账号库、数据库、日志与 `.ovpn` 文件，提交前仍建议自行检查。

---

## 已知限制 / 踩坑记录

- **status 日志格式**：同时兼容 OpenVPN status v1（`CLIENT LIST` + `ROUTING TABLE`）与 v3（`CLIENT_LIST`）。只认 v3 会导致在线列表与连接历史为空。
- **连接历史去重**：不能只靠内存去重（manager 重启会重复插入同一连接），应以数据库中未关闭记录与 `connected_since` 比对。
- **时间戳**：容器时区通常为 UTC，解析 status 时间需按 UTC 换算。
- **修改网段**：已下发的固定 IP、`ccd` 文件、客户端配置都需要同步调整。
- **重复登录**：`duplicate-cn` 允许同一账号多端在线，配合账号的「在线数上限」使用。
- **无 docker CLI 场景**：`tools/dds.py` 可直接通过 `docker.sock` 执行 `ps / mounts / exec / cpout / cpin`，方便在容器内维护。

---

## 开发

```bash
# 本地跑后端（不需要真实 OpenVPN，仅调 UI/API 时可用）
OVPN_DATA_DIR=/tmp/ovpn-data OVPN_WEB_PORT=8089 python3 app/app.py
```

管理页面在 `app/static/`，改完刷新即可（后端对静态资源禁用了缓存）。

---

## License

本仓库自身代码采用 **MIT License**（见 `LICENSE`）。

需要注意：`hwdsl2/openvpn-server` 镜像、OpenVPN、EasyRSA 等第三方组件**不适用**本仓库的 MIT 许可，它们各自遵循上游的许可证；本项目仅以容器方式引用，不重新分发其代码。使用前请阅读上游项目的许可条款。
