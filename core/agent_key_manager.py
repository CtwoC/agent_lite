"""
Agent API Key 管理器 - Serverless版本
负责 API Key 的加载、分配和健康管理
去除Redis依赖，直接从Supabase数据库获取
"""

import json
from typing import Dict, Any, List, Optional
from datetime import datetime

from utils.logger import get_logger
from storage.supabase_client import get_supabase_client

logger = get_logger(__name__)

class AgentKeyManager:
    """Agent API Key 管理器 - Serverless版本"""

    def __init__(self):
        # Serverless版本：内存缓存最近使用的key
        self._key_usage_times: Dict[int, float] = {}  # {key_id: last_used_timestamp}

    async def initialize(self):
        """初始化 Key 管理器"""
        try:
            logger.info("初始化 Agent Key 管理器 (Serverless)")
            logger.info("✅ Agent Key 管理器初始化完成 (无Redis依赖)")
        except Exception as e:
            logger.error(f"❌ Agent Key 管理器初始化失败: {str(e)}")
            raise

    async def close(self):
        """关闭 Key 管理器"""
        self._key_usage_times.clear()
        logger.info("Agent Key 管理器已关闭")
    

    async def get_best_api_key(self, agent_id: int) -> Optional[str]:
        """获取最优的 API Key - Serverless版本（直接从数据库）"""
        try:
            supabase_client = await get_supabase_client()

            logger.debug(f"开始为 Agent {agent_id} 获取最优 API Key")

            # 步骤1: 获取 agent 的 api_key_ids
            agent_config = await supabase_client.get_agent_by_id(agent_id)

            logger.debug(f"Agent {agent_id} 配置查询结果: {agent_config}")

            if not agent_config or not agent_config.get('api_key_ids'):
                logger.warning(f"Agent {agent_id} 未配置 API keys")
                return None

            # 解析 api_key_ids - 可能是JSON字符串、整数或数组
            api_key_ids_raw = agent_config['api_key_ids']
            logger.debug(f"Agent {agent_id} api_key_ids 原始值: {api_key_ids_raw}")

            # 统一转换为列表
            if isinstance(api_key_ids_raw, str):
                # JSON字符串，如 "[1,2,3]"
                api_key_ids = json.loads(api_key_ids_raw)
            elif isinstance(api_key_ids_raw, int):
                # 单个整数，如 1
                api_key_ids = [api_key_ids_raw]
            elif isinstance(api_key_ids_raw, list):
                # 已经是列表，如 [1,2,3]
                api_key_ids = api_key_ids_raw
            else:
                logger.error(f"Agent {agent_id} api_key_ids 格式不支持: {type(api_key_ids_raw)}")
                return None

            logger.debug(f"Agent {agent_id} 解析后的 api_key_ids: {api_key_ids}")

            if not api_key_ids:
                logger.warning(f"Agent {agent_id} api_key_ids 为空")
                return None

            # 步骤2: 选择最优 key (内存LRU策略)
            best_key_id = self._select_best_api_key(api_key_ids)
            logger.debug(f"Agent {agent_id} 选择的最优 key_id: {best_key_id}")

            if not best_key_id:
                logger.warning(f"Agent {agent_id} 无可用的 API keys")
                return None

            # 步骤3: 获取实际的 API key
            response = await supabase_client._client.table("biz_agent_api_key")\
                .select("api_key")\
                .eq("id", best_key_id)\
                .eq("status", 1)\
                .limit(1)\
                .execute()

            logger.debug(f"Key ID {best_key_id} 查询结果: 已隐藏完整key")

            if not response.data:
                logger.error(f"API Key {best_key_id} 不存在或已禁用")
                return None

            actual_api_key = response.data[0]['api_key']
            logger.debug(f"获取到的实际 API Key 前8位: {actual_api_key[:8] if actual_api_key else 'None'}")

            # 步骤4: 更新内存中的使用时间
            self._update_key_usage_time(best_key_id)

            logger.debug(f"为 Agent {agent_id} 分配 API Key: {best_key_id}")
            return actual_api_key

        except Exception as e:
            logger.error(f"❌ 获取 API Key 失败 (Agent {agent_id}): {str(e)}")
            import traceback
            logger.error(f"❌ 错误堆栈: {traceback.format_exc()}")
            return None

    def _select_best_api_key(self, api_key_ids: List[int]) -> Optional[int]:
        """选择最优的 API Key（内存LRU策略）"""
        import time

        if not api_key_ids:
            return None

        # 找出最久未使用的key
        best_key = None
        min_time = float('inf')

        for key_id in api_key_ids:
            last_used = self._key_usage_times.get(key_id, 0)
            if last_used < min_time:
                min_time = last_used
                best_key = key_id

        return best_key if best_key else api_key_ids[0]

    def _update_key_usage_time(self, key_id: int):
        """更新 API Key 的使用时间（内存）"""
        import time
        self._key_usage_times[key_id] = time.time()
        logger.debug(f"更新 API Key {key_id} 使用时间: {self._key_usage_times[key_id]}")

# 全局实例
_key_manager: Optional[AgentKeyManager] = None

async def get_key_manager() -> AgentKeyManager:
    """获取全局 Key 管理器实例"""
    global _key_manager
    
    if _key_manager is None:
        _key_manager = AgentKeyManager()
        await _key_manager.initialize()
    
    return _key_manager

async def close_key_manager():
    """关闭全局 Key 管理器"""
    global _key_manager
    
    if _key_manager:
        await _key_manager.close()
        _key_manager = None 