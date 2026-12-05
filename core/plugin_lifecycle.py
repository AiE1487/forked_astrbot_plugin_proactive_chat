"""插件生命周期模块。"""

from __future__ import annotations

import asyncio
import time
import traceback
import zoneinfo
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from astrbot.api import logger, star


class LifecycleMixin:
    """插件生命周期混入类。"""

    # 等待平台适配器加载的兜底超时与轮询间隔（秒）。
    # 正常情况下由 on_astrbot_loaded 钩子触发，无需等待到超时。
    STARTUP_PLATFORM_WAIT_TIMEOUT = 60.0
    STARTUP_PLATFORM_POLL_INTERVAL = 1.0

    context: star.Context
    data_lock: asyncio.Lock
    plugin_start_time: float
    manual_trigger_sessions: set[str]
    _background_tasks: set[asyncio.Task]
    scheduler: AsyncIOScheduler
    timezone: zoneinfo.ZoneInfo | None
    session_data: dict
    last_message_times: dict[str, float]
    group_timers: dict[str, asyncio.TimerHandle]
    auto_trigger_timers: dict[str, asyncio.TimerHandle]
    data_dir: Any
    session_data_file: Any
    admin_api: Any
    _terminating: bool
    # 平台就绪后的启动流程是否已完成（幂等保护）、并发保护锁，以及延迟启动兜底任务句柄。
    _startup_finalized: bool
    _startup_lock: asyncio.Lock
    _startup_task: asyncio.Task[None] | None

    def _track_task(self, task: asyncio.Task) -> None:
        """登记后台任务引用，供 terminate 统一取消与回收。

        v1.4.0 移除遥测机制时误删了任务纳管逻辑，导致调度回调每次触发
        都抛 AttributeError；这里恢复为登记到插件自有的后台任务集合
        （与遥测无关），任务完成后通过 done_callback 自动从集合移除。
        """
        background_tasks = getattr(self, "_background_tasks", None)
        if background_tasks is None:
            return
        background_tasks.add(task)
        task.add_done_callback(background_tasks.discard)

    async def initialize(self) -> None:
        """插件的异步初始化函数。"""
        # 复位终止标志：同一进程重载场景下可能复用旧的终止状态。
        self._terminating = False
        # 复位后台任务集合：重载会创建新实例，旧集合随旧实例回收。
        self._background_tasks = set()
        # 复位延迟启动状态：插件重载会创建新实例，需要重新判定平台时序。
        self._startup_finalized = False
        self._startup_lock = asyncio.Lock()
        self._startup_task = None

        # 初始化共享锁
        self.data_lock = asyncio.Lock()

        # 配置校验（异常不阻断启动）
        try:
            await self._validate_config()
        except Exception as e:
            logger.warning(
                f"[主动消息] 配置验证发现问题喵: {e}，将继续使用默认设置喵。"
            )

        # 加载持久化数据
        async with self.data_lock:
            await self._load_data_internal()
        logger.info("[主动消息] 已成功从文件加载会话数据喵。")

        # 说明：last_message_times 的恢复同样依赖规范化会话键，而规范化在
        # 平台加载完成前可能漂移，因此该步骤一并推迟到 _finalize_startup 执行。

        # 读取时区设置（失败时回退系统时区）
        try:
            self.timezone = zoneinfo.ZoneInfo(self.context.get_config().get("timezone"))
        except (zoneinfo.ZoneInfoNotFoundError, TypeError, KeyError, ValueError) as e:
            logger.warning(
                f"[主动消息] 时区配置无效或未配置喵 ({e})，将使用服务器系统时区作为备用喵。"
            )
            self.timezone = None

        # 一次性清理 v1.3.x 遗留的通知缓存与遥测实例文件（对应功能已移除）。
        await self._cleanup_legacy_data_files()

        # 启动调度器
        self.scheduler = AsyncIOScheduler(timezone=self.timezone)
        self.scheduler.start()

        # AstrBot 首次启动时插件 initialize() 早于平台初始化，此时推迟到
        # on_astrbot_loaded 钩子执行；插件热重载时平台已就绪，可立即执行。
        if self._are_platforms_available():
            logger.debug("[主动消息] 平台适配器已就绪，立即恢复定时任务喵。")
            try:
                await self._finalize_startup()
            except Exception:
                # 立即恢复失败不应中断插件初始化，转为延迟任务重试。
                logger.error(
                    f"[主动消息] 立即恢复定时任务失败喵，将转为延迟重试喵:\n"
                    f"{traceback.format_exc()}"
                )
                self._startup_task = asyncio.create_task(
                    self._wait_for_platforms_then_finalize()
                )
        else:
            logger.info(
                "[主动消息] 平台适配器尚未加载，定时任务恢复将推迟至 AstrBot 加载完成后执行喵。"
            )
            self._startup_task = asyncio.create_task(
                self._wait_for_platforms_then_finalize()
            )

        # 说明：管理页 API 已在插件实例创建阶段注册到 Dashboard 转发层，
        # 无需独立启动流程，也不再存在独立 HTTP 服务的生命周期。

    async def _cleanup_legacy_data_files(self) -> None:
        """清理历史版本遗留的数据文件。

        通知系统与遥测机制已在 v1.4.0 移除，对应缓存文件不再被任何代码
        读写；这里做一次 best-effort 清理，避免用户数据目录残留孤儿文件。
        """
        legacy_files = (
            self.data_dir / "notifications_cache.json",
            self.data_dir / ".telemetry_id",
        )
        for legacy_file in legacy_files:
            try:
                if legacy_file.is_file():
                    legacy_file.unlink()
                    logger.info(f"[主动消息] 已清理遗留数据文件喵: {legacy_file.name}")
            except Exception as e:
                logger.debug(f"[主动消息] 清理遗留数据文件失败喵: {e}")

    def _are_platforms_available(self) -> bool:
        """判断是否已有可用的 IM 平台适配器实例。

        用于区分「AstrBot 首次启动（插件早于平台加载）」与「插件热重载（平台已就绪）」
        两种场景。webchat 由框架内置，不能作为平台已加载的依据。
        """
        try:
            insts = self.context.platform_manager.get_insts()
        except Exception:
            return False
        return any(p.meta().id and "webchat" not in p.meta().id.lower() for p in insts)

    async def _finalize_startup(self, *, allow_retry: bool = False) -> None:
        """在平台适配器就绪后完成依赖平台的启动流程。

        具备以下保护：
        - 并发保护：加载完成钩子与延迟轮询任务可能同时触发，用锁保证串行；
        - 终止保护：每个 await 让出执行权后重新检查，避免已清理调度器与计时器后，
          本流程又恢复出调度状态；
        - 失败可重试：仅在所有步骤都成功后才置位，异常时保持「未完成」，后续钩子或轮询仍可重试。

        Args:
            allow_retry: 为 True 时不置位完成标志（用于平台等待超时的
                best-effort 恢复），以便平台稍后就绪时仍能补做规范化与恢复。
        """
        if self._startup_finalized or getattr(self, "_terminating", False):
            return

        async with self._startup_lock:
            # 双重检查：等待锁期间可能已被其他调用完成，或已进入终止流程。
            if self._startup_finalized or getattr(self, "_terminating", False):
                return

            # 平台已就绪，规范化会话键
            async with self.data_lock:
                if self._normalize_session_data():
                    await self._save_data_internal()

            if getattr(self, "_terminating", False):
                return

            # 恢复插件启动后的消息时间：此时会话键已完成规范化，
            # 写入的键才能与事件监听侧保持一致。
            self._restore_last_message_times()

            # 先恢复持久化任务，再初始化自动触发器，避免重复调度。
            await self._init_jobs_from_data()
            logger.info("[主动消息] 调度器已初始化喵。")

            if getattr(self, "_terminating", False):
                return

            await self._setup_auto_triggers_for_enabled_sessions()
            logger.info("[主动消息] 自动主动消息触发器初始化完成喵。")

            # 仅在全部步骤成功后置位；allow_retry 时保留未完成状态以便补做。
            if not allow_retry:
                self._startup_finalized = True

    def _restore_last_message_times(self) -> None:
        """从持久化数据恢复插件启动后的会话消息时间（用于自动触发判定）。"""
        restored_count = 0
        for session_id, session_info in self.session_data.items():
            if not isinstance(session_info, dict):
                continue
            last_time = session_info.get("last_message_time")
            if not isinstance(last_time, (int, float)) or last_time <= 0:
                continue

            # 仅恢复“本次启动后”的消息时间，避免历史消息误触发逻辑
            if last_time < self.plugin_start_time:
                logger.debug(
                    f"[主动消息] 忽略插件启动前的历史消息时间用于自动主动消息任务喵: "
                    f"{self._get_session_log_str(session_id)} -> {last_time}"
                )
                continue

            # last_message_times 全局统一使用规范化键，
            # 否则与事件监听侧写入的键不一致时自动触发判定会永远读到 0。
            normalized_session_id = self._normalize_session_id(session_id)
            self.last_message_times[normalized_session_id] = last_time
            restored_count += 1
            logger.debug(
                f"[主动消息] 已恢复 {self._get_session_log_str(session_id)} "
                f"在插件启动后的消息时间喵 -> {last_time}"
            )

        if restored_count > 0:
            logger.info(
                f"[主动消息] 已从持久化数据恢复 {restored_count} 个会话在插件启动后的消息时间喵。"
            )

    async def _on_astrbot_loaded(self) -> None:
        """AstrBot 加载完成回调：平台已加载，恢复持久化定时任务。"""
        try:
            await self._finalize_startup()
        except Exception:
            logger.error(
                f"[主动消息] AstrBot 加载完成钩子处理失败喵:\n{traceback.format_exc()}"
            )

    async def _wait_for_platforms_then_finalize(self) -> None:
        """兜底等待平台加载后再完成任务恢复。

        正常情况下由 on_astrbot_loaded 钩子触发；插件重载等钩子不会触发的场景，
        通过轮询 + 超时兜底避免任务恢复被无限推迟。
        """
        deadline = time.monotonic() + self.STARTUP_PLATFORM_WAIT_TIMEOUT
        try:
            while not self._are_platforms_available():
                if time.monotonic() >= deadline:
                    # 超时后按当前状态做一次 best-effort 恢复，但不视为最终完成：
                    # 若目标平台稍后才加载，加载完成钩子仍可再次触发规范化与恢复。
                    logger.warning(
                        "[主动消息] 等待平台适配器加载超时喵，将按当前可用平台尝试恢复定时任务喵。"
                    )
                    await self._finalize_startup(allow_retry=True)
                    return
                await asyncio.sleep(self.STARTUP_PLATFORM_POLL_INTERVAL)
            await self._finalize_startup()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.error(
                f"[主动消息] 延迟恢复定时任务失败喵:\n{traceback.format_exc()}"
            )

    async def terminate(self) -> None:
        """插件被卸载或停用时调用的清理函数。"""
        logger.info("[主动消息] 收到插件终止指令，开始清理资源喵。")

        # 置位终止标志
        self._terminating = True

        # 先同步取消尚未完成的延迟启动任务，避免终止后仍恢复出新的调度任务。
        startup_task = getattr(self, "_startup_task", None)
        self._startup_task = None
        if startup_task and not startup_task.done():
            startup_task.cancel()

        # 调度器关闭与计时器取消必须最先执行，且先于本方法内的任何 await：
        if getattr(self, "scheduler", None) and self.scheduler.running:
            try:
                jobs = self.scheduler.get_jobs()
                self.scheduler.remove_all_jobs()
                logger.info(f"[主动消息] 已清理 {len(jobs)} 个调度器任务喵。")
                self.scheduler.shutdown(wait=False)
                logger.info("[主动消息] 调度器已关闭喵。")
            except Exception as e:
                logger.error(f"[主动消息] 关闭调度器时出错喵: {e}")

        # 先于首个 await 取消群聊沉默计时器，避免回调在终止过程中被投递
        timer_count = len(self.group_timers)
        for session_id, timer in list(self.group_timers.items()):
            try:
                timer.cancel()
            except Exception as e:
                logger.warning(f"[主动消息] 取消计时器时出错喵: {e}")
        self.group_timers.clear()
        logger.info(f"[主动消息] 已取消 {timer_count} 个正在运行的群聊沉默计时器喵。")

        # 同样先于首个 await 取消自动触发计时器
        auto_trigger_count = len(self.auto_trigger_timers)
        for session_id, timer in list(self.auto_trigger_timers.items()):
            try:
                timer.cancel()
            except Exception as e:
                logger.warning(f"[主动消息] 取消自动触发计时器时出错喵: {e}")
        self.auto_trigger_timers.clear()
        logger.info(f"[主动消息] 已取消 {auto_trigger_count} 个自动触发计时器喵。")

        # 取消并等待全部在途后台任务，避免重载期间游离协程继续执行
        background_tasks = list(getattr(self, "_background_tasks", ()))
        if background_tasks:
            for task in background_tasks:
                task.cancel()
            await asyncio.gather(*background_tasks, return_exceptions=True)
            logger.info(f"[主动消息] 已回收 {len(background_tasks)} 个后台任务喵。")
        self._background_tasks = set()

        try:
            if startup_task:
                try:
                    await startup_task
                except asyncio.CancelledError:
                    pass

            # 终止前最后一次持久化，尽量保留当前会话状态
            if self.data_lock:
                try:
                    async with self.data_lock:
                        await self._save_data_internal()
                    logger.info("[主动消息] 会话数据已保存喵。")
                except Exception as e:
                    logger.error(f"[主动消息] 保存数据时出错喵: {e}")
        except Exception as e:
            logger.error(f"[主动消息] 生命周期终止阶段发生异常喵: {e}")
        finally:
            # 确保终止日志一定输出
            logger.info("[主动消息] 主动消息插件已终止喵。")
