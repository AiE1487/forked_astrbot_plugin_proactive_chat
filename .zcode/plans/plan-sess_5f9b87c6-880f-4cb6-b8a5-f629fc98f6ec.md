## 已验证的三个根因

1. **「小窝」口癖**：插件补写主动消息进流水表（`core/message_sender.py:298-304`，sender="bot"）→ 用户私聊配了 `platform_message_history` 模式 → 模型唯一上下文是自己的旧主动消息 → 回声循环。bot_identifiers="morting" 与 "bot" 精确匹配失败，识别/过滤全部失效（`core/llm_adapter.py:329-352`）。
2. **管理台「尚未命中 session_list」**：`admin/js/hooks/useApi.js` 6 处路径参数 `encodeURIComponent` × AstrBot Dashboard 插件页 `PluginPagePage.vue::normalizePluginEndpoint` 逐段再编码一次 = 双重编码，后端收到 `QQ%3A...` 解析失败 → `base=None` → 警告。影响会话差异配置读/存/清与任务触发/取消/重排接口。
3. **用户发言与主动消息的上下文同步断开（本次新增确认）**：AstrBot 核心写流水的全部入口（`persist_group_message`、`persist_llm_response`、`Context.send_message`）均限「群聊 + group_message_history_enable（默认关）」，**私聊核心永不写流水表**；表中只有插件补写的 bot 消息，且插件回退保护只在流水完全为空时触发（`llm_adapter.py:504-510`）→ platform 模式下私聊永远只见 bot 自己的话。用户真实发言在对话管理器中，`conversation_history`/`hybrid` 模式可读到；计数同步（unanswered_count 重置等）正常。

## 修复 A：反口癖 + bot 识别（core/llm_adapter.py + _conf_schema.json）

1. `_is_platform_bot_record`：`content_type == "bot"`（插件补写固定标志）无条件判为 bot；匹配集合改为默认 `{"bot"}` ∪ 用户配置（"bot" 恒生效）。
2. `_format_platform_history_as_context`：分别统计 bot 行与用户侧行数（返回值加一项）；注入的 bot 行 >0 时在渲染结果末尾追加代码内写死的说明段：标注 Bot 的行是你自己过去发的主动消息，仅作语气参考；禁止沿用其中反复出现的固定名词/口头禅/句式；流水中已有的表达本次不得再用；禁止复述原句。计入 max_chars 截断。
3. 回退硬编码模板（约 408-427 行）[使用原则] 追加同语义第 5 条。
4. `_conf_schema.json`：私聊/群聊 `platform_history_prompt` 默认模板追加该原则；私聊/群聊 `proactive_prompt` [最终指令] 追加反口癖句（覆盖 conversation_history 模式）；`bot_identifiers`/`include_bot_messages` hint 更新。

## 修复 B：管理台会话识别（admin/js/hooks/useApi.js + core/admin_api.py）

1. `useApi.js`：移除全部路径参数 `encodeURIComponent`（session-config×3、jobs×3、markdown-files×1；useWebSocket 的 query 编码保留），修正注释。
2. `core/admin_api.py`：新增 `_decode_umo_param()`（解析失败时尝试一次 unquote，解码后可解析才采用），应用到 session-config 读/存/清与 jobs trigger/reschedule/cancel 六个端点，兼容旧前端。

## 修复 C：私聊流水同步保护（core/llm_adapter.py + _conf_schema.json）

1. `_build_effective_history_context`：platform_message_history / hybrid 模式下，若格式化结果中**用户侧行数为 0**（流水里只有插件补写的 bot 消息），将 platform_context 视为无效置 None，走既有的「回退对话历史」分支，并输出明确 warning：说明 AstrBot 核心不记录私聊消息、流水仅含插件补写的主动消息、已回退对话历史（提示私聊建议 conversation_history/hybrid 模式）。效果：私聊 + platform 模式自动改用含用户真实发言的对话历史，回声源头被切断；hybrid 模式下丢弃 bot-only 流水块；群聊正常场景（流水含用户发言）不受影响。
2. `_conf_schema.json`：私聊 `source_mode` hint 增加说明——核心仅持久化群聊消息（需核心 group_message_history_enable 开关），私聊流水表只含本插件补写的主动消息，私聊建议使用 conversation_history 或 hybrid。

不做：插件自行补写私聊用户消息到流水表（与对话管理器重复存储、未来核心支持私聊记录时会双写）；不改 `_get_typed_session_config` 命中宽容度、不改 chat_flow 对话存档行为。

## 版本与交付

- `metadata.yaml` patch 版本 +1；`CHANGELOG.md` 顶部加修复记录（简体中文）。
- `ruff format .` + `ruff check --fix .`；改动 .py 文件 `python -m py_compile` 语法检查。
- 用 astrbot-plugin-dev 技能脚本打包 zip（顶层目录名 `astrbot_plugin_proactive_chat`），抽查包内容。
- 提醒用户重载插件后实测：①会话差异配置警告消失、可保存；②任务立即触发恢复；③后续主动消息不再复用「小窝」类固定词；④私聊 platform 模式下日志出现回退说明。报告方案 3 的污染历史清理（删 id 94/100/101/102）仍建议手动做一次止血。