# OpenVPN Web Manager

[English](README.en.md) | [简体中文](README.md) | **繁體中文**

一個給 OpenVPN 用的輕量 Web 管理面板：**帳號密碼驗證 + 帳號/群組管理 + 線上狀態 + 伺服器設定 + 用戶端設定一鍵下發**。

後端只依賴 Python 3 標準函式庫（零第三方依賴），前端原生 HTML/CSS/JS，單檔案後端 + 靜態頁面，適合跑在 NAS、軟路由、小主機上的 Docker 裡。

> 最初為 Synology NAS 上的 OpenVPN 容器編寫，已在 Docker 24.0.2 環境實際運行驗證。

## 致謝 / Credits

本專案的 VPN 伺服器能力來自以下開源專案，本專案**只新增了 Web 管理面板與帳號驗證邏輯**，沒有重新實作 VPN：

- **[hwdsl2/docker-openvpn](https://github.com/hwdsl2/docker-openvpn)** —— 本專案使用的基礎映像
  `hwdsl2/openvpn-server`（Alpine + OpenVPN + EasyRSA，自動 PKI 初始化）由 **HWDSL2** 開發維護。
  感謝作者及所有貢獻者。本專案與 hwdsl2 無隸屬關係，僅使用其公開發布的映像。
- **[OpenVPN](https://openvpn.net/community/)** —— 實際的 VPN 伺服器與用戶端實作。
- **[EasyRSA](https://github.com/OpenVPN/easy-rsa)** —— 憑證簽發工具（由上游映像內建）。
- **[python:3.11-alpine](https://hub.docker.com/_/python)** —— 管理面板的基礎映像，由 Docker 官方維護。

如果這些上游專案對你有幫助，請也給它們點個 Star ⭐。

---

## 功能

- **使用者名稱密碼驗證**：用戶端不需要個人憑證，帳號即憑證（`verify-client-cert none` + `auth-user-pass-verify`）。
- **儀表板**：服務狀態、啟動時間、VPN 閘道/網段、上下行總流量、目前線上用戶端（即時速率、連線時長、用戶端 IP、VPN IP）。
- **線上操作**：中斷連線（management 介面 `kill`）、封鎖網路（容器內 iptables DROP）、限速（容器內 tc）。
- **帳號管理**：
  - 姓名、帳號、密碼（可隨機產生）、有效期（按天數或指定到期日）
  - 群組（樹狀結構，含預設群組）、固定 IP、同帳號上線數上限
  - 啟用/停用、手機號碼、多行備註
  - 搜尋、分頁、一鍵下載 `.ovpn`
  - 編輯視窗顯示目前密碼；可依目前篩選與分頁匯出本頁帳號為 CSV（含密碼）
- **群組管理**：樹狀群組、排序、改名、刪除（預設群組不可刪）。
- **伺服器設定**：連接埠、通訊協定、VPN 網段、最大連線數、keepalive、推送路由等線上修改；也可直接編輯 `server.conf`。
- **用戶端設定**：統一維護 `remote` 位址，依目前 `server.conf` 的連接埠/通訊協定即時產生 `.ovpn`（內含 CA 與 tls-crypt 金鑰）。
- **連線歷史 / 操作稽核**：SQLite 記錄連線流水與所有管理操作。
- **憑證備份**：一鍵打包 CA、伺服器憑證、金鑰、帳號資料庫、設定（下載後請妥善保管）。
- **管理員**：預設帳號 + 登入後修改密碼；登入頁內建「忘記密碼？」提示與容器內重設指令。

---

## 架構

```
                    ┌─────────────────────────────┐
  瀏覽器 ──HTTP──▶  │  openvpn-manager            │
                    │  python:3.11-alpine         │
                    │  app.py + static/           │
                    │  :8089                      │
                    └───────┬──────────┬──────────┘
                            │          │ /var/run/docker.sock
                 共用資料卷 │          │ (restart / exec iptables、tc)
                            ▼          ▼
                    ┌─────────────────────────────┐
                    │  openvpn                    │
                    │  hwdsl2/openvpn-server      │
                    │  UDP 1194 / tun             │
                    │  /etc/openvpn               │
                    └─────────────────────────────┘
```

- 兩個容器使用 **host 網路**（管理連接埠與 VPN 連接埠直接監聽主機）。
- `openvpn` 與 `openvpn-manager` **共用同一個 `/etc/openvpn` 資料卷**。
- `openvpn-manager` 掛載 `docker.sock`，用於重新啟動 VPN 容器、在容器內執行 `iptables`/`tc`。
- manager 重新啟動不影響 VPN；重新啟動 `openvpn` 容器會中斷所有用戶端。

---

## 目錄結構

```
.
├── app/
│   ├── app.py                 # 後端（HTTP API + 監控 + Docker 控制）
│   ├── verify.sh              # OpenVPN auth-user-pass-verify 腳本
│   ├── reset-pass.sh          # 在容器內重設管理員密碼的腳本
│   └── static/
│       ├── index.html
│       └── app.js
├── config/
│   └── server.conf.example    # 伺服器設定範本（密碼驗證）
├── tools/
│   └── dds.py                 # 無 docker CLI 時透過 docker.sock 操作容器的小工具
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── README.md                 # 简体中文（預設）
├── README.en.md              # English
└── README.zh-TW.md
```

---

## 快速開始

### 1. 準備目錄

```bash
git clone <this-repo> openvpn-web-manager
cd openvpn-web-manager
mkdir -p data
```

### 2. 啟動 OpenVPN 容器，產生憑證

```bash
docker compose up -d openvpn
docker compose logs -f openvpn     # 等待 CA / 伺服器憑證產生完成
```

首次啟動後，`data/` 下應出現 `server/ca.crt`、`server/server.crt`、`server/server.key`、`server/dh.pem`、`server/tc.key` 等檔案。

> 不同版本的 `hwdsl2/openvpn-server` 初始化方式可能略有差異，若目錄結構不同，請以映像文件為準，並相應調整 `server.conf` 中的路徑。

### 3. 寫入密碼驗證設定

```bash
# 伺服器設定：連接埠 / 網段 / 驗證腳本等
cp config/server.conf.example data/server/server.conf

# 驗證腳本必須可執行
cp app/verify.sh data/verify.sh
chmod 755 data/verify.sh

# 空帳號資料庫（也可以在面板裡直接新建第一個帳號）
touch data/accounts.tsv
```

### 4. 啟動管理面板

```bash
cp .env.example .env
# 編輯 .env：至少修改 OVPN_ADMIN_PASS 和 OVPN_PUBLIC_ADDR
docker compose up -d --build manager
```

已發布預建置映像：`chenchenxixi/openvpn-web-manager:latest`（Docker Hub）。不想在本機建置可直接使用：

```bash
docker pull chenchenxixi/openvpn-web-manager:latest
OVPN_MANAGER_IMAGE=chenchenxixi/openvpn-web-manager:latest docker compose up -d --no-build manager
```

開啟 `http://<主機IP>:8089`，用 `.env` 裡的管理員帳號登入。

### 5. 新建帳號並下發設定

1. 在「帳號管理」新建帳號（密碼可留空自動隨機產生，建立後會顯示一次）。
2. 在「用戶端設定」填寫用戶端要連線的位址（區域網路 IP / 公網 IP / DDNS 網域）。
3. 點帳號列的「.ovpn」下載設定，匯入 OpenVPN 用戶端即可。

> 外網存取需要在路由器/防火牆上把 **UDP 1194** 轉送到主機；改連接埠後用戶端設定裡的連接埠會自動跟隨 `server.conf`。

---

## 環境變數

| 變數 | 預設值 | 說明 |
|---|---|---|
| `OVPN_DATA_DIR` | `/etc/openvpn` | 資料目錄（與 openvpn 容器共用） |
| `OVPN_WEB_PORT` | `8089` | 管理面板監聽連接埠 |
| `OVPN_ADMIN_USER` | `admin` | 首次初始化時建立的管理員帳號 |
| `OVPN_ADMIN_PASS` | `admin123` | 首次初始化時的管理員密碼（**務必修改**） |
| `OVPN_PUBLIC_ADDR` | 空 | 用戶端 `.ovpn` 的預設 `remote` 位址 |
| `OVPN_CONTAINER` | `openvpn` | VPN 容器名稱（用於重新啟動/exec） |
| `OVPN_MGMT_HOST` | `127.0.0.1` | OpenVPN management 介面位址 |
| `OVPN_MGMT_PORT` | `7505` | OpenVPN management 介面連接埠 |
| `DOCKER_HOST` / socket | `/var/run/docker.sock` | 程式內固定使用該 socket |

管理員帳號/密碼只在**資料庫首次初始化**時寫入；之後修改請用面板右上角「修改密碼」。

如果忘記了管理員密碼，在 `openvpn-manager` 容器內執行以下指令即可重設（把 `新密碼` 換成至少 6 位的新密碼）：

```sh
sh /etc/openvpn/reset-pass.sh 新密碼
```

等價於 `python3 /app/app.py reset-password 新密碼`。

---

## 帳號與驗證

`accounts.tsv` 以 Tab 分隔，共 11 欄：

```
username  pass_hash  expire_ts  group  fixed_ip  max_online  name  enabled  phone  remark  password
```

| 欄 | 說明 |
|---|---|
| 1 | 帳號 |
| 2 | 密碼 SHA-256（hex） |
| 3 | 到期時間戳（秒），`0` 表示永不過期 |
| 4 | 群組 id |
| 5 | 固定 VPN IP（可空） |
| 6 | 同帳號上線數上限 |
| 7 | 姓名 |
| 8 | 是否啟用（`1`/`0`） |
| 9 | 手機號碼 |
| 10 | 備註（JSON 編碼，支援多行） |
| 11 | 明文密碼（供管理頁檢視/匯出；此欄出現前建立的舊帳號為空） |

`app/verify.sh` 在 OpenVPN 驗證階段讀取該檔案：檢查帳號存在、已啟用、密碼雜湊、是否過期。第 11 欄僅用於管理頁顯示與匯出密碼，`verify.sh` 仍只驗證第 2 欄雜湊；舊帳號該欄為空，需在編輯視窗重設一次密碼後才能檢視。固定 IP 由 `ccd/<username>` 下發（`ifconfig-push`）。

> 注意：固定 IP 使用 `topology subnet`，`ifconfig-push` 的遮罩需與 VPN 網段一致；修改 VPN 網段後要同步更新所有固定 IP 帳號。

---

## 伺服器設定

`server.conf` 中由面板管理的常用項目：

- `port` / `proto`
- `server <network> <netmask>`（支援 CIDR 輸入，儲存時自動轉換）
- `max-clients`
- `keepalive <interval> <retry>`
- `push "route ..."`（推送路由，支援 CIDR）
- `push "redirect-gateway def1 bypass-dhcp"`（全域代理開關）

說明：

- `topology subnet` 模式下，VPN 閘道固定為網段第一個位址（如 `10.8.0.0/24` → `10.8.0.1`），沒有獨立可設指令，面板會自動推導。
- 儲存設定後需重新啟動 VPN 服務才生效；重新啟動會中斷線上用戶端。
- 驗證相關行（`auth-user-pass-verify`、`verify-client-cert none`、`username-as-common-name`、`client-config-dir`、`status`、`management`）不建議刪除，面板會做檢查。

---

## API 概覽

除 `/api/login` 外均需要 `Authorization: Bearer <token>`。

| 方法 | 路徑 | 說明 |
|---|---|---|
| POST | `/api/login` | 登入，回傳 token |
| POST | `/api/logout` | 登出 |
| GET | `/api/overview` | 儀表板資料 |
| GET | `/api/clients` | 線上用戶端 |
| POST | `/api/client/<cn>/<action>` | `kill` / `block` / `unblock` / `limit` |
| GET/POST | `/api/accounts` | 帳號列表 / 新建 |
| GET | `/api/accounts/export` | 依目前篩選與分頁匯出本頁帳號 CSV（含密碼） |
| GET | `/api/accounts/<username>` | 帳號詳情（含密碼） |
| PUT/DELETE | `/api/accounts/<username>` | 修改 / 刪除 |
| GET | `/api/accounts/<username>/ovpn` | 下載該帳號 `.ovpn` |
| GET/POST | `/api/groups` | 群組列表 / 新建 |
| PUT/DELETE | `/api/groups/<gid>` | 修改 / 刪除群組 |
| POST | `/api/groups/sort` | 群組排序 |
| GET/POST | `/api/config` | 讀取 / 儲存 server.conf 結構化設定 |
| POST | `/api/service/restart` | 重新啟動 VPN 容器 |
| GET | `/api/history` | 連線歷史 |
| GET | `/api/logs` | 操作稽核 |
| GET/POST | `/api/settings` | 系統設定 |
| GET/POST | `/api/clientcfg` | 用戶端統一 remote 位址 |
| GET | `/api/clientcfg/ovpn` | 下載通用 `client.ovpn` |
| POST | `/api/change_pass` | 修改管理員密碼 |
| GET | `/api/cert/backup` | 下載憑證/帳號資料庫備份 tar.gz |

---

## 安全須知

這是一個**內網管理工具**，請務必注意：

1. **不要直接暴露到公網**。如確需遠端管理，請放在 HTTPS 反向代理之後，並加上存取控制（VPN、IP 白名單、Basic Auth 等）。
2. **立即修改預設管理員密碼**（`admin123`），建議透過 `OVPN_ADMIN_PASS` 指定強密碼。
3. 掛載 `docker.sock` 等價於主機 root 權限，請限制容器與面板的存取範圍。
4. 憑證備份包內含 **CA 私鑰、伺服器私鑰、帳號資料庫**，下載後請離線妥善保管，不要提交到程式碼倉庫。
5. `.ovpn` 內含 CA 憑證與 tls-crypt 金鑰，等同於伺服器信任憑證，不要公開分享。
6. 帳號密碼第 2 欄使用 SHA-256 儲存（與 OpenVPN `verify.sh` 檢查方式一致），未加鹽；第 11 欄另存明文密碼供管理頁檢視與匯出，請據此限制資料目錄與備份的存取權限。本專案定位是輕量內網工具，不建議用於高安全要求場景。

倉庫的 `.gitignore` 已排除憑證、金鑰、帳號資料庫、資料庫、日誌與 `.ovpn` 檔案，提交前仍建議自行檢查。

---

## 已知限制 / 注意事項

- **status 日誌格式**：同時相容 OpenVPN status v1（`CLIENT LIST` + `ROUTING TABLE`）與 v3（`CLIENT_LIST`）。只認 v3 會導致線上列表與連線歷史為空。
- **連線歷史去重**：不能只靠記憶體去重（manager 重新啟動會重複插入同一連線），應以資料庫中未關閉記錄與 `connected_since` 比對。
- **時間戳**：容器時區通常為 UTC，解析 status 時間需按 UTC 換算。
- **修改網段**：已下發的固定 IP、`ccd` 檔案、用戶端設定都需要同步調整。
- **重複登入**：`duplicate-cn` 允許同一帳號多裝置同時上線，配合帳號的「上線數上限」使用。
- **無 docker CLI 場景**：`tools/dds.py` 可直接透過 `docker.sock` 執行 `ps / mounts / exec / cpout / cpin`，方便在容器內維護。

---

## 開發

```bash
# 本機跑後端（不需要真實 OpenVPN，僅調 UI/API 時可用）
OVPN_DATA_DIR=/tmp/ovpn-data OVPN_WEB_PORT=8089 python3 app/app.py
```

管理頁面在 `app/static/`，改完重新整理即可（後端對靜態資源停用了快取）。

---

## License

本倉庫自身程式碼採用 **MIT License**（見 `LICENSE`）。

需要注意：`hwdsl2/openvpn-server` 映像、OpenVPN、EasyRSA 等第三方元件**不適用**本倉庫的 MIT 授權，它們各自遵循上游的授權條款；本專案僅以容器方式引用，不重新散布其程式碼。使用前請閱讀上游專案的授權條款。
