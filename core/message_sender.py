"""发送与装饰钩子模块。"""

from __future__ import annotations

import asyncio
import math
import random
import re
import traceback
from typing import Any

from astrbot.api import logger
from astrbot.api.event import MessageChain, MessageEventResult
from astrbot.api.message_components import Plain, Record
from astrbot.api.platform import AstrBotMessage, Group, MessageMember, MessageType

try:
    from astrbot.api.event import AstrMessageEvent as AstrBotMessageEvent
except ImportError:
    AstrBotMessageEvent = None

try:
    # 以下为宿主内部非稳定接口（公开命名空间暂无出口）：
    # EventType / star_handlers_registry 用于手工派发装饰钩子；
    # star_map / plugin_scope 用于让装饰钩子在插件作用域中执行。
    # 未来宿主搬家/改名时降级为跳过装饰阶段（或退化为不限制插件作用域）。
    from astrbot.core.star.star import star_map
    from astrbot.core.star.star_handler import EventType, star_handlers_registry
    from astrbot.core.utils.plugin_scope import plugin_scope
except ImportError:  # pragma: no cover - 仅在宿主核心重构后触发
    EventType = None
    star_handlers_registry = None
    star_map = None
    plugin_scope = None


class SenderMixin:
    """发送与装饰钩子混入类。"""

    context: Any
    session_data: dict
    data_dir: Any

    def _split_text(self, text: str, settings: dict) -> list[str]:
        """根据配置对文本进行分段。"""
        split_mode = settings.get("split_mode", "regex")

        # 新版 AstrBot（如 v4.20.1+）中，分段正则本身不再承担“匹配后自动移除命中字符”的旧行为。
        # 因此这里显式增加一个独立的内容清理阶段：
        # 1. 先按 split_mode 执行“切段”；
        # 2. 再在每个切好的分段上按 content_cleanup_rule 做二次清理。
        # 这样可以与官方的 segmented_reply.content_cleanup_rule 机制保持一致。
        enable_content_cleanup = settings.get("enable_content_cleanup", False)
        # 只有开关开启时才启用内容过滤规则；关闭时直接置空，确保完全保持旧版插件行为。
        content_cleanup_rule = (
            settings.get("content_cleanup_rule", "") if enable_content_cleanup else ""
        )
        content_cleanup_pattern: re.Pattern[str] | None = None
        if content_cleanup_rule:
            try:
                content_cleanup_pattern = re.compile(content_cleanup_rule)
            except re.error:
                logger.error(
                    "[主动消息] 内容清理正则表达式错误，将跳过内容清理并保留原始分段: "
                    f"{traceback.format_exc()}"
                )

        if split_mode == "words":
            # words 模式下，先用分段词列表识别切分点。
            # 注意：这里的“切分”与“内容清理”是两件不同的事：
            # - split_words 负责决定在哪里断句；
            # - content_cleanup_rule 负责决定是否移除分段后的特定字符（如换行）。
            split_words = settings.get("split_words", ["。", "？", "！", "~", "…"])
            if not split_words:
                # 用户未提供分段词时退化为不分段，避免构造空正则导致行为不可预期。
                return [text]

            escaped_words = sorted(
                [re.escape(word) for word in split_words], key=len, reverse=True
            )
            # 保留分隔符，避免语气符号在切分时丢失
            pattern = re.compile(f"(.*?({'|'.join(escaped_words)})|.+$)", re.DOTALL)

            segments = pattern.findall(text)
            result: list[str] = []
            for seg in segments:
                if isinstance(seg, tuple):
                    content = seg[0]
                    if not isinstance(content, str):
                        continue
                    if content_cleanup_pattern:
                        # 这里的 sub 属于“分段后清理”：
                        # content 已经是单个分段，不会再影响其他分段边界。
                        # 这样可避免把正则切分职责与内容删除职责耦合在一起。
                        content = content_cleanup_pattern.sub("", content)
                    if content.strip():
                        # 清理后若只剩空白，则直接丢弃，避免发送空消息段。
                        result.append(content)
                elif seg:
                    cleaned_seg = seg
                    if content_cleanup_pattern:
                        # 极少数情况下 findall 可能返回非 tuple 的字符串分段；
                        # 这里保持同样的清理策略，确保两类返回值行为一致。
                        cleaned_seg = content_cleanup_pattern.sub("", cleaned_seg)
                    if cleaned_seg.strip():
                        result.append(cleaned_seg)
            return result if result else [text]

        # 正则分段模式
        # regex 仅用于“如何找出每一个分段”，不再假设其天然具备“删除命中字符”的副作用。
        # 若需要删除换行、句号等字符，应通过 content_cleanup_rule 明确声明。
        regex_pattern = settings.get("regex", r".*?[。？！~…\n]+|.+$")
        try:
            split_response = re.findall(regex_pattern, text, re.DOTALL | re.MULTILINE)
        except re.error:
            logger.error(
                f"[主动消息] 分段回复正则表达式错误，使用默认分段方式: {traceback.format_exc()}"
            )
            split_response = re.findall(
                r".*?[。？！~…\n]+|.+$", text, re.DOTALL | re.MULTILINE
            )

        result: list[str] = []
        for seg in split_response:
            cleaned_seg = seg
            if content_cleanup_pattern:
                # 与 words 模式保持一致：先完成切分，再对每段内容做独立清理。
                # 这样当默认规则为 [\n] 时，可稳定去除分段回复中残留的空行字符。
                cleaned_seg = content_cleanup_pattern.sub("", cleaned_seg)
            if cleaned_seg.strip():
                # 过滤掉清理后为空的分段，避免平台收到空 Plain 消息。
                result.append(cleaned_seg)
        return result if result else [text]

    async def _calc_interval(self, text: str, settings: dict) -> float:
        """计算分段回复的间隔时间。"""
        interval_method = settings.get("interval_method", "random")

        # 对数间隔模式（模拟打字速度）
        if interval_method == "log":
            log_base = float(settings.get("log_base", 1.8))
            if all(ord(c) < 128 for c in text):
                word_count = len(text.split())
            else:
                word_count = len([c for c in text if c.isalnum()])
            i = math.log(word_count + 1, log_base)
            return random.uniform(i, i + 0.5)

        # 随机区间模式
        interval_str = settings.get("interval", "1.5, 3.5")
        try:
            interval_ls = [float(t) for t in interval_str.replace(" ", "").split(",")]
            interval = interval_ls if len(interval_ls) == 2 else [1.5, 3.5]
        except Exception:
            interval = [1.5, 3.5]

        return random.uniform(interval[0], interval[1])

    def _resolve_session_plugins_name(self, session_id: str) -> list[str] | None:
        """解析会话生效配置中可派发钩子的插件名集合（与宿主管线语义一致）。

        会话配置中 disabled_plugins 命中的插件、以及未列入 plugin_set 的插件，
        其装饰钩子不应在本会话的主动消息上执行。返回 None 表示未做插件级限制。
        """
        try:
            effective_config = self.context.get_config(umo=session_id)
        except Exception:
            return None
        if not isinstance(effective_config, dict):
            return None

        disabled_plugins = effective_config.get("disabled_plugins", [])
        enabled_plugins_name = effective_config.get("plugin_set", ["*"])
        if not disabled_plugins:
            return None if enabled_plugins_name == ["*"] else list(enabled_plugins_name)

        # 与宿主一致：保留内置保留插件（reserved），剔除被禁用/未启用的插件
        try:
            from astrbot.core.star.star import star_registry

            enabled_plugins_name = [
                plugin.name
                for plugin in star_registry
                if plugin.name
                and (
                    plugin.reserved
                    or (
                        plugin.name not in disabled_plugins
                        and (
                            "*" in enabled_plugins_name
                            or plugin.name in enabled_plugins_name
                        )
                    )
                )
            ]
        except Exception:
            return None
        return enabled_plugins_name or []

    async def _trigger_decorating_hooks(self, session_id: str, chain: list) -> list:
        """触发 OnDecoratingResultEvent 钩子。"""
        parsed = self._parse_session_id(session_id)
        if not parsed:
            return chain
        if (
            EventType is None
            or star_handlers_registry is None
            or not AstrBotMessageEvent
        ):
            # 宿主内部钩子接口不可用时跳过装饰阶段，直接发送原链
            return chain

        # 解析出平台、消息类型、目标 ID，用于构造事件上下文
        platform_name, msg_type_str, target_id = parsed
        platform_inst = None
        for p in self.context.platform_manager.platform_insts:
            if p.meta().id == platform_name:
                platform_inst = p
                break

        # 兼容按平台显示名匹配（部分平台可能用 name 进行标识）
        if not platform_inst:
            for p in self.context.platform_manager.platform_insts:
                if p.meta().name == platform_name:
                    platform_inst = p
                    break

        if not platform_inst:
            return chain

        # 构造伪造的消息对象以触发装饰链
        message_obj = AstrBotMessage()
        if "Friend" in msg_type_str:
            message_obj.type = MessageType.FRIEND_MESSAGE
        elif "Group" in msg_type_str:
            message_obj.type = MessageType.GROUP_MESSAGE
            message_obj.group = Group(group_id=target_id)
        else:
            message_obj.type = MessageType.FRIEND_MESSAGE

        # 构造最小可用消息对象，让装饰器可在统一事件结构上改写链
        message_obj.session_id = target_id
        message_obj.message = chain
        message_obj.self_id = self.session_data.get(session_id, {}).get(
            "self_id", "bot"
        )
        message_obj.sender = MessageMember(user_id=target_id)
        message_obj.message_str = ""
        message_obj.raw_message = None
        message_obj.message_id = ""

        event = AstrBotMessageEvent(
            message_str="",
            message_obj=message_obj,
            platform_meta=platform_inst.meta(),
            session_id=target_id,
        )

        # 注入结果链以便装饰器修改
        res = MessageEventResult()
        res.chain = chain
        event.set_result(res)

        # 顺序执行所有 OnDecoratingResultEvent 处理器；
        # plugins_name 与宿主管线保持一致：会话中禁用的插件其钩子不执行。
        handlers = star_handlers_registry.get_handlers_by_event_type(
            EventType.OnDecoratingResultEvent,
            plugins_name=self._resolve_session_plugins_name(session_id),
        )
        for handler in handlers:
            try:
                logger.debug(
                    f"[主动消息] 正在执行装饰钩子: {handler.handler_full_name} ({handler.handler_module_path}) 喵"
                )
                # 与宿主一致：在插件作用域中执行，保证钩子内插件身份归属正确
                plugin_meta = (
                    star_map.get(handler.handler_module_path)
                    if star_map is not None
                    else None
                )
                plugin_id = getattr(plugin_meta, "plugin_id", None)
                if plugin_scope is not None:
                    with plugin_scope(plugin_id):
                        await handler.handler(event)
                else:
                    await handler.handler(event)
            except Exception as e:
                error_type = type(e).__name__
                logger.error(
                    f"[主动消息] 执行装饰钩子失败喵！来源: {handler.handler_full_name}, "
                    f"错误类型: {error_type}, 错误详情: {e}"
                )
                if "Available" in error_type:
                    logger.error(
                        f"[主动消息] 抓到可能导致 ApiNotAvailable 的嫌疑人喵！模块: {handler.handler_module_path}"
                    )

            # 与宿主一致：钩子停止事件传播后不再继续派发
            if event.is_stopped():
                logger.debug(
                    f"[主动消息] 装饰钩子 {handler.handler_full_name} 停止了事件传播喵。"
                )
                break

        res = event.get_result()
        if res is not None:
            return res.chain if res.chain is not None else []
        return chain

    async def _send_chain_with_hooks(self, session_id: str, components: list) -> None:
        """发送消息链（含装饰钩子）。"""
        processed_chain_list = await self._trigger_decorating_hooks(
            session_id, components
        )
        if not processed_chain_list:
            return

        # 将处理后的组件列表封装为统一消息链对象
        chain = MessageChain(processed_chain_list)

        # 平台未运行的拦截保留在 send_message 之前，避免无效调用
        parsed = self._parse_session_id(session_id)
        if parsed:
            p_id = parsed[0]
            target_platform = next(
                (
                    p
                    for p in self.context.platform_manager.get_insts()
                    if p.meta().id == p_id
                ),
                None,
            )
            if not target_platform:
                logger.warning(
                    f"[主动消息] 找不到指定的平台 {p_id} 喵，消息可能无法送达喵。"
                )
            elif not self._platform_status_is(target_platform, "running"):
                logger.warning(f"[主动消息] 平台 {p_id} 未运行喵，跳过主动消息喵。")
                return

        try:
            # 统一走宿主 send_message：内部完成平台匹配、事件 trace 记录与
            # 群聊 LTM 平台历史持久化，不再手工匹配平台或自建流水补写
            # （自建补写与宿主群聊 LTM 落库同表，会双写两条流水）。
            sent = await self.context.send_message(session_id, chain)
            if sent:
                logger.debug("[主动消息] 消息已通过宿主 send_message 送达喵。")
            else:
                logger.warning(
                    f"[主动消息] send_message 未匹配到可用平台喵，消息可能未送达: {session_id}"
                )
        except ValueError as e:
            # 宿主对不合法的 session 字符串抛 ValueError
            logger.error(f"[主动消息] 会话标识不合法，主动消息未发送喵: {e}")
        except Exception as e:
            logger.error(f"[主动消息] 发送主动消息失败喵: {e}")
            logger.debug(traceback.format_exc())

    async def _send_proactive_message(self, session_id: str, text: str) -> None:
        """发送主动消息（支持TTS与分段）。"""
        session_config = self._get_session_config(session_id)
        if not session_config:
            logger.info(
                f"[主动消息] 无法获取会话配置，跳过 {self._get_session_log_str(session_id)} 的消息发送喵。"
            )
            return

        logger.info(
            f"[主动消息] 开始发送 {self._get_session_log_str(session_id, session_config)} 的主动消息喵。"
        )

        tts_conf = session_config.get("tts_settings", {})
        seg_conf = session_config.get("segmented_reply_settings", {})

        # 先尝试 TTS：成功后是否继续发文本由 always_send_text 控制
        is_tts_sent = False
        if tts_conf.get("enable_tts", True):
            try:
                logger.info("[主动消息] 尝试进行手动TTS喵。")
                # 同步版 get_using_tts_provider 已 @deprecated，改用异步版
                tts_provider = await self.context.get_using_tts_provider_async(
                    umo=session_id
                )
                if tts_provider:
                    audio_path = await tts_provider.get_audio(text)
                    if audio_path:
                        await self._send_chain_with_hooks(
                            session_id, [Record(file=audio_path)]
                        )
                        is_tts_sent = True
                        await asyncio.sleep(0.5)
            except Exception as e:
                logger.error(f"[主动消息] 手动TTS流程发生异常喵: {e}")

        # 是否继续发送文本：未发出 TTS 或配置要求始终发文本
        should_send_text = not is_tts_sent or tts_conf.get("always_send_text", True)

        if should_send_text:
            enable_seg = seg_conf.get("enable", False)
            threshold = seg_conf.get("words_count_threshold", 150)

            # 注意：这里的 threshold 语义是“**不分段字数阈值**”，与字段名历史含义保持一致。
            # 也就是说：
            # 1. 文本较短（<= threshold）时，允许按规则切成多段，模拟更自然的连续输出；
            # 2. 文本较长（> threshold）时，直接整段发送，避免长文被切碎后影响阅读体验。
            # 该行为与 [`_conf_schema.json`](./_conf_schema.json) 和 [`README.md`](README.md) 的现有说明一致，
            # 因此这里不是“超过阈值才分段”的常见语义，而是本插件刻意保留的兼容策略。
            if enable_seg and len(text) <= threshold:
                segments = self._split_text(text, seg_conf)
                if not segments:
                    segments = [text]

                logger.info(
                    f"[主动消息] 分段回复已启用，将发送 {len(segments)} 条消息喵。"
                )

                # 分段顺序发送，段间按策略等待，模拟自然输出节奏
                for idx, seg in enumerate(segments):
                    await self._send_chain_with_hooks(session_id, [Plain(text=seg)])
                    if idx < len(segments) - 1:
                        interval = await self._calc_interval(seg, seg_conf)
                        logger.debug(f"[主动消息] 分段回复等待 {interval:.2f} 秒喵。")
                        await asyncio.sleep(interval)
            else:
                await self._send_chain_with_hooks(session_id, [Plain(text=text)])

        # Bot 在群聊发言后需要重置沉默计时
        if "group" in session_id.lower():
            await self._reset_group_silence_timer(session_id)
            logger.info(
                f"[主动消息] Bot主动消息已发送，已重置 {self._get_session_log_str(session_id, session_config)} 的沉默倒计时喵。"
            )
