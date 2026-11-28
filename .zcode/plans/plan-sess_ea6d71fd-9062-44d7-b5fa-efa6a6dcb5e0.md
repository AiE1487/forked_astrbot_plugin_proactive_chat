# 移除通知系统与遥测 + 修复管理台 Logo + 移除侧边栏底部信息

## 根因与方案要点

**Logo 异常**：`admin/js/components/layout/Sidebar.jsx:23-48` 用 `/logo.png`、`../logo.png`、`logo.png` 三个相对路径探测，但 `logo.png` 仅存在于插件根目录；Pages 沙箱 iframe 中三者全部 404（asset 接口白名单限定 `admin/` 内且拒绝 `../` 穿越），最终渲染破图 + alt 文字"Logo"。修复：复制 `logo.png` → `admin/logo.png`（后端 `api_get_asset` 已支持 `.png` 自动转 base64 data URL 下发），Sidebar 在沙箱环境改走 `HttpUtil.get('asset/logo.png')` 取 data URL，独立页维持 `../logo.png` 不变。

**移除边界**：通知系统与遥测的后端调用点分布在 main.py、plugin_lifecycle.py、chat_flow.py、llm_adapter.py、message_sender.py、admin_api.py 共 6 个文件；前端独立成 NotificationsView + 散点引用。删除时保留各处原有 try/except 与日志逻辑，不影响主业务。

## A. 后端移除

1. **删除文件**：`core/notification_center.py`、`core/telemetry_manager.py`、`docs/notification-api-spec.md`（docs/ 随之清空删除）。
2. **main.py**：删 `NotificationCenter`/`TelemetryManager` import 与实例化（L23/L29/L70/L83-86）；删遥测专属基础设施 `_telemetry_tasks`、`_heartbeat_task`、`_start_time`、`_original_exception_handler`、`_exception_handler_installed`（L87-98）及方法 `_track_task`、`_cleanup_telemetry_tasks`、`_deferred_startup_telemetry`、`_heartbeat_loop`、`_handle_asyncio_exception`（L120-236）；删随之无用的 `import re`；修正相关注释。
3. **core/plugin_lifecycle.py**：删 initialize 中遥测块（L85-96）与通知启动块（L125-140）；删 terminate 中心跳取消、track_shutdown、异常处理器恢复、通知停止、track_error、telemetry.close 各块（L323-341、L343-350、L360-381 中遥测/通知部分，保留最终日志）；删 L36-42 相关类型注解；**新增**：initialize 里一次性 best-effort 清理遗留数据文件 `notifications_cache.json` 与 `.telemetry_id`（功能已移除，残留无害但顺手清掉）。
4. **core/chat_flow.py / core/llm_adapter.py / core/message_sender.py**：仅删 `telemetry` 类型注解与全部 `track_feature`/`track_error` 调用（chat_flow 2 处、llm_adapter 8 处、message_sender 5 处），保留原 try/except 结构与 logger 输出。
5. **core/admin_api.py**：删 4 个通知路由注册（L162-186）+ 处理函数（L1100-1159）+ `_build_notification_payload`（L597-608）；删 `open-directory` 路由（L203-208）+ `api_open_directory`（L1203-1277）+ 仅其使用的 `_is_running_in_docker`（L56-74）；`api_get_config` 返回体与 `api_update_config` 白名单去掉 `notification_settings`、`telemetry_config`（"5 个配置组"注释改"3 个"）。**保留** asset 接口（logo 修复要用）与 `broadcast` 占位（chat_flow 的 jobs 调用仍在用，非通知专属）。
6. **utils/version.py**：删仅供遥测使用的 AstrBot 版本探测（`get_astrbot_version_info`、`get_astrbot_version`、专用 resolver、`AstrBotVersionInfo`），保留 `get_plugin_version`（执行时 grep 确认无其他引用）。
7. **_conf_schema.json**：删除 `notification_settings`（L557-575）与 `telemetry_config`（L580-589）两个配置组。
8. **requirements.txt 不动**：aiofiles 仍被 data_storage.py 使用；aiohttp 从未声明。

## B. 前端（admin/ 与 pages/）

9. 复制 `logo.png` → `admin/logo.png`（进 zip，asset 白名单自动覆盖）。
10. **Sidebar.jsx**：新 logo 逻辑——沙箱（`window.__PROACTIVE_EMBEDDED__`）用 `HttpUtil.get('asset/logo.png')` 取 `kind==='dataurl'` 的 content 赋给 img src，独立页直接 `../logo.png`，未加载前不渲染 img；删通知菜单项与未读角标逻辑（L22、L54、L106-123）；删底部整个区块：两个「打开目录」按钮、`openDirectory`、GitHub 卡片、Star 文案、`SidebarActionButton` 组件（L8-16、L59-80、L129-176）；更新文件头注释。
11. **app.jsx**：`loadAll` 去掉通知请求与两个 dispatch（L22-34）；WebSocket 回调去掉通知/notificationsMeta 分支（L73-79）；`renderView` 删 `case 'notifications'`（L203-204）。
12. **Header.jsx** 删 notifications 标题映射；**AppContext.jsx** 删 notifications/notificationsMeta 状态与对应 reducer；**useApi.js** 删 4 个通知 API 函数与导出；**ConfigRenderer.jsx** 保存提交列表去掉两个配置组（L851-857）。
13. **删除** `admin/js/views/NotificationsView.jsx`；`admin/index.html` 删 L394 queueScript；`pages/console/index.html` 删 ASSETS 中 L184 条目。
14. **style.css**：删通知中心样式块（L476-553、L1425-1553、L1698-1910）、侧边栏未读角标样式（L353-376）、底部按钮/GitHub 卡样式（L797-880）及残留引用，删后 grep 校验无 orphan 类名。
15. **明确保留**：`useWebSocket.js`（独立页仍加载，status/jobs/sessions 推送分支与通知无关）、`ConfirmDialog.jsx`（ConfigRenderer 在用）、`markdown.js`（文档浏览在用）。

## C. 文档与版本

16. **metadata.yaml**：版本 v1.3.2 → **v1.4.0**（功能移除级变更）。
17. **CHANGELOG.md**：顶部新增 v1.4.0 条目（移除通知系统/遥测/目录按钮/GitHub 卡片、修复沙箱 logo 显示），历史条目不改写。
18. **README.md / README_EN.md / README_JP.md**：清理通知系统与遥测的功能列表、配置章节（§4/§5）、目录树、mermaid 架构图与架构叙述。
19. **AGENTS.md**：同步更新模块清单（去掉 notification_center、telemetry_manager、notification-api-spec 引用）。

## D. 收尾校验与交付

20. **残余检查**：全仓 grep `notification|telemetry|NotificationCenter|TelemetryManager|open.directory|plugincenter|unread|通知|遥测`（.git/.venv/CHANGELOG 历史除外），逐一确认清零。
21. 工作目录 `.venv` 内 `ruff format .` + `ruff check --fix .`（顺带清掉因删除产生的无用 import）。
22. 按规范打 zip（技能打包脚本，产物在 `dist/`），抽查包内含 `admin/logo.png`、无 `AGENTS.md`/`.v2c` 等本地文件。
23. 提醒：本地跑不了插件，需在真实 AstrBot 重载插件并打开管理台验证——logo 正常显示、侧边栏只剩 4 个菜单项且无底部信息、运行状态/任务/文档/配置四页功能正常。

## 不做的事

- 不改 `broadcast()` 占位与 chat_flow 对它的调用（jobs 场景，非通知专属）。
- 不动 `useWebSocket.js`、`requirements.txt`。
- 不改写 CHANGELOG 历史条目。