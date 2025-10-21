"""
客户Profile加载模块 - Serverless版本
负责从PostgreSQL加载客户历史对话、偏好设置和Agent配置
不再依赖Redis缓存
"""

import asyncio
from typing import Dict, Any, Optional, List, Union
from datetime import datetime, timedelta

from utils.logger import get_logger
from utils.status_codes import ChatStatus, create_status_info
from models.api_models import CustomerProfile, CustomerMemory, ConversationInfo
from storage.supabase_client import get_supabase_client
from config.settings import get_settings
from core.agent_key_manager import get_key_manager

logger = get_logger(__name__)

class LoadProfile:
    """客户Profile加载处理器"""
    
    def __init__(self):
        self.settings = get_settings()
        
    async def process(self, request_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        处理客户Profile加载
        
        Args:
            request_data: 包含uid、sid等请求信息的字典
            
        Returns:
            Dict[str, Any]: 包含Profile数据的增强请求字典
        """
        uid = request_data.get("uid")
        sid = request_data.get("sid")
        session_id = request_data.get("session_id") 
        
        logger.debug(f"开始加载客户Profile: {uid}:{sid}")
        
        # 更新状态
        status_info = create_status_info(
            ChatStatus.LOADING_PROFILE,
            message=f"正在加载客户 {uid} 与销售 {sid} 的资料",
            progress=0.1
        )
        
        try:
            # 获取agent_id
            agent_id = request_data.get("agent_id")
            if not agent_id:
                logger.warning("未提供agent_id，将尝试使用默认配置")

            # 并行加载各种数据（Serverless版本：不再从Redis加载Profile/Memory/Preferences）
            tasks = []
            # Profile、Memory和Preferences现在使用默认值（未来可从PostgreSQL加载）
            tasks.append(self._get_default_profile_async(uid, sid))
            tasks.append(self._get_default_memory_async())
            tasks.append(self._get_default_preferences_async())
            
            # 根据是否有agent_id决定如何加载各种配置
            if agent_id:
                tasks.append(self._load_system_prompt(agent_id))
                tasks.append(self._load_mcp_urls(agent_id))
                tasks.append(self._load_model_provider(agent_id))
                tasks.append(self._load_api_key(agent_id))
                tasks.append(self._load_model_name(agent_id))
                tasks.append(self._load_api_base_url(agent_id))
                # 如果是解析模式，还需要加载response_format
                if request_data.get("is_parse_mode"):
                    tasks.append(self._load_response_format(agent_id))
                else:
                    async def get_empty_response_format():
                        return None
                    tasks.append(get_empty_response_format())
            else:
                async def get_default_prompt():
                    return self._get_default_system_prompt()
                async def get_empty_urls():
                    return []
                async def get_default_provider():
                    return "openai"  # 默认使用openai
                async def get_default_api_key():
                    return self.settings.openai.api_key  # 降级到配置文件
                async def get_default_model_name():
                    return self.settings.openai.model
                async def get_default_base_url():
                    return getattr(self.settings.openai, 'base_url', None)
                async def get_empty_response_format():
                    return None
                tasks.append(get_default_prompt())
                tasks.append(get_empty_urls())
                tasks.append(get_default_provider())
                tasks.append(get_default_api_key())
                tasks.append(get_default_model_name())
                tasks.append(get_default_base_url())
                tasks.append(get_empty_response_format())
            
            tasks.append(self._load_chat_history(uid, sid, request_data.get("tenant_id")))
            
            # 等待所有数据加载完成
            if agent_id:
                profile, memory, preferences, system_prompt, mcp_urls, model_provider, api_key, model_name, api_base_url, response_format, chat_history = await asyncio.gather(
                    *tasks, return_exceptions=True
                )
            else:
                profile, memory, preferences, system_prompt, mcp_urls, model_provider, api_key, model_name, api_base_url, response_format, chat_history = await asyncio.gather(
                    *tasks, return_exceptions=True
                )
            
            # 处理加载异常
            if isinstance(profile, Exception):
                logger.warning(f"Profile加载异常: {profile}")
                profile = self._create_default_profile(uid, sid)
                
            if isinstance(memory, Exception):
                logger.warning(f"Memory加载异常: {memory}")
                memory = self._create_default_memory()
                
            if isinstance(preferences, Exception):
                logger.warning(f"Preferences加载异常: {preferences}")
                preferences = {}
                
            if isinstance(system_prompt, Exception):
                logger.warning(f"System Prompt加载异常: {system_prompt}")
                system_prompt = await self._get_fallback_system_prompt()
                
            if isinstance(chat_history, Exception):
                logger.warning(f"Chat History加载异常: {chat_history}")
                chat_history = []
            
            if isinstance(mcp_urls, Exception):
                logger.warning(f"MCP URLs加载异常: {mcp_urls}")
                mcp_urls = []
            
            if isinstance(model_provider, Exception):
                logger.warning(f"Model Provider加载异常: {model_provider}")
                model_provider = "openai"  # 默认使用openai
            
            if isinstance(response_format, Exception):
                logger.warning(f"Response Format加载异常: {response_format}")
                response_format = None
            
            if isinstance(api_key, Exception):
                logger.warning(f"API Key加载异常: {api_key}")
                api_key = await self._get_fallback_api_key()
            
            if isinstance(model_name, Exception):
                logger.warning(f"Model Name加载异常: {model_name}")
                model_name = await self._get_fallback_config("model_name")
            
            if isinstance(api_base_url, Exception):
                logger.warning(f"API Base URL加载异常: {api_base_url}")
                api_base_url = await self._get_fallback_config("api_base_url")
            
            # 更新进度
            status_info.progress = 0.8
            
            # 构建增强的请求数据
            enhanced_data = {
                **request_data,
                "customer_profile": profile,
                "customer_memory": memory,
                "customer_preferences": preferences,
                "system_prompt": system_prompt,
                "chat_history": chat_history,
                "mcp_urls": mcp_urls,
                "model_provider": model_provider,
                "api_key": api_key,
                "model_name": model_name,
                "api_base_url": api_base_url,
                "response_format": response_format,
                "load_timestamp": datetime.now(),
                "status": status_info
            }
            
            # Serverless版本：不再记录加载活动到Redis

            logger.debug(f"客户Profile加载完成: {uid}:{sid}")
            status_info.progress = 1.0
            status_info.message = "客户资料加载完成"
            
            return enhanced_data
            
        except Exception as e:
            logger.error(f"客户Profile加载失败 {uid}:{sid}: {str(e)}")
            
            # 创建默认数据并记录错误
            enhanced_data = {
                **request_data,
                "customer_profile": self._create_default_profile(uid, sid),
                "customer_memory": self._create_default_memory(),
                "customer_preferences": {},
                "system_prompt": await self._get_fallback_system_prompt(),
                "chat_history": [],
                "mcp_urls": [],
                "model_provider": "openai",  # 默认使用openai
                "api_key": self.settings.openai.api_key,
                "model_name": self.settings.openai.model,
                "api_base_url": getattr(self.settings.openai, 'base_url', None),
                "response_format": None,
                "load_timestamp": datetime.now(),
                "load_error": str(e),
                "status": create_status_info(
                    ChatStatus.ERROR,
                    message=f"Profile加载失败: {str(e)}",
                    error_details=str(e)
                )
            }
            
            return enhanced_data
    
    async def _get_default_profile_async(self, uid: str, sid: str) -> CustomerProfile:
        """异步获取默认Profile（Serverless版本）"""
        return self._create_default_profile(uid, sid)

    async def _get_default_memory_async(self) -> CustomerMemory:
        """异步获取默认Memory（Serverless版本）"""
        return self._create_default_memory()

    async def _get_default_preferences_async(self) -> Dict[str, Any]:
        """异步获取默认Preferences（Serverless版本）"""
        return {}
    
    async def _load_system_prompt(self, agent_id: int) -> str:
        """
        加载系统Prompt
        
        流程：
        1. 根据agent_id验证agent配置
        2. 查询当前生效的版本号
        3. 根据agent_id和版本号获取prompt内容
        """
        try:
            supabase_client = await get_supabase_client()

            # 步骤1: 根据agent_id验证agent配置
            response = await supabase_client._client.table("biz_agent_config")\
                .select("id, agent_name")\
                .eq("id", agent_id)\
                .eq("status", 1)\
                .limit(1)\
                .execute()

            agent_config = response.data[0] if response.data else None

            if not agent_config:
                logger.warning(f"未找到Agent配置: agent_id={agent_id}")
                return await self._get_fallback_system_prompt()
            
            logger.debug(f"找到Agent配置，ID: {agent_id}, 名称: {agent_config['agent_name']}")
            
            # 步骤2: 查询当前生效的版本号（默认查询prod环境，如果没有则查询其他环境）
            response = await supabase_client._client.table("biz_agent_prompt_env")\
                .select("active_version, env_code")\
                .eq("agent_id", agent_id)\
                .eq("env_code", "prod")\
                .not_.is_("active_version", "null")\
                .order("switch_time", desc=True)\
                .limit(1)\
                .execute()

            prompt_env = response.data[0] if response.data else None

            # 如果prod环境没有配置，尝试其他环境
            if not prompt_env:
                response = await supabase_client._client.table("biz_agent_prompt_env")\
                    .select("active_version, env_code")\
                    .eq("agent_id", agent_id)\
                    .not_.is_("active_version", "null")\
                    .order("switch_time", desc=True)\
                    .limit(1)\
                    .execute()

                prompt_env = response.data[0] if response.data else None
            
            if not prompt_env:
                logger.warning(f"未找到Agent环境配置: agent_id={agent_id}")
                # 尝试获取最新版本
                response = await supabase_client._client.table("biz_agent_prompt")\
                    .select("version, content")\
                    .eq("agent_id", agent_id)\
                    .eq("status", 1)\
                    .order("id", desc=True)\
                    .limit(1)\
                    .execute()

                latest_prompt = response.data[0] if response.data else None

                if latest_prompt:
                    logger.info(f"🔄 使用最新版本Prompt: {latest_prompt['version']}")
                    return latest_prompt["content"]
                else:
                    return await self._get_fallback_system_prompt()
            
            prompt_version = prompt_env["active_version"]
            env_code = prompt_env["env_code"]
            logger.debug(f"当前生效版本: {prompt_version} (环境: {env_code})")
            
            # 步骤3: 根据agent_id和版本号获取prompt内容
            response = await supabase_client._client.table("biz_agent_prompt")\
                .select("content, title")\
                .eq("agent_id", agent_id)\
                .eq("version", prompt_version)\
                .eq("status", 1)\
                .limit(1)\
                .execute()

            prompt_data = response.data[0] if response.data else None

            if not prompt_data:
                logger.warning(f"未找到Prompt内容: agent_id={agent_id}, version={prompt_version}")
                return await self._get_fallback_system_prompt()
            
            logger.debug(f"System Prompt加载成功: {prompt_data.get('title', 'Unknown')}")
            return prompt_data["content"]
            
        except Exception as e:
            logger.error(f"System Prompt加载失败: {str(e)}")
            return await self._get_fallback_system_prompt()
    
    def _get_default_system_prompt(self) -> str:
        """获取默认System Prompt"""
        return """你是一个专业的客服助手，名字叫小助理。

你的职责：
- 为客户提供专业、友善的服务
- 准确理解客户需求并给出有用的建议
- 保持耐心和礼貌的沟通方式
- 在无法确定答案时，诚实告知并寻求帮助

请用简洁、清晰的语言回复客户，让沟通高效愉快。"""

    async def _load_chat_history(self, uid: str, sid: str, tenant_id: Union[str, int] = None) -> List[Dict[str, Any]]:
        """
        从数据库加载历史对话记录（优化版：单次JOIN查询）
        
        Args:
            uid: 外部用户ID 
            sid: 外部客服ID 
            tenant_id: 租户ID (可选)
            
        Returns:
            List[Dict[str, Any]]: 格式化的对话历史列表
        """
        try:
            supabase_client = await get_supabase_client()
            
            # 优化：一次JOIN查询完成所有逻辑（替代原来的3次查询）
            # tenant_id是必需的，用于数据隔离和防止数据泄露
            if not tenant_id:
                logger.warning(f"未提供tenant_id，出于安全考虑不返回历史对话: {uid}:{sid}")
                return []
            
            # 将tenant_id转换为整数
            try:
                tenant_id_int = int(tenant_id)
            except (ValueError, TypeError):
                logger.error(f"tenant_id必须是有效的整数，当前值: {tenant_id}")
                return []
            
            chat_records = await supabase_client.fetchall("""
                SELECT 
                    c.content_,
                    c.direction_,
                    c.is_agent,
                    c.create_time
                FROM biz_chat_content c
                INNER JOIN biz_customer cust ON c.customer_id = cust.id_
                INNER JOIN biz_external_user eu ON c.biz_user_id = eu.id_
                WHERE cust.external_customer_id = $1 
                  AND eu.external_user_id = $2
                  AND c.tenant_id = $3
                  AND cust.tenant_id = $4
                  AND eu.tenant_id = $5
                  AND c.is_delete = 0
                  AND cust.is_delete = 0
                  AND eu.is_delete = 0
                ORDER BY c.create_time DESC 
                LIMIT 30
            """, sid, uid, tenant_id_int, tenant_id_int, tenant_id_int)
            
            if not chat_records:
                logger.debug(f"未找到历史对话: {uid}:{sid}")
                return []
            
            # 格式化对话记录
            formatted_history = []
            for record in chat_records:
                content = record["content_"]
                direction = record["direction_"]
                is_agent = record["is_agent"]
                
                # 根据direction和is_agent确定角色
                if direction == 1:  # 聊天人发起
                    if is_agent == 1:
                        role = "assistant"  # AI发起
                    else:
                        role = "saler"      # 销售发起
                elif direction == 2:  # 客户发起
                    role = "customer"
                else:
                    role = "unknown"    # 未知类型，保险起见
                
                formatted_history.append({
                    "role": role,
                    "content": content,
                    "timestamp": record["create_time"].isoformat() if record["create_time"] else None
                })
            
            # 反转列表，使其按时间正序排列（旧的在前，新的在后）
            formatted_history.reverse()
            
            logger.info(f"加载历史对话成功: {uid}:{sid}, 共{len(formatted_history)}条记录")
            return formatted_history
            
        except Exception as e:
            # 检查是否是数据类型转换错误（通常意味着是新用户）
            error_msg = str(e)
            if "invalid literal for int()" in error_msg or "could not convert" in error_msg:
                logger.debug(f"新用户无历史对话: {uid}:{sid}")
            else:
                logger.error(f"历史对话加载失败: {uid}:{sid} - {error_msg}")
            return []

    
    def _create_default_profile(self, uid: str, sid: str) -> CustomerProfile:
        """创建默认客户Profile"""
        return CustomerProfile(
            uid=uid,
            sid=sid,
            created_at=datetime.now(),
            last_active=datetime.now(),
            total_conversations=0,
            total_tokens=0,
            preferences={},
            learning_data={},
            satisfaction_score=None,
            service_level="standard"
        )
    
    def _create_default_memory(self) -> CustomerMemory:
        """创建默认客户记忆"""
        return CustomerMemory(
            short_term=[],
            long_term_summary=None,
            preferences={},
            total_context_tokens=0,
            key_topics=[]
        )

    async def _load_mcp_urls(self, agent_id: int) -> List[str]:
        """
        加载MCP服务URL列表
        
        流程：
        1. 根据agent_id获取agent配置和mcp_ids
        2. 根据mcp_ids查询biz_agent_mcp表获取mcp_url列表
        """
        try:
            supabase_client = await get_supabase_client()
            
            # 步骤1: 根据agent_id获取agent配置和mcp_ids
            response = await supabase_client._client.table("biz_agent_config")\
                .select("id, agent_name, mcp_ids")\
                .eq("id", agent_id)\
                .eq("status", 1)\
                .limit(1)\
                .execute()

            agent_config = response.data[0] if response.data else None

            if not agent_config:
                logger.warning(f"未找到Agent配置: agent_id={agent_id}")
                return []
            
            mcp_ids_str = agent_config.get("mcp_ids")
            agent_name = agent_config.get("agent_name", f"Agent{agent_id}")
            
            logger.debug(f"找到Agent配置，ID: {agent_id}, 名称: {agent_name}")
            
            if not mcp_ids_str:
                logger.info(f"🔧 Agent {agent_name} 未配置MCP服务")
                return []
            
            # 解析mcp_ids JSON字段
            import json
            try:
                mcp_ids = json.loads(mcp_ids_str)
                if not isinstance(mcp_ids, list) or not mcp_ids:
                    logger.info(f"🔧 Agent {agent_name} MCP服务配置为空")
                    return []
            except json.JSONDecodeError as e:
                logger.warning(f"mcp_ids JSON解析失败: {e}")
                return []
            
            logger.debug(f"解析到MCP IDs: {mcp_ids}")
            
            # 步骤2: 根据mcp_ids查询biz_agent_mcp表获取mcp_url
            if not mcp_ids:
                return []

            response = await supabase_client._client.table("biz_agent_mcp")\
                .select("id, mcp_name, mcp_url")\
                .in_("id", mcp_ids)\
                .eq("status", 1)\
                .execute()

            mcp_services = response.data if response.data else []

            if not mcp_services:
                logger.warning(f"未找到有效的MCP服务: mcp_ids={mcp_ids}")
                return []
            
            # 提取mcp_url列表
            mcp_urls = []
            for service in mcp_services:
                mcp_url = service.get("mcp_url")
                if mcp_url:
                    mcp_urls.append(mcp_url)
                    logger.debug(f"找到MCP服务: {service.get('mcp_name', 'Unknown')} -> {mcp_url}")
            
            logger.debug(f"MCP URLs加载成功，共{len(mcp_urls)}个服务")
            return mcp_urls
            
        except Exception as e:
            logger.error(f"MCP URLs加载失败: {str(e)}")
            return []

    async def _load_model_provider(self, agent_id: int) -> str:
        """
        加载模型提供商配置
        
        流程：
        1. 根据agent_id获取agent配置中的model_provider字段
        2. 如果未配置，则返回默认值openai
        """
        try:
            supabase_client = await get_supabase_client()
            
            # 查询agent配置中的model_provider字段
            response = await supabase_client._client.table("biz_agent_config")\
                .select("id, agent_name, model_provider")\
                .eq("id", agent_id)\
                .eq("status", 1)\
                .limit(1)\
                .execute()

            agent_config = response.data[0] if response.data else None

            if not agent_config:
                logger.warning(f"未找到Agent配置: agent_id={agent_id}")
                return await self._get_fallback_config("model_provider")
            
            model_provider = agent_config.get("model_provider")
            agent_name = agent_config.get("agent_name", f"Agent{agent_id}")
            
            if not model_provider:
                logger.info(f"🔧 Agent {agent_name} 未配置model_provider，使用降级配置")
                return await self._get_fallback_config("model_provider")
            
            logger.debug(f"Agent {agent_name} 配置的model_provider: {model_provider}")
            return model_provider.lower().strip()
            
        except Exception as e:
            logger.error(f"Model Provider加载失败: {str(e)}")
            return await self._get_fallback_config("model_provider") 

    async def _load_response_format(self, agent_id: int) -> Dict[str, Any]:
        """
        加载响应格式配置
        
        流程：
        1. 根据agent_id从biz_agent_prompt表查询response_format字段
        2. 状态必须为1(启用状态)
        3. 如果未配置，则返回默认值None
        """
        try:
            supabase_client = await get_supabase_client()
            
            # 查询biz_agent_prompt表中的response_format字段
            response = await supabase_client._client.table("biz_agent_prompt")\
                .select("id, title, response_format")\
                .eq("agent_id", agent_id)\
                .eq("status", 1)\
                .limit(1)\
                .execute()

            prompt_config = response.data[0] if response.data else None

            if not prompt_config:
                logger.warning(f"未找到Agent Prompt配置: agent_id={agent_id}")
                return None
            
            response_format = prompt_config.get("response_format")
            prompt_title = prompt_config.get("title", f"Prompt{prompt_config.get('id')}")
            
            if not response_format:
                logger.info(f"🔧 Agent Prompt {prompt_title} 未配置response_format，使用默认值None")
                return None
            
            logger.debug(f"Agent Prompt {prompt_title} 配置的response_format: {response_format}")
            
            # 如果response_format是JSON字符串，尝试解析
            if isinstance(response_format, str):
                import json
                try:
                    return json.loads(response_format)
                except json.JSONDecodeError:
                    logger.warning(f"response_format不是有效的JSON格式，直接返回字符串")
                    return response_format
            
            return response_format
            
        except Exception as e:
            logger.error(f"Response Format加载失败: {str(e)}")
            return None 

    async def _load_api_key(self, agent_id: int) -> str:
        """
        加载并分配最优的 API Key
        
        流程 (Serverless版本)：
        1. 根据 agent_id 获取 agent 配置中的 api_key_ids
        2. 从内存中获取这些 key 的使用状态（LRU）
        3. 选择最久未使用的 key
        4. 更新该 key 的内存使用时间
        """
        try:
            key_manager = await get_key_manager()
            api_key = await key_manager.get_best_api_key(agent_id)
            
            if not api_key:
                logger.warning(f"Agent {agent_id} 未配置有效的 API keys，使用降级配置")
                return await self._get_fallback_api_key()
            
            logger.debug(f"为 Agent {agent_id} 成功分配 API Key")
            return api_key
            
        except Exception as e:
            logger.error(f"API Key 加载失败: {str(e)}")
            return await self._get_fallback_api_key()

    async def _load_model_name(self, agent_id: int) -> str:
        """
        加载模型名称配置
        
        流程：
        1. 根据agent_id获取agent配置中的model_name字段
        2. 如果未配置，则返回默认值
        """
        try:
            supabase_client = await get_supabase_client()
            
            # 查询agent配置中的model_name字段
            response = await supabase_client._client.table("biz_agent_config")\
                .select("id, agent_name, model_name")\
                .eq("id", agent_id)\
                .eq("status", 1)\
                .limit(1)\
                .execute()

            agent_config = response.data[0] if response.data else None

            if not agent_config:
                logger.warning(f"未找到Agent配置: agent_id={agent_id}")
                return await self._get_fallback_config("model_name")
            
            model_name = agent_config.get("model_name")
            agent_name = agent_config.get("agent_name", f"Agent{agent_id}")
            
            if not model_name:
                logger.info(f"🔧 Agent {agent_name} 未配置model_name，使用降级配置")
                return await self._get_fallback_config("model_name")
            
            logger.debug(f"Agent {agent_name} 配置的model_name: {model_name}")
            return model_name.strip()
            
        except Exception as e:
            logger.error(f"Model Name加载失败: {str(e)}")
            return await self._get_fallback_config("model_name")

    async def _load_api_base_url(self, agent_id: int) -> Optional[str]:
        """
        加载API基础URL配置
        
        流程：
        1. 根据agent_id获取agent配置中的api_base_url字段
        2. 如果未配置，则返回None
        """
        try:
            supabase_client = await get_supabase_client()
            
            # 查询agent配置中的api_base_url字段
            response = await supabase_client._client.table("biz_agent_config")\
                .select("id, agent_name, api_base_url")\
                .eq("id", agent_id)\
                .eq("status", 1)\
                .limit(1)\
                .execute()

            agent_config = response.data[0] if response.data else None

            if not agent_config:
                logger.warning(f"未找到Agent配置: agent_id={agent_id}")
                return await self._get_fallback_config("api_base_url")
            
            api_base_url = agent_config.get("api_base_url")
            agent_name = agent_config.get("agent_name", f"Agent{agent_id}")
            
            if not api_base_url:
                logger.info(f"🔧 Agent {agent_name} 未配置api_base_url，使用降级配置")
                return await self._get_fallback_config("api_base_url")
            
            logger.debug(f"Agent {agent_name} 配置的api_base_url: {api_base_url}")
            return api_base_url.strip()
            
        except Exception as e:
            logger.error(f"API Base URL加载失败: {str(e)}")
            return await self._get_fallback_config("api_base_url")

    async def _get_fallback_config(self, field_name: str) -> Any:
        """
        获取降级配置值
        
        降级策略：
        1. 使用 Agent ID = 1 的配置作为默认值
        2. 如果 Agent 1 也没有配置，则使用硬编码默认值
        
        Args:
            field_name: 配置字段名 (model_provider, model_name, api_base_url 等)
            
        Returns:
            Any: 降级配置值
        """
        try:
            supabase_client = await get_supabase_client()
            
            # 查询 Agent 1 的配置
            response = await supabase_client._client.table("biz_agent_config")\
                .select(field_name)\
                .eq("id", 1)\
                .eq("status", 1)\
                .limit(1)\
                .execute()

            fallback_config = response.data[0] if response.data else None

            if fallback_config and fallback_config.get(field_name):
                fallback_value = fallback_config[field_name]
                logger.info(f"🔄 使用 Agent 1 的 {field_name} 作为降级值: {fallback_value}")
                return fallback_value
            
            # Agent 1 也没有配置，使用硬编码默认值
            defaults = {
                "model_provider": "openai",
                "model_name": "gpt-4.1", 
                "api_base_url": "http://43.130.31.174:8003/v1"
            }
            
            default_value = defaults.get(field_name)
            logger.warning(f"⚠️ Agent 1 的 {field_name} 也未配置，使用硬编码默认值: {default_value}")
            return default_value
            
        except Exception as e:
            logger.error(f"获取降级配置失败: {str(e)}")
            
            # 最终降级到硬编码值
            defaults = {
                "model_provider": "openai",
                "model_name": "gpt-4.1",
                "api_base_url": "http://43.130.31.174:8003/v1"
            }
            return defaults.get(field_name)

    async def _get_fallback_api_key(self) -> str:
        """
        获取降级 API Key
        
        降级策略：
        1. 使用 Agent ID = 1 的 API Key
        2. 如果 Agent 1 也没有配置，使用配置文件
        3. 最终降级到 fallback-key
        """
        try:
            key_manager = await get_key_manager()
            
            # 尝试获取 Agent 1 的 API Key
            fallback_api_key = await key_manager.get_best_api_key(1)
            
            if fallback_api_key:
                logger.info(f"🔄 使用 Agent 1 的 API Key 作为降级值")
                return fallback_api_key
            
            # Agent 1 也没有配置，使用配置文件
            if self.settings.openai.api_key:
                logger.warning(f"⚠️ Agent 1 的 API Key 也未配置，使用配置文件")
                return self.settings.openai.api_key
            
            # 最终降级
            logger.error("所有 API Key 源都不可用，使用 fallback-key")
            return "fallback-key"
            
        except Exception as e:
            logger.error(f"获取降级 API Key 失败: {str(e)}")
            return self.settings.openai.api_key or "fallback-key"

    async def _get_fallback_system_prompt(self) -> str:
        """
        获取降级 System Prompt
        
        降级策略：
        1. 使用 Agent ID = 1 的 System Prompt
        2. 如果 Agent 1 也没有配置，使用硬编码默认值
        """
        try:
            # 尝试获取 Agent 1 的 System Prompt
            fallback_prompt = await self._load_system_prompt_for_agent(1)
            
            if fallback_prompt and fallback_prompt != self._get_default_system_prompt():
                logger.info(f"🔄 使用 Agent 1 的 System Prompt 作为降级值")
                return fallback_prompt
            
            # Agent 1 也没有配置，使用硬编码默认值
            logger.warning(f"⚠️ Agent 1 的 System Prompt 也未配置，使用硬编码默认值")
            return self._get_default_system_prompt()
            
        except Exception as e:
            logger.error(f"获取降级 System Prompt 失败: {str(e)}")
            return self._get_default_system_prompt()

    async def _load_system_prompt_for_agent(self, agent_id: int) -> str:
        """
        为指定 Agent 加载 System Prompt（内部方法，避免递归）
        """
        try:
            supabase_client = await get_supabase_client()
            
            # 步骤1: 验证agent配置
            response = await supabase_client._client.table("biz_agent_config")\
                .select("id, agent_name")\
                .eq("id", agent_id)\
                .eq("status", 1)\
                .limit(1)\
                .execute()

            agent_config = response.data[0] if response.data else None

            if not agent_config:
                return None
            
            # 步骤2: 查询当前生效的版本号
            response = await supabase_client._client.table("biz_agent_prompt_env")\
                .select("active_version, env_code")\
                .eq("agent_id", agent_id)\
                .eq("env_code", "prod")\
                .not_.is_("active_version", "null")\
                .order("switch_time", desc=True)\
                .limit(1)\
                .execute()

            prompt_env = response.data[0] if response.data else None

            # 如果prod环境没有配置，尝试其他环境
            if not prompt_env:
                response = await supabase_client._client.table("biz_agent_prompt_env")\
                    .select("active_version, env_code")\
                    .eq("agent_id", agent_id)\
                    .not_.is_("active_version", "null")\
                    .order("switch_time", desc=True)\
                    .limit(1)\
                    .execute()

                prompt_env = response.data[0] if response.data else None

            if not prompt_env:
                # 尝试获取最新版本
                response = await supabase_client._client.table("biz_agent_prompt")\
                    .select("version, content")\
                    .eq("agent_id", agent_id)\
                    .eq("status", 1)\
                    .order("id", desc=True)\
                    .limit(1)\
                    .execute()

                latest_prompt = response.data[0] if response.data else None

                if latest_prompt:
                    return latest_prompt["content"]
                else:
                    return None
            
            prompt_version = prompt_env["active_version"]
            
            # 步骤3: 根据agent_id和版本号获取prompt内容
            response = await supabase_client._client.table("biz_agent_prompt")\
                .select("content, title")\
                .eq("agent_id", agent_id)\
                .eq("version", prompt_version)\
                .eq("status", 1)\
                .limit(1)\
                .execute()

            prompt_data = response.data[0] if response.data else None

            if prompt_data:
                return prompt_data["content"]
            else:
                return None
                
        except Exception as e:
            logger.error(f"Agent {agent_id} System Prompt加载失败: {str(e)}")
            return None