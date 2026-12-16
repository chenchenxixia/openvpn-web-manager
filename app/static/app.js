// OpenVPN 管理前端逻辑
let TOKEN = localStorage.getItem('ovpn_token') || '';
let CUR_PAGE = 'overview';
let OVERVIEW_TIMER = null;
let ACCT_EDIT = null; // 当前编辑的账号名(null=新增)
let GROUPS = [];       // 分组列表
let CUR_GROUP = '';    // 当前筛选分组 id
let GROUP_EDIT = null; // 当前编辑的分组 id(null=新增)
let DEFAULT_GROUP = '';// 默认分组 id
let ACCT_PAGE = 1;     // 账号列表当前页
let ACCT_PWD_ORIG = '';// 编辑账号时的原密码（用于判断是否改密）

const API = {
  async req(method, path, body) {
    const opts = { method, headers: {} };
    if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    if (TOKEN) opts.headers['Authorization'] = 'Bearer ' + TOKEN;
    const r = await fetch(path, opts);
    if (r.status === 401) { handleUnauth(); throw new Error('unauth'); }
    return r;
  },
  async json(method, path, body) { const r = await this.req(method, path, body); return r.json(); },
  async text(method, path) { const r = await this.req(method, path); return r.text(); }
};

// 未登录/凭证失效统一处理：只执行一次，清掉轮询定时器，避免反复弹窗
function handleUnauth() {
  if (OVERVIEW_TIMER) { clearInterval(OVERVIEW_TIMER); OVERVIEW_TIMER = null; }
  if (!TOKEN) return; // 已处理过
  TOKEN = '';
  localStorage.removeItem('ovpn_token');
  showLogin();
  toast('登录已失效，请重新登录');
}

function $(id) { return document.getElementById(id); }
function toast(msg, ms=2500) {
  const t = $('toast'); t.textContent = msg; t.style.display = 'block';
  clearTimeout(t._t); t._t = setTimeout(() => t.style.display = 'none', ms);
}
function fmtBytes(b) {
  b = Number(b) || 0;
  if (b < 1024) return b + ' B';
  if (b < 1048576) return (b/1024).toFixed(1) + ' KB';
  if (b < 1073741824) return (b/1048576).toFixed(1) + ' MB';
  return (b/1073741824).toFixed(2) + ' GB';
}
function fmtRate(bps) { return fmtBytes(bps) + '/s'; }
function fmtDur(sec) {
  sec = Number(sec) || 0;
  const d = Math.floor(sec/86400), h = Math.floor(sec%86400/3600), m = Math.floor(sec%3600/60), s = Math.floor(sec%60);
  if (d) return d + '天 ' + h + '时';
  if (h) return h + '时' + m + '分';
  return m + '分' + s + '秒';
}
function fmtTime(epoch) {
  if (!epoch) return '-';
  const d = new Date(epoch * 1000);
  return d.toLocaleString('zh-CN', {hour12:false});
}
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }

// ---------- 登录 ----------
function showLogin() {
  if (OVERVIEW_TIMER) { clearInterval(OVERVIEW_TIMER); OVERVIEW_TIMER = null; }
  $('loginPage').style.display = 'flex'; $('app').style.display = 'none';
}
function showApp() { $('loginPage').style.display = 'none'; $('app').style.display = 'block'; }

async function doLogin() {
  const user = $('loginUser').value.trim(), pass = $('loginPass').value;
  $('loginMsg').textContent = '';
  try {
    const r = await fetch('/api/login', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({user,pass})});
    const d = await r.json();
    if (r.ok && d.token) {
      TOKEN = d.token; localStorage.setItem('ovpn_token', TOKEN); localStorage.setItem('ovpn_user', user);
      $('adminName').textContent = user;
      showApp(); switchPage('overview');
    } else { $('loginMsg').textContent = d.error || '登录失败'; }
  } catch(e) { $('loginMsg').textContent = '网络错误'; }
}
async function doLogout() {
  try { await API.req('POST', '/api/logout'); } catch(e) {}
  TOKEN = ''; localStorage.removeItem('ovpn_token'); showLogin();
}

// ---------- 用户菜单 / 修改密码 ----------
function toggleUserMenu(e) {
  e.stopPropagation();
  const m = $('umenu');
  const willShow = !m.classList.contains('show');
  document.querySelectorAll('.umenu').forEach(x => x.classList.remove('show'));
  if (willShow) m.classList.add('show');
}
function openPassModal() {
  $('p_msg').textContent = ''; $('p_old').value = ''; $('p_new').value = ''; $('p_new2').value = '';
  $('passModal').style.display = 'flex';
  setTimeout(() => $('p_old').focus(), 50);
}
function closePassModal() { $('passModal').style.display = 'none'; }
async function changePass() {
  const oldp = $('p_old').value, n1 = $('p_new').value, n2 = $('p_new2').value;
  $('p_msg').textContent = '';
  if (!oldp) { $('p_msg').textContent = '请输入旧密码'; return; }
  if (n1.length < 6) { $('p_msg').textContent = '新密码至少 6 位'; return; }
  if (n1 !== n2) { $('p_msg').textContent = '两次新密码不一致'; return; }
  try {
    const d = await API.json('POST', '/api/change_pass', { old_pass: oldp, new_pass: n1 });
    if (d.error) { $('p_msg').textContent = d.error; return; }
    toast('密码已修改'); closePassModal();
  } catch(e) { $('p_msg').textContent = '修改失败'; }
}

// ---------- 导航 ----------
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('.nav a').forEach(a => {
    a.addEventListener('click', () => switchPage(a.dataset.page));
  });
  $('loginPass').addEventListener('keydown', e => { if (e.key === 'Enter') doLogin(); });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    if ($('confModal').style.display === 'flex') closeConfModal();
    if ($('acctModal').style.display === 'flex') closeAcctModal();
    if ($('passModal').style.display === 'flex') closePassModal();
    if ($('cfgModal').style.display === 'flex') closeCfgModal();
    if ($('groupModal').style.display === 'flex') closeGroupModal();
  });
  // 配置项帮助气泡（自绘，替代原生 title）
  const tip = document.createElement('div');
  tip.id = 'tip'; tip.className = 'tip';
  document.body.appendChild(tip);
  function showTip(el) {
    const txt = (el.getAttribute('data-tip') || '').replace(/\\n/g, '\n') || (OPT_LABEL[el.getAttribute('data-k')] || [])[1];
    if (!txt) return;
    tip.textContent = txt;
    tip.style.display = 'block';
    const r = el.getBoundingClientRect();
    let left = r.left, top = r.bottom + 10;
    const tw = tip.offsetWidth, th = tip.offsetHeight;
    if (left + tw > window.innerWidth - 8) left = window.innerWidth - tw - 8;
    if (left < 8) left = 8;
    if (top + th > window.innerHeight - 8) top = r.top - th - 10;
    if (top < 8) top = 8;
    tip.style.left = left + 'px'; tip.style.top = top + 'px';
  }
  function hideTip() { tip.style.display = 'none'; }
  document.addEventListener('mouseover', e => {
    const el = e.target.closest ? e.target.closest('.i') : null;
    if (el) showTip(el);
  });
  document.addEventListener('mouseout', e => {
    const el = e.target.closest ? e.target.closest('.i') : null;
    if (el) hideTip();
  });
  document.addEventListener('click', e => {
    const el = e.target.closest ? e.target.closest('.i') : null;
    if (el) { showTip(el); return; }
    hideTip(); // 点击其他地方关闭
    if (!e.target.closest('.user-menu')) document.querySelectorAll('.umenu').forEach(x => x.classList.remove('show'));
  });
  const u = localStorage.getItem('ovpn_user') || 'admin';
  $('adminName').textContent = u;
  _initCalcLink();
  if (TOKEN) { showApp(); switchPage('overview'); } else { showLogin(); }
});

function switchPage(page) {
  CUR_PAGE = page;
  document.querySelectorAll('.nav a').forEach(a => a.classList.toggle('active', a.dataset.page === page));
  document.querySelectorAll('.page').forEach(p => p.classList.toggle('active', p.id === 'page-' + page));
  clearInterval(OVERVIEW_TIMER);
  if (page === 'overview') { loadOverview(); OVERVIEW_TIMER = setInterval(loadOverview, 5000); }
  else if (page === 'accounts') { loadGroups(); loadAccounts(1); }
  else if (page === 'history') loadHistory(1);
  else if (page === 'logs') loadLogs(1);
  else if (page === 'config') loadConfig();
}

// ---------- 首页 ----------
async function loadOverview() {
  if (!TOKEN) return;
  try {
    const d = await API.json('GET', '/api/overview');
    $('overviewCards').innerHTML = `
      <div class="card"><div class="label">网关地址</div><div class="value">${d.gateway}</div></div>
      <div class="card"><div class="label">服务状态</div><div class="value ${d.running?'ok':'bad'}">${d.running?'运行中':'已停止'}</div></div>
      <div class="card"><div class="label">在线 / 最大</div><div class="value">${d.online} / ${d.max_clients}</div></div>
      <div class="card"><div class="label">总上传 / 下载</div><div class="value" style="font-size:16px">${fmtBytes(d.total_tx)} / ${fmtBytes(d.total_rx)}</div></div>
      <div class="card"><div class="label">服务启动时间</div><div class="value" style="font-size:14px">${d.started_at?new Date(d.started_at).toLocaleString('zh-CN',{hour12:false}):'-'}</div></div>
      <div class="card"><div class="label">运行时长</div><div class="value" style="font-size:16px">${fmtDur(d.uptime)}</div></div>`;
    await loadClients();
  } catch(e) {}
}
async function loadClients() {
  if (!TOKEN) return;
  try {
    const list = await API.json('GET', '/api/clients');
    $('onlineCount').textContent = list.length;
    const body = $('clientBody');
    if (!list.length) { body.innerHTML = ''; $('clientEmpty').style.display = 'block'; return; }
    $('clientEmpty').style.display = 'none';
    body.innerHTML = list.map(c => `
      <tr>
        <td>${c.name}</td><td>${c.username}</td><td>${c.vpn_ip}</td><td>${c.client_ip}</td>
        <td style="color:#f59e0b">${fmtRate(c.rx_rate)}</td>
        <td style="color:#16a34a">${fmtRate(c.tx_rate)}</td>
        <td>${c.connected_since?fmtTime(c.connected_since):'-'}</td>
        <td>${c.connected_since?fmtDur(Math.floor(Date.now()/1000)-c.connected_since):'-'}</td>
        <td><div class="ops">
          <button class="btn btn-danger btn-sm" onclick="clientAction('${c.cn}','disconnect')">断开</button>
          <button class="btn btn-warn btn-sm" onclick="clientAction('${c.cn}','block')">禁网</button>
          <button class="btn btn-gray btn-sm" onclick="clientAction('${c.cn}','unblock')">解禁</button>
          <button class="btn btn-primary btn-sm" onclick="clientLimit('${c.cn}')">限速</button>
        </div></td>
      </tr>`).join('');
  } catch(e) {}
}
async function clientAction(cn, action) {
  if (action === 'disconnect' && !confirm('确认断开 ' + cn + ' ?')) return;
  try {
    const d = await API.json('POST', '/api/client/' + encodeURIComponent(cn) + '/' + action);
    toast(d.msg || (d.ok ? '操作成功' : '操作失败'));
    loadOverview();
  } catch(e) { toast('操作失败'); }
}
async function clientLimit(cn) {
  const rate = prompt('限速值（Mbps，填 0 取消限速）', '1');
  if (rate === null) return;
  try {
    const d = await API.json('POST', '/api/client/' + encodeURIComponent(cn) + '/limit', {mbps: Number(rate)});
    toast(d.msg || '已设置'); loadOverview();
  } catch(e) { toast('操作失败'); }
}

// ---------- 账号管理 ----------
async function loadAccounts(page) {
  ACCT_PAGE = page || 1;
  const search = $('acctSearch').value.trim();
  const size = $('acctSize').value;
  const gq = CUR_GROUP ? '&group=' + encodeURIComponent(CUR_GROUP) : '';
  try {
    const d = await API.json('GET', '/api/accounts?search=' + encodeURIComponent(search) + gq + '&page=' + page + '&size=' + size);
    const body = $('acctBody');
    if (!d.list.length) { body.innerHTML = '<tr><td colspan="10" class="empty">暂无账号</td></tr>'; }
    else {
      body.innerHTML = d.list.map(a => `
        <tr>
          <td>${esc(a.name)}</td><td>${esc(a.username)}</td><td>${esc(a.group_name)}</td>
          <td>${esc(a.phone)||'-'}</td><td>${a.fixed_ip==='0'?'-':a.fixed_ip}</td><td>${a.max_online}</td>
          <td>${a.expire_ts?fmtTime(a.expire_ts).split(' ')[0]:'永久'}</td>
          <td>${a.expired?'<span class="badge badge-bad">已过期</span>':(a.enabled?'<span class="badge badge-ok">启用</span>':'<span class="badge badge-bad">停用</span>')}</td>
          <td><span class="rmk" title="${esc(a.remark)}">${esc(a.remark)||'-'}</span></td>
          <td><div class="ops">
            <button class="btn btn-sm ${a.enabled?'btn-warn':'btn-ok'}" onclick="toggleAccount('${esc(a.username)}', ${a.enabled?0:1})">${a.enabled?'停用':'启用'}</button>
            <button class="btn btn-primary btn-sm" onclick="openAcctModal('${esc(a.username)}')">编辑</button>
            <button class="btn btn-danger btn-sm" onclick="delAccount('${esc(a.username)}')">删除</button>
          </div></td>
        </tr>`).join('');
    }
    renderPager('acctPager', d.page, d.total, d.size, loadAccounts);
  } catch(e) {}
}
async function exportAccounts() {
  const search = $('acctSearch').value.trim();
  const size = $('acctSize').value;
  const page = ACCT_PAGE || 1;
  const gq = CUR_GROUP ? '&group=' + encodeURIComponent(CUR_GROUP) : '';
  try {
    const r = await API.req('GET', '/api/accounts/export?search=' + encodeURIComponent(search) + gq + '&page=' + page + '&size=' + size);
    if (!r.ok) { toast('导出失败'); return; }
    const blob = await r.blob();
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'accounts_page' + page + '.csv';
    document.body.appendChild(a); a.click(); a.remove();
    URL.revokeObjectURL(a.href);
    toast('已导出当前页账号（含密码）');
  } catch(e) { toast('导出失败'); }
}
async function delAccount(u) {
  if (!confirm('确认删除账号 ' + u + ' ?')) return;
  try { await API.json('DELETE', '/api/accounts/' + encodeURIComponent(u)); toast('已删除'); loadAccounts(1); }
  catch(e) { toast('删除失败'); }
}
async function toggleAccount(u, enabled) {
  try {
    const d = await API.json('PUT', '/api/accounts/' + encodeURIComponent(u), { enabled: !!enabled });
    if (d.error) { toast(d.error); return; }
    toast(enabled ? '已启用' : '已停用');
    loadAccounts(1);
  } catch(e) { toast('操作失败'); }
}
// ---------- 客户端统一配置 ----------
async function downloadClientCfg() {
  try {
    const r = await API.req('GET', '/api/clientcfg/ovpn');
    const blob = await r.blob();
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'client.ovpn';
    document.body.appendChild(a); a.click(); a.remove();
    URL.revokeObjectURL(a.href);
  } catch(e) { toast('下载失败'); }
}
async function openCfgModal() {
  $('cfgMsg').textContent = '';
  try { const d = await API.json('GET', '/api/clientcfg'); $('cfgAddr').value = d.addr || ''; }
  catch(e) { $('cfgAddr').value = ''; }
  try {
    const c = await API.json('GET', '/api/config');
    const proto = (c.port || ''); $('cfgPort').value = c.port ? (c.port + ' / ' + (c.proto || 'udp').toUpperCase()) : '';
  } catch(e) { $('cfgPort').value = ''; }
  $('cfgModal').style.display = 'flex';
}
function closeCfgModal() { $('cfgModal').style.display = 'none'; }
async function saveClientCfg() {
  const addr = $('cfgAddr').value.trim();
  $('cfgMsg').textContent = '';
  if (!addr) { $('cfgMsg').textContent = '服务器地址不能为空'; return; }
  try {
    const d = await API.json('POST', '/api/clientcfg', { addr });
    if (d.error) { $('cfgMsg').textContent = d.error; return; }
    toast('已保存客户端配置地址'); closeCfgModal();
  } catch(e) { $('cfgMsg').textContent = '保存失败'; }
}

// ---------- 分组 ----------
function groupChildren(parentId) {
  return GROUPS.filter(g => (g.parent_id || '') === (parentId || ''))
               .sort((a, b) => (a.sort || 0) - (b.sort || 0));
}
function groupDescIds(gid) {
  const out = new Set(); const stack = [gid];
  while (stack.length) {
    const cur = stack.pop();
    GROUPS.forEach(g => { if (g.parent_id === cur && !out.has(g.id)) { out.add(g.id); stack.push(g.id); } });
  }
  return out;
}
function groupPath(gid) {
  // 返回 gid 的祖先链(含自身)，用于下拉缩进
  const chain = []; let cur = gid; const seen = new Set();
  while (cur && !seen.has(cur)) {
    const g = GROUPS.find(x => x.id === cur); if (!g) break;
    chain.unshift(g); seen.add(cur); cur = g.parent_id;
  }
  return chain;
}
async function loadGroups() {
  try {
    const d = await API.json('GET', '/api/groups');
    GROUPS = d.list || [];
    DEFAULT_GROUP = d.default_id || '';
    renderGroupTree();
    fillGroupSelect($('f_group'));
  } catch(e) {}
}
function renderGroupTree() {
  const tree = $('groupTree');
  function node(g, depth) {
    const kids = groupChildren(g.id);
    const sel = CUR_GROUP === g.id ? ' sel' : '';
    const def = g.is_default ? '<span class="gdef">默认</span>' : '';
    const delBtn = g.is_default ? '' : `<button onclick="delGroup('${g.id}')" title="删除">🗑</button>`;
    return `<div class="gnode${sel}" style="padding-left:${depth * 18}px">
      <span class="gname" onclick="selectGroup('${g.id}')" title="${esc(g.name)}">${esc(g.name)}${def}</span>
      <span class="gops">
        <button onclick="openGroupModal('${g.id}')" title="重命名/改上级">✏️</button>
        <button onclick="addChildGroup('${g.id}')" title="新增子组">＋</button>
        <button onclick="moveGroup('${g.id}',-1)" title="上移">▲</button>
        <button onclick="moveGroup('${g.id}',1)" title="下移">▼</button>
        ${delBtn}
      </span>
    </div>` + kids.map(k => node(k, depth + 1)).join('');
  }
  const roots = groupChildren('');
  tree.innerHTML = roots.length ? roots.map(r => node(r, 0)).join('')
    : '<div class="gempty">暂无分组，点右上 ＋ 新增</div>';
}
function selectGroup(gid) {
  CUR_GROUP = (CUR_GROUP === gid) ? '' : gid; // 再次点击取消筛选
  renderGroupTree();
  loadAccounts(1);
}
function fillGroupSelect(sel) {
  if (!sel) return;
  const cur = sel.value;
  let html = '<option value="">（未分组）</option>';
  function walk(pid, depth) {
    groupChildren(pid).forEach(g => {
      html += `<option value="${g.id}">${'　'.repeat(depth)}${esc(g.name)}</option>`;
      walk(g.id, depth + 1);
    });
  }
  walk('', 0);
  sel.innerHTML = html;
  if (cur) sel.value = cur;
}
function fillGroupParentSelect(sel, excludeId, isDefaultGroup) {
  if (!sel) return;
  if (isDefaultGroup) {
    // 默认分组=根分组：不可改上级
    sel.innerHTML = '<option value="">（根分组·默认，不可改）</option>';
    sel.disabled = true;
    return;
  }
  sel.disabled = false;
  let html = '';
  const exclude = excludeId ? groupDescIds(excludeId) : new Set();
  if (excludeId) exclude.add(excludeId);
  function walk(pid, depth) {
    groupChildren(pid).forEach(g => {
      if (exclude.has(g.id)) return;
      html += `<option value="${g.id}">${'　'.repeat(depth)}${esc(g.name)}${g.is_default ? '（根·默认）' : ''}</option>`;
      walk(g.id, depth + 1);
    });
  }
  walk('', 0);
  sel.innerHTML = html;
}
function addChildGroup(pid) { openGroupModal(null, pid); }
function openGroupModal(gid, presetParent) {
  GROUP_EDIT = gid || null;
  $('groupModalTitle').textContent = gid ? '编辑分组' : '新增分组';
  $('g_msg').textContent = '';
  if (gid) {
    const g = GROUPS.find(x => x.id === gid);
    $('g_name').value = g ? g.name : '';
    const isDef = !!(g && g.is_default);
    fillGroupParentSelect($('g_parent'), gid, isDef);
    $('g_parent').value = isDef ? '' : (g ? (g.parent_id || DEFAULT_GROUP) : '');
  } else {
    $('g_name').value = '';
    fillGroupParentSelect($('g_parent'), null, false);
    // 新建分组默认挂到根分组（默认分组）下；若从某分组「＋」进入则挂该分组下
    $('g_parent').value = presetParent || DEFAULT_GROUP || '';
  }
  $('groupModal').style.display = 'flex';
  setTimeout(() => $('g_name').focus(), 50);
}
function closeGroupModal() { $('groupModal').style.display = 'none'; }
async function saveGroup() {
  const name = $('g_name').value.trim();
  const parent = $('g_parent').value;
  $('g_msg').textContent = '';
  if (!name) { $('g_msg').textContent = '请输入分组名'; return; }
  try {
    let d;
    if (GROUP_EDIT) d = await API.json('PUT', '/api/groups/' + encodeURIComponent(GROUP_EDIT), { name, parent_id: parent });
    else d = await API.json('POST', '/api/groups', { name, parent_id: parent });
    if (d.error) { $('g_msg').textContent = d.error; return; }
    toast('已保存'); closeGroupModal(); loadGroups(); loadAccounts(1);
  } catch(e) { $('g_msg').textContent = '保存失败'; }
}
async function moveGroup(gid, dir) {
  const g = GROUPS.find(x => x.id === gid); if (!g) return;
  const sibs = groupChildren(g.parent_id).map(x => x.id);
  const i = sibs.indexOf(gid), j = i + dir;
  if (j < 0 || j >= sibs.length) return;
  [sibs[i], sibs[j]] = [sibs[j], sibs[i]];
  try { await API.json('POST', '/api/groups/sort', { ids: sibs }); loadGroups(); }
  catch(e) { toast('排序失败'); }
}
async function delGroup(gid) {
  const g = GROUPS.find(x => x.id === gid); if (!g) return;
  if (!confirm('删除分组「' + g.name + '」？\n其子组会上移，组内账号移入上级分组。')) return;
  try { await API.json('DELETE', '/api/groups/' + encodeURIComponent(gid)); if (CUR_GROUP === gid) CUR_GROUP = ''; loadGroups(); loadAccounts(1); }
  catch(e) { toast('删除失败'); }
}
function openAcctModal(username) {
  ACCT_EDIT = username || null;
  ACCT_PWD_ORIG = '';
  $('acctModalTitle').textContent = username ? '编辑账号：' + username : '新增账号';
  $('f_msg').textContent = '';
  $('f_password').value = ''; $('f_password').placeholder = '';
  $('f_password_lbl').textContent = username ? '（当前密码，可直接修改）' : '（留空随机生成）';
  $('f_days').value = ''; $('f_date').value = '';
  fillGroupSelect($('f_group'));
  if (username) {
    $('f_username').value = username; $('f_username').disabled = true;
  } else {
    $('f_username').value = ''; $('f_username').disabled = false;
    $('f_name').value = ''; $('f_group').value = DEFAULT_GROUP; $('f_fixedip').value = ''; $('f_maxonline').value = '1';
    $('f_phone').value = ''; $('f_remark').value = '';
  }
  // 编辑时拉取当前值（含明文密码）
  if (username) {
    API.json('GET', '/api/accounts/' + encodeURIComponent(username)).then(a => {
      if (!a || a.error) return;
      $('f_name').value = a.name || ''; $('f_group').value = a.group || '';
      $('f_fixedip').value = a.fixed_ip === '0' ? '' : a.fixed_ip;
      $('f_maxonline').value = a.max_online;
      $('f_phone').value = a.phone || ''; $('f_remark').value = a.remark || '';
      ACCT_PWD_ORIG = a.password || '';
      $('f_password').value = ACCT_PWD_ORIG;
      if (!ACCT_PWD_ORIG) $('f_password').placeholder = '未记录，可在此重设密码';
      if (a.expire_ts) {
        const dt = new Date(a.expire_ts * 1000);
        const d0 = new Date(dt); d0.setHours(0, 0, 0, 0);
        $('f_date').value = _fmtDate(dt);
        $('f_days').value = Math.max(0, Math.round((d0 - _today0()) / 86400000));
      }
    }).catch(() => {});
  }
  $('acctModal').style.display = 'flex';
}
function closeAcctModal() { $('acctModal').style.display = 'none'; }
async function saveAccount() {
  const pwd = $('f_password').value;
  const body = {
    name: $('f_name').value.trim(), username: $('f_username').value.trim(),
    password: ACCT_EDIT ? (pwd === ACCT_PWD_ORIG ? '' : pwd) : pwd, group: $('f_group').value,
    fixed_ip: $('f_fixedip').value.trim(), max_online: Number($('f_maxonline').value) || 1,
    phone: $('f_phone').value.trim(), remark: $('f_remark').value,
    expire_days: $('f_days').value || undefined, expire_date: $('f_date').value || undefined
  };
  try {
    let d;
    if (ACCT_EDIT) d = await API.json('PUT', '/api/accounts/' + encodeURIComponent(ACCT_EDIT), body);
    else d = await API.json('POST', '/api/accounts', body);
    if (d.error) { $('f_msg').textContent = d.error; return; }
    closeAcctModal();
    toast(d.password ? ('已保存，密码：' + d.password) : '已保存', 6000);
    loadAccounts(1);
  } catch(e) { $('f_msg').textContent = '保存失败'; }
}

// ---------- 连接历史 ----------
async function loadHistory(page) {
  const search = $('histSearch').value.trim();
  const size = $('histSize').value;
  try {
    const d = await API.json('GET', '/api/history?search=' + encodeURIComponent(search) + '&page=' + page + '&size=' + size);
    const body = $('histBody');
    if (!d.list.length) body.innerHTML = '<tr><td colspan="7" class="empty">暂无记录</td></tr>';
    else body.innerHTML = d.list.map(h => `
      <tr>
        <td>${h.username}</td><td>${h.vpn_ip}</td><td>${h.client_ip}</td>
        <td>${fmtTime(h.connected_at)}</td>
        <td>${h.disconnected_at?fmtTime(h.disconnected_at):'-'}</td>
        <td>${h.duration}</td>
        <td>${h.active?'<span class="badge badge-ok">在线</span>':'<span class="badge">已断开</span>'}</td>
      </tr>`).join('');
    renderPager('histPager', d.page, d.total, d.size, loadHistory);
  } catch(e) {}
}

// ---------- 操作日志 ----------
async function loadLogs(page) {
  try {
    const d = await API.json('GET', '/api/logs?page=' + page + '&size=20');
    const body = $('logBody');
    if (!d.list.length) body.innerHTML = '<tr><td colspan="4" class="empty">暂无日志</td></tr>';
    else body.innerHTML = d.list.map(l => `
      <tr><td>${fmtTime(l.ts)}</td><td>${l.user}</td><td>${l.action}</td><td style="color:#6b7280">${l.detail||''}</td></tr>`).join('');
    renderPager('logPager', d.page, d.total, d.size, loadLogs);
  } catch(e) {}
}

// ---------- 配置 ----------
const OPT_LABEL = {
  port: ['服务端口', 'OpenVPN 监听的端口。\n\n· 默认 1194（UDP）。\n· 若改用 TCP，常用 443。\n\n改动后必须重启服务才生效，且客户端 .ovpn 里的 remote 端口要同步改成一致，否则连不上。'],
  proto: ['协议', '传输层协议。\n\n· udp：默认。延迟低、吞吐高，多数场景首选。\n· tcp4 / tcp6：走 TCP，被某些网络或防火墙限制时更稳，端口建议配 443。\n\n改动后需重启，客户端 remote 的协议须保持一致。'],
  server: ['内网网段', 'VPN 客户端 IP 池，支持两种写法：\n\n· 「网络 掩码」：10.8.0.0 255.255.255.0\n· CIDR：10.8.0.0/24（保存时自动转为「网络 掩码」）\n\n默认 10.8.0.0/24，客户端分配到 10.8.0.2 ~ 10.8.0.254。改动会更换客户端 IP 段，需同步调整固定 IP 和已下发的 .ovpn；且不能与局域网网段（如 192.168.x）重叠，否则路由冲突。'],
  push_gateway: ['推送网关', 'redirect-gateway：是否把客户端全部流量导入 VPN。\n\n· 开：全局代理，远程办公、需要全链路加密时用。\n· 关：仅访问 VPN 网段走 VPN，浏览外网仍走本地宽带，速度更快。'],
  dns1: ['DNS 1', '推送给客户端的第一个 DNS。\n\n· 默认 8.8.8.8（谷歌）。\n· 国内推荐 223.5.5.5（阿里）或 119.29.29.29（腾讯），解析更快更稳。\n\n留空则不推送 DNS。开启「阻止外部 DNS」后，客户端只能用这里配置的 DNS。'],
  dns2: ['DNS 2', '推送给客户端的备用 DNS，同上。\n\n· 默认 8.8.4.4。\n· 留空则不推送。'],
  block_outside_dns: ['阻止外部 DNS', 'block-outside-dns：仅对 Windows 客户端生效。\n\n· 开：客户端只能用推送的 DNS，防止 DNS 泄漏。\n· 关：允许客户端使用系统 DNS。\n\n若 Windows 客户端出现 DNS 解析异常，先尝试关闭此项。'],
  push_routes: ['推送路由', '推送给客户端的额外路由，每行一条，支持两种写法：\n\n· 「网络 掩码」：192.168.1.0 255.255.255.0\n· CIDR：192.168.1.0/24（保存时自动转为「网络 掩码」）\n\n· 例如填 192.168.1.0/24，客户端就能访问家里局域网/NAS，而不用全部流量走 VPN。\n· 配合「推送网关」关使用：只把指定网段走 VPN，其余走本地宽带，速度更快。\n· 可填多行多条网段；留空则不推送额外路由。\n\n改动后需重启服务生效，且客户端网段不能与 VPN 内网网段重复。'],
  keepalive_interval: ['探活间隔', '心跳探活间隔（秒）：客户端每隔 N 秒向服务器发送一次心跳确认在线。\n\n· 默认 1 秒。\n· 调大（如 10~30）：减少 NAT/运营商设备因空闲超时而掐断连接导致的掉线，但断线检测会变慢。\n· 调小：检测更快，心跳流量略增。\n\n和「重连次数」配合：间隔 × 次数 ≈ 判定断线所需时长。'],
  keepalive_retry: ['重连次数', '心跳超时重连次数：连续 N 次未收到心跳即判定断线并自动重连。\n\n· 默认 12。\n· 调大（如 30~60）：更抗网络抖动，不容易误判断线。\n· 调小（如 3~5）：断线判定更快、重连更及时。\n\n移动网络经验值：探活 10 秒 + 重连 3 次（约 30 秒判死）。'],
  cipher: ['加密算法', '数据加密算法。\n\n· AES-128-GCM：默认。速度最快，安全性足够。\n· AES-256-GCM：更安全，CPU 开销略高。\n· CHACHA20-POLY1305：旧设备/无硬件 AES 加速的客户端更快。\n\n改动后需重启；GCM 系列客户端会自动协商，无需改客户端。'],
  max_clients: ['最大连接数', '同时在线客户端会话上限。\n\n· 默认 100。\n· 调大：支持更多并发连接，但受服务器 CPU/带宽限制。\n· 调小：防止超载，超过上限的新连接会被拒绝。'],
  duplicate_cn: ['允许同账号多端在线', 'duplicate-cn：同一账号是否允许多台设备同时在线。\n\n· 开：同一账号可在多台设备同时在线，互不踢下线。\n· 关：新连接会顶掉旧连接（后登先断），适合一人一号防共享。\n\n默认关。'],
  explicit_exit_notify: ['显式退出通知', 'explicit-exit-notify：服务器主动断开时是否通知客户端。\n\n· 开：断电/重启时客户端立即感知，重连更快。\n· 关：客户端靠心跳超时才发现，较慢但兼容性更好。\n\n默认开。'],
  verb: ['日志级别', '日志详细程度 0~4。\n\n· 0：最静默，只记错误。\n· 1~2：常规。\n· 3：较详细，排障用。\n· 4：最详细，日志会很大。\n\n平时用 2~3，排障时用 4。'],
};
let CFG = null;
function esc(s) { return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;'); }
async function loadConfig() {
  try {
    CFG = await API.json('GET', '/api/config');
    $('confText').value = CFG.content || '';
    const o = CFG.options || {};
    $('confInfo').textContent = `端口 ${o.port||'-'} / ${o.proto||'-'} / 网段 ${o.server||'-'}`;
    renderOptForm();
  } catch(e) {}
}
function renderOptForm() {
  if (!CFG) return;
  const groups = {};
  for (const f of (CFG.fields || [])) { (groups[f[2]] = groups[f[2]] || []).push(f); }
  let html = '';
  for (const g of Object.keys(groups)) {
    html += `<div class="opt-group">${esc(g)}</div>`;
    const rows = {};
    for (const f of groups[g]) { const rk = f[3] || ('__' + f[0]); (rows[rk] = rows[rk] || []).push(f); }
    for (const rk of Object.keys(rows)) {
      html += '<div class="opt-row">';
      for (const f of rows[rk]) {
        const [key, type] = f;
        const v = (CFG.options || {})[key];
        const lb = OPT_LABEL[key] || [key, ''];
        if (type === 'bool') {
          html += `<div class="opt-check"><input type="checkbox" data-o="${key}" ${v ? 'checked' : ''}>
                   <span class="opt-label">${esc(lb[0])} <span class="i" data-k="${key}">ⓘ</span></span></div>`;
        } else {
          html += `<div><span class="opt-label">${esc(lb[0])} <span class="i" data-k="${key}">ⓘ</span></span>`;
          if (type === 'choice') html += `<select data-o="${key}">${(CFG.choices && CFG.choices[key] || []).map(x => `<option value="${x}" ${x == v ? 'selected' : ''}>${x}</option>`).join('')}</select>`;
          else if (type === 'routes') html += `<textarea class="rt" data-o="${key}" rows="3" spellcheck="false">${esc(v)}</textarea>`;
          else html += `<input data-o="${key}" value="${esc(v)}">`;
          html += '</div>';
        }
      }
      html += '</div>';
    }
  }
  $('optForm').innerHTML = html;
}
function collectOpts() {
  const vals = {};
  document.querySelectorAll('#optForm [data-o]').forEach(el => {
    vals[el.dataset.o] = el.type === 'checkbox' ? el.checked : el.value;
  });
  return vals;
}
function openConfModal() {
  $('confText').value = (CFG && CFG.content) || '';
  updConfMeta();
  $('confModal').style.display = 'flex';
}
function closeConfModal() { $('confModal').style.display = 'none'; }
function updConfMeta() {
  const el = $('confMeta'); if (!el) return;
  const v = $('confText').value || '';
  el.textContent = v.length + ' 字符 / ' + v.split('\n').length + ' 行';
}
async function reloadConfModal() {
  try { await loadConfig(); $('confText').value = (CFG && CFG.content) || ''; updConfMeta(); } catch(e) {}
}
// ---------- CIDR 归一化 ----------
function normNet(s) {
  // CIDR(10.8.0.0/24) -> '10.8.0.0 255.255.255.0'；已是掩码形式则原样返回
  s = (s || '').trim();
  if (!s || s.indexOf('/') < 0) return s;
  try {
    const [net, pfx] = s.split('/');
    const n = net.split('.').map(Number), p = Number(pfx);
    if (n.length !== 4 || n.some(isNaN) || isNaN(p) || p < 0 || p > 32) return s;
    const mask = [];
    for (let i = 0; i < 4; i++) {
      const bits = Math.max(0, Math.min(8, p - i * 8));
      mask.push(bits >= 8 ? 255 : 256 - Math.pow(2, 8 - bits));
    }
    const netaddr = n.map((x, i) => x & mask[i]);
    return netaddr.join('.') + ' ' + mask.join('.');
  } catch (e) { return s; }
}
async function saveConfig() {
  const vals = collectOpts();
  vals.server = normNet(vals.server || '').trim();
  vals.push_routes = (vals.push_routes || '').split('\n').map(normNet).join('\n');
  if (!confirm('保存后需重启服务才生效，继续？')) return;
  try {
    const d = await API.json('POST', '/api/config', {mode: 'fields', vals});
    if (d.error) { toast(d.error, 4000); return; }
    toast(d.msg || '已保存'); closeConfModal(); loadConfig();
  } catch(e) { toast('保存失败'); }
}
async function saveConfigRaw() {
  try {
    const d = await API.json('POST', '/api/config', {mode: 'raw', content: $('confText').value});
    if (d.error) { toast(d.error, 4000); return; }
    closeConfModal();
    toast(d.msg || '已保存');
    loadConfig();
  } catch(e) { toast('保存失败'); }
}
async function restartService() {
  if (!confirm('确认重启 OpenVPN 服务？所有在线连接会断开。')) return;
  try { const d = await API.json('POST', '/api/service/restart'); toast(d.msg || '已重启'); setTimeout(loadOverview, 3000); }
  catch(e) { toast('重启失败'); }
}

// ---------- 设置 ----------
// ---------- 有效期 天数<->日期 双向联动 ----------
let _calcLock = false;
function _fmtDate(d) {
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
}
function _today0() { const n = new Date(); n.setHours(0, 0, 0, 0); return n; }
// 输入天数 → 算出到期日期
function calcDateFromDays() {
  if (_calcLock) return;
  const v = $('f_days').value.trim();
  if (v === '') return;
  const days = parseInt(v, 10);
  if (isNaN(days) || days < 0) return;
  const dt = new Date(_today0().getTime() + days * 86400000);
  _calcLock = true; $('f_date').value = _fmtDate(dt); _calcLock = false;
}
// 编辑到期日期 → 算出天数
function calcDaysFromDate() {
  if (_calcLock) return;
  const v = $('f_date').value;
  if (!v) return;
  const dv = new Date(v + 'T00:00:00');
  if (isNaN(dv)) return;
  const days = Math.round((dv - _today0()) / 86400000);
  _calcLock = true; $('f_days').value = Math.max(0, days); _calcLock = false;
}
function _initCalcLink() {
  if ($('f_days') && $('f_date')) {
    $('f_days').addEventListener('input', calcDateFromDays);
    $('f_days').addEventListener('change', calcDateFromDays);
    $('f_date').addEventListener('input', calcDaysFromDate);
    $('f_date').addEventListener('change', calcDaysFromDate);
  }
}
// ---------- 分页 ----------
function renderPager(id, page, total, size, fn) {
  const pages = Math.max(Math.ceil(total / size), 1);
  const el = $(id);
  el.innerHTML = `<span>共 ${total} 条 / 第 ${page}/${pages} 页</span>
    <button onclick="(${fn.name})(1)" ${page<=1?'disabled':''}>首页</button>
    <button onclick="(${fn.name})(${page-1})" ${page<=1?'disabled':''}>上一页</button>
    <button onclick="(${fn.name})(${page+1})" ${page>=pages?'disabled':''}>下一页</button>
    <button onclick="(${fn.name})(${pages})" ${page>=pages?'disabled':''}>末页</button>`;
}
