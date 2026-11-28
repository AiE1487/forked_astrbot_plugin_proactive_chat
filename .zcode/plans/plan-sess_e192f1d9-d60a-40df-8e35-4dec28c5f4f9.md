使用 Temp 里已有的 ruff 0.14.2（CI 同版本，只调用 exe，不安装），完成校验与打包：

1. **清理我误建的目录**：删除 `C:/Users/14835/.local/tools/ruff/`（只含我下载中断的半截 zip，删除前已确认内容）。
2. **ruff 校验**（用 `C:/Users/14835/AppData/Local/Temp/ruff-ci/bin/ruff.exe`，与 CI 的 `ruff==0.14.2` 一致）：
   - `ruff format .`
   - `ruff check --fix .`
   - 若有剩余问题则修复后重跑，直至通过。
3. **schema 校验**：python 解析 `_conf_schema.json`，确认 JSON 合法、布尔类型均为 `bool`（出现 `boolean` 会导致插件加载失败）、`enable_quiet_hours` 在私聊/群聊两处各一份。
4. **打包**：运行技能脚本
   `python "C:/Users/14835/.agents/skills/astrbot-plugin-dev/scripts/package_plugin.py" <工作区>`
   产出 `dist/astrbot_plugin_proactive_chat-v1.3.2.zip`；抽查 zip：顶层目录名为 `astrbot_plugin_proactive_chat`、无 `AGENTS.md`/`.v2c`/`.git` 等违禁内容、版本号一致。
5. **汇总**：报告三个问题的修复内容（POST body 丢失根因、免打扰禁用开关、矩形开关样式），并提醒在真实 AstrBot 中重载插件实测（保存免打扰时间、验证会话差异保存、看开关样式）。

已完成待验证的代码改动（本次会话前半段已完成，无需重做）：
- `core/admin_api.py`：`_json_body` 改用 `request.json(default={})`（修复所有 POST 保存静默失效的根因）+ 任务卡片载荷新增 `quiet_hours_enabled`
- `core/chat_flow.py`：免打扰判断前先检查 `enable_quiet_hours` 开关
- `_conf_schema.json`：私聊/群聊 `schedule_settings` 各新增 `enable_quiet_hours` bool（默认开启）
- `admin/js/app.jsx`：MuiSwitch 主题级直角矩形样式；`admin/js/components/config/ConfigRenderer.jsx`：移除开关自定义圆角样式
- `admin/js/views/TasksView.jsx`：免打扰显示"已禁用"
- `CHANGELOG.md` 新增 v1.3.2 条目；`metadata.yaml` 版本号 → v1.3.2