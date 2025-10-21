"""
内存锁管理器
替代Redis分布式锁，适用于单实例Serverless部署
"""

import asyncio
from typing import Dict, Optional
from datetime import datetime, timedelta
from utils.logger import get_logger

logger = get_logger(__name__)


class LockManager:
    """内存锁管理器 - 单实例并发控制"""

    def __init__(self):
        self._locks: Dict[str, asyncio.Lock] = {}
        self._lock_holders: Dict[str, str] = {}  # lock_key -> session_id
        self._lock_timestamps: Dict[str, datetime] = {}  # lock_key -> timestamp
        self._deprecated_requests: Dict[str, datetime] = {}  # request_key -> timestamp
        self._cleanup_lock = asyncio.Lock()

    async def acquire(self, user_key: str, session_id: str, timeout: int = 180) -> tuple[bool, Optional[str]]:
        """
        获取用户锁

        Args:
            user_key: 用户键 (uid:sid)
            session_id: 当前请求的session_id
            timeout: 锁超时时间（秒）

        Returns:
            tuple[bool, Optional[str]]: (是否成功获取, 现有的session_id)
        """
        # 清理过期锁
        await self._cleanup_expired_locks()

        lock_key = f"processing_lock:{user_key}"

        # 检查是否已有锁
        if lock_key in self._lock_holders:
            existing_session = self._lock_holders[lock_key]
            if existing_session != session_id:
                # 检查锁是否过期
                lock_time = self._lock_timestamps.get(lock_key)
                if lock_time and datetime.now() - lock_time > timedelta(seconds=timeout):
                    # 锁已过期，强制释放
                    logger.warning(f"锁已过期，强制释放: {user_key}, 旧session: {existing_session}")
                    await self._force_release(lock_key)
                else:
                    # 锁仍然有效，拒绝新请求
                    logger.warning(f"用户 {user_key} 已在处理中（session: {existing_session}），拒绝新请求（session: {session_id}）")
                    return False, existing_session

        # 获取或创建锁对象
        if lock_key not in self._locks:
            self._locks[lock_key] = asyncio.Lock()

        # 尝试获取锁（非阻塞）
        lock = self._locks[lock_key]
        if lock.locked():
            logger.warning(f"用户 {user_key} 锁已被占用")
            return False, self._lock_holders.get(lock_key)

        # 获取锁
        await lock.acquire()
        self._lock_holders[lock_key] = session_id
        self._lock_timestamps[lock_key] = datetime.now()

        logger.info(f"用户 {user_key} 获得处理锁，session: {session_id}")
        return True, None

    async def release(self, user_key: str, session_id: str) -> bool:
        """
        释放用户锁

        Args:
            user_key: 用户键 (uid:sid)
            session_id: 当前请求的session_id

        Returns:
            bool: 释放成功返回True，失败返回False
        """
        lock_key = f"processing_lock:{user_key}"

        # 检查锁的持有者是否为当前session
        current_holder = self._lock_holders.get(lock_key)
        if current_holder != session_id:
            logger.info(f"用户 {user_key} 锁已被其他session获得，不释放，当前: {current_holder}, 请求: {session_id}")
            return False

        # 释放锁
        if lock_key in self._locks:
            lock = self._locks[lock_key]
            if lock.locked():
                lock.release()
                logger.info(f"用户 {user_key} 锁已释放，session: {session_id}")

            # 清理锁记录
            self._lock_holders.pop(lock_key, None)
            self._lock_timestamps.pop(lock_key, None)
            return True

        return False

    async def _force_release(self, lock_key: str):
        """强制释放锁（内部使用）"""
        if lock_key in self._locks:
            lock = self._locks[lock_key]
            if lock.locked():
                lock.release()

        self._lock_holders.pop(lock_key, None)
        self._lock_timestamps.pop(lock_key, None)

    async def mark_deprecated(self, request_key: str, ttl: int = 300):
        """
        标记请求为废弃状态

        Args:
            request_key: 请求唯一标识 (uid:sid:session_id)
            ttl: 过期时间（秒）
        """
        self._deprecated_requests[request_key] = datetime.now() + timedelta(seconds=ttl)
        logger.info(f"标记请求为废弃: {request_key}")

    async def is_deprecated(self, request_key: str) -> bool:
        """
        检查请求是否被标记为废弃

        Args:
            request_key: 请求唯一标识 (uid:sid:session_id)

        Returns:
            bool: 是否被废弃
        """
        if request_key in self._deprecated_requests:
            expiry_time = self._deprecated_requests[request_key]
            if datetime.now() < expiry_time:
                logger.info(f"检测到废弃标记: {request_key}")
                return True
            else:
                # 过期标记，清理
                self._deprecated_requests.pop(request_key, None)

        return False

    async def interrupt(self, uid: str, sid: str, target_session_id: Optional[str] = None) -> tuple[bool, str]:
        """
        打断用户请求：标记指定session为废弃并解除锁

        Args:
            uid: 用户ID
            sid: 销售ID
            target_session_id: 目标session_id，如果不提供则打断当前正在处理的session

        Returns:
            tuple[bool, str]: (是否成功打断, 消息)
        """
        user_key = f"{uid}:{sid}"
        lock_key = f"processing_lock:{user_key}"

        # 1. 获取当前正在处理的session_id
        current_session = self._lock_holders.get(lock_key)

        if not current_session:
            return False, f"用户 {uid}:{sid} 当前没有正在处理的请求"

        # 2. 确定要打断的session_id
        if target_session_id:
            # 如果指定了目标session_id，检查是否匹配当前session
            if target_session_id != current_session:
                return False, f"指定的session_id {target_session_id} 不是当前正在处理的session {current_session}"
            session_to_interrupt = target_session_id
        else:
            # 如果没有指定，则打断当前session
            session_to_interrupt = current_session

        # 3. 标记指定session为废弃
        request_key = f"{uid}:{sid}:{session_to_interrupt}"
        await self.mark_deprecated(request_key)

        # 4. 强制释放处理锁
        await self._force_release(lock_key)

        logger.info(f"成功打断用户请求: {user_key}, 被打断的session: {session_to_interrupt}")
        return True, f"成功打断 session {session_to_interrupt}"

    async def get_active_locks(self) -> list[str]:
        """
        获取当前活跃的锁列表

        Returns:
            list[str]: 活跃的user_key列表
        """
        await self._cleanup_expired_locks()
        return [key.replace("processing_lock:", "") for key in self._lock_holders.keys()]

    async def _cleanup_expired_locks(self):
        """清理过期的锁和废弃标记"""
        async with self._cleanup_lock:
            now = datetime.now()

            # 清理过期锁（超过3分钟）
            expired_locks = []
            for lock_key, timestamp in list(self._lock_timestamps.items()):
                if now - timestamp > timedelta(seconds=180):
                    expired_locks.append(lock_key)

            for lock_key in expired_locks:
                logger.warning(f"清理过期锁: {lock_key}")
                await self._force_release(lock_key)

            # 清理过期的废弃标记
            expired_deprecations = [
                key for key, expiry in self._deprecated_requests.items()
                if now >= expiry
            ]
            for key in expired_deprecations:
                self._deprecated_requests.pop(key, None)


# 全局锁管理器实例
_lock_manager: Optional[LockManager] = None


async def get_lock_manager() -> LockManager:
    """获取锁管理器实例（单例模式）"""
    global _lock_manager
    if _lock_manager is None:
        _lock_manager = LockManager()
        logger.info("内存锁管理器初始化成功")
    return _lock_manager


async def close_lock_manager():
    """关闭锁管理器（清理资源）"""
    global _lock_manager
    if _lock_manager is not None:
        # 清理所有锁
        for lock_key in list(_lock_manager._locks.keys()):
            await _lock_manager._force_release(lock_key)
        _lock_manager = None
        logger.info("内存锁管理器已关闭")
