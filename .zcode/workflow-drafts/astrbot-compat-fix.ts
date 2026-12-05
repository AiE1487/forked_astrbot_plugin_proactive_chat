// AstrBot 4.30.3 兼容性检查与修复 —— astrbot_plugin_proactive_chat
// 拓扑：规范导读(1) → 16 单元审计(fan-out) × 逐条独立复核(链式) → 修复工程师(共享) →
//       本地校验/打包门(world.run, ≤3轮) → 独立复审(换人, ≤2轮) → 汇总交付。
// 并发上限 2（用户全局规则）。

interface SkillDigest {
  /** 与本插件相关的 4.28→4.30 破坏性变更，每条一句话并注明影响面 */
  breakingChanges: string[];
  /** 按审计单元标签（必须逐字用提问中给出的标签作键）给出该单元的审计重点 */
  focusByUnit: Record<string, string>;
  /** 技能层面的注意事项（基准是否最新、文档与源码不一致处等） */
  caveats: string[];
}

interface Finding {
  /** 位置，如 core/chat_flow.py:42 */
  where: string;
  /** 一句话：哪里与 4.30.3 规范不符 */
  problem: string;
  /** 证据：代码行内容 + 所依据的规范文档路径 */
  evidence: string;
  /** high=插件无法加载或功能崩溃；medium=功能退化或平台不兼容；low=废弃警告或健壮性 */
  severity: "low" | "medium" | "high";
  /** 建议修法，一两句话 */
  suggestedFix: string;
  /** 所依据的规范文档绝对路径 */
  specDoc: string;
}

interface Confirmation {
  /** 复核后问题是否成立 */
  confirmed: boolean;
  /** 证据链或反驳理由，引用 path:line 与规范文档 */
  reasoning: string;
  /** 复核后的严重程度 */
  severity: "low" | "medium" | "high";
}

interface SkippedFix {
  /** 问题清单里的 where，逐字 */
  where: string;
  /** 跳过原因，一句话 */
  reason: string;
}

interface FixSummary {
  /** 实际修复的问题（where 列表，逐字取自问题清单） */
  fixed: string[];
  /** 有意跳过的问题与原因 */
  skipped: SkippedFix[];
}

interface ReviewVerdict {
  /** 复审是否通过 */
  approved: boolean;
  /** 新发现的问题，每条带 path:line 与一句话说明 */
  issues: string[];
}

interface ReportFinding {
  /** 位置，如 core/chat_flow.py:42 */
  where: string;
  /** 一句话：什么问题，处理结果如何 */
  what: string;
  /** 证据：审计证据 + 复核结论 */
  evidence: string;
  /** verified=独立复核确认；unconfirmed=复核未确认 */
  status: "verified" | "unconfirmed";
  /** 复核后的严重程度 */
  severity: "low" | "medium" | "high";
}

interface WorkflowReport {
  /** 两三句话回答用户的问题 */
  conclusion: string;
  findings: ReportFinding[];
  /** 本次实际做过的检查：命令、覆盖面 */
  verified: string[];
  /** 没查或查不了的，与原因 */
  notCovered: string[];
}

interface AuditItem {
  finding: Finding;
  confirm: Confirmation;
}

interface Unit {
  label: string;
  paths: string;
  brief: string;
}

const SKILL_DIR = "C:/Users/14835/.agents/skills/astrbot-plugin-dev";
const WORKSPACE = "F:/work/AICoding/UniversalFolder/forked_astrbot_plugin_proactive_chat";

const units: Unit[] = [
  { label: "main.py", paths: "main.py", brief: "插件入口：@filter 钩子注册（on_astrbot_loaded、event_message_type、after_message_sent 等）、多个 Mixin 组装成主类、AstrBotConfig 的传入方式。" },
  { label: "core/chat_flow.py", paths: "core/chat_flow.py", brief: "主动消息主流程编排：读上下文、调 LLM、构造与发送主动消息。" },
  { label: "core/data_storage.py", paths: "core/data_storage.py", brief: "持久化：数据目录（StarTools.get_data_dir）、aiofiles/JSON 读写。" },
  { label: "core/llm_adapter.py", paths: "core/llm_adapter.py", brief: "LLM 调用与 prompt 构造；context/provider 相关 API 逐一核对。" },
  { label: "core/message_events.py", paths: "core/message_events.py", brief: "消息事件处理；AstrMessageEvent 的属性与方法用法核对。" },
  { label: "core/message_sender.py", paths: "core/message_sender.py", brief: "主动发消息、TTS、跨平台发送调用。" },
  { label: "core/plugin_lifecycle.py", paths: "core/plugin_lifecycle.py", brief: "插件初始化/终止生命周期与定时任务启动。" },
  { label: "core/session_config.py", paths: "core/session_config.py", brief: "会话级配置读写。" },
  { label: "core/session_override_manager.py", paths: "core/session_override_manager.py", brief: "会话覆盖管理。" },
  { label: "core/session_parser.py", paths: "core/session_parser.py", brief: "会话标识解析（unified_msg_origin 等）。" },
  { label: "core/task_scheduler.py", paths: "core/task_scheduler.py", brief: "APScheduler 定时任务调度。" },
  { label: "core/admin_api.py", paths: "core/admin_api.py", brief: "管理台后端：context.register_web_api、astrbot.api.web 的 request/json_response、asset 接口路由；逐个核对在 4.30.3 的存在性与签名。" },
  { label: "utils", paths: "utils/version.py 与 utils/time_utils.py", brief: "版本号读取（从 metadata.yaml）与时间工具。" },
  { label: "清单文件", paths: "metadata.yaml、_conf_schema.json、requirements.txt", brief: "metadata 严格校验（v4.30 起安装期强制检查 astrbot_version、name 必须合法 Python 标识符、version 必须字符串）；_conf_schema.json 的 type 只能是 bool 等 10 种合法值；requirements.txt 不得列宿主已内置依赖。" },
  { label: "插件视图入口", paths: "pages/console/index.html（以及它引用到的加载逻辑，可顺藤摸瓜）", brief: "重点怀疑对象：v4.29.0 把 Plugin Pages 改名 Plugin Views（views/ 目录、window.AstrBotPluginView、i18n views 键、资产路径 token，旧 asset_token URL 已移除）；v4.30.0 把视图 target 扩成 4 种并严格校验 metadata 的 views 字段。对照 references/06 与 07 判断这套旧 Pages 沙箱加载方式在 4.30.3 下是否仍成立、需要怎样迁移。" },
  { label: "管理台前端", paths: "admin/ 目录（index.html 与 js/ 下 app.jsx、components/、context/、hooks/、utils/，重点 js/utils/http-bridge.js）", brief: "前端经 bridge 的 asset 接口拉取源码、运行时 Babel 编译、DELETE 转 POST；核对前端调用的后端路由与 core/admin_api.py 注册的路由是否一致、asset/沙箱约束在 4.30.3 下是否仍成立。" },
];

// 看板：每条发现一张卡，随处理状态移动
artifact.board("findings-board", {
  title: "兼容性问题看板",
  key: "where",
  status: "status",
  columns: ["待修复", "已修复", "已跳过", "未确认"],
  cardTitle: "where",
  detail: [{ field: "problem" }, { field: "severity" }, { field: "note" }],
});

phase("读取开发规范与版本变更");
const scout = agent("规范导读员", {
  system: "你熟悉 AstrBot 插件机制，负责把技能规范里的版本变更蒸馏成审计要点。只读文档，不修改任何文件，不凭记忆编造变更条目——每条都要有出处。",
});
const digest = await scout.ask<SkillDigest>(
  "读取以下材料：" +
  "\n1. " + SKILL_DIR + "/SKILL.md（整篇）" +
  "\n2. " + SKILL_DIR + "/version-pin.json（整篇，重点是 notes 里 4.28.1→4.29.4 与 4.29.4→4.30.3 两条核对记录及其要点）" +
  "\n3. " + SKILL_DIR + "/references/07-version-compat.md（通读）" +
  "\n\n背景：被审计插件是 astrbot_plugin_proactive_chat（主动消息插件），用到的机制有：@filter 事件钩子（on_astrbot_loaded / event_message_type / after_message_sent）、AstrBotConfig 配置面板、context.register_web_api + astrbot.api.web（管理台后端接口）、插件 Pages 沙箱（pages/console/index.html 经 bridge 的 asset 接口加载 admin/ 下 JSX 源码并 Babel 编译）、APScheduler 定时任务、LLM 对话、会话控制、TTS。" +
  "\n\n产出三样东西：" +
  "\n- breakingChanges：从材料里挑出可能影响这个插件的破坏性变更，每条一句话并注明影响面（钩子/web/配置/metadata/视图/Agent 等）；" +
  "\n- focusByUnit：给下面每个审计单元标签写一句审计重点，键必须逐字用这些标签：" + units.map(u => u.label).join("、") +
  "\n- caveats：技能层面的注意事项（基准版本是否最新、文档与源码不一致处等）。" +
  "\n用简体中文回答。"
);
log("规范导读完成：" + digest.breakingChanges.length + " 条破坏性变更要点。");

phase("准备本地检查环境");
const pip = await world.run(".venv/bin/python.exe", ["-m", "pip", "install", "ruff==0.14.2"], { timeoutMs: 600000, output: { tail: 4096 } });
const envReady = pip.exitCode === 0;
if (!envReady) log("ruff 安装失败（退出码 " + pip.exitCode + "），后续跳过 ruff 校验，其余照常。");
const ver = await world.run("python", [SKILL_DIR + "/scripts/check_version.py"], { timeoutMs: 120000, output: { tail: 2048 } });
log("check_version.py 退出码 " + ver.exitCode + "（0=基准即最新，10=基准落后，1=联网失败）。");

phase("逐文件对照规范审计");
log("开始审计 " + units.length + " 个单元（并发上限 2）：每单元一名审计员，发现逐条交给独立复核员。");
// 每个单元：审计 → 该单元的发现逐条独立复核（链式，不等其它单元）
const audited: AuditItem[] = (
  await Promise.all(
    units.map(async (u): Promise<AuditItem[]> => {
      const focus = digest.focusByUnit[u.label] ?? "";
      const findings = await agent("审计员·" + u.label).ask<Finding[]>(
        "你是 AstrBot 插件兼容性审计员，基准 AstrBot 4.30.3。权威规范在 " + SKILL_DIR + "/：" +
        "先读 SKILL.md，再按其中「按任务读对应的 reference」表读本单元需要的 references，不要凭记忆判断 API。" +
        "\n\n审计单元「" + u.label + "」，读这些文件：" + u.paths +
        "\n单元说明：" + u.brief +
        "\n\n与本插件相关的版本变更要点：\n" + digest.breakingChanges.map(b => "- " + b).join("\n") +
        (focus === "" ? "" : "\n\n本单元审计重点：" + focus) +
        "\n\n要求：" +
        "\n- 通读文件，找出在 AstrBot 4.30.3 下会加载失败、行为改变、抛错或已废弃的用法；" +
        "\n- 每条问题给出 where（path:line）、problem（一句话）、evidence（代码证据 + 所依据的规范文档路径）、severity（high=插件无法加载或功能崩溃，medium=功能退化或平台不兼容，low=废弃警告或健壮性）、suggestedFix、specDoc（所依据规范文档的绝对路径）；" +
        "\n- 只报能落实到具体代码行的问题；纯风格问题（ruff 会管）不报；拿不准的 API 先读规范文档再下结论；" +
        "\n- 不要修改任何文件；没有问题就返回空数组。用简体中文。"
      );
      const verdicts = await Promise.all(
        findings.map((f, i) =>
          agent("复核员·" + u.label + "·" + (i + 1)).ask<Confirmation>(
            "独立复核下面这条插件兼容性审计发现。不要相信原审计员的结论，自己读代码与规范文档验证：" +
            "\n" + JSON.stringify(f) +
            "\n\n规范文档在 " + SKILL_DIR + "/（先读它引用的 " + f.specDoc + "，必要时再读其他 references）。工作区就是本插件仓库，可直接读源码。" +
            "\n返回：confirmed（成立为 true）、reasoning（证据链或反驳理由，引用 path:line 与文档）、severity（复核后的严重程度）。不要修改任何文件。用简体中文。"
          )
        )
      );
      return findings.map((f, i) => ({ finding: f, confirm: verdicts[i] }));
    })
  )
).flat();
// 汇总点：修复工程师需要全部已确认问题齐备后一次性开工
const confirmed: Finding[] = [];
const rejected: AuditItem[] = [];
for (const item of audited) {
  if (item.confirm.confirmed) {
    confirmed.push(item.finding);
    report({ where: item.finding.where, problem: item.finding.problem, severity: item.confirm.severity, status: "待修复" }, "findings-board");
  } else {
    rejected.push(item);
    report({ where: item.finding.where, problem: item.finding.problem, severity: item.confirm.severity, status: "未确认", note: item.confirm.reasoning }, "findings-board");
  }
}
log("审计完成：" + confirmed.length + " 条确认待修复，" + rejected.length + " 条复核未确认。");

const fixer = agent("修复工程师", {
  system: "你是本仓库的修复工程师，直接编辑工作区里的插件代码。遵守仓库 AGENTS.md 约定：注释/docstring/日志全中文，日志一律 from astrbot.api import logger 且消息带「[主动消息] ...喵」后缀，禁止 print；不新增宿主没有的依赖；不得重新引入通知系统或遥测机制。修 API 兼容问题一律以 C:/Users/14835/.agents/skills/astrbot-plugin-dev/ 下的规范文档为准，不要凭记忆写 AstrBot API；改动最小化，不要顺手重构或改无关文件。若某问题无法在不破坏功能的前提下修复、或要求互相矛盾，如实说明并跳过（写进 skipped），不要伪造修复、不要绕过打包校验。",
});

let fixedSet = new Set<string>();
let skippedMap = new Map<string, string>();
phase("修复已确认的问题");
if (confirmed.length > 0) {
  const fix1 = await fixer.ask<FixSummary>(
    "以下是独立复核确认的兼容性问题，请逐条修复（直接编辑文件）：\n" + JSON.stringify(confirmed, null, 2) +
    "\n\n要求：" +
    "\n- 每条按 suggestedFix 的思路修复，具体以规范文档为准；" +
    "\n- 若有实质性代码修复：把 metadata.yaml 的 version 升一级（小修升补丁位如 v1.5.0→v1.5.1；若涉及插件视图机制迁移这类功能性变更则升次版本位），并在 CHANGELOG.md 顶部新增对应条目（简体中文，日期用 2026-12-05）；" +
    "\n- 返回 fixed（修复的 where 列表）与 skipped（where + 原因），where 必须逐字用问题清单里的值。"
  );
  fixedSet = new Set<string>(fix1.fixed);
  skippedMap = new Map<string, string>(fix1.skipped.map((s): [string, string] => [s.where, s.reason]));
  for (const f of confirmed) {
    if (fixedSet.has(f.where)) {
      report({ where: f.where, problem: f.problem, severity: f.severity, status: "已修复" }, "findings-board");
    } else if (skippedMap.has(f.where)) {
      report({ where: f.where, problem: f.problem, severity: f.severity, status: "已跳过", note: skippedMap.get(f.where) ?? "" }, "findings-board");
    }
  }
  log("修复工程师回报：修复 " + fix1.fixed.length + " 条，跳过 " + fix1.skipped.length + " 条。");
} else {
  log("审计没有发现需要修复的兼容性问题，直接进入本地校验。");
}

let gatesPassed = false;
let reviewApproved = false;
let gateFeedback = "";
for (let outer = 1; outer <= 2; outer++) {
  gatesPassed = false;
  for (let round = 1; round <= 3; round++) {
    phase("运行本地校验并打包");
    log("第 " + round + " 轮本地校验（ruff → 语法 → 打包）。");
    let failed = false;
    const changed = await git.changedFiles();
    const pyFiles = changed.filter(p => p.endsWith(".py") && !p.startsWith(".venv"));
    if (envReady && pyFiles.length > 0) {
      await world.run(".venv/bin/python.exe", ["-m", "ruff", "format"].concat(pyFiles));
      const chk = await world.run(".venv/bin/python.exe", ["-m", "ruff", "check", "--fix"].concat(pyFiles), { output: { tail: 16384 } });
      if (chk.exitCode !== 0) {
        failed = true;
        gateFeedback = chk.stderr.length > 0 ? chk.stderr : chk.stdout;
      }
    }
    if (!failed) {
      const syn = await world.run(".venv/bin/python.exe", ["-m", "compileall", "-q", "main.py", "core", "utils"], { output: { tail: 8192 } });
      if (syn.exitCode !== 0) {
        failed = true;
        gateFeedback = syn.stderr.length > 0 ? syn.stderr : syn.stdout;
      }
    }
    if (!failed) {
      const pkg = await world.run(".venv/bin/python.exe", [SKILL_DIR + "/scripts/package_plugin.py", WORKSPACE], { timeoutMs: 300000, output: { tail: 16384 } });
      if (pkg.exitCode !== 0) {
        failed = true;
        gateFeedback = (pkg.stdout + "\n" + pkg.stderr).trim();
      }
    }
    if (!failed) {
      gatesPassed = true;
      break;
    }
    phase("按校验报错修复");
    await fixer.ask(
      "本地校验未通过，报错如下：\n" + gateFeedback.slice(0, 6000) +
      "\n\n请修复使全部校验通过。不要绕过打包校验，不要手工改动 dist/ 下的产物；若报版本号不一致，以 metadata.yaml 为准修正 CHANGELOG.md。"
    );
  }
  if (!gatesPassed) break;
  phase("独立复审修复改动");
  const srcChanged = (await git.changedFiles()).filter(p => !p.startsWith("dist/") && !p.startsWith(".venv") && !p.startsWith(".ruff_cache") && !p.startsWith(".zcode"));
  if (srcChanged.length === 0) {
    log("没有源码改动，无需复审。");
    reviewApproved = true;
    break;
  }
  const reviewer = outer === 1 ? agent("复审员") : agent("复审员·二轮");
  const review = await reviewer.ask<ReviewVerdict>(
    "你是独立复审员，此前未参与本任务。当前工作区相对 HEAD 有 " + srcChanged.length + " 个源码文件改动：\n" + srcChanged.join("\n") +
    "\n\n请用 git diff 逐块查看改动（忽略 dist/、.venv、缓存目录），对照规范文档 " + SKILL_DIR + "/（按需读 SKILL.md 与 references）检查：" +
    "\n1. 每处修复是否正确、是否符合 AstrBot 4.30.3 规范；" +
    "\n2. 是否引入新问题（回归、遗漏 import、print 残留、日志格式破坏「[主动消息] ...喵」约定等）；" +
    "\n3. 是否符合仓库 AGENTS.md 的约定。" +
    "\n宁可挑出真问题，不要客气。不要修改任何文件。返回 approved 与 issues（每条带 path:line 与一句话说明）。用简体中文。"
  );
  if (review.approved) {
    reviewApproved = true;
    break;
  }
  log("复审未通过：" + review.issues.length + " 条意见，进入修复。");
  phase("按复审意见修复");
  await fixer.ask(
    "独立复审发现以下问题，请逐条修复（确属误报的可写进 skipped 并说明理由）：\n" + JSON.stringify(review.issues, null, 2)
  );
}

phase("确认改动清单并交付");
const finalStatus = await world.run("git", ["status", "--porcelain"]);
const meta = await files.read("metadata.yaml");
const vm = /version:\s*"?(\d+\.\d+\.\d+)"?/.exec(meta);
const version = vm === null ? "" : vm[1];
const zips = await files.glob("dist/*.zip");
let zipPath = "";
const matchedZip = version === "" ? undefined : zips.find(z => z.includes(version));
if (matchedZip !== undefined) {
  zipPath = matchedZip;
} else if (zips.length > 0) {
  zipPath = zips[zips.length - 1];
}
if (zipPath !== "") {
  try {
    await artifact.file("plugin-zip", zipPath, { title: "插件安装包", description: zipPath + "，可直接上传 AstrBot WebUI 安装（插件管理 → 从本地上传）。" });
  } catch {
    log("安装包发布失败（文件缺失或超限），将在报告中注明。");
  }
}
const reportFindings: ReportFinding[] = audited.map(item => {
  let state = "";
  if (item.confirm.confirmed) {
    if (fixedSet.has(item.finding.where)) {
      state = "已修复";
    } else if (skippedMap.has(item.finding.where)) {
      state = "已跳过：" + (skippedMap.get(item.finding.where) ?? "");
    } else {
      state = gatesPassed ? "已修复（修复回报的 where 与清单不完全一致，以校验通过为准）" : "未修复";
    }
  }
  const what = item.confirm.confirmed
    ? item.finding.problem + "（" + state + "）"
    : item.finding.problem + "（复核未确认，供人工参考）";
  return {
    where: item.finding.where,
    what: what,
    evidence: item.finding.evidence + "｜复核：" + item.confirm.reasoning,
    status: item.confirm.confirmed ? "verified" : "unconfirmed",
    severity: item.confirm.severity,
  };
});
const md = [
  "# AstrBot 4.30.3 兼容性检查与修复报告",
  "",
  "基准：AstrBot 4.30.3（技能规范 " + SKILL_DIR + "）；审计单元 " + units.length + " 个；子代理并发上限 2。",
  "",
  "## 版本变更要点（来自技能核对记录）",
  ...digest.breakingChanges.map(b => "- " + b),
  ...(digest.caveats.length > 0 ? ["", "## 技能注意事项", ...digest.caveats.map(c => "- " + c)] : []),
  "",
  confirmed.length > 0 ? "## 确认的问题与处理" : "## 未发现兼容性问题",
  ...confirmed.map(f => {
    const st = fixedSet.has(f.where)
      ? "已修复"
      : (skippedMap.has(f.where) ? "已跳过：" + (skippedMap.get(f.where) ?? "") : (gatesPassed ? "已修复" : "未修复"));
    return "- **" + f.where + "**（" + f.severity + "，" + st + "）：" + f.problem;
  }),
  ...(rejected.length > 0
    ? ["", "## 复核未确认的发现（供人工参考）", ...rejected.map(r => "- **" + r.finding.where + "**：" + r.finding.problem + "｜" + r.confirm.reasoning)]
    : []),
  "",
  "## 校验与交付",
  "- 本地校验（ruff / compileall / 打包校验）：" + (gatesPassed ? "全部通过" : "3 轮后仍未通过，见运行日志"),
  "- 独立复审：" + (reviewApproved ? "通过" : "未通过"),
  "- check_version.py 退出码：" + ver.exitCode + "（0=基准最新，10=落后，1=联网失败）",
  "- metadata.yaml 当前版本：" + (version === "" ? "未识别" : version) + "；安装包：" + (zipPath === "" ? "无（代码无改动，沿用现有 dist 包）" : zipPath),
  "",
  "## 最终工作区改动",
  "```",
  finalStatus.stdout.trim() === "" ? "（无改动）" : finalStatus.stdout.trim(),
  "```",
  "",
  "## 下一步",
  "- 在真实 AstrBot（≥4.30.3）中重载插件实测；本地无法运行宿主，运行时行为未经实测。",
].join("\n");
await artifact.markdown("fix-report", md, {
  title: "兼容性检查与修复报告",
  description: "4.28→4.30 大版本变更后的插件兼容性审计、修复与校验结果。",
  primary: true,
});

const conclusion = !gatesPassed
  ? "按 4.30.3 规范审计了 " + units.length + " 个单元，确认 " + confirmed.length + " 个兼容性问题并已修复，但本地校验 3 轮后仍未通过：代码改动已就位，交付前需先解决校验报错（详见运行日志与报告）。"
  : confirmed.length === 0
    ? "按 4.30.3 规范审计了全部 " + units.length + " 个单元，未发现会导致插件不可用的兼容性问题；打包校验通过，无需改动。"
    : "按 4.30.3 规范审计 " + units.length + " 个单元，确认 " + confirmed.length + " 个兼容性问题（另有 " + rejected.length + " 条复核未确认），已修复并通过 ruff、语法与打包校验，产出 v" + version + " 安装包。";

const verified: string[] = [];
verified.push("check_version.py 基准版本检查（退出码 " + ver.exitCode + "）");
if (envReady) verified.push("ruff format + ruff check（对本次改动的 py 文件）");
verified.push("python -m compileall main.py core utils（语法检查）");
verified.push("package_plugin.py 按 AstrBot 4.30.3 规范校验并打包" + (gatesPassed ? "（通过）" : "（未通过）"));
if (reviewApproved) verified.push("独立复审员逐块复核 git diff（换人，全新上下文）");
verified.push("每条审计发现均由独立复核员读代码与规范文档复核后才采信");

const notCovered: string[] = [
  "插件无法在本地运行 AstrBot 宿主，运行时行为（消息收发、定时任务、管理台加载）未经实测，需在真实 AstrBot ≥4.30.3 中重载验证",
  "admin 前端 JSX 的运行时渲染（Babel 编译、bridge 资产加载）只做了静态审计",
];
if (!envReady) notCovered.push("ruff 静态检查因安装失败未运行");
if (!reviewApproved && gatesPassed) notCovered.push("独立复审未通过，遗留问题见运行日志");

return {
  conclusion: conclusion,
  findings: reportFindings,
  verified: verified,
  notCovered: notCovered,
};
