"""会话解析与日志格式化模块。"""

from __future__ import annotations

from typing import Any

try:
    # 宿主内部非稳定接口：公开命名空间 astrbot.api.platform 尚未导出
    # PlatformStatus（4.30.3 已核实）。未来宿主搬家/改名时回退为按
    # 状态值字符串比较，避免一次核心重构就让插件加载失败。
    from astrbot.core.platform.platform import PlatformStatus
except ImportError:  # pragma: no cover - 仅在宿主核心重构后触发
    PlatformStatus = None


class SessionMixin:
    """会话解析与日志格式化混入类。"""

    context: Any

    def _parse_session_id(self, session_id: str) -> tuple[str, str, str] | None:
        """
        解析会话 UMO，返回 (platform, message_type, target_id)。

        该方法仅用于解析与展示，不对 UMO 做任何修正或重写。
        """
        # 仅接受字符串类型的 UMO
        if not isinstance(session_id, str):
            return None

        # 优先匹配标准消息类型锚点。
        # 宿主 MessageType 枚举实际取值只有 FriendMessage / GroupMessage /
        # OtherMessage（此前列表中的 PrivateMessage / GuildMessage 并不存在，
        # 属于永不命中的死分支）；OtherMessage 等其余类型由下方三段式兜底解析。
        # 历史数据中仍可能存在 PrivateMessage / GuildMessage 形式的旧键，
        # 三段式兜底可照常解析，后缀判断里的 "Private"/"Guild" 前缀继续兼容。
        known_types = [
            "FriendMessage",
            "GroupMessage",
        ]

        # 先走锚点匹配，避免 platform/target 中包含冒号导致误切分
        for msg_type in known_types:
            search_pattern = f":{msg_type}:"
            idx = session_id.find(search_pattern)
            if idx != -1:
                platform = session_id[:idx]
                after_type = session_id[idx + len(search_pattern) :]
                return platform, msg_type, after_type

        # 兼容普通三段式 UMO
        parts = session_id.split(":")
        if len(parts) == 3:
            return parts[0], parts[1], parts[2]

        # 兼容多段 platform 或 target_id 的情况
        if len(parts) > 3:
            return ":".join(parts[:-2]), parts[-2], parts[-1]

        return None

    def _get_session_name(
        self, session_id: str, session_config: dict | None = None
    ) -> str:
        """获取会话备注名（用于日志与前端展示）。"""
        normalized_session_id = self._normalize_session_id(session_id)

        def _pick_name(payload: dict | None) -> str:
            if not isinstance(payload, dict):
                return ""
            for key in ("session_name", "_session_name", "alias"):
                raw = payload.get(key)
                if raw is None:
                    continue
                text = str(raw).strip()
                if text:
                    return text
            return ""

        # 1) 优先用已传入的会话配置（减少重复查询）
        name = _pick_name(session_config)
        if name:
            return name

        # 2) 再尝试读取当前生效配置
        try:
            resolved_config = self._get_session_config(normalized_session_id)
            name = _pick_name(resolved_config)
            if name:
                return name
        except Exception:
            pass

        # 3) 读取会话覆写记录（兼容仅保存在 override 中的备注名）
        manager = getattr(self, "session_override_manager", None)
        if manager:
            try:
                override = manager.get_override(normalized_session_id)
                name = _pick_name(override)
                if name:
                    return name
            except Exception:
                pass

        # 4) 兼容历史运行态数据中的备注名
        data = getattr(self, "session_data", {})
        if isinstance(data, dict):
            name = _pick_name(data.get(normalized_session_id))
            if name:
                return name
            name = _pick_name(data.get(session_id))
            if name:
                return name

        return ""

    def _get_session_display_name(
        self, session_id: str, session_config: dict | None = None
    ) -> str:
        """获取会话展示名：备注名优先，缺失时回退 UMO。"""
        name = self._get_session_name(session_id, session_config)
        return name if name else session_id

    def _get_session_log_str(
        self, session_id: str, session_config: dict | None = None
    ) -> str:
        """
        获取统一格式的会话日志字符串。

        格式：私聊/群聊 ID (备注名)
        """
        parsed = self._parse_session_id(session_id)
        session_name = self._get_session_name(session_id, session_config)

        if not parsed:
            return f"{session_id} ({session_name})" if session_name else session_id

        # 仅用于日志展示，不参与业务逻辑
        _, msg_type, target_id = parsed
        type_str = "未知类型"
        if "Friend" in msg_type or "Private" in msg_type:
            type_str = "私聊"
        elif "Group" in msg_type or "Guild" in msg_type:
            type_str = "群聊"

        log_str = f"{type_str} {target_id}"
        if session_name:
            log_str += f" ({session_name})"
        return log_str

    @staticmethod
    def _platform_status_is(inst: Any, expected: str) -> bool:
        """判断平台实例状态是否为 expected（"running"/"pending" 等状态值）。

        PlatformStatus 枚举可用时按枚举值反查比较；导入失败（宿主重构）
        时回退为状态值字符串比较，保证插件不因内部接口搬家而崩溃。
        """
        try:
            status = inst.status
        except Exception:
            return False
        if PlatformStatus is not None:
            try:
                return status == PlatformStatus(expected)
            except ValueError:
                return False
        value = getattr(status, "value", status)
        return str(value).lower() == expected

    def _resolve_full_umo(
        self, target_id: str, msg_type: str, preferred_platform: str | None = None
    ) -> str:
        """
        动态解析并验证存活的 UMO。

        解析顺序遵循「优先保住原平台会话键」原则：
        1. 首选平台处于 RUNNING 或启动阶段 PENDING 时直接复用；
        2. 仅当首选平台确实不可用（ERROR/STOPPED 或尚未实例化）时，
           才回退到历史平台 / 当前运行平台；
        3. 仍未命中时，只要原 UMO 带有明确平台 ID 就原样保留，
           避免启动期平台未加载导致持久化会话键漂移到 default。
        """
        type_keyword = (
            "Friend" if "Friend" in msg_type or "Private" in msg_type else "Group"
        )

        # webchat 命名空间会话（如 astrbot_plugin_webui 酒馆风 WebUI 插件、
        # Dashboard 内置 WebChat 创建的会话）的 UMO 第三段固定为
        # 「webchat!<creator>!<cid>」，只存在于宿主内置 webchat 平台上。
        # 这里强制回归 webchat：既保证 webUI 会话可正常注册/发送，也能把
        # 旧版本错误规范化到其他平台的持久化会话键自愈回来。
        if isinstance(target_id, str) and target_id.startswith("webchat!"):
            preferred_platform = "webchat"

        # webchat 是宿主无条件实例化的内置适配器，不能作为其他平台会话的
        # 回退目标（否则 QQ 等会话会漂移到 webchat）；仅当会话本身属于
        # webchat 命名空间时，才把 webchat 保留在可用平台集合中。
        preferred_is_webchat = preferred_platform == "webchat"
        active_insts = {
            p.meta().id: p
            for p in self.context.platform_manager.get_insts()
            if p.meta().id
            and (preferred_is_webchat or "webchat" not in p.meta().id.lower())
        }

        # 首选平台仍在线时优先复用，保持会话平台一致性
        if (
            preferred_platform
            and preferred_platform in active_insts
            and self._platform_status_is(active_insts[preferred_platform], "running")
        ):
            return f"{preferred_platform}:{msg_type}:{target_id}"

        # 这里只覆盖 PENDING；ERROR/STOPPED 仍走后续回退以保证可送达。
        if (
            preferred_platform
            and preferred_platform in active_insts
            and self._platform_status_is(active_insts[preferred_platform], "pending")
        ):
            return f"{preferred_platform}:{msg_type}:{target_id}"

        # 次选：从历史 session_data 中寻找同目标且在线的平台
        for existing_id in self.session_data.keys():
            if type_keyword in existing_id and existing_id.endswith(f":{target_id}"):
                p_id = existing_id.split(":")[0]
                if p_id in active_insts and self._platform_status_is(
                    active_insts[p_id], "running"
                ):
                    return existing_id

        # 再次回退：任取一个当前运行平台
        running_platforms = [
            p for p in active_insts.values() if self._platform_status_is(p, "running")
        ]
        if running_platforms:
            return f"{running_platforms[0].meta().id}:{msg_type}:{target_id}"

        # 启动阶段平台适配器可能尚未实例化（active_insts 为空）。
        # 此时原 UMO 已包含明确的平台 ID，必须原样保留，否则会导致持久化任务被误清理。
        if preferred_platform:
            return f"{preferred_platform}:{msg_type}:{target_id}"

        # 最终回退：无任何平台信息时仅保证 UMO 结构可用
        fallback_p_id = list(active_insts.keys())[0] if active_insts else "default"
        return f"{fallback_p_id}:{msg_type}:{target_id}"

    def _build_stable_group_key(self, session_id: str, group_id: str | None) -> str:
        """
        构造群聊稳定会话键：结合 get_group_id() 剥离隔离对话追加的发送者后缀。

        宿主开启「隔离对话」后，群聊 UMO 第三段会被改写为「发送者 + 群」的复合 ID
        （各平台分隔符不统一，钉钉甚至只含发送者 ID），直接拿 UMO 当键会让同一个群
        按发送者碎片化。事件监听侧拿到 event 后应调用本方法，用 get_group_id() 还原
        出「平台:GroupMessage:群号」的稳定键；私聊 UMO 天然独立，不受影响。
        """
        if not group_id or not isinstance(session_id, str):
            return session_id

        parsed = self._parse_session_id(session_id)
        if not parsed:
            return session_id

        platform, msg_type, target_id = parsed
        # 仅群聊类会话需要还原；私聊 UMO 本身就是稳定键
        if "Group" not in msg_type and "Guild" not in msg_type:
            return session_id
        if str(target_id) == str(group_id):
            return session_id
        return f"{platform}:{msg_type}:{group_id}"

    def _normalize_session_id(self, session_id: str) -> str:
        """
        规范化 UMO，确保使用可运行的平台前缀。
        """
        parsed = self._parse_session_id(session_id)
        if not parsed:
            return session_id

        platform, msg_type, target_id = parsed
        return self._resolve_full_umo(target_id, msg_type, platform)
