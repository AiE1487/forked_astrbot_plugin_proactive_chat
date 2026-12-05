# AGENTS.md

AstrBot 插件「主动消息 (Proactive Chat)」：让 Bot 在私聊/群聊主动发消息（上下文感知、持久化数据、动态情绪、免打扰时段、TTS，管理台内置于 AstrBot 面板插件页）。本目录是 `Pancakes-Labs/astrbot_plugin_proactive_chat` 的 fork（`AiE1487/forked_astrbot_plugin_proactive_chat`）。要求 AstrBot >=4.24.1，Python >=3.12。**不要凭记忆写 AstrBot API**：本机技能 `astrbot-plugin-dev`（基准 4.28.1，已核对为最新）里有权威规范，拿不准就查它。

## 环境红线（任何操作的前提）

- 一切操作均建立在**不修改本机环境**的基础上：不全局安装任何包/工具（含 `pip install --user`、`pipx`、`npm -g`）、不向工作目录外写入或下载文件、不改系统 PATH / 注册表 / 服务。
- 需要额外工具或依赖时，**在工作目录内使用虚拟环境**操作：`python -m venv .venv` 后一律走 `.venv/Scripts/python -m pip ...`；打包时确认 `.venv/` 不进 zip。
- 虚拟环境仅用于工具链（ruff、打包脚本等）；插件本体在本地跑不起来（见「常用命令」），功能验证交给用户在真实 AstrBot 里重载实测。

## 结构

- `main.py` — 插件入口。`ProactiveChatPlugin` 由 `core/` 中 9 个 Mixin 组装而成；主类只做入口转发（`@filter.*` 钩子注册在这里，逻辑委托给对应 Mixin）。新增事件/指令时遵守这个模式，流程代码写进 `core/`。
- `core/` — 按职责拆分的 Mixin/组件：`chat_flow`（主流程编排）、`data_storage`、`llm_adapter`、`message_events`、`message_sender`、`plugin_lifecycle`、`session_config`、`session_override_manager`、`session_parser`、`task_scheduler`、`admin_api`。（通知系统与遥测机制已在 v1.4.0 完全移除，不要重新引入，也不要接任何远端统计/公告服务。）
- `admin/` — 管理台前端源码（React/MUI JSX）。真正入口是 `views/console/index.html`（AstrBot 插件 Views 沙箱 iframe，metadata.yaml 已声明 views）：它经 bridge 的 `asset/` 接口拉取 `admin/` 下源码并按序注入，`.jsx` 由运行时 Babel 编译；bridge 环境用 `admin/js/utils/http-bridge.js`（`DELETE` 会被转成 POST），独立页 `admin/index.html` 才用 `http.js` + `auth.js`。发布时 CI（`.github/workflows/release.yml`）才预编译 JSX→JS 并 sed 改写 index.html，其中有多个 grep 校验，动 WebUI 加载逻辑前先读它。沙箱 iframe 内相对路径静态资源一律 404，图片类资源须经 asset 接口以 data URL 下发（参考 `Sidebar.jsx` 的 logo 加载与 `admin/logo.png`）。
- `core/admin_api.py` — 管理台全部后端接口，经 `context.register_web_api` 注册到 AstrBot Dashboard。读 POST body 只能用 `request.json(default={})`：astrbot.api.web 请求代理**没有** `get_json()`，误用抛出的 AttributeError 会被 except 吞掉、body 静默变空对象，保存类接口就会"看似成功实际未写入"（v1.3.2 修过的真实事故）。
- `utils/version.py` — 插件版本号运行时从 `metadata.yaml` 读取；`main.py` 头部注释里的版本号是历史遗留，别信。版本唯一真源是 `metadata.yaml`，发版时与 `CHANGELOG.md` 顶部、zip 文件名四处保持一致。
- `_conf_schema.json` — 配置面板 schema（很大），改前先搜索确认是否已有同名键；布尔类型只能写 `bool`（写 `boolean` 会让整个插件加载失败）。

## 常用命令

- 格式化/检查：`ruff format .` + `ruff check --fix .`（CI 用 `ruff==0.14.2`）。`run_ruff.bat` 假设插件位于 AstrBot 安装目录三层深处且有 `venv/`，在本工作区跑不了；本机 PATH 也没有 ruff，按「环境红线」在工作目录内 `.venv/` 里安装使用。
- 本地跑不了插件：不要 `pip install astrbot`、不要试图在本地跑 `main.py` 验证功能。本地能做的只有 ruff、语法检查和打包校验；功能验证交给用户在真实 AstrBot 里重载插件实测。改完记得提醒用户重载插件。

## 打包（每次修改完成后必须执行）

改完代码必须打出可直接安装的 zip，交付给用户上传 AstrBot（WebUI → 插件管理 → 从本地上传，或解压到 `AstrBot/data/plugins/` 后重载）：

```bash
python "C:/Users/14835/.agents/skills/astrbot-plugin-dev/scripts/package_plugin.py" "F:/work/AICoding/UniversalFolder/forked_astrbot_plugin_proactive_chat"
```

- 产物在 `dist/` 下，文件名含版本号；**zip 顶层必须是名为 `astrbot_plugin_proactive_chat` 的目录**（metadata.yaml 的 `name`，AstrBot 安装器的硬性要求），不要把仓库根目录的散文件直接压缩。
- 严禁打进包里的内容：`.git/`、`.github/`、`.devin/`、`.idea/`、`.vscode/`、`.v2c/`、`AGENTS.md`、`__pycache__/`、`.pytest_cache/`、`.ruff_cache/`、`.mypy_cache/`、`.venv/`、`venv/`、`dist/`、`build/`、`*.pyc`、`.DS_Store`。技能打包脚本会自动排除大部分，手工打包时照 `.github/workflows/release.yml` 里的 rsync 排除表，打完抽查 zip 内容确认没有 `AGENTS.md`、`.v2c` 之类本地文件混入。
- 打包脚本校验到 ERROR（缺必需文件、版本号不一致、schema 类型错误、废弃 API 等）就不出包，先修复再打包，不要绕过校验手工压缩了事。

## 约定

- 提交信息用**简体中文** + Conventional Commits（feat/fix/docs/style/refactor/perf/chore）；分支名 `feat/xxx`、`fix/xxx`，上游开发主线为 `dev/X.X.X`。
- 注释、docstring、日志全中文；日志统一 `from astrbot.api import logger`，消息格式为 `[主动消息] ...喵`（现有代码一致风格，保持），禁止 print。
- 尽量为函数和类写类型注解；格式以 ruff 为准。
- 平台兼容面见 `metadata.yaml` 的 `support_platforms`（aiocqhttp / qq_official / telegram / wecom / lark / dingtalk / kook），平台相关逻辑要在这 7 个适配器范围内考虑。
- 持久化数据写 `star.StarTools.get_data_dir("astrbot_plugin_proactive_chat")`（插件会随更新重装，插件目录内不放运行时数据）。
- `requirements.txt` 只声明 AstrBot 未内置的依赖（apscheduler / aiofiles / fastapi / uvicorn / tomli），不要加宿主已有的包。
- 涉及 WebUI 视觉效果的 PR 需附截图或录屏（见 `CONTRIBUTING.md`）。
