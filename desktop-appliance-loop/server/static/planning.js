const $ = (t, a, ...c) => {
  const e = document.createElement(t);
  for (const k in a || {})
    k === "class"
      ? (e.className = a[k])
      : k === "value"
        ? (e.value = a[k])
        : k === "checked"
          ? (e.checked = !!a[k])
          : k.startsWith("on")
            ? e.addEventListener(k.slice(2), a[k])
            : e.setAttribute(k, a[k]);
  c.flat().forEach((x) => e.append(x instanceof Node ? x : document.createTextNode(x == null ? "" : x)));
  return e;
};
const OP = {
  cat: ["桌面小家电", "可穿戴", "智能家居", "IoT 传感器", "手持工具", "其他"],
  power: [
    ["usb", "USB-C 5V 受电", 0],
    ["adapter", "外置认证电源适配器", 1],
    ["li", "内置锂电池", 3],
    ["mains", "机内市电", 5],
  ],
  radio: [
    ["none", "无无线", 0],
    ["ble", "蓝牙 BLE", 1],
    ["wifi", "Wi-Fi", 2],
    ["cell", "蜂窝", 3],
  ],
  haz: [
    ["heat", "发热元件", 3],
    ["motor", "电机/运动部件", 1],
    ["water", "水/液体", 3],
    ["contact", "接触食品或皮肤", 2],
  ],
  mk: ["CN", "US", "EU", "多市场"],
};
const GP = {
    mains: "机内市电：必须由安规人员评审，不建议作为第一轮试点",
    li: "内置锂电池：电池保护、运输与安全评审（标准待核实）",
    adapter: "外置电源：选用已认证电源，核对额定输出与接口",
  },
  GR = {
    ble: "蓝牙：无线认证与天线布局（按目标市场待核实）",
    wifi: "Wi-Fi：无线认证与天线布局（按目标市场待核实）",
    cell: "蜂窝：无线认证与运营商要求（待核实）",
  },
  GH = {
    heat: "发热元件：过温冗余保护、阻燃材料等级",
    motor: "电机/运动部件：防护网与防夹、堵转保护",
    water: "水/液体：防水、绝缘、防干烧",
    contact: "接触食品或皮肤：材料合规（标准待核实）",
  };
const lab = (l, k) => (l.find((x) => x[0] === k) || [, k])[1],
  w = (l, k) => (l.find((x) => x[0] === k) || [0, 0, 0])[2];
const gates = (p) =>
  [
    GP[p.power] && p.power !== "usb" ? GP[p.power] : null,
    GR[p.radio],
    ...(p.haz || []).map((h) => GH[h]),
  ].filter(Boolean);
const risk = (p) => {
  const s = w(OP.power, p.power) + w(OP.radio, p.radio) + (p.haz || []).reduce((a, h) => a + w(OP.haz, h), 0);
  return s <= 1
    ? ["低", "ok", "适合作为第一轮试点：直接跑通阶段 0–5。"]
    : s <= 4
      ? ["中", "wn", "先做不含高风险特性的最小版本，跑通后再逐项引入。"]
      : ["高", "er", "不建议作为第一轮：先拆出低风险最小版；高风险项须由专业人员主导。"];
};
const plan = (p) => {
  const S = [],
    A = (n, a, t) => S.push({ n, a, t }),
    e = p.elec,
    f = p.fw;
  A(
    "0 产品定义",
    [
      "填写需求清单，每条有 ID 与验证方法",
      "登记假设与待确认问题（标明假设）",
      "确定目标市场（" + p.market + "）与合规边界（待核实）",
    ],
    ["product.yaml", "自动检查脚本"],
  );
  A(
    "1 造型",
    ["出效果图或草图，评审注塑可行性、风道/散热、内部布置", "确定整机包络、CMF 与分型思路"],
    ["设计任务书", "选型清单"],
  );
  A(
    "2 约束求解",
    ["几何自检：包络与核心部件尺寸", ...(e ? ["电气自检：电压、电流与保护余量"] : []), "关闭需求冲突"],
    ["几何/电气自检"],
  );
  A(
    "3 并行开发",
    [
      "结构：参数化 3D 骨架，包络与装配检查",
      ...(e ? ["电路：源码化网表，ERC，封装与引脚核对"] : []),
      ...(f ? ["固件：逻辑与硬件分离，主机单元测试，交叉编译"] : []),
    ],
    ["CadQuery", ...(e ? ["SKiDL", "KiCad"] : []), ...(f ? ["PlatformIO", "Unity"] : [])],
  );
  A(
    "4 耦合检查",
    [
      ...(e ? ["PCB↔结构：外形、接口位置、器件限高、净空"] : []),
      ...(e && f ? ["网表↔引脚表↔固件一致"] : []),
      "BOM↔需求↔物料状态对账",
    ],
    ["接口契约", "交叉检查脚本"],
  );
  A(
    "5 制造输出",
    [
      ...(e ? ["Gerber、钻孔、坐标、BOM 自动导出，DRC 通过"] : []),
      "STEP 与工程图由 3D 模型导出",
      "包装稿由 3D 模型渲染",
    ],
    [...(e ? ["Freerouting", "KiBot"] : []), "kicad-cli"],
  );
  A(
    "6 实物验证",
    ["原型装配与台架测试，回填全部占位参数", ...gates(p).map((x) => "专项验证：" + x)],
    ["台架", "测试记录"],
  );
  A(
    "7 量产准备",
    ["模具 DFM 由模具厂复核", "认证与合规（按目标市场，待核实）", "成本核算与供应链核对"],
    ["外部机构"],
  );
  return S;
};
const yml = (p) => {
  const hazards = [...p.haz];
  if (p.power === "li") hazards.push("battery");
  if (p.power === "mains") hazards.push("mains");
  const needsReview = hazards.some((h) => ["water", "heat", "battery", "mains"].includes(h));
  const requirements = (p.funcs || "")
    .split("\n")
    .map((text) => text.trim())
    .filter(Boolean)
    .map((text) => ({ text, verify: "TBD" }))
    .concat(p.reqs || []);
  const spec = {
    schema_version: 0.1,
    project: {
      focus: ["id", "mech", ...(p.elec ? ["electrical"] : []), ...(p.fw ? ["firmware"] : [])],
      deferred: ["cost", "packaging", "compliance"],
    },
    meta: { product_name: p.name, category: p.cat, version: "v0.1", hazards },
    market: { status: "draft", target_regions: [p.market] },
    requirements: {
      status: "draft",
      items: requirements.map(({ text, verify }, i) => ({
        id: "REQ-" + String(i + 1).padStart(3, "0"),
        text,
        priority: "must",
        verify: verify || "TBD",
        owner: "system",
      })),
    },
    mech: { status: "draft", envelope_mm: { l: "TBD", w: "TBD", h: "TBD" } },
    ...(p.elec
      ? {
          electrical: {
            status: "draft",
            power: { input: lab(OP.power, p.power), mains_in_device: p.power === "mains" },
            radio: p.radio,
            mcu: p.fw ? "TBD" : "none",
            pins: [],
          },
        }
      : {}),
    ...(p.fw ? { firmware: { status: "draft", toolchain: "PlatformIO" } } : {}),
    compliance: {
      status: "draft",
      safety_review_required: needsReview,
      notes: gates(p).join("；") || "待核实",
    },
    open_questions: (p.assume || ["目标成本与价带", "核心部件选型与数据表核对"]).map((text, i) => ({
      id: "Q" + (i + 1),
      status: "open",
      text,
    })),
    change_log: [
      {
        date: p.created || new Date().toISOString().slice(0, 10),
        by: "platform",
        reason: "由产品规划生成骨架",
      },
    ],
  };
  // Encode scalars as JSON literals to preserve quotes, colons and YAML keywords.
  function yaml(value, indent = "") {
    if (!value || typeof value !== "object" || !Object.keys(value).length) return JSON.stringify(value);
    return Object.entries(value)
      .map(([key, child]) => {
        const label = Array.isArray(value) ? "-" : key + ":";
        const nested = child && typeof child === "object" && Object.keys(child).length;
        return indent + label + (nested ? "\n" : " ") + yaml(child, indent + "  ");
      })
      .join("\n");
  }
  return yaml(spec) + "\n";
};
async function transfer(p, spec, button) {
  button.disabled = true;
  const token = sessionStorage.getItem("vpes-token");
  try {
    const response = await fetch("/api/products", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Appliance-Workbench": "1",
        ...(token ? { Authorization: "Bearer " + token } : {}),
      },
      body: JSON.stringify({ name: p.name, template: "blank", spec }),
    });
    if (!response.ok)
      throw new Error(response.status === 401 ? "请先返回工程验证登录。" : "创建未成功，请检查服务和规格。");
    const product = await response.json();
    sessionStorage.setItem("vpes-project", product.id);
    location.assign("./");
  } catch (error) {
    button.disabled = false;
    document.getElementById("transfer-status").textContent = error.message;
  }
}
function download(spec) {
  const url = URL.createObjectURL(new Blob([spec], { type: "application/yaml;charset=utf-8" }));
  const a = document.createElement("a");
  a.download = "product.yaml";
  a.href = url;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
let items = [],
  tab = "path";
const LIT = {
  id: "lit",
  demo: 1,
  name: "lit 桌面风扇（示例）",
  cat: "桌面小家电",
  power: "usb",
  radio: "none",
  haz: ["motor"],
  elec: 1,
  fw: 1,
  market: "CN",
  funcs: "USB-C 供电\n关、低、高两档风速，单按键切换\n堵转与过流保护",
  done: {},
  stat: { 0: "done", 1: "done", 2: "done", 3: "done", 4: "done", 5: "done", 6: "todo", 7: "todo" },
};
try {
  const s = localStorage.getItem("vp");
  if (s && Array.isArray(JSON.parse(s))) items = JSON.parse(s);
} catch (e) {}
const all = () => [LIT, ...items];
const save = (p) => {
  if (p.demo) return;
  try {
    localStorage.setItem("vp", JSON.stringify(items));
  } catch {
    alert("浏览器未能保存规划，请先导出规格。");
  }
};
const prog = (p) => {
  const S = plan(p);
  let n = 0,
    t = 0;
  S.forEach((s, i) =>
    s.a.forEach((_, j) => {
      t++;
      if ((p.demo && i <= 5) || p.done?.[i + "-" + j]) n++;
    }),
  );
  return Math.round((100 * n) / t);
};
const v = document.getElementById("v"),
  nav = document.getElementById("nav");
const go = () => {
  const h = location.hash.slice(1),
    m = h.match(/^p\/(.+)/),
    k = m ? "p" : h === "new" ? "new" : "lib";
  nav.replaceChildren(
    $("a", { href: "#lib", class: k === "lib" ? "on" : "" }, "产品库"),
    $("a", { href: "#new", class: k === "new" ? "on" : "" }, "新建产品"),
  );
  v.replaceChildren(...(k === "p" ? proj(all().find((x) => x.id === m[1])) : k === "new" ? form() : lib()));
};
const lib = () => [
  $(
    "p",
    { class: "n" },
    "规划和勾选进度保存在当前浏览器。新建产品后，可在规格骨架页导出 YAML 或创建工程项目。",
  ),
  $(
    "div",
    { class: "g" },
    all().map((p) => {
      const r = risk(p);
      return $(
        "button",
        { class: "c k", onclick: () => (location.hash = "p/" + p.id) },
        $("h3", {}, p.name),
        $("span", { class: "b " + r[1] }, "风险 " + r[0]),
        " ",
        $("span", { class: "tg" }, p.cat),
        $("div", { class: "bar" }, $("i", { style: "width:" + prog(p) + "%" })),
        $("span", { class: "mu" }, "进度 " + prog(p) + "%"),
      );
    }),
  ),
  all().length === 1 ? $("p", { class: "n" }, "还没有自己的产品，去“新建产品”试试。") : "",
];
const form = () => {
  const f = {
    name: "",
    cat: OP.cat[0],
    power: "usb",
    radio: "none",
    haz: [],
    elec: 1,
    fw: 1,
    market: "CN",
    funcs: "",
  };
  const sel = (k, o) =>
    $(
      "select",
      { onchange: (e) => (f[k] = e.target.value) },
      o.map((x) =>
        $(
          "option",
          {
            value: Array.isArray(x) ? x[0] : x,
            ...(f[k] === (Array.isArray(x) ? x[0] : x) ? { selected: "" } : {}),
          },
          Array.isArray(x) ? x[1] : x,
        ),
      ),
    );
  return [
    $("h2", {}, "新建产品"),
    $(
      "div",
      { class: "c" },
      $("label", {}, "产品名称"),
      $("input", {
        oninput: (e) => (f.name = e.target.value),
        maxlength: "60",
        placeholder: "例如：便携加湿器",
      }),
      $(
        "div",
        { class: "row" },
        $("div", {}, $("label", {}, "品类"), sel("cat", OP.cat)),
        $("div", {}, $("label", {}, "目标市场"), sel("market", OP.mk)),
      ),
      $(
        "div",
        { class: "row" },
        $("div", {}, $("label", {}, "供电方式"), sel("power", OP.power)),
        $("div", {}, $("label", {}, "无线"), sel("radio", OP.radio)),
      ),
      $("label", {}, "风险特性"),
      OP.haz.map((h) =>
        $(
          "div",
          { class: "ck" },
          $("input", {
            type: "checkbox",
            onchange: (e) => {
              f.haz = e.target.checked ? [...f.haz, h[0]] : f.haz.filter((x) => x !== h[0]);
            },
          }),
          h[1],
        ),
      ),
      $(
        "div",
        { class: "ck" },
        $("input", { type: "checkbox", checked: 1, onchange: (e) => (f.elec = +e.target.checked) }),
        "含电路板（PCB）",
      ),
      $(
        "div",
        { class: "ck" },
        $("input", { type: "checkbox", checked: 1, onchange: (e) => (f.fw = +e.target.checked) }),
        "含嵌入式固件",
      ),
      $("label", {}, "核心功能（每行一条）"),
      $("textarea", {
        oninput: (e) => (f.funcs = e.target.value),
        placeholder: "例如：\n水箱缺水自动停机\n两档雾量，单按键切换",
      }),
      $(
        "p",
        {},
        $(
          "button",
          {
            onclick: () => {
              if (!f.name.trim()) return alert("请先填写产品名称");
              f.created = new Date().toISOString().slice(0, 10);
              f.id = "p" + Date.now().toString(36);
              f.done = {};
              f.stat = {};
              items.push(f);
              save(f);
              location.hash = "p/" + f.id;
            },
          },
          "创建并生成路径",
        ),
      ),
    ),
  ];
};
const proj = (p) => {
  if (!p) return [$("p", {}, "找不到该产品"), $("a", { href: "#lib" }, "返回")];
  const r = risk(p),
    S = plan(p),
    g = gates(p);
  const tb = (k, t) =>
    $(
      "button",
      {
        class: tab === k ? "on" : "",
        onclick: () => {
          tab = k;
          go();
        },
      },
      t,
    );
  const body = [];
  if (tab === "path")
    S.forEach((s, i) => {
      const st = p.demo ? p.stat[i] : p.stat[i] || "todo";
      body.push(
        $(
          "div",
          { class: "c" },
          $("h3", {}, s.n + " "),
          $(
            "span",
            { class: "b " + (st === "done" ? "ok" : st === "doing" ? "wn" : "mu") },
            { todo: "待做", doing: "进行中", done: "完成" }[st],
          ),
          " ",
          p.demo
            ? ""
            : $(
                "select",
                {
                  style: "width:auto;margin-left:6px",
                  onchange: (e) => {
                    p.stat[i] = e.target.value;
                    save(p);
                    go();
                  },
                },
                ["todo", "doing", "done"].map((x) =>
                  $(
                    "option",
                    { value: x, ...(x === st ? { selected: "" } : {}) },
                    { todo: "待做", doing: "进行中", done: "完成" }[x],
                  ),
                ),
              ),
          s.a.map((x, j) =>
            $(
              "div",
              { class: "ck" },
              $("input", {
                type: "checkbox",
                ...(p.demo ? { disabled: "", checked: i <= 5 } : { checked: p.done?.[i + "-" + j] }),
                onchange: (e) => {
                  p.done = p.done || {};
                  p.done[i + "-" + j] = e.target.checked;
                  save(p);
                  go();
                },
              }),
              x,
            ),
          ),
          s.t.map((x) => $("span", { class: "tg" }, x)),
        ),
      );
    });
  if (tab === "risk")
    body.push(
      $(
        "div",
        { class: "c" },
        $("h3", {}, "风险评级：" + r[0]),
        $("p", {}, r[2]),
        g.length
          ? $(
              "ul",
              {},
              g.map((x) => $("li", {}, x)),
            )
          : $("p", { class: "mu" }, "未触发额外门禁。"),
      ),
      $("p", { class: "n" }, "以上为规则化提示，不是认证结论；具体标准与限值须由专业机构核实。"),
    );
  if (tab === "spec") {
    const y = yml(p);
    body.push(
      $(
        "p",
        { class: "n" },
        "请核对待定值。创建后，规格将复制到独立的通用项目，可使用工作台的规格助手继续完善。",
      ),
      $(
        "p",
        {},
        $("button", { onclick: () => download(y) }, "下载 product.yaml"),
        " ",
        $("button", { onclick: (event) => transfer(p, y, event.currentTarget) }, "创建通用工程项目"),
      ),
      $("p", { id: "transfer-status", role: "status" }),
      $("div", { class: "c" }, $("pre", {}, y)),
    );
  }
  return [
    $("h2", {}, p.name),
    $("span", { class: "b " + r[1] }, "风险 " + r[0]),
    " ",
    $("span", { class: "mu" }, "进度 " + prog(p) + "%"),
    p.demo ? $("p", { class: "n" }, "示例进度仅供说明，实际结果请查看工程验证中的任务记录。") : "",
    $("div", { class: "tabs" }, tb("path", "路径与清单"), tb("risk", "风险与门禁"), tb("spec", "规格骨架")),
    ...body,
    p.demo
      ? ""
      : $(
          "p",
          {},
          $(
            "button",
            {
              class: "s",
              onclick: () => {
                if (confirm("删除该产品？")) {
                  items = items.filter((x) => x !== p);
                  try {
                    localStorage.setItem("vp", JSON.stringify(items));
                  } catch (e) {}
                  location.hash = "lib";
                }
              },
            },
            "删除产品",
          ),
        ),
  ];
};
addEventListener("hashchange", go);
document.getElementById("th").addEventListener("click", () => {
  const r = document.documentElement;
  r.dataset.theme =
    (r.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark"
      ? "light"
      : "dark";
});
go();
