"""
客户Profile存储模块 - Serverless版本
负责将对话结果存储到PostgreSQL数据库
不再依赖Redis存储
"""

import json
from typing import Dict, Any
from datetime import datetime

from utils.logger import get_logger
from utils.status_codes import ChatStatus, create_status_info
from storage.supabase_client import get_supabase_client
from config.settings import get_settings

logger = get_logger(__name__)

class StoreProfile:
    """客户Profile存储处理器 - Serverless版本"""

    def __init__(self):
        self.settings = get_settings()

    async def process(self, completion_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        处理对话记录存储 - Serverless版本

        Args:
            completion_data: 包含对话处理结果的字典

        Returns:
            Dict[str, Any]: 包含存储结果的字典
        """
        uid = completion_data.get("uid")
        sid = completion_data.get("sid")

        logger.debug(f"开始存储对话记录到数据库: {uid}:{sid}")

        # 更新状态
        status_info = create_status_info(
            ChatStatus.STORING_PROFILE,
            message=f"正在保存客户 {uid} 与销售 {sid} 的对话记录",
            progress=0.9
        )

        try:
            # Serverless版本：只存储到数据库，不再使用Redis
            await self._store_conversation_to_database(completion_data)

            # 构建最终结果
            final_result = {
                **completion_data,
                "storage_timestamp": datetime.now(),
                "status": create_status_info(
                    ChatStatus.COMPLETED,
                    message="对话记录保存完成",
                    progress=1.0
                )
            }

            logger.debug(f"对话记录存储完成: {uid}:{sid}")

            return final_result

        except Exception as e:
            logger.error(f"对话记录存储失败 {uid}:{sid}: {str(e)}")

            # 创建错误结果
            error_result = {
                **completion_data,
                "storage_timestamp": datetime.now(),
                "storage_error": str(e),
                "status": create_status_info(
                    ChatStatus.ERROR,
                    message=f"对话存储失败: {str(e)}",
                    error_details=str(e)
                )
            }

            return error_result

    async def _store_conversation_to_database(self, completion_data: Dict[str, Any]):
        """存储对话记录到数据库biz_agent_conversation表 - Serverless版本"""
        try:
            uid = completion_data.get("uid")
            sid = completion_data.get("sid")
            user_message = completion_data.get("message", "")
            agent_message = completion_data.get("response_content", "")
            usage_info = completion_data.get("usage_info")  # 完整的usage对象
            processing_time = completion_data.get("flow_duration", 0)  # 处理时长（秒）
            thinking_process = completion_data.get("thinking_process", [])  # 思考过程

            # 获取Agent ID（从请求数据中获取）
            agent_id = completion_data.get("agent_id")

            if not agent_id:
                logger.warning("未提供agent_id，跳过数据库存储")
                return

            supabase_client = await get_supabase_client()

            # 验证agent_id是否有效（使用Supabase方法）
            agent_config = await supabase_client.get_agent_by_id(agent_id)

            if not agent_config:
                logger.warning(f"未找到Agent配置: agent_id={agent_id}，跳过数据库存储")
                return

            # 获取使用的prompt版本
            prompt_version = None
            prompt_env = await supabase_client.get_agent_prompt_by_env(agent_id, "prod")

            if prompt_env:
                prompt_version = prompt_env.get("version", "1.0")
            else:
                # 如果没有环境配置，使用默认版本
                prompt_version = "1.0"

            # 构建存储数据
            tokens_used_json = None
            if usage_info:
                try:
                    tokens_used_json = json.dumps(usage_info)
                except Exception as e:
                    logger.error(f"usage_info序列化失败: {e}")
                    tokens_used_json = None
            else:
                logger.debug("usage_info为空或None")

            # 序列化思考过程
            thinking_process_json = None
            if thinking_process:
                try:
                    thinking_process_json = json.dumps(thinking_process, ensure_ascii=False)
                except Exception as e:
                    logger.error(f"thinking_process序列化失败: {e}")
                    thinking_process_json = None

            processing_time_ms = int(processing_time * 1000) if processing_time else 0

            conversation_data = {
                "agent_id": agent_id,
                "uid": uid,
                "sid": sid,
                "user_message": user_message,
                "agent_message": agent_message,
                "thinking_process": thinking_process_json,  # 存储思考过程
                "tokens_used": tokens_used_json,  # 直接存储完整的usage对象
                "prompt_version": prompt_version,
                "processing_time": processing_time_ms,  # 转换为毫秒
                "created_time": datetime.now().isoformat()  # 转换为ISO格式字符串
            }

            # 插入数据库
            conversation_id = await supabase_client.insert("biz_agent_conversation", conversation_data)

            logger.debug(f"对话记录存储到数据库成功: {uid}:{sid}, ID: {conversation_id}")

            # 将conversation_id添加到completion_data中供后续使用
            completion_data["conversation_id"] = conversation_id

        except Exception as e:
            logger.error(f"对话记录数据库存储失败: {str(e)}")
            # 抛出异常，让上层处理
            raise
