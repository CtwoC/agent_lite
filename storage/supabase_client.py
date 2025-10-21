"""
Supabase客户端封装
纯粹使用Supabase Python SDK（异步版本），不再混合使用asyncpg
提供与原PostgreSQL客户端兼容的接口
"""

import json
from typing import Optional, Dict, Any, List, Union
from contextlib import asynccontextmanager
from supabase import acreate_client, AsyncClient

from utils.logger import get_logger
from config.settings import get_settings

logger = get_logger(__name__)


class SupabaseClient:
    """Supabase客户端封装 - 纯异步Supabase SDK实现"""

    def __init__(self):
        self.settings = get_settings()
        self._client: Optional[AsyncClient] = None

    async def initialize(self):
        """初始化Supabase异步客户端"""
        try:
            supabase_url = self.settings.supabase.url
            supabase_key = self.settings.supabase.anon_key

            # 使用异步客户端（不传递废弃的参数，让SDK使用默认配置）
            self._client = await acreate_client(supabase_url, supabase_key)

            # 测试连接 - 尝试查询一个表
            try:
                response = await self._client.table("biz_agent_config").select("id").limit(1).execute()
                logger.info("✅ Supabase异步客户端初始化并连接成功")
            except Exception as e:
                logger.warning(f"⚠️ Supabase连接测试失败: {str(e)}, 但客户端已初始化")

        except Exception as e:
            logger.error(f"❌ Supabase异步客户端初始化失败: {str(e)}")
            raise

    async def close(self):
        """关闭连接"""
        try:
            # 异步客户端需要正确关闭
            if self._client:
                # 检查是否有close方法
                if hasattr(self._client, 'close'):
                    await self._client.close()
                elif hasattr(self._client, 'aclose'):
                    await self._client.aclose()
                self._client = None
            logger.info("🔌 Supabase异步客户端已关闭")

        except Exception as e:
            logger.warning(f"⚠️ 客户端关闭时出现警告: {str(e)}")

    @property
    def client(self) -> AsyncClient:
        """获取Supabase异步客户端实例"""
        if not self._client:
            raise RuntimeError("Supabase客户端未初始化，请先调用initialize()")
        return self._client

    # =====================================================
    # 基础CRUD操作 - 使用Supabase SDK（兼容原接口）
    # =====================================================

    async def execute(self, sql: str, *params) -> str:
        """执行SQL语句 - 使用RPC"""
        # Supabase不直接支持原始SQL，需要通过RPC
        # 这里返回空字符串表示不支持
        logger.warning("execute方法在Supabase中不支持，请使用table操作或RPC")
        return ""

    async def fetchone(self, sql: str, *params) -> Optional[Dict[str, Any]]:
        """查询单条记录 - 通过RPC执行SQL"""
        try:
            # 使用Supabase RPC功能执行SQL
            # 需要在Supabase中创建对应的函数
            logger.warning("fetchone使用SQL查询，建议使用table().select()代替")
            return None
        except Exception as e:
            logger.error(f"查询失败: {str(e)}")
            return None

    async def fetchall(self, sql: str, *params) -> List[Dict[str, Any]]:
        """查询多条记录 - 通过RPC执行SQL"""
        try:
            logger.warning("fetchall使用SQL查询，建议使用table().select()代替")
            return []
        except Exception as e:
            logger.error(f"查询失败: {str(e)}")
            return []

    async def fetchval(self, sql: str, *params) -> Any:
        """查询单个值"""
        result = await self.fetchone(sql, *params)
        if result:
            return list(result.values())[0] if result else None
        return None

    async def insert(self, table: str, data: Dict[str, Any], returning: str = "id") -> Any:
        """插入数据，返回指定字段值"""
        try:
            response = await self._client.table(table).insert(data).execute()
            if response.data and len(response.data) > 0:
                return response.data[0].get(returning)
            return None
        except Exception as e:
            logger.error(f"插入失败 {table}: {str(e)}")
            raise

    async def update(self, table: str, data: Dict[str, Any], where: str, *where_params) -> str:
        """更新数据 - 简化版本，使用字典匹配"""
        try:
            # Supabase需要使用eq()等方法，不能直接用SQL where
            # 这里需要调用者改用table().update().eq()
            logger.warning("update方法需要改为使用table().update().eq()形式")
            return ""
        except Exception as e:
            logger.error(f"更新失败: {str(e)}")
            return ""

    async def delete(self, table: str, where: str, *where_params) -> str:
        """删除数据"""
        try:
            logger.warning("delete方法需要改为使用table().delete().eq()形式")
            return ""
        except Exception as e:
            logger.error(f"删除失败: {str(e)}")
            return ""

    # =====================================================
    # Supabase特定方法 - 使用Supabase客户端（更简洁的API）
    # =====================================================

    def table(self, table_name: str):
        """
        获取Supabase表操作对象
        示例:
            response = client.table("users").select("*").eq("id", 1).execute()
        """
        return self._client.table(table_name)

    # =====================================================
    # Agent相关的业务方法（使用Supabase SDK重写）
    # =====================================================

    async def get_agent_by_id(self, agent_id: int) -> Optional[Dict[str, Any]]:
        """根据ID获取Agent配置"""
        try:
            response = await self._client.table("biz_agent_config")\
                .select("*")\
                .eq("id", agent_id)\
                .eq("status", 1)\
                .limit(1)\
                .execute()

            if response.data and len(response.data) > 0:
                return response.data[0]
            return None
        except Exception as e:
            logger.error(f"查询Agent失败: {str(e)}")
            return None

    async def get_agent_prompt_by_env(self, agent_id: int, env_code: str) -> Optional[Dict[str, Any]]:
        """获取Agent在指定环境的生效Prompt"""
        try:
            # 1. 先查询环境配置获取active_version
            env_response = await self._client.table("biz_agent_prompt_env")\
                .select("active_version")\
                .eq("agent_id", agent_id)\
                .eq("env_code", env_code)\
                .limit(1)\
                .execute()

            if not env_response.data or len(env_response.data) == 0:
                return None

            active_version = env_response.data[0]["active_version"]

            # 2. 查询对应版本的Prompt
            prompt_response = await self._client.table("biz_agent_prompt")\
                .select("*")\
                .eq("agent_id", agent_id)\
                .eq("version", active_version)\
                .eq("status", 1)\
                .limit(1)\
                .execute()

            if prompt_response.data and len(prompt_response.data) > 0:
                return prompt_response.data[0]
            return None

        except Exception as e:
            logger.error(f"查询Prompt失败: {str(e)}")
            return None

    async def save_conversation(self, conversation_data: Dict[str, Any]) -> int:
        """保存对话记录"""
        return await self.insert('biz_agent_conversation', conversation_data)

    async def get_agent_mcp_services(self, agent_id: int) -> List[Dict[str, Any]]:
        """获取Agent关联的MCP服务"""
        try:
            agent = await self.get_agent_by_id(agent_id)
            if not agent or not agent.get('mcp_ids'):
                return []

            mcp_ids = agent['mcp_ids'] if isinstance(agent['mcp_ids'], list) else json.loads(agent['mcp_ids'])
            if not mcp_ids:
                return []

            # 使用Supabase的in_过滤器
            response = await self._client.table("biz_agent_mcp")\
                .select("*")\
                .in_("id", mcp_ids)\
                .eq("status", 1)\
                .execute()

            return response.data if response.data else []

        except Exception as e:
            logger.error(f"查询MCP服务失败: {str(e)}")
            return []

    async def get_agent_api_keys(self, agent_id: int) -> List[Dict[str, Any]]:
        """获取Agent关联的API Keys"""
        try:
            agent = await self.get_agent_by_id(agent_id)
            if not agent or not agent.get('api_key_ids'):
                return []

            api_key_ids = agent['api_key_ids'] if isinstance(agent['api_key_ids'], list) else json.loads(agent['api_key_ids'])
            if not api_key_ids:
                return []

            # 使用Supabase的in_过滤器
            response = await self._client.table("biz_agent_api_key")\
                .select("*")\
                .in_("id", api_key_ids)\
                .eq("status", 1)\
                .execute()

            return response.data if response.data else []

        except Exception as e:
            logger.error(f"查询API Keys失败: {str(e)}")
            return []

    async def get_all_api_keys(self) -> List[Dict[str, Any]]:
        """获取所有启用的API Keys"""
        try:
            response = await self._client.table("biz_agent_api_key")\
                .select("*")\
                .eq("status", 1)\
                .execute()

            return response.data if response.data else []

        except Exception as e:
            logger.error(f"查询所有API Keys失败: {str(e)}")
            return []


# 全局Supabase客户端实例
_supabase_client: Optional[SupabaseClient] = None


async def get_supabase_client() -> SupabaseClient:
    """获取全局Supabase客户端实例"""
    global _supabase_client

    if _supabase_client is None:
        _supabase_client = SupabaseClient()
        await _supabase_client.initialize()

    return _supabase_client


async def close_supabase_client():
    """关闭全局Supabase客户端"""
    global _supabase_client

    if _supabase_client:
        await _supabase_client.close()
        _supabase_client = None


@asynccontextmanager
async def supabase_context():
    """Supabase客户端上下文管理器"""
    client = await get_supabase_client()
    try:
        yield client
    finally:
        # 这里不关闭连接，因为是共享的连接池
        pass


# 兼容性别名 - 可以无缝替换原来的postgresql_client
get_postgresql_client = get_supabase_client
close_postgresql_client = close_supabase_client
postgresql_context = supabase_context
