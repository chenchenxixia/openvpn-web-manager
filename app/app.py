#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OpenVPN Web 管理后端 (Python 标准库零依赖)"""
import http.server, socketserver, json, os, re, sqlite3, hashlib, secrets, time, threading, fcntl, socket, subprocess, http.client, ipaddress, calendar, csv, io, sys
from urllib.parse import urlparse, parse_qs

DATA = os.environ.get("OVPN_DATA_DIR", "/etc/openvpn")   # 数据卷（与 openvpn 容器共享）
TSV = os.path.join(DATA, "accounts.tsv")
STATUS = os.path.join(DATA, "openvpn-status.log")
SRVCONF = os.path.join(DATA, "server", "server.conf")
CCD = os.path.join(DATA, "ccd")
CLIENTS_TT = os.path.join(DATA, "server", "client-common.tt")
CA_CRT = os.path.join(DATA, "server", "ca.crt")
TC_KEY = os.path.join(DATA, "server", "tc.key")
DB = os.path.join(DATA, "manager.db")
GROUPS_FILE = os.path.join(DATA, "groups.json")
OVPN_CONTAINER = os.environ.get("OVPN_CONTAINER", "openvpn")
DOCKER_SOCK = "/var/run/docker.sock"
MGMT_HOST = os.environ.get("OVPN_MGMT_HOST", "127.0.0.1")
MGMT_PORT = int(os.environ.get("OVPN_MGMT_PORT", "7505"))
WEB_PORT = int(os.environ.get("OVPN_WEB_PORT", "8089"))
DEFAULT_ADDR = os.environ.get("OVPN_PUBLIC_ADDR", "")     # 客户端 .ovpn 里的服务器地址
ADMIN_USER = os.environ.get("OVPN_ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("OVPN_ADMIN_PASS", "admin123")
LOCK = threading.Lock()

# ---------- DB ----------
def db():
    conn = sqlite3.connect(DB, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    c = db()
    c.executescript('''CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
    CREATE TABLE IF NOT EXISTS connlog(id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT, vpn_ip TEXT, client_ip TEXT, connected_at INTEGER, disconnected_at INTEGER, rx INTEGER DEFAULT 0, tx INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS auditlog(id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, user TEXT, action TEXT, detail TEXT);''')
    if not c.execute("SELECT v FROM settings WHERE k='admin_user'").fetchone():
        c.execute("INSERT INTO settings VALUES('admin_user',?)", (ADMIN_USER,))
        c.execute("INSERT INTO settings VALUES('admin_pass',?)", (sha256(ADMIN_PASS),))
        c.execute("INSERT INTO settings VALUES('listen_addr',?)", (DEFAULT_ADDR,))
        c.commit()
    c.close()

def sha256(s):
    return hashlib.sha256(s.encode()).hexdigest()

def get_setting(k, d=""):
    c = db(); r = c.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone(); c.close()
    return r["v"] if r else d

def set_setting(k, v):
    c = db(); c.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (k, v)); c.commit(); c.close()

def audit(user, action, detail=""):
    c = db(); c.execute("INSERT INTO auditlog(ts,user,action,detail) VALUES(?,?,?,?)", (int(time.time()), user, action, detail)); c.commit(); c.close()

# ---------- Accounts (TSV) ----------
# 字段: username, pass_hash, expire_ts, group, fixed_ip, max_online, name, enabled(1/0), phone, remark(JSON), password(明文, 供查看/导出; 旧账号为空)
def read_accounts():
    out = []
    if not os.path.exists(TSV): return out
    with open(TSV) as f:
        for line in f:
            line = line.rstrip("\n")
            if not line.strip(): continue
            p = (line.split("\t") + [""] * 11)[:11]
            try:
                remark = json.loads(p[9]) if p[9] else ""
            except Exception:
                remark = p[9]
            out.append({"username": p[0], "pass_hash": p[1], "expire_ts": int(p[2] or 0),
                        "group": p[3], "fixed_ip": p[4] or "0", "max_online": int(p[5] or 1),
                        "name": p[6], "enabled": 0 if p[7] == "0" else 1,
                        "phone": p[8], "remark": remark, "password": p[10]})
    return out

def write_accounts(accs):
    tmp = TSV + ".tmp"
    with open(tmp, "w") as f:
        for a in accs:
            f.write("\t".join([a["username"], a["pass_hash"], str(a["expire_ts"]), a["group"],
                               a["fixed_ip"] or "0", str(a["max_online"]), a["name"],
                               "0" if not a.get("enabled", 1) else "1",
                               a.get("phone") or "", json.dumps(a.get("remark") or "", ensure_ascii=False),
                               a.get("password") or ""]) + "\n")
    os.replace(tmp, TSV)
    os.chmod(TSV, 0o644)

# ---------- Groups (JSON: [{id,name,parent_id,sort}]) ----------
def read_groups():
    if not os.path.exists(GROUPS_FILE): return []
    try:
        g = json.load(open(GROUPS_FILE))
        return g if isinstance(g, list) else []
    except Exception:
        return []

def write_groups(gs):
    with LOCK:
        with open(GROUPS_FILE, "w") as f:
            json.dump(gs, f, ensure_ascii=False, indent=1)
        os.chmod(GROUPS_FILE, 0o644)

def _gid():
    while True:
        gid = "g" + secrets.token_hex(4)
        if not any(g["id"] == gid for g in read_groups()): return gid

def _desc_ids(gs, gid):
    """gid 及其全部后代 id"""
    out = set(); stack = [gid]
    while stack:
        cur = stack.pop()
        for g in gs:
            if g["parent_id"] == cur and g["id"] not in out:
                out.add(g["id"]); stack.append(g["id"])
    return out

def _group_name(gs, gid):
    for g in gs:
        if g["id"] == gid: return g["name"]
    return "未分组"

def _default_gid():
    gs = read_groups()
    for g in gs:
        if g.get("is_default"): return g["id"]
    for g in gs:
        if g["name"] == "default": return g["id"]
    return gs[0]["id"] if gs else None

def ensure_default_group():
    """确保唯一根分组=默认分组（幂等）：
    1) 有且仅有一个默认分组（is_default）；
    2) 默认分组恒为根（parent_id=''）；
    3) 其他任何根级分组一律改为挂到默认分组下，防止出现多个根分组，
       进而导致可删除的根分组被删后账号信息变为「未分组」。"""
    gs = read_groups()
    dg = next((g for g in gs if g.get("is_default")), None)
    if dg is None:
        dg = next((g for g in gs if g["name"] == "default"), None)
    if dg is None and gs:
        dg = gs[0]
    if dg is None:
        gid = _gid()
        gs.append({"id": gid, "name": "默认分组", "parent_id": "", "sort": 0, "is_default": 1})
        write_groups(gs)
        return
    changed = False
    if not dg.get("is_default"):
        dg["is_default"] = 1; changed = True
    if dg.get("parent_id"):
        dg["parent_id"] = ""; changed = True
    for g in gs:
        if g["id"] == dg["id"]: continue
        if not g.get("parent_id"):
            g["parent_id"] = dg["id"]; changed = True
    if changed: write_groups(gs)

def migrate_groups():
    """旧账号 group 存的是分组名，自动升级为分组 id（幂等）"""
    gs = read_groups()
    ids = {g["id"] for g in gs}
    accs = read_accounts()
    changed = False; gchanged = False
    for a in accs:
        grp = (a.get("group") or "").strip()
        if not grp: continue
        if grp not in ids:
            gid = _gid()
            gs.append({"id": gid, "name": grp, "parent_id": "", "sort": len(gs)})
            ids.add(gid); a["group"] = gid; changed = True; gchanged = True
    if gchanged: write_groups(gs)
    if changed: write_accounts(accs)

def sync_ccd(username, fixed_ip):
    path = os.path.join(CCD, username)
    if fixed_ip and fixed_ip != "0":
        with open(path, "w") as f:
            f.write("ifconfig-push %s 255.255.255.0\n" % fixed_ip)
        os.chmod(path, 0o644)
    elif os.path.exists(path):
        os.remove(path)

# ---------- Docker (unix socket) ----------
class UnixConn(http.client.HTTPConnection):
    def __init__(self):
        super().__init__("localhost"); self.unix = DOCKER_SOCK
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); self.sock.connect(self.unix)

def docker_api(method, path, body=None):
    c = UnixConn()
    data = json.dumps(body).encode() if body is not None else None
    c.request(method, path, body=data, headers={"Content-Type": "application/json"} if data else {})
    r = c.getresponse(); out = r.read(); c.close()
    return r.status, out

def docker_exec(container, cmd, env=None):
    st, out = docker_api("POST", "/containers/%s/exec" % container,
                         {"AttachStdout": True, "AttachStderr": True, "Env": env or [], "Cmd": cmd})
    if st != 201: return st, out
    eid = json.loads(out)["Id"]
    docker_api("POST", "/exec/%s/start" % eid, {"Detach": False})
    st2, out2 = docker_api("GET", "/exec/%s/json" % eid)
    code = json.loads(out2).get("ExitCode", -1) if st2 == 200 else -1
    return code, out2

def restart_openvpn():
    return docker_api("POST", "/containers/%s/restart?t=3" % OVPN_CONTAINER)

def container_started_at():
    st, out = docker_api("GET", "/containers/%s/json" % OVPN_CONTAINER)
    if st != 200: return None
    return json.loads(out).get("State", {}).get("StartedAt")

# ---------- Management (kill client) ----------
def mgmt_kill(cn):
    try:
        s = socket.create_connection((MGMT_HOST, MGMT_PORT), timeout=5)
        s.recv(4096)
        s.sendall(("kill %s\n" % cn).encode()); time.sleep(0.3)
        s.close(); return True
    except Exception:
        return False

# ---------- Status ----------
_prev = {}  # cn -> (ts, rx, tx) 速率采样
_traffic_hist = {"rx": 0, "tx": 0}  # 历史累计 (断开的连接流量)

def _ts_to_epoch(s):
    """状态日志时间戳(容器时区=UTC, 'YYYY-MM-DD HH:MM:SS') -> epoch"""
    try:
        return int(calendar.timegm(time.strptime(s.strip(), "%Y-%m-%d %H:%M:%S")))
    except Exception:
        return None

def parse_status():
    clients = []
    if not os.path.exists(STATUS): return clients, {}
    with open(STATUS) as f: lines = f.readlines()
    total = {"rx": 0, "tx": 0}
    now = time.time()
    seen = set()
    rows = []
    # 兼容两种 status 版本：
    #  v3:  CLIENT_LIST,cn,real,virtual,v6,rx,tx,connected_since,epoch,username,...
    #  v1:  OpenVPN CLIENT LIST / Common Name,Real Address,Bytes Received,Bytes Sent,Connected Since
    #       + ROUTING TABLE / Virtual Address,Common Name,Real Address,Last Ref
    is_v3 = any(ln.startswith("CLIENT_LIST,") for ln in lines)
    if is_v3:
        for ln in lines:
            if not ln.startswith("CLIENT_LIST,"): continue
            p = ln.strip().split(",")
            if len(p) < 9: continue
            cn, real, vpnip = p[1], p[2], p[3]
            try: rx, tx = int(p[5]), int(p[6])
            except: rx = tx = 0
            epoch = p[8] if len(p) > 8 and p[8].isdigit() else None
            rows.append({"cn": cn, "username": cn,
                         "client_ip": real.split(":")[0] if ":" in real else real,
                         "vpn_ip": vpnip, "rx": rx, "tx": tx, "connected_since": epoch})
    else:
        # v1: 先扫 ROUTING TABLE 拿 cn -> vpn_ip
        route_map = {}
        in_routing = False
        for ln in lines:
            s = ln.strip()
            if s.startswith("ROUTING TABLE"):
                in_routing = True; continue
            if in_routing:
                if s.startswith("Virtual Address"): continue
                if not s or s.startswith("GLOBAL STATS") or s.startswith("END"):
                    in_routing = False; continue
                p = s.split(",")
                if len(p) >= 2: route_map[p[1].strip()] = p[0].strip()
        in_clients = False
        for ln in lines:
            s = ln.strip()
            if s.startswith("OpenVPN CLIENT LIST"):
                in_clients = True; continue
            if s.startswith("ROUTING TABLE") or s.startswith("END"):
                in_clients = False; continue
            if not in_clients or not s: continue
            if s.startswith("Updated") or s.startswith("Common Name"): continue
            p = s.split(",")
            if len(p) < 5: continue
            cn = p[0].strip()
            try: rx, tx = int(p[2]), int(p[3])
            except: rx = tx = 0
            rows.append({"cn": cn, "username": cn,
                         "client_ip": p[1].split(":")[0] if ":" in p[1] else p[1].strip(),
                         "vpn_ip": route_map.get(cn, ""),
                         "rx": rx, "tx": tx,
                         "connected_since": _ts_to_epoch(p[4])})
    for c in rows:
        seen.add(c["cn"])
        total["rx"] += c["rx"]; total["tx"] += c["tx"]
        clients.append(c)
    # 速率: 与上次采样比较
    result = []
    for c in clients:
        cn = c["cn"]
        if cn in _prev:
            pt, prx, ptx = _prev[cn]
            dt = max(now - pt, 0.001)
            c["rx_rate"] = max((c["rx"] - prx) / dt, 0)
            c["tx_rate"] = max((c["tx"] - ptx) / dt, 0)
        else:
            c["rx_rate"] = 0; c["tx_rate"] = 0
        _prev[cn] = (now, c["rx"], c["tx"])
        result.append(c)
    # 清理已断开
    for cn in list(_prev.keys()):
        if cn not in seen:
            pt, prx, ptx = _prev.pop(cn)
            _traffic_hist["rx"] += prx; _traffic_hist["tx"] += ptx
    return result, total

# ---------- Client .ovpn ----------
def gen_ovpn(username, server_addr, port, proto):
    tt = open(CLIENTS_TT).read() if os.path.exists(CLIENTS_TT) else ""
    # 基于模板重建密码认证客户端配置
    lines = ["client", "dev tun", "proto %s" % proto, "remote %s %s" % (server_addr, port),
             "resolv-retry infinite", "nobind", "persist-key", "persist-tun",
             "remote-cert-tls server", "auth SHA256", "cipher AES-128-GCM",
             "auth-user-pass", "verb 3", "", "<ca>", open(CA_CRT).read().strip(), "</ca>",
             "", "<tls-crypt>", open(TC_KEY).read().strip(), "</tls-crypt>"]
    return "\n".join(lines) + "\n"

# ---------- HTTP ----------
SESSIONS = {}
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        elif isinstance(body, bytes):
            pass
        else:
            body = str(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        # 页面/JS 始终取最新版，避免用户一直看到缓存里的旧界面
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        try: self.wfile.write(body)
        except: pass
    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        if n == 0: return {}
        try: return json.loads(self.rfile.read(n).decode())
        except: return {}
    def _auth(self):
        tok = self.headers.get("Authorization", "").replace("Bearer ", "").strip()
        return tok in SESSIONS
    def _user(self):
        tok = self.headers.get("Authorization", "").replace("Bearer ", "").strip()
        return SESSIONS.get(tok, "admin")
    def do_GET(self): self.route("GET")
    def do_POST(self): self.route("POST")
    def do_PUT(self): self.route("PUT")
    def do_DELETE(self): self.route("DELETE")
    def route(self, m):
        u = urlparse(self.path); path = u.path; q = parse_qs(u.query)
        if m == "GET" and not path.startswith("/api/"):
            return self.serve_static(path)
        if path == "/api/login" and m == "POST":
            return self.api_login()
        if path == "/api/cert/backup" and m == "GET":
            if not self._auth(): return self._send(401, {"error": "unauth"})
            return self.api_cert_backup()
        if not self._auth():
            return self._send(401, {"error": "unauthorized"})
        user = self._user()
        routes = {
            ("POST", "/api/logout"): self.api_logout,
            ("GET", "/api/overview"): self.api_overview,
            ("GET", "/api/clients"): self.api_clients,
            ("GET", "/api/accounts"): self.api_accounts_list,
            ("GET", "/api/accounts/export"): self.api_accounts_export,
            ("POST", "/api/accounts"): self.api_accounts_create,
            ("GET", "/api/config"): self.api_config_get,
            ("POST", "/api/config"): self.api_config_save,
            ("POST", "/api/service/restart"): self.api_restart,
            ("GET", "/api/history"): self.api_history,
            ("GET", "/api/logs"): self.api_logs,
            ("GET", "/api/settings"): self.api_settings_get,
            ("POST", "/api/settings"): self.api_settings_save,
            ("GET", "/api/groups"): self.api_groups_list,
            ("POST", "/api/groups"): self.api_groups_create,
            ("POST", "/api/groups/sort"): self.api_groups_sort,
            ("GET", "/api/clientcfg"): self.api_clientcfg_get,
            ("POST", "/api/clientcfg"): self.api_clientcfg_save,
            ("GET", "/api/clientcfg/ovpn"): self.api_clientcfg_ovpn,
            ("POST", "/api/change_pass"): self.api_change_pass,
        }
        key = (m, path)
        if key in routes:
            return routes[key](q, user)
        # 动态路由
        parts = [x for x in path.split("/") if x]
        if m == "POST" and len(parts) == 4 and parts[0] == "api" and parts[1] == "client":
            return self.api_client_action(parts[2], parts[3], user)
        if m == "PUT" and len(parts) == 3 and parts[1] == "accounts":
            return self.api_accounts_update(parts[2], user)
        if m == "DELETE" and len(parts) == 3 and parts[1] == "accounts":
            return self.api_accounts_delete(parts[2], user)
        if m == "PUT" and len(parts) == 3 and parts[1] == "groups":
            return self.api_groups_update(parts[2], user)
        if m == "DELETE" and len(parts) == 3 and parts[1] == "groups":
            return self.api_groups_delete(parts[2], user)
        if m == "GET" and len(parts) == 3 and parts[1] == "accounts":
            return self.api_account_detail(parts[2], user)
        if m == "GET" and len(parts) == 4 and parts[1] == "accounts" and parts[3] == "ovpn":
            return self.api_ovpn(parts[2])
        self._send(404, {"error": "not found"})
    def serve_static(self, path):
        if path == "/" or path == "/index.html":
            fp = os.path.join(STATIC_DIR, "index.html")
        else:
            rel = path.lstrip("/").replace("static/", "")
            fp = os.path.join(STATIC_DIR, rel)
        if not os.path.isfile(fp):
            return self._send(404, "not found", "text/plain")
        ext = fp.rsplit(".", 1)[-1]
        ct = {"html": "text/html", "js": "application/javascript", "css": "text/css",
              "png": "image/png", "svg": "image/svg+xml", "ico": "image/x-icon"}.get(ext, "text/plain")
        with open(fp, "rb") as f: data = f.read()
        self._send(200, data, ct)
    # ---- auth ----
    def api_login(self):
        b = self._body()
        user, pwd = b.get("user", ""), b.get("pass", "")
        if user == get_setting("admin_user") and sha256(pwd) == get_setting("admin_pass"):
            tok = secrets.token_hex(24); SESSIONS[tok] = user
            audit(user, "login", "登录成功")
            return self._send(200, {"token": tok})
        audit(user or "?", "login", "登录失败")
        return self._send(401, {"error": "用户名或密码错误"})
    def api_logout(self, q, user):
        tok = self.headers.get("Authorization", "").replace("Bearer ", "").strip()
        SESSIONS.pop(tok, None)
        return self._send(200, {"ok": True})
    # ---- overview ----
    def api_overview(self, q, user):
        clients, total = parse_status()
        started = container_started_at()
        running = started is not None
        addr = get_setting("listen_addr", "")
        try:
            st, out = docker_api("GET", "/containers/%s/json" % OVPN_CONTAINER)
            started_epoch = int(time.mktime(time.strptime(started[:19], "%Y-%m-%dT%H:%M:%S"))) if started else 0
        except:
            started_epoch = 0
        return self._send(200, {
            "gateway": _current_gateway(read_srvconf()), "server_addr": addr,
            "running": running, "started_at": started, "started_epoch": started_epoch,
            "uptime": int(time.time() - started_epoch) if started_epoch else 0,
            "total_rx": total["rx"] + _traffic_hist["rx"], "total_tx": total["tx"] + _traffic_hist["tx"],
            "online": len(clients), "max_clients": 100})
    # ---- clients ----
    def api_clients(self, q, user):
        clients, _ = parse_status()
        accs = {a["username"]: a for a in read_accounts()}
        for c in clients:
            a = accs.get(c["username"], {})
            c["name"] = a.get("name", "-")
            c["group"] = a.get("group", "-")
        return self._send(200, clients)
    def api_client_action(self, cn, action, user):
        if action == "disconnect":
            ok = mgmt_kill(cn)
            audit(user, "disconnect", "%s -> %s" % (cn, ok))
            return self._send(200, {"ok": ok})
        # block/unblock/limit 需要 vpn_ip
        clients, _ = parse_status()
        vpnip = next((c["vpn_ip"] for c in clients if c["cn"] == cn), None)
        if action == "block":
            docker_exec(OVPN_CONTAINER, ["/sbin/iptables", "-I", "FORWARD", "-s", vpnip, "-j", "DROP"])
            audit(user, "block", cn + " " + str(vpnip))
            return self._send(200, {"ok": True, "msg": "已禁网"})
        if action == "unblock":
            docker_exec(OVPN_CONTAINER, ["/sbin/iptables", "-D", "FORWARD", "-s", vpnip, "-j", "DROP"])
            audit(user, "unblock", cn)
            return self._send(200, {"ok": True, "msg": "已解除禁网"})
        if action == "limit":
            b = self._body(); mbps = b.get("mbps", 1)
            rate = "%smbit" % mbps
            docker_exec(OVPN_CONTAINER, ["/bin/sh", "-c",
                "tc qdisc replace dev tun0 root handle 1: htb default 99 && "
                "tc class replace dev tun0 parent 1: classid 1:1 htb rate 100mbit ceil 100mbit && "
                "tc class replace dev tun0 parent 1:1 classid 1:%s htb rate %s ceil %s && "
                "tc filter replace dev tun0 parent 1: protocol ip prio 1 u32 match ip src %s/32 flowid 1:%s && "
                "tc filter replace dev tun0 parent 1: protocol ip prio 2 u32 match ip dst %s/32 flowid 1:%s"
                % ("10", rate, rate, vpnip, "10", vpnip, "10")])
            audit(user, "limit", "%s %smbps" % (cn, mbps))
            return self._send(200, {"ok": True, "msg": "已限速 %sMbps" % mbps})
        return self._send(400, {"error": "unknown action"})
    # ---- accounts ----
    def _account_query(self, search, grp):
        search = (search or "").strip().lower()
        online = {c["cn"] for c in parse_status()[0]}
        now = int(time.time())
        gs = read_groups()
        gids = set()
        if grp:
            gids.add(grp); gids |= _desc_ids(gs, grp)
        rows = []
        for a in read_accounts():
            if search and search not in a["username"].lower() and search not in a["name"].lower():
                continue
            if gids and a.get("group") not in gids:
                continue
            expired = a["expire_ts"] != 0 and a["expire_ts"] < now
            rows.append({"username": a["username"], "name": a["name"], "group": a["group"],
                         "group_name": _group_name(gs, a.get("group") or ""),
                         "fixed_ip": a["fixed_ip"], "max_online": a["max_online"],
                         "expire_ts": a["expire_ts"], "expired": expired,
                         "enabled": a.get("enabled", 1),
                         "phone": a.get("phone") or "", "remark": a.get("remark") or "",
                         "online": a["username"] in online,
                         "password": a.get("password") or ""})
        return rows
    def api_accounts_list(self, q, user):
        search = q.get("search", [""])[0].strip()
        grp = q.get("group", [""])[0].strip()
        page = max(int(q.get("page", ["1"])[0]), 1)
        size = min(max(int(q.get("size", ["10"])[0]), 1), 100)
        rows = self._account_query(search, grp)
        total = len(rows)
        rows = rows[(page - 1) * size: page * size]
        for r in rows:
            r.pop("password", None)
        return self._send(200, {"total": total, "page": page, "size": size, "list": rows})
    def api_account_detail(self, username, user):
        acc = next((a for a in read_accounts() if a["username"] == username), None)
        if not acc:
            return self._send(404, {"error": "账号不存在"})
        gs = read_groups()
        now = int(time.time())
        expired = acc["expire_ts"] != 0 and acc["expire_ts"] < now
        return self._send(200, {"username": acc["username"], "name": acc["name"],
                                "group": acc.get("group") or "",
                                "group_name": _group_name(gs, acc.get("group") or ""),
                                "fixed_ip": acc["fixed_ip"], "max_online": acc["max_online"],
                                "expire_ts": acc["expire_ts"], "expired": expired,
                                "enabled": acc.get("enabled", 1),
                                "phone": acc.get("phone") or "",
                                "remark": acc.get("remark") or "",
                                "password": acc.get("password") or ""})
    def api_accounts_export(self, q, user):
        search = q.get("search", [""])[0].strip()
        grp = q.get("group", [""])[0].strip()
        page = max(int(q.get("page", ["1"])[0]), 1)
        size = min(max(int(q.get("size", ["10"])[0]), 1), 100)
        allrows = self._account_query(search, grp)
        rows = allrows[(page - 1) * size: page * size]
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\r\n")
        w.writerow(["姓名", "账号", "密码", "分组", "手机号", "固定IP", "同账号在线数", "有效期", "状态", "备注"])
        for r in rows:
            expire = time.strftime("%Y-%m-%d", time.localtime(r["expire_ts"])) if r["expire_ts"] else "永久"
            status = "已过期" if r["expired"] else ("启用" if r["enabled"] else "停用")
            w.writerow([r["name"], r["username"], r["password"], r["group_name"], r["phone"],
                        "" if r["fixed_ip"] == "0" else r["fixed_ip"], r["max_online"],
                        expire, status, r["remark"]])
        data = ("\ufeff" + buf.getvalue()).encode("utf-8")
        fn = "accounts_page%d.csv" % page
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", "attachment; filename=%s" % fn)
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try: self.wfile.write(data)
        except: pass
        audit(user, "export_accounts", "page=%d size=%d count=%d" % (page, size, len(rows)))
    def api_accounts_create(self, q, user):
        b = self._body()
        username = (b.get("username") or "").strip()
        if not username or "/" in username or " " in username:
            return self._send(400, {"error": "账号名非法"})
        accs = read_accounts()
        if any(a["username"] == username for a in accs):
            return self._send(400, {"error": "账号已存在"})
        pwd = b.get("password") or secrets.token_urlsafe(10)
        expire_ts = calc_expire(b.get("expire_days"), b.get("expire_date"))
        gid = (b.get("group") or "").strip()
        if gid and gid not in {g["id"] for g in read_groups()}: gid = ""
        if not gid:
            dg = _default_gid()
            if dg: gid = dg
        acc = {"username": username, "pass_hash": sha256(pwd), "expire_ts": expire_ts,
               "group": gid, "fixed_ip": b.get("fixed_ip") or "0",
               "max_online": int(b.get("max_online") or 1), "name": b.get("name") or username,
               "enabled": 1, "phone": b.get("phone") or "", "remark": b.get("remark") or "",
               "password": pwd}
        accs.append(acc)
        with LOCK: write_accounts(accs)
        sync_ccd(username, acc["fixed_ip"])
        audit(user, "create_account", username)
        return self._send(200, {"ok": True, "username": username, "password": pwd})
    def api_accounts_update(self, username, user):
        b = self._body()
        accs = read_accounts()
        target = next((a for a in accs if a["username"] == username), None)
        if not target:
            return self._send(404, {"error": "账号不存在"})
        if b.get("name") is not None: target["name"] = b["name"]
        if b.get("group") is not None:
            gid = (b["group"] or "").strip()
            if gid and gid not in {g["id"] for g in read_groups()}: gid = ""
            target["group"] = gid
        if b.get("fixed_ip") is not None: target["fixed_ip"] = b["fixed_ip"] or "0"
        if b.get("max_online") is not None: target["max_online"] = int(b["max_online"])
        if b.get("enabled") is not None: target["enabled"] = 1 if b["enabled"] else 0
        if b.get("phone") is not None: target["phone"] = b["phone"]
        if b.get("remark") is not None: target["remark"] = b["remark"]
        if b.get("expire_days") or b.get("expire_date"):
            target["expire_ts"] = calc_expire(b.get("expire_days"), b.get("expire_date"))
        if b.get("expire_clear"):
            target["expire_ts"] = 0
        pwd = b.get("password")
        newpwd = pwd if pwd else (secrets.token_urlsafe(10) if b.get("reset_pwd") else None)
        if newpwd:
            target["pass_hash"] = sha256(newpwd)
            target["password"] = newpwd
        with LOCK: write_accounts(accs)
        sync_ccd(username, target["fixed_ip"])
        audit(user, "update_account", username)
        return self._send(200, {"ok": True, "password": newpwd})
    def api_accounts_delete(self, username, user):
        accs = read_accounts()
        accs = [a for a in accs if a["username"] != username]
        with LOCK: write_accounts(accs)
        p = os.path.join(CCD, username)
        if os.path.exists(p): os.remove(p)
        audit(user, "delete_account", username)
        return self._send(200, {"ok": True})
    # ---- groups ----
    def api_groups_list(self, q, user):
        return self._send(200, {"list": read_groups(), "default_id": _default_gid()})
    def api_groups_create(self, q, user):
        b = self._body()
        name = (b.get("name") or "").strip()
        if not name: return self._send(400, {"error": "分组名不能为空"})
        ensure_default_group()          # 先保证唯一根=默认分组
        gs = read_groups()
        gid = _gid()
        p = b.get("parent_id") or ""
        # 根分组=默认分组：不允许新建根级（顶级）分组，空/无效一律挂到默认分组下
        if not p or not any(x["id"] == p for x in gs):
            p = _default_gid() or ""
        gs.append({"id": gid, "name": name, "parent_id": p, "sort": len(gs)})
        write_groups(gs)
        audit(user, "create_group", name)
        return self._send(200, {"ok": True, "id": gid})
    def api_groups_update(self, gid, user):
        b = self._body()
        ensure_default_group()
        gs = read_groups()
        g = next((x for x in gs if x["id"] == gid), None)
        if not g: return self._send(404, {"error": "分组不存在"})
        if b.get("name") is not None:
            name = b["name"].strip()
            if not name: return self._send(400, {"error": "分组名不能为空"})
            g["name"] = name
        if b.get("parent_id") is not None:
            p = b["parent_id"] or ""
            if g.get("is_default"):
                # 默认分组=根分组：只能保持根级，不能改上级
                if p: return self._send(400, {"error": "默认分组（根分组）不能改上级"})
            else:
                # 非默认分组：必须挂在某分组下，不能设为根级（顶级）
                if not p: return self._send(400, {"error": "分组必须挂在某分组下，不能作为根分组（根分组=默认分组）"})
                if p == gid or p in _desc_ids(gs, gid):
                    return self._send(400, {"error": "上级分组不能是自己或其后代"})
                if not any(x["id"] == p for x in gs):
                    return self._send(400, {"error": "上级分组不存在"})
                g["parent_id"] = p
        write_groups(gs)
        audit(user, "update_group", g["name"])
        return self._send(200, {"ok": True})
    def api_groups_delete(self, gid, user):
        ensure_default_group()
        gs = read_groups()
        g = next((x for x in gs if x["id"] == gid), None)
        if not g: return self._send(404, {"error": "分组不存在"})
        if g.get("is_default"): return self._send(400, {"error": "默认分组（根分组）不能删除"})
        parent = g["parent_id"]
        if not parent:
            # 安全兜底：根级非默认分组（不应存在）删除时并入默认分组，避免账号变未分组
            parent = _default_gid() or ""
        for x in gs:
            if x["parent_id"] == gid: x["parent_id"] = parent
        gs = [x for x in gs if x["id"] != gid]
        accs = read_accounts()
        for a in accs:
            if a.get("group") == gid: a["group"] = parent
        write_groups(gs)
        with LOCK: write_accounts(accs)
        audit(user, "delete_group", g["name"])
        return self._send(200, {"ok": True})
    def api_groups_sort(self, q, user):
        b = self._body()
        ids = b.get("ids") or []
        pos = {gid: i for i, gid in enumerate(ids)}
        gs = read_groups()
        for g in gs:
            if g["id"] in pos: g["sort"] = pos[g["id"]]
        write_groups(gs)
        return self._send(200, {"ok": True})
    # ---- 客户端统一配置 ----
    def api_clientcfg_get(self, q, user):
        return self._send(200, {"addr": get_setting("listen_addr", DEFAULT_ADDR)})
    def api_clientcfg_save(self, q, user):
        b = self._body()
        addr = (b.get("addr") or "").strip()
        if not addr: return self._send(400, {"error": "服务器地址不能为空"})
        set_setting("listen_addr", addr)
        audit(user, "set_client_addr", addr)
        return self._send(200, {"ok": True})
    def api_clientcfg_ovpn(self, q, user):
        conf = read_srvconf()
        port = get_conf_val(conf, "port") or "1194"
        proto = get_conf_val(conf, "proto") or "udp"
        addr = get_setting("listen_addr", "")
        text = gen_ovpn("client", addr, port, proto)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Disposition", "attachment; filename=client.ovpn")
        self.send_header("Content-Length", str(len(text.encode())))
        self.end_headers()
        self.wfile.write(text.encode())
    # ---- 修改管理员密码 ----
    def api_change_pass(self, q, user):
        b = self._body()
        old = b.get("old_pass") or ""
        new = b.get("new_pass") or ""
        if sha256(old) != get_setting("admin_pass"):
            return self._send(400, {"error": "旧密码错误"})
        if len(new) < 6:
            return self._send(400, {"error": "新密码至少 6 位"})
        set_setting("admin_pass", sha256(new))
        audit(user, "change_password", "")
        return self._send(200, {"ok": True})
    def api_ovpn(self, username):
        if not any(a["username"] == username for a in read_accounts()):
            return self._send(404, "账号不存在", "text/plain")
        conf = read_srvconf()
        port = get_conf_val(conf, "port") or "1194"
        proto = get_conf_val(conf, "proto") or "udp"
        addr = get_setting("listen_addr", "")
        text = gen_ovpn(username, addr, port, proto)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Disposition", "attachment; filename=%s.ovpn" % username)
        self.send_header("Content-Length", str(len(text.encode())))
        self.end_headers()
        self.wfile.write(text.encode())
    # ---- config ----
    def api_config_get(self, q, user):
        conf = read_srvconf()
        return self._send(200, {"content": conf, "port": get_conf_val(conf, "port"),
                                "proto": get_conf_val(conf, "proto"),
                                "subnet": get_conf_val(conf, "server"),
                                "max_clients": get_conf_val(conf, "max-clients"),
                                "options": get_options(conf),
                                "fields": CONF_FIELDS,
                                "choices": {"proto": CHOICE_PROTO, "cipher": CHOICE_CIPHER, "verb": CHOICE_VERB}})
    def api_config_save(self, q, user):
        b = self._body()
        if b.get("mode") == "raw":
            newconf = b.get("content", "")
        else:
            newconf = apply_options(read_srvconf(), b.get("vals", {}))
        # 关键项校验（整词匹配，防 auth-user-pass-verifyXX 这类拼写错误混过子串判断）
        if not re.search(r'^\s*verify-client-cert\s+none\s*$', newconf, re.M) or \
           not re.search(r'^\s*auth-user-pass-verify\s+\S', newconf, re.M):
            return self._send(400, {"error": "缺少密码认证必需配置，拒绝保存（需保留 verify-client-cert none 与 auth-user-pass-verify）"})
        with open(SRVCONF, "w") as f: f.write(newconf)
        audit(user, "save_config", "%d bytes mode=%s" % (len(newconf), b.get("mode", "fields")))
        return self._send(200, {"ok": True, "msg": "已保存，重启服务后生效"})
    def api_restart(self, q, user):
        st, out = restart_openvpn()
        audit(user, "restart_service", "status=%s" % st)
        return self._send(200, {"ok": st == 204, "msg": "重启指令已发送"})
    # ---- history / logs ----
    def api_history(self, q, user):
        page = max(int(q.get("page", ["1"])[0]), 1)
        size = min(max(int(q.get("size", ["10"])[0]), 1), 100)
        search = q.get("search", [""])[0].strip()
        conn = db()
        if search:
            total = conn.execute("SELECT COUNT(*) c FROM connlog WHERE username LIKE ?", ("%" + search + "%",)).fetchone()["c"]
            rows = conn.execute("SELECT * FROM connlog WHERE username LIKE ? ORDER BY id DESC LIMIT ? OFFSET ?", ("%" + search + "%", size, (page - 1) * size)).fetchall()
        else:
            total = conn.execute("SELECT COUNT(*) c FROM connlog").fetchone()["c"]
            rows = conn.execute("SELECT * FROM connlog ORDER BY id DESC LIMIT ? OFFSET ?", (size, (page - 1) * size)).fetchall()
        conn.close()
        out = []
        for r in rows:
            dur = ""
            if r["connected_at"]:
                end = r["disconnected_at"] or int(time.time())
                dur = fmt_dur(end - r["connected_at"])
            out.append({"username": r["username"], "vpn_ip": r["vpn_ip"], "client_ip": r["client_ip"],
                        "connected_at": r["connected_at"], "disconnected_at": r["disconnected_at"],
                        "duration": dur, "active": r["disconnected_at"] is None})
        return self._send(200, {"total": total, "page": page, "size": size, "list": out})
    def api_logs(self, q, user):
        page = max(int(q.get("page", ["1"])[0]), 1)
        size = min(max(int(q.get("size", ["20"])[0]), 1), 200)
        conn = db()
        total = conn.execute("SELECT COUNT(*) c FROM auditlog").fetchone()["c"]
        rows = conn.execute("SELECT * FROM auditlog ORDER BY id DESC LIMIT ? OFFSET ?", (size, (page - 1) * size)).fetchall()
        conn.close()
        return self._send(200, {"total": total, "page": page, "size": size,
                                "list": [dict(r) for r in rows]})
    # ---- settings ----
    def api_settings_get(self, q, user):
        return self._send(200, {"admin_user": get_setting("admin_user"),
                                "listen_addr": get_setting("listen_addr")})
    def api_settings_save(self, q, user):
        b = self._body()
        if b.get("admin_user"): set_setting("admin_user", b["admin_user"].strip())
        if b.get("listen_addr") is not None: set_setting("listen_addr", b["listen_addr"].strip())
        if b.get("admin_pass"):
            if len(b["admin_pass"]) < 6:
                return self._send(400, {"error": "密码至少 6 位"})
            set_setting("admin_pass", sha256(b["admin_pass"]))
        audit(user, "save_settings", ",".join([k for k in b if k]))
        return self._send(200, {"ok": True, "msg": "设置已保存"})
    # ---- cert backup ----
    def api_cert_backup(self):
        import tarfile, io
        buf = io.BytesIO()
        keep = ["server/ca.crt", "server/ca.key", "server/server.crt", "server/server.key",
                "server/dh.pem", "server/tc.key", "server/crl.pem", "server/client-common.tt",
                "server/server.conf", "accounts.tsv", "manager.db", "ipp.txt"]
        with tarfile.open(fileobj=buf, mode="w:gz") as t:
            for rel in keep:
                fp = os.path.join(DATA, rel)
                if os.path.isfile(fp):
                    t.add(fp, arcname=rel)
            if os.path.isdir(CCD):
                for fn in os.listdir(CCD):
                    t.add(os.path.join(CCD, fn), arcname="ccd/" + fn)
        data = buf.getvalue()
        self.send_response(200)
        self.send_header("Content-Type", "application/gzip")
        self.send_header("Content-Disposition", "attachment; filename=openvpn-backup.tar.gz")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

def fmt_dur(sec):
    sec = int(sec)
    d, sec = divmod(sec, 86400); h, sec = divmod(sec, 3600); m, s = divmod(sec, 60)
    if d: return "%d天%02d:%02d:%02d" % (d, h, m, s)
    return "%02d:%02d:%02d" % (h, m, s)

# ---------- 连接历史记录线程 ----------
_seen = {}
def _status_complete():
    """状态文件是否完整（含 END）：openvpn 每秒重写，轮换瞬间可能读到空/半截，完整才可信"""
    try:
        with open(STATUS) as f:
            return "END" in f.read()
    except Exception:
        return False
def monitor():
    while True:
        try:
            clients, _ = parse_status()
            cur = {c["cn"]: c for c in clients}
            now = int(time.time())
            for cn, c in cur.items():
                cs = c.get("connected_since") or None
                conn = db()
                row = conn.execute("SELECT id, connected_at FROM connlog WHERE username=? AND disconnected_at IS NULL ORDER BY id DESC LIMIT 1", (cn,)).fetchone()
                if row and (cs is None or row["connected_at"] == cs):
                    # 同一条连接仍在（manager 重启后 _seen 丢失，用库中 open 行 connected_at==连接时间 判定）
                    # → 不重复插入，仅恢复 _seen
                    _seen[cn] = (row["connected_at"], c["vpn_ip"], c["client_ip"])
                    conn.close()
                    continue
                if row:
                    # 旧连接未正确关闭（重启期间断开/重连）→ 关闭旧行，再记新连接
                    conn.execute("UPDATE connlog SET disconnected_at=? WHERE id=?", (cs if cs is not None else now, row["id"]))
                connected_at = cs if cs is not None else now
                conn.execute("INSERT INTO connlog(username,vpn_ip,client_ip,connected_at) VALUES(?,?,?,?)", (cn, c["vpn_ip"], c["client_ip"], connected_at))
                conn.commit()
                _seen[cn] = (connected_at, c["vpn_ip"], c["client_ip"])
                conn.close()
            # 断开检测：仅当状态文件完整时执行，避免轮换瞬间读到空文件误判断开→重连→重复记录
            if _status_complete():
                for cn in list(_seen.keys()):
                    if cn not in cur:
                        _seen.pop(cn)
                        conn = db()
                        row = conn.execute("SELECT id FROM connlog WHERE username=? AND disconnected_at IS NULL ORDER BY id DESC LIMIT 1", (cn,)).fetchone()
                        if row:
                            conn.execute("UPDATE connlog SET disconnected_at=? WHERE id=?", (now, row["id"]))
                            conn.commit()
                        conn.close()
        except Exception:
            pass
        time.sleep(10)

def calc_expire(days, date_str):
    if date_str:
        try: return int(time.mktime(time.strptime(date_str, "%Y-%m-%d")))
        except: pass
    if days:
        try: return int(time.time()) + int(days) * 86400
        except: pass
    return 0

def read_srvconf():
    try: return open(SRVCONF).read()
    except: return ""

# ---------- 网段/网关工具 ----------
def _norm_net(s):
    """CIDR(10.8.0.0/24) -> '网络 掩码'(10.8.0.0 255.255.255.0)；已是掩码形式则原样返回"""
    s = (s or "").strip()
    if not s or "/" not in s:
        return s
    try:
        n = ipaddress.IPv4Network(s, strict=False)
        return "%s %s" % (n.network_address, n.netmask)
    except Exception:
        return s

def _derive_gateway(subnet_str):
    """由网段推导网关（网段的 .1），支持 '网络 掩码' 与 CIDR"""
    try:
        s = _norm_net(subnet_str)
        if "/" in s:
            net = ipaddress.IPv4Network(s, strict=False)
        else:
            parts = s.split()
            if len(parts) < 2:
                return ""
            net = ipaddress.IPv4Network((parts[0], parts[1]), strict=False)
        return str(net.network_address + 1)
    except Exception:
        return ""

def _current_gateway(conf):
    """网关始终由网段自动推导（网段的 .1），随网段变更自动同步"""
    subnet = get_conf_val(conf, "server")
    return _derive_gateway(subnet) or "10.8.0.1"

def get_conf_val(conf, key):
    for ln in conf.splitlines():
        ln = ln.strip()
        if ln.startswith(key + " ") or ln.startswith(key + "\t"):
            return ln.split(None, 1)[1].strip().strip('"') if len(ln.split(None, 1)) > 1 else ""
    return ""

# ---------- 服务配置结构化选项 ----------
# (选项key, 类型, 分组, 行组) —— 行组相同者渲染在同一行，否则独占一行
CONF_FIELDS = [
    ("port", "int", "网络", "net"),
    ("proto", "choice", "网络", "net"),
    ("server", "str", "网络", "srv"),
    ("push_gateway", "bool", "推送", "push"),
    ("dns1", "str", "推送", "dns"),
    ("dns2", "str", "推送", "dns"),
    ("block_outside_dns", "bool", "推送", "bods"),
    ("push_routes", "routes", "推送", "routes"),
    ("keepalive_interval", "int", "性能", "ka"),
    ("keepalive_retry", "int", "性能", "ka"),
    ("cipher", "choice", "加密", "cipher"),
    ("max_clients", "int", "连接", "mc"),
    ("duplicate_cn", "bool", "连接", "conn"),
    ("explicit_exit_notify", "bool", "连接", "conn"),
    ("verb", "int", "其他", "verb"),
]
CHOICE_PROTO = ["udp", "tcp4", "tcp6"]
CHOICE_CIPHER = ["AES-128-GCM", "AES-256-GCM", "CHACHA20-POLY1305"]
CHOICE_VERB = [0, 1, 2, 3, 4]


def _line_on(conf, pat):
    """行存在且未被注释 -> True"""
    for ln in conf.splitlines():
        s = ln.strip()
        if pat in s:
            return not (s.startswith(";") or s.startswith("#"))
    return False


def _dns_values(conf):
    out = []
    for ln in conf.splitlines():
        s = ln.strip()
        if "dhcp-option DNS" not in s:
            continue
        b = re.sub(r'^[;\s#]+', '', s)
        if not b.startswith('push "dhcp-option DNS'):
            continue
        m = re.search(r'DNS\s+([^"]+)"', b)
        if not m:
            continue
        out.append("" if (s.startswith(";") or s.startswith("#")) else m.group(1))
    while len(out) < 2:
        out.append("")
    return out[:2]


def get_options(conf):
    o = {
        "port": get_conf_val(conf, "port"),
        "proto": get_conf_val(conf, "proto"),
        "server": get_conf_val(conf, "server"),
        "cipher": get_conf_val(conf, "cipher"),
        "max_clients": get_conf_val(conf, "max-clients"),
        "verb": get_conf_val(conf, "verb"),
        "push_gateway": _line_on(conf, "redirect-gateway"),
        "block_outside_dns": _line_on(conf, "block-outside-dns"),
        "duplicate_cn": _line_on(conf, "duplicate-cn"),
        "explicit_exit_notify": _line_on(conf, "explicit-exit-notify"),
    }
    _kv = (get_conf_val(conf, "keepalive") or "1 12").split()
    o["keepalive_interval"] = _kv[0] if _kv else "1"
    o["keepalive_retry"] = _kv[1] if len(_kv) > 1 else "12"
    d1, d2 = _dns_values(conf)
    o["dns1"], o["dns2"] = d1, d2
    # 推送路由：收集所有 push "route 网段 掩码" 行
    routes = []
    for ln in conf.splitlines():
        s = ln.strip()
        if s.startswith('push "route '):
            m = re.search(r'push "route ([^"]+)"', s)
            if m: routes.append(m.group(1))
    o["push_routes"] = "\n".join(routes)
    return o


def apply_options(conf, vals):
    vals = dict(vals)
    # CIDR -> 网络 掩码 归一化（server 与每条 push_routes）
    if vals.get("server"):
        vals["server"] = _norm_net(vals["server"])
    if "push_routes" in vals:
        vals["push_routes"] = "\n".join(_norm_net(x) for x in str(vals["push_routes"]).splitlines())
    lines = conf.splitlines()
    out = []
    dns_i = 0
    simple_map = {
        "port": "port", "proto": "proto", "server": "server",
        "cipher": "cipher",
        "max-clients": "max_clients", "verb": "verb",
    }
    for ln in lines:
        s = ln.strip()
        b = re.sub(r'^[;\s#]+', '', s)
        changed = False
        # push 网关 / 阻止外部 DNS / duplicate-cn / explicit-exit-notify (注释开关)
        if "redirect-gateway" in s:
            out.append(b if vals.get("push_gateway") else ";" + b)
            changed = True
        elif b.startswith('push "block-outside-dns"'):
            out.append(b if vals.get("block_outside_dns") else ";" + b)
            changed = True
        elif b == "duplicate-cn" or b.startswith("duplicate-cn "):
            out.append(b if vals.get("duplicate_cn") else ";" + b)
            changed = True
        elif b == "explicit-exit-notify" or b.startswith("explicit-exit-notify "):
            out.append(b if vals.get("explicit_exit_notify") else ";" + b)
            changed = True
        # DNS push
        elif b.startswith('push "dhcp-option DNS'):
            key = "dns1" if dns_i == 0 else "dns2"
            v = (vals.get(key) or "").strip()
            out.append('push "dhcp-option DNS %s"' % v if v else ";" + b)
            dns_i += 1
            changed = True
        # keepalive：探活间隔 + 重连次数（两字段拼回一行）
        elif b.startswith("keepalive ") or b == "keepalive":
            i = vals.get("keepalive_interval"); r = vals.get("keepalive_retry")
            if i not in (None, "") and r not in (None, ""):
                out.append("keepalive %s %s" % (i, r))
            else:
                out.append(ln)
            changed = True
        # simple 项
        if not changed:
            for key, fkey in simple_map.items():
                if s.startswith(key + " ") or s == key:
                    v = vals.get(fkey)
                    if v not in (None, ""):
                        out.append("%s %s" % (key, v))
                    else:
                        out.append(ln)
                    changed = True
                    break
        if not changed:
            out.append(ln)
    if "push_routes" in vals:
        desired = [x.strip() for x in str(vals["push_routes"]).splitlines() if x.strip()]
        out = [ln for ln in out if not ln.strip().startswith('push "route ')]
        for r in desired:
            out.append(r if r.startswith("push ") else 'push "route %s"' % r)
    return "\n".join(out) + "\n"


def main():
    init_db()
    migrate_groups()
    ensure_default_group()
    os.makedirs(STATIC_DIR, exist_ok=True)
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    httpd = socketserver.ThreadingTCPServer(("0.0.0.0", WEB_PORT), Handler)
    threading.Thread(target=monitor, daemon=True).start()
    print("OpenVPN Web Manager listening on %s" % WEB_PORT)
    if ADMIN_PASS == "admin123":
        print("[WARN] 正在使用默认管理员密码 admin123，请登录后立即修改，或设置 OVPN_ADMIN_PASS 环境变量。")
    httpd.serve_forever()

def reset_admin_password_cli(pwd):
    if not pwd or len(pwd) < 6:
        print("密码至少 6 位")
        return 1
    init_db()
    set_setting("admin_pass", sha256(pwd))
    audit("cli", "reset_admin_pass", "")
    print("管理员密码已重置，请返回登录页用新密码登录")
    return 0

if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "reset-password":
        sys.exit(reset_admin_password_cli(sys.argv[2] if len(sys.argv) >= 3 else ""))
    main()
