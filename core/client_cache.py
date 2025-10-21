"""
LLM客户端缓存管理器
包装ClientFactory，实现用户会话级别的客户端复用
"""

import time
import asyncio
from collections import OrderedDict
from typing import Optional, Dict, Any, Tuple
from datetime import datetime

from utils.logger import get_logger
from client.factory import ClientFactory

logger = get_logger(__name__)


class ClientCacheManager:
    """客户端缓存管理器，包装ClientFactory提供缓存功能"""
    
    def __init__(self, max_clients: int = 200, default_ttl: int = 1800):
        """
        初始化客户端缓存
        
        Args:
            max_clients: 最大缓存客户端数量
            default_ttl: 默认TTL时间（秒），默认30分钟
        """
        self._cache = OrderedDict()  # {cache_key: (client, expire_time, last_access)}
        self._max_clients = max_clients
        self._default_ttl = default_ttl
        self._lock = asyncio.Lock()
        
        logger.info(f"客户端缓存初始化: max_clients={max_clients}, ttl={default_ttl}s")
        
        # 启动后台清理任务
        asyncio.create_task(self._periodic_cleanup())
    
    def _build_cache_key(self, uid: str, sid: str, agent_id: str, **config) -> str:
        """构建缓存键"""
        # 包含关键配置信息以确保配置变更时创建新client
        model_info = f"{config.get('provider', '')}:{config.get('model', '')}"
        return f"{uid}:{sid}:{agent_id}:{model_info}"
    
    async def get_or_create_client(
        self, 
        uid: str, 
        sid: str, 
        agent_id: str,
        provider: str,
        api_key: str,
        model: str,
        base_url: Optional[str] = None,
        mcp_urls: Optional[list] = None,
        **kwargs
    ):
        """
        获取或创建客户端（包装ClientFactory的逻辑）
        
        这个方法保持与ClientFactory.create_client相同的参数接口
        """
        cache_key = self._build_cache_key(
            uid, sid, agent_id,
            provider=provider, model=model
        )
        
        async with self._lock:
            # 1. 检查缓存
            if cache_key in self._cache:
                client, expire_time, _ = self._cache[cache_key]
                
                if time.time() < expire_time:
                    # 缓存命中，更新访问时间
                    self._cache.move_to_end(cache_key)
                    self._cache[cache_key] = (client, expire_time, time.time())
                    logger.info(f"Client缓存命中 - {cache_key}")

                    # 重置对话状态，确保干净的会话
                    if hasattr(client, 'reset_conversation'):
                        client.reset_conversation()

                    return client
                else:
                    # 过期，清理
                    await self._remove_client(cache_key)
                    logger.info(f"Client缓存过期清理 - {cache_key}")
        
        # 2. 缓存未命中，使用原有逻辑创建
        logger.info(f"创建新Client - {cache_key}")
        
        # 调用原始的ClientFactory逻辑
        client = await ClientFactory.create_client(
            provider=provider,
            api_key=api_key,
            model=model,
            base_url=base_url,
            mcp_urls=mcp_urls or [],
            **kwargs
        )
        
        # 初始化客户端（原有逻辑）
        await client.__aenter__()
        
        # 3. 添加到缓存
        await self._add_to_cache(cache_key, client)
        return client
    
    async def _add_to_cache(self, cache_key: str, client):
        """添加client到缓存"""
        async with self._lock:
            current_time = time.time()
            expire_time = current_time + self._default_ttl
            
            # 检查容量限制（LRU淘汰）
            while len(self._cache) >= self._max_clients:
                oldest_key = next(iter(self._cache))
                await self._remove_client(oldest_key)
                logger.info(f"LRU淘汰Client - {oldest_key}")
            
            # 添加新client
            self._cache[cache_key] = (client, expire_time, current_time)
            logger.info(f"Client已缓存 - {cache_key}, TTL: {self._default_ttl}s")
    
    async def _remove_client(self, cache_key: str):
        """安全移除client"""
        if cache_key in self._cache:
            client, _, _ = self._cache.pop(cache_key)
            try:
                # 重置对话状态
                if hasattr(client, 'reset_conversation'):
                    client.reset_conversation()
                
                # 关闭连接（原有的关闭逻辑）
                await client.__aexit__(None, None, None)
                logger.info(f"Client已清理 - {cache_key}")
            except Exception as e:
                logger.warning(f"Client清理失败 - {cache_key}: {e}")
    
    async def _periodic_cleanup(self):
        """定期清理过期client"""
        while True:
            try:
                await asyncio.sleep(300)  # 每5分钟检查一次
                await self._cleanup_expired()
            except Exception as e:
                logger.error(f"定期清理失败: {e}")
    
    async def _cleanup_expired(self):
        """清理过期的client"""
        current_time = time.time()
        expired_keys = []
        
        async with self._lock:
            for cache_key, (client, expire_time, _) in self._cache.items():
                if current_time >= expire_time:
                    expired_keys.append(cache_key)
        
        # 清理过期的client
        for cache_key in expired_keys:
            await self._remove_client(cache_key)
            logger.info(f"TTL过期清理 - {cache_key}")
        
        if expired_keys:
            logger.info(f"定期清理完成，清理了{len(expired_keys)}个过期Client")
    
    async def force_cleanup_user(self, uid: str, sid: str):
        """强制清理某用户的所有client"""
        prefix = f"{uid}:{sid}:"
        cleanup_keys = [key for key in self._cache.keys() if key.startswith(prefix)]
        
        for cache_key in cleanup_keys:
            await self._remove_client(cache_key)
            logger.info(f"强制清理用户Client - {cache_key}")
        
        if cleanup_keys:
            logger.info(f"用户{uid}:{sid}的{len(cleanup_keys)}个Client已强制清理")
    
    async def force_cleanup_all(self):
        """强制清理所有client"""
        cleanup_keys = list(self._cache.keys())
        
        for cache_key in cleanup_keys:
            await self._remove_client(cache_key)
        
        logger.info(f"强制清理所有Client完成，共清理{len(cleanup_keys)}个")
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """获取缓存统计信息"""
        current_time = time.time()
        total_clients = len(self._cache)
        expired_count = sum(
            1 for _, expire_time, _ in self._cache.values() 
            if current_time >= expire_time
        )
        
        # 计算最近访问统计
        recent_access_count = sum(
            1 for _, _, last_access in self._cache.values()
            if current_time - last_access < 300  # 5分钟内访问
        )
        
        return {
            "total_clients": total_clients,
            "expired_clients": expired_count,
            "active_clients": total_clients - expired_count,
            "recent_access_clients": recent_access_count,
            "cache_capacity": self._max_clients,
            "usage_rate": f"{total_clients / self._max_clients * 100:.1f}%",
            "timestamp": datetime.now().isoformat()
        }


# 全局客户端缓存实例
_client_cache_manager: Optional[ClientCacheManager] = None


def get_client_cache_manager() -> ClientCacheManager:
    """获取全局客户端缓存管理器实例"""
    global _client_cache_manager
    if _client_cache_manager is None:
        _client_cache_manager = ClientCacheManager()
    return _client_cache_manager


async def close_client_cache_manager():
    """关闭客户端缓存管理器"""
    global _client_cache_manager
    if _client_cache_manager is not None:
        await _client_cache_manager.force_cleanup_all()
        _client_cache_manager = None
        logger.info("客户端缓存管理器已关闭")


class CachedClientFactory:
    """
    带缓存的ClientFactory包装器
    保持与原始ClientFactory相同的接口，但添加了缓存功能
    """
    
    def __init__(self):
        self.cache_manager = get_client_cache_manager()
    
    async def create_client(
        self,
        provider: str,
        api_key: str,
        model: str,
        base_url: Optional[str] = None,
        mcp_urls: Optional[list] = None,
        # 缓存相关参数
        uid: Optional[str] = None,
        sid: Optional[str] = None,
        agent_id: Optional[str] = None,
        use_cache: bool = True,
        **kwargs
    ):
        """
        创建客户端（可选使用缓存）
        
        如果提供了uid、sid、agent_id且use_cache=True，则使用缓存
        否则回退到原始的ClientFactory逻辑
        """
        if use_cache and uid and sid and agent_id:
            # 使用缓存
            return await self.cache_manager.get_or_create_client(
                uid=uid,
                sid=sid,
                agent_id=agent_id,
                provider=provider,
                api_key=api_key,
                model=model,
                base_url=base_url,
                mcp_urls=mcp_urls,
                **kwargs
            )
        else:
            # 回退到原始逻辑（不使用缓存）
            client = await ClientFactory.create_client(
                provider=provider,
                api_key=api_key,
                model=model,
                base_url=base_url,
                mcp_urls=mcp_urls or [],
                **kwargs
            )
            # 需要手动初始化
            await client.__aenter__()
            return client