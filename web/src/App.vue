<script setup lang="ts">
import { ref, computed, onMounted } from "vue";
import {
  LayoutGrid,
  Bot,
  Users,
  ShieldCheck,
  Blocks,
  ScrollText,
  Settings,
  LogOut,
  Menu,
  X,
  Plus,
  ArrowUpRight,
  RefreshCw,
  MessagesSquare,
  Send,
  ShieldAlert,
  Upload,
  ChevronRight,
  Box,
  Check,
  Trash2,
} from "lucide-vue-next";
type Obj = Record<string, any>;
const pages = [
  "运行总览",
  "机器人",
  "群管理",
  "广告巡查",
  "插件中心",
  "事件日志",
  "系统设置",
];
const icons = [
  LayoutGrid,
  Bot,
  Users,
  ShieldCheck,
  Blocks,
  ScrollText,
  Settings,
];
const page = ref(0),
  menu = ref(false),
  status = ref<Obj>({}),
  cfg = ref<Obj>({ bots: [], groups: {}, plugins: [] }),
  sum = ref<Obj>({}),
  login = ref({ name: "admin", password: "", token: "", old: "" }),
  pending = ref(false),
  toast = ref(""),
  error = ref(false);
const modal = ref(""),
  draft = ref<Obj>({}),
  existing = ref(false),
  file = ref<HTMLInputElement>(),
  replace = ref<Obj>(),
  json = ref(""),
  entries = ref<Obj[]>([]),
  kind = ref(""),
  query = ref(""),
  group = ref(""),
  op = ref<Obj>({}),
  result = ref(""),
  last = ref("");
let timeout = 0;
const act: Record<string, string> = {
  bot_state: "机器人权限",
  info: "群资料",
  members: "成员列表",
  restrict_chat_setting: "禁言列表",
  join_request_list: "入群申请",
  member_blacklist: "黑名单",
  mute: "禁言",
  extend: "调整时长",
  unmute: "解除禁言",
  recall: "撤回消息",
  approve: "同意入群",
  decline: "拒绝入群",
  kick: "移出群聊",
  block: "加入黑名单",
  unblock: "解除黑名单",
};
const modes: Record<string, string> = {
  off: "关闭",
  watch: "仅记录",
  warn: "警告",
  recall: "撤回",
  mute: "撤回并累计禁言",
};
const permissions: Record<string, string> = {
  reply: "回复消息",
  storage: "独立存储",
  media: "富媒体",
  recall: "撤回当前消息",
  log: "写日志",
  mute: "禁言发送人",
  manage: "执行管理指令",
  flag: "提交广告判定",
};
const mutating = computed(() => Object.keys(act).indexOf(op.value.action) >= 6);
const groups = computed(() =>
  Object.keys(cfg.value.groups).filter(
    (k) =>
      !query.value ||
      [k, cfg.value.groups[k].name]
        .join(" ")
        .toLowerCase()
        .includes(query.value.toLowerCase()),
  ),
);
const trend = computed(() => sum.value.stats || []);
const max = computed(() => Math.max(4, ...trend.value.map((r: any[]) => r[1])));
const metrics = computed(() => [
  ["收到消息", trend.value.at(-1)?.[1] || 0, MessagesSquare],
  ["成功回复", trend.value.at(-1)?.[2] || 0, Send],
  ["广告命中", trend.value.at(-1)?.[3] || 0, ShieldAlert],
  ["接入群聊", Object.keys(cfg.value.groups).length, Users],
]);
const when = (s: number) =>
  new Date(s * 1000).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
const clone = (o: any) => JSON.parse(JSON.stringify(o));
const guardActive = computed(() =>
  cfg.value.plugins.some(
    (p: Obj) => p.id === "guard" && p.enabled && p.grants.includes("flag"),
  ),
);
const aiReady = computed(() => cfg.value.ai);
function alertMsg(s: string, bad = false) {
  toast.value = s;
  error.value = bad;
  clearTimeout(timeout);
  timeout = window.setTimeout(() => (toast.value = ""), 4400);
}
async function api(
  path: string,
  data?: any,
  method = data === undefined ? "GET" : "POST",
  headers: Obj = {},
) {
  const r = await fetch("/api/" + path, {
    method,
    headers: {
      "X-Myth": "1",
      "Content-Type":
        data instanceof File ? "application/zip" : "application/json",
      ...headers,
    },
    body: data instanceof File ? data : JSON.stringify(data),
  });
  const v = await r.json().catch(() => ({ detail: "服务暂不可用" }));
  if (r.status === 401) status.value.user = "";
  if (!r.ok) throw Error(v.detail || "请求失败");
  return v;
}
async function run(fn: () => Promise<any>) {
  if (pending.value) return;
  pending.value = true;
  try {
    await fn();
  } catch (e: any) {
    alertMsg(e.message, true);
  } finally {
    pending.value = false;
  }
}
async function refresh() {
  const [s, c] = await Promise.all([api("summary"), api("config")]);
  sum.value = s;
  cfg.value = c;
  last.value = new Date().toLocaleTimeString("zh-CN");
  if (page.value === 5) await logs();
}
async function logs(more = false) {
  const data = await api(
    "logs?kind=" +
      encodeURIComponent(kind.value) +
      "&before=" +
      (more ? entries.value.at(-1)?.id : 0),
  );
  entries.value = more ? [...entries.value, ...data] : data;
  if (more && !data.length) alertMsg("已到最后一条");
}
function go(i: number) {
  toast.value = "";
  page.value = i;
  menu.value = false;
  modal.value = "";
  query.value = "";
  window.scrollTo(0, 0);
  run(refresh);
}
function signIn() {
  run(async () => {
    const res = await api("login", login.value);
    Object.assign(status.value, { ...res, setup: false });
    login.value = { name: res.user, password: "", token: "", old: "" };
    page.value = 0;
    await refresh();
  });
}
function logout() {
  run(async () => {
    await api("logout", {});
    location.reload();
  });
}
function account() {
  run(async () => {
    await api("account", login.value);
    location.reload();
  });
}
function edit(type: string, obj?: Obj) {
  draft.value = clone(obj || {});
  existing.value = !!obj;
  modal.value = type;
}
function bot(b?: Obj) {
  edit("机器人", b);
  if (!b)
    draft.value = {
      app: "",
      name: "",
      secret: "",
      mode: "webhook",
      enabled: true,
      sandbox: false,
      intents: 33554432,
      owners: [],
      supers: [],
    };
}
function policy(key = "") {
  if (!cfg.value.bots.length) return alertMsg("请先接入机器人", true);
  edit("群策略", cfg.value.groups[key]);
  const [app, g] = key.split(":");
  draft.value = {
    ...clone(cfg.value.groups[key] || cfg.value.defaults),
    app: app || cfg.value.bots[0].app,
    g: g || "",
  };
}
function action(k: string) {
  group.value = k;
  op.value = {
    action: "bot_state",
    target: "",
    seconds: 600,
    cursor: "",
    request_id: "",
  };
  result.value = "";
  edit("群管操作");
}
function plugin(p: Obj) {
  edit("插件设置", p);
  json.value = JSON.stringify(p.config, null, 2);
}
function save() {
  run(async () => {
    const d = clone(draft.value);
    if (modal.value === "机器人") await api("bots", d);
    if (modal.value === "群策略") {
      const { app, g, ...settings } = d;
      await api("groups/" + app + "/" + encodeURIComponent(g), settings);
    }
    if (modal.value === "插件设置") {
      const { enabled, grants, digest } = d;
      await api("plugins/" + d.id, {
        enabled,
        grants,
        digest,
        config: JSON.parse(json.value),
      });
    }
    modal.value = "";
    await refresh();
    alertMsg("已保存");
  });
}
function remove(type: string, id: string) {
  if (
    !confirm(
      type === "plugins"
        ? "卸载插件并删除其存储数据？"
        : "移除机器人？群策略将保留。",
    )
  )
    return;
  run(async () => {
    await api(type + "/" + id, undefined, "DELETE");
    modal.value = "";
    await refresh();
    alertMsg("已移除");
  });
}
function operate() {
  if (
    mutating.value &&
    !confirm(act[op.value.action] + " · " + op.value.target + "，确认执行？")
  )
    return;
  run(async () => {
    result.value = "";
    const v = await api(
      "groups/" + group.value.replace(":", "/") + "/action",
      op.value,
    );
    result.value = JSON.stringify(v, null, 2);
  });
}
function pick(p?: Obj) {
  replace.value = p;
  file.value!.click();
}
function install() {
  const f = file.value?.files?.[0];
  if (!f) return;
  file.value!.value = "";
  run(async () => {
    if (f.size > 1048576) throw Error("ZIP 不能超过 1 MiB");
    const p = replace.value;
    const v = await api(
      "plugins",
      f,
      "POST",
      p ? { "X-Replace": p.digest } : {},
    );
    await refresh();
    plugin(cfg.value.plugins.find((i: Obj) => i.id === v.id));
    alertMsg("安装完成，请核对权限后启用");
  });
}
function list(event: Event, k: string) {
  draft.value[k] = (event.target as HTMLTextAreaElement).value
    .split(/[，,\n]/)
    .map((s) => s.trim())
    .filter(Boolean);
}
const listFields = computed(() =>
  modal.value === "机器人"
    ? [
        ["owners", "主人 OpenID"],
        ["supers", "超级管理员 OpenID"],
      ]
    : [
        ["admins", "群管理员 OpenID"],
        ["allow", "免检成员 OpenID"],
        ["words", "关键词"],
        ["domains", "放行域名"],
        ["disabled", "本群禁用的插件 ID"],
      ],
);
onMounted(async () => {
  await run(async () => {
    status.value = await api("status");
    if (status.value.user) {
      login.value.name = status.value.user;
      await refresh();
    }
  });
  setInterval(() => {
    if (
      !pending.value &&
      status.value.user &&
      !modal.value &&
      !document.hidden
    ) {
      if (page.value === 5 && entries.value.length <= 100)
        logs().catch(() => {});
      if (page.value === 0) refresh().catch(() => (last.value = "连接中断"));
    }
  }, 8000);
});
</script>
<template>
  <div v-if="toast" class="toast" :class="{ bad: error }" role="status">
    {{ toast }}
  </div>
  <div v-if="!status.user" class="auth">
    <form class="card authbox" @submit.prevent="signIn" v-if="status.version">
      <div class="brand"><span class="logo">M</span>MythBot</div>
      <h1>{{ status.setup ? "初始化管理员" : "登录管理台" }}</h1>
      <p>
        {{
          status.setup
            ? "安装码由服务器首次运行安装脚本时生成。"
            : "神话机器人框架 · v" + status.version
        }}
      </p>
      <label v-if="status.setup"
        >安装码<input
          required
          type="password"
          autocomplete="off"
          v-model="login.token"
      /></label>
      <label
        >管理员账号<input
          required
          maxlength="40"
          v-model.trim="login.name"
          autocomplete="username"
      /></label>
      <label
        >登录密码<input
          type="password"
          required
          minlength="10"
          maxlength="128"
          v-model="login.password"
          placeholder="至少 10 位"
          :autocomplete="status.setup ? 'new-password' : 'current-password'"
      /></label>
      <button class="primary" :disabled="pending">
        {{ pending ? "连接中…" : status.setup ? "完成初始化" : "登录"
        }}<ArrowUpRight />
      </button>
    </form>
    <span v-else>连接管理服务中…</span>
  </div>
  <template v-else>
    <div class="veil mobile" v-if="menu" @click="menu = false"></div>
    <aside :class="{ open: menu }">
      <div class="brand"><span class="logo">M</span>MythBot</div>
      <nav>
        <button
          v-for="(name, i) in pages"
          :key="name"
          :class="{ active: page === i }"
          @click="go(i)"
        >
          <component :is="icons[i]" />{{ name }}
        </button>
      </nav>
      <div class="foot">
        <small>神话机器人 · {{ status.version }}</small
        ><small>酷猫爱玩机</small
        ><button @click="logout"><LogOut />退出登录</button>
      </div>
    </aside>
    <main>
      <header>
        <button class="mobile" aria-label="菜单" @click="menu = true">
          <Menu /></button
        ><b>{{ pages[page] }}</b>
        <div class="spacer" />
        <span class="muted desktop">{{ last }}</span><button
          aria-label="刷新"
          @click="run(refresh)"
        >
          <RefreshCw :class="{ spin: pending }" /></button
        ><span class="avatar">{{ status.user[0].toUpperCase() }}</span>
      </header>
      <div class="body">
        <template v-if="page === 0">
          <div class="row heading">
            <div>
              <h1>今日概况</h1>
              <p>北京时间 · {{ trend.at(-1)?.[0] }}</p>
            </div>
            <button class="primary" @click="bot()"><Plus />接入机器人</button>
          </div>
          <div class="metrics">
            <article v-for="m in metrics" :key="m[0]" class="card">
              <div class="row">
                <span>{{ m[0] }}</span><component :is="m[2]" />
              </div>
              <strong>{{ m[1] }}</strong>
            </article>
          </div>
          <div class="split">
            <section class="card">
              <div class="row">
                <h2>消息接收量</h2>
                <small>最近 7 天</small>
              </div>
              <div class="chart">
                <div v-for="d in trend" :key="d[0]">
                  <b>{{ d[1] }}</b><i
                    :style="{ height: (d[1] / max) * 116 + 3 + 'px' }"
                  /><small>{{ d[0].slice(5) }}</small>
                </div>
              </div>
            </section>
            <section class="card">
              <h2>服务状态</h2>
              <div
                class="kv"
                v-for="i in [
                  ['插件执行器', sum.runner ? '运行中' : '未就绪'],
                  ['待处理事件', sum.queue || 0],
                  ['主进程内存', (sum.memory || 0) + ' MB'],
                  [
                    '连续运行',
                    Math.floor((sum.uptime || 0) / 3600) +
                      ' 小时 ' +
                      Math.floor(((sum.uptime || 0) / 60) % 60) +
                      ' 分钟',
                  ],
                ]"
              >
                <span>{{ i[0] }}</span><b>{{ i[1] }}</b>
              </div>
            </section>
          </div>
          <section class="card">
            <div class="row">
              <h2>最近事件</h2>
              <button @click="go(5)">查看全部<ChevronRight /></button>
            </div>
            <div v-for="l in sum.logs" class="event">
              <time>{{ when(l.time) }}</time><span class="tag">{{
                l.kind
              }}</span
              ><span>{{ l.text }}</span>
            </div>
          </section>
        </template>
        <template v-if="page === 1">
          <div class="row heading">
            <h1>机器人接入</h1>
            <button class="primary" @click="bot()"><Plus />添加</button>
          </div>
          <section class="card item" v-for="b in cfg.bots">
            <div>
              <h2>
                {{ b.name }} <span class="tag">{{ sum.states?.[b.app] }}</span>
              </h2>
              <p>
                {{ b.app }} · {{ b.mode === "ws" ? "WebSocket" : "Webhook" }} ·
                {{ b.sandbox ? "沙箱" : "正式环境" }}
              </p>
            </div>
            <div class="actions">
              <button
                :disabled="!b.enabled || pending"
                @click="
                  run(async () =>
                    alertMsg(
                      (await api('bots/' + b.app + '/test', {})).message,
                    ),
                  )
                "
              >
                验证令牌</button
              ><button @click="bot(b)">设置</button>
            </div>
          </section>
          <div v-if="!cfg.bots.length" class="empty card">
            <Bot />
            <h2>尚未接入机器人</h2>
            <p>准备好 QQ 开放平台的 AppID 和 AppSecret 即可添加。</p>
          </div>
        </template>
        <template v-if="page === 2 || page === 3">
          <div class="row heading">
            <h1>{{ page === 2 ? "群聊列表" : "巡查策略" }}</h1>
            <button class="primary" @click="policy()"><Plus />添加群</button>
          </div>
          <p v-if="!guardActive" class="note red">
            广告巡查未启用或缺少判定权限，当前策略不生效。
          </p>
          <p v-if="page === 3" class="note">
            仅检测 QQ
            实际推送的消息。新群默认只记录，启用自动处置前请核实机器人权限。
          </p>
          <input
            class="search"
            v-model="query"
            placeholder="搜索群备注、OpenID 或 AppID"
          />
          <section class="card item" v-for="k in groups">
            <div>
              <h2>
                {{ cfg.groups[k].name || "未备注群聊" }}
                <span class="tag">{{
                  cfg.groups[k].disabled.includes("guard") || !guardActive
                    ? "巡查停用"
                    : modes[cfg.groups[k].mode]
                }}</span>
              </h2>
              <p>{{ k.replace(":", " / ") }}</p>
            </div>
            <div class="actions">
              <button @click="policy(k)">编辑策略</button
              ><button v-if="page === 2" @click="action(k)">群管操作</button>
            </div>
          </section>
          <div v-if="!groups.length" class="empty card">
            <Users />
            <h2>没有匹配的群聊</h2>
            <p>收到群事件后会自动登记，也可手动添加。</p>
          </div>
          <button
            v-if="page === 3"
            @click="
              kind = '广告';
              go(5);
            "
          >
            查看命中记录<ChevronRight />
          </button>
        </template>
        <template v-if="page === 4">
          <div class="row heading">
            <h1>已安装插件</h1>
            <button class="primary" @click="pick()"><Upload />安装 ZIP</button>
          </div>
          <input
            hidden
            ref="file"
            type="file"
            accept=".zip"
            @change="install"
          />
          <div class="plugins">
            <section class="card" v-for="p in cfg.plugins">
              <div class="row">
                <span class="symbol"><Box /></span
                ><span class="tag" :class="{ off: !p.enabled }">{{
                  p.enabled ? "已启用" : "未启用"
                }}</span>
              </div>
              <h2>
                {{ p.name }} <small>v{{ p.version }}</small>
              </h2>
              <small>{{ p.id }} · {{ p.author }}</small>
              <p>{{ p.description }}</p>
              <div class="actions">
                <button @click="plugin(p)">配置与权限</button
                ><button @click="pick(p)">更新</button>
              </div>
            </section>
          </div>
          <p class="note">
            仅安装可信作者的插件。更新后会自动停用，需重新核对权限。
          </p>
        </template>
        <template v-if="page === 5">
          <div class="row heading">
            <h1>事件记录</h1>
            <select v-model="kind" @change="run(() => logs())">
              <option value="">全部类型</option>
              <option
                v-for="k in [
                  '系统',
                  '连接',
                  '事件',
                  '群管',
                  '广告',
                  '配置',
                  '插件',
                  '异常',
                ]"
              >
                {{ k }}
              </option>
            </select>
          </div>
          <section class="card">
            <p v-if="!entries.length">暂无记录</p>
            <div v-for="l in entries" class="event">
              <time>{{ when(l.time) }}</time><span
                class="tag"
                :class="{ red: l.kind === '异常' }"
                >{{ l.kind }}</span
              ><span>{{ l.text }}</span>
            </div>
            <button v-if="entries.length >= 100" @click="run(() => logs(true))">
              更早记录
            </button>
          </section>
        </template>
        <template v-if="page === 6">
          <div class="split">
            <form class="card" @submit.prevent="account">
              <h2>修改管理员凭据</h2>
              <label
                >管理员账号<input required v-model.trim="login.name" /></label
              ><label
                >原密码<input
                  required
                  type="password"
                  v-model="login.old" /></label
              ><label
                >新密码<input
                  required
                  minlength="10"
                  type="password"
                  v-model="login.password"
                  placeholder="至少 10 位" /></label
              ><button class="primary">保存并重新登录</button>
            </form>
            <section class="card">
              <h2>运行信息</h2>
              <div class="kv"><span>MythBot</span>v{{ status.version }}</div>
              <div class="kv"><span>作者</span>酷猫爱玩机</div>
              <div class="kv">
                <span>语义服务</span>{{ aiReady ? "已配置" : "未配置" }}
              </div>
              <p>数据备份和升级均在服务器执行，命令见搭建说明。</p>
            </section>
          </div>
        </template>
      </div>
    </main>
    <div v-if="modal" class="veil" @click.self="modal = ''">
      <div class="dialog card" role="dialog" aria-modal="true">
        <div class="row">
          <h2>{{ modal }}</h2>
          <button aria-label="关闭" @click="modal = ''"><X /></button>
        </div>
        <form @submit.prevent="modal === '群管操作' ? operate() : save()">
          <template v-if="modal === '机器人'"
            ><label>名称<input required v-model.trim="draft.name" /></label
            ><label
              >AppID<input
                required
                pattern="[0-9]{4,32}"
                :disabled="existing"
                v-model.trim="draft.app" /></label
            ><label
              >AppSecret<input
                type="password"
                autocomplete="new-password"
                :required="!existing"
                :placeholder="existing ? '留空保持不变' : ''"
                v-model.trim="draft.secret" /></label
            ><label
              >接收方式<select v-model="draft.mode">
                <option value="webhook">Webhook 回调</option>
                <option value="ws">WebSocket 网关</option>
              </select></label
            >
            <p v-if="draft.mode === 'webhook'">
              回调路径 /qq/{{ draft.app || "AppID" }}
            </p>
            <label v-else
              >Intents 事件位值<input
                type="number"
                required
                min="1"
                v-model.number="draft.intents"
            /></label>
            <div class="actions">
              <label class="check"
                ><input type="checkbox" v-model="draft.enabled" />启用</label
              ><label class="check"
                ><input type="checkbox" v-model="draft.sandbox" />沙箱</label
              >
            </div></template
          >
          <template v-if="modal === '群策略'">
            <label
              >所属机器人<select :disabled="existing" v-model="draft.app">
                <option v-for="b in cfg.bots" :value="b.app">
                  {{ b.name }} · {{ b.app }}
                </option>
              </select></label
            >
            <label
              >群 OpenID<input
                required
                :disabled="existing"
                v-model.trim="draft.g" /></label
            ><label>群备注<input v-model.trim="draft.name" /></label>
            <label
              >广告处置<select v-model="draft.mode">
                <option v-for="(v, k) in modes" :value="k">{{ v }}</option>
              </select></label
            >
            <template v-if="draft.mode === 'mute'"
              ><label
                >24 小时内命中次数<input
                  required
                  type="number"
                  min="1"
                  max="100"
                  v-model.number="draft.limit" /></label
              ><label
                >禁言秒数<input
                  required
                  type="number"
                  min="1"
                  max="2592000"
                  v-model.number="draft.seconds" /></label
            ></template>
            <div class="actions">
              <label
                class="check"
                v-for="i in [
                  ['links', '外链'],
                  ['ocr', '图片文字'],
                  ['qr', '二维码'],
                  ['ai', '外部语义服务'],
                ]"
                ><input
                  type="checkbox"
                  :disabled="i[0] === 'ai' && !aiReady && !draft.ai"
                  v-model="draft[i[0]]"
                />{{ i[1] }}</label
              >
            </div>
            <p v-if="draft.ai">消息正文及识别文字会发送至配置的外部服务。</p>
            <label
              >30 秒内重复次数，0 为关闭<input
                type="number"
                min="0"
                max="50"
                required
                v-model.number="draft.repeat" /></label
            ><label>正则表达式<input v-model="draft.pattern" /></label
          ></template>
          <template v-if="['机器人', '群策略'].includes(modal)"
            ><label v-for="i in listFields" :key="i[0]"
              >{{ i[1]
              }}<textarea
                rows="2"
                placeholder="多项用逗号或换行分隔"
                :value="draft[i[0]].join('\n')"
                @change="list($event, i[0])"
              ></textarea></label
          ></template>
          <template v-if="modal === '插件设置'"
            ><h3>{{ draft.name }}</h3>
            <label class="check"
              ><input type="checkbox" v-model="draft.enabled" />启用插件</label
            >
            <p>允许的操作</p>
            <div class="actions">
              <label v-for="k in draft.permissions" class="check"
                ><input type="checkbox" :value="k" v-model="draft.grants" />{{
                  permissions[k]
                }}</label
              >
            </div>
            <label
              >配置 JSON<textarea
                class="code"
                rows="8"
                v-model="json"
              ></textarea></label
          ></template>
          <template v-if="modal === '群管操作'"
            ><p>{{ group }}</p>
            <label
              >操作<select
                v-model="op.action"
                @change="
                  result = '';
                  op.target = '';
                  op.cursor = '';
                  op.request_id = '';
                "
              >
                <option v-for="(v, k) in act" :value="k">{{ v }}</option>
              </select></label
            ><label v-if="mutating"
              >{{ op.action === "recall" ? "消息 ID" : "成员 OpenID"
              }}<input required v-model.trim="op.target" /></label
            ><label
              v-else-if="
                ['members', 'member_blacklist', 'join_request_list'].includes(
                  op.action,
                )
              "
              >分页游标（可选）<input v-model.trim="op.cursor" /></label
            ><label v-if="['mute', 'extend'].includes(op.action)"
              >时长（秒）<input
                type="number"
                min="1"
                max="2592000"
                v-model.number="op.seconds" /></label
            ><label v-if="['approve', 'decline'].includes(op.action)"
              >申请 ID<input v-model.trim="op.request_id"
            /></label>
            <pre v-if="result">{{ result }}</pre>
          </template>
          <div class="actions bottom">
            <button
              type="button"
              class="danger"
              v-if="existing && ['插件设置', '机器人'].includes(modal)"
              @click="
                remove(
                  modal === '机器人' ? 'bots' : 'plugins',
                  draft.id || draft.app,
                )
              "
            >
              <Trash2 />{{ modal === "机器人" ? "移除" : "卸载" }}
            </button>
            <div class="spacer" />
            <button class="primary" :disabled="pending">
              <Check />{{ modal === "群管操作" ? "执行" : "保存设置" }}
            </button>
          </div>
        </form>
      </div>
    </div>
  </template>
</template>
