"""
聊天处理模块 - Serverless版本
负责AI对话生成和流式内容处理（无Redis中转存储）
直接yield chunks供上层SSE推送使用
"""

import asyncio
import json
import uuid
import time
from typing import Dict, Any, Optional, AsyncGenerator, List
from datetime import datetime

from utils.logger import get_logger
from utils.status_codes import ChatStatus, create_status_info
from models.api_models import CustomerProfile, CustomerMemory
from config.settings import get_settings
from core.client_cache import CachedClientFactory

logger = get_logger(__name__)

class ChatProcessor:
    """聊天处理核心"""
    
    def __init__(self):
        self.settings = get_settings()
        self.cached_client_factory = CachedClientFactory()
        
    async def process_stream(self, enhanced_data: Dict[str, Any]) -> AsyncGenerator[Dict[str, Any], None]:
        """
        流式处理AI对话生成 - Serverless直推模式

        Args:
            enhanced_data: 包含Profile数据的增强请求字典

        Yields:
            Dict[str, Any]: 流式chunk数据
        """
        uid = enhanced_data.get("uid")
        sid = enhanced_data.get("sid")
        message = enhanced_data.get("message")
        session_id = enhanced_data.get("session_id") or str(uuid.uuid4())

        logger.info(f"开始流式处理客户对话: {uid}:{sid}")
        start_time = datetime.now()

        try:
            # 构建对话上下文
            context = await self._build_context(enhanced_data)

            # 直接流式生成并yield - 无Redis中转
            async for chunk_data in self._generate_stream_response(context, enhanced_data):
                # 直接yield chunk，由main.py通过SSE推送
                yield chunk_data

            # 流式结束后yield完成信息
            end_time = datetime.now()
            processing_duration = (end_time - start_time).total_seconds()

            yield {
                "type": "stream_complete",
                "session_id": session_id,
                "flow_duration": processing_duration,
                "timestamp": end_time.isoformat()
            }

            logger.info(f"客户对话流式处理完成: {uid}:{sid}, 耗时: {processing_duration:.2f}s")

        except Exception as e:
            logger.error(f"客户对话流式处理失败 {uid}:{sid}: {str(e)}")
            yield {
                "type": "error",
                "error": str(e),
                "session_id": session_id
            }
    
    async def _build_context(self, enhanced_data: Dict[str, Any]) -> str:
        """构建对话上下文"""
        try:
            memory: CustomerMemory = enhanced_data.get("customer_memory") 
            message = enhanced_data.get("message")
            
            # 使用从load_profile阶段加载的system prompt
            system_prompt = enhanced_data.get("system_prompt") or self._get_default_system_prompt()
            logger.debug(f"使用System Prompt，长度: {len(system_prompt)} 字符")
            
            # 构建对话历史（从数据库获取）
            chat_history = enhanced_data.get("chat_history", [])
            conversation_history = self._build_conversation_history(chat_history)
            
            # 获取当前时间
            current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            
            # 获取uid和sid
            uid = enhanced_data.get("uid")
            sid = enhanced_data.get("sid")
            
            # 组合完整上下文，只拼接真正的变量
            context_parts = [
                f"系统提示词:\n{system_prompt}",
                f"当前时间: {current_time}",
                f"uid: {uid}",
                f"sid: {sid}",
                f"对话历史:\n{conversation_history}" if conversation_history else "",
                f"用户输入:\n{message}"
            ]
            
            context = "\n\n".join(part for part in context_parts if part)
            
            logger.debug(f"构建上下文完成，长度: {len(context)} 字符")
            return context
            
        except Exception as e:
            logger.warning(f"上下文构建失败，使用简单模式: {str(e)}")
            return f"用户消息: {enhanced_data.get('message', '')}"
    
    def _get_default_system_prompt(self) -> str:
        """获取默认系统提示词"""
        # TODO: 后续会从数据库获取，目前使用固定的默认提示词
        return """你是一个专业的AI助手，能够为用户提供优质的服务和支持。请用中文回复，保持友好和专业的态度。"""
    
    def _build_conversation_history(self, chat_history: List[Dict[str, Any]]) -> str:
        """构建对话历史"""
        if not chat_history:
            return ""
        
        history_parts = []
        
        # 处理历史对话记录
        for chat in chat_history:
            role = chat.get("role", "unknown")
            content = chat.get("content", "")
            
            if role == "customer":
                history_parts.append(f"客户: {content}")
            elif role == "saler":
                history_parts.append(f"销售: {content}")
            elif role == "assistant":
                history_parts.append(f"AI助手: {content}")
            else:
                history_parts.append(f"{role}: {content}")
        
        logger.debug(f"构建对话历史完成，包含{len(chat_history)}条记录")
        return "\n".join(history_parts)
    
    
    async def _generate_stream_response(self, context: str, enhanced_data: Dict[str, Any]) -> AsyncGenerator[Dict[str, Any], None]:
        """生成流式响应（根据model_provider动态选择客户端）"""
        client = None
        try:
            # 从enhanced_data获取所有配置（都来自数据库）
            model_provider = enhanced_data.get("model_provider", "openai")
            api_key = enhanced_data.get("api_key")
            model = enhanced_data.get("model_name")
            base_url = enhanced_data.get("api_base_url")
            mcp_urls = enhanced_data.get("mcp_urls", [])
            
            logger.debug(f"准备创建{model_provider}客户端: {model}, base_url: {base_url}")
            
            # 验证关键配置
            if not api_key:
                logger.error("API Key 为空")
            elif api_key == "fallback-key":
                logger.error("使用了降级的 fallback-key")
            if not model:
                logger.error("Model 为空")
            if not model_provider:
                logger.error("Model Provider 为空")
            
            # 使用带缓存的ClientFactory创建客户端
            logger.debug(f"获取或创建{model_provider}客户端实例")
            t_client_get = time.time()
            
            client = await self.cached_client_factory.create_client(
                provider=model_provider,
                api_key=api_key,
                model=model,
                base_url=base_url,
                mcp_urls=mcp_urls,
                # 缓存参数
                uid=enhanced_data.get("uid"),
                sid=enhanced_data.get("sid"), 
                agent_id=enhanced_data.get("agent_id"),
                use_cache=True
            )
            
            logger.info(f"客户端获取耗时: {time.time() - t_client_get:.3f}s")
            
            # 获取图片URLs和PDF URLs
            image_urls = enhanced_data.get("image_urls", [])
            pdf_urls = enhanced_data.get("pdf_urls", [])

            # 调用流式对话 - 纯透传模式
            chunk_count = 0
            t_stream_start = time.time()
            logger.debug(f"开始流式调用 {model_provider}")
            if image_urls:
                logger.debug(f"包含{len(image_urls)}张图片")
            if pdf_urls:
                logger.debug(f"包含{len(pdf_urls)}个PDF文件")

            async for chunk in client.stream_chat(context, image_urls=image_urls, pdf_urls=pdf_urls):
                chunk_count += 1
                # 直接yield原始chunk，不做任何修改
                yield chunk
            
            logger.info(f"流式调用完成，共{chunk_count}个chunks，耗时: {time.time() - t_stream_start:.3f}s")
            
            # 流式结束后，主动获取思考过程
            if hasattr(client, 'get_thinking_process'):
                thinking_process = client.get_thinking_process()
                if thinking_process:
                    yield {
                        "type": "thinking_process", 
                        "thinking_process": thinking_process
                    }
                    logger.debug(f"输出思考过程: {len(thinking_process)} 条")
            
            # 获取最终的usage信息
            if hasattr(client, 'usage'):
                usage_obj = client.usage
                if usage_obj:
                    try:
                        # Usage 是 dataclass，使用 asdict 转换
                        from dataclasses import asdict
                        usage_info = asdict(usage_obj)
                        if usage_info and usage_info.get('total_tokens', 0) > 0:
                            yield {
                                "type": "usage",
                                "usage": usage_info
                            }
                            logger.debug(f"输出usage信息: {usage_info}")
                    except Exception as e:
                        logger.warning(f"无法序列化usage对象: {e}")
                        # 降级处理：手动提取字段
                        try:
                            usage_info = {
                                'input_tokens': getattr(usage_obj, 'input_tokens', 0),
                                'output_tokens': getattr(usage_obj, 'output_tokens', 0),
                                'total_tokens': getattr(usage_obj, 'total_tokens', 0),
                                'input_cost': getattr(usage_obj, 'input_cost', 0.0),
                                'output_cost': getattr(usage_obj, 'output_cost', 0.0),
                                'total_cost': getattr(usage_obj, 'total_cost', 0.0)
                            }
                            if usage_info.get('total_tokens', 0) > 0:
                                yield {
                                    "type": "usage",
                                    "usage": usage_info
                                }
                                logger.debug(f"降级输出usage信息: {usage_info}")
                        except Exception as e2:
                            logger.error(f"完全无法获取usage信息: {e2}")
            
            # 注意：usage和thinking_process信息现在通过主动获取的方式输出
            
        except NotImplementedError as e:
            # NotImplementedError 应该向上抛出，不应该被捕获
            logger.error(f"功能不支持: {str(e)}")
            raise
        except Exception as e:
            logger.error(f"流式生成失败: {str(e)}")
            logger.debug(f"错误类型: {type(e).__name__}")
            import traceback
            logger.debug(f"错误堆栈: {traceback.format_exc()}")
            yield {"type": "error", "error": str(e)}
            
        finally:
            # 使用缓存时，客户端由缓存管理器管理生命周期
            # 不需要手动关闭，缓存会根据TTL和LRU策略自动管理
            logger.debug("流式生成完成，客户端返回缓存池管理")

    async def process(self, enhanced_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        非流式处理AI对话生成（直接调用非流式API）

        Args:
            enhanced_data: 包含Profile数据的增强请求字典

        Returns:
            Dict[str, Any]: 包含AI响应的结果字典
        """
        uid = enhanced_data.get("uid")
        sid = enhanced_data.get("sid")

        logger.info(f"开始非流式处理客户对话: {uid}:{sid}")

        try:
            # 记录开始时间
            start_time = datetime.now()

            # 构建对话上下文
            context = await self._build_context(enhanced_data)

            # 执行非流式对话
            response_content = ""
            usage_info = None

            # 调用非流式对话方法
            response_content, usage_info = await self._generate_chat_response(context, enhanced_data)

            # 计算处理时间
            end_time = datetime.now()
            processing_duration = (end_time - start_time).total_seconds()

            # 构建结果
            result = {
                **enhanced_data,
                "response_content": response_content,  # 使用 response_content 字段名以保持一致性
                "ai_response": response_content,  # 保留 ai_response 作为别名
                "usage_info": usage_info,
                "tokens_used": usage_info.get("total_tokens", 0) if usage_info else 0,
                "flow_duration": processing_duration,
                "processing_timestamp": end_time,
                "status": create_status_info(
                    ChatStatus.COMPLETED,
                    message="AI响应生成完成",
                    progress=1.0
                )
            }

            logger.info(f"客户对话非流式处理完成: {uid}:{sid}, tokens: {usage_info.get('total_tokens', 0) if usage_info else 0}, 耗时: {processing_duration:.2f}s")
            return result

        except Exception as e:
            logger.error(f"非流式对话处理失败: {uid}:{sid} - {str(e)}")

            return {
                **enhanced_data,
                "ai_response": "",
                "processing_error": str(e),
                "processing_timestamp": datetime.now(),
                "status": create_status_info(
                    ChatStatus.ERROR,
                    message=f"AI对话处理失败: {str(e)}",
                    error_details=str(e)
                )
            }

    async def _generate_chat_response(self, context: str, enhanced_data: Dict[str, Any]) -> tuple[str, Optional[Dict[str, Any]]]:
        """生成非流式对话响应"""
        client = None
        try:
            # 从enhanced_data获取所有配置（都来自数据库）
            model_provider = enhanced_data.get("model_provider", "openai")
            api_key = enhanced_data.get("api_key")
            model = enhanced_data.get("model_name")
            base_url = enhanced_data.get("api_base_url")
            mcp_urls = enhanced_data.get("mcp_urls", [])

            logger.debug(f"准备创建非流式对话客户端: {model_provider}, model: {model}")

            # 使用带缓存的ClientFactory创建客户端
            client = await self.cached_client_factory.create_client(
                provider=model_provider,
                api_key=api_key,
                model=model,
                base_url=base_url,
                mcp_urls=mcp_urls,
                uid=enhanced_data.get("uid"),
                sid=enhanced_data.get("sid"),
                agent_id=enhanced_data.get("agent_id")
            )

            logger.debug("非流式对话客户端获取完成")

            # 获取图片URLs和PDF URLs
            image_urls = enhanced_data.get("image_urls", [])
            pdf_urls = enhanced_data.get("pdf_urls", [])

            # 调用非流式API（不传response_format）
            logger.debug("开始非流式对话API调用")
            if image_urls:
                logger.debug(f"包含{len(image_urls)}张图片")
            if pdf_urls:
                logger.debug(f"包含{len(pdf_urls)}个PDF文件")

            response_data = await client.chat(context, image_urls=image_urls, pdf_urls=pdf_urls)

            # 从response_data中提取内容和usage信息
            message = response_data.get("choices", [{}])[0].get("message", {})
            response_content = message.get("content", "")
            usage_info = response_data.get("usage", {})

            logger.debug(f"非流式对话完成，响应长度: {len(response_content)} 字符")

            return response_content, usage_info

        except Exception as e:
            logger.error(f"非流式对话响应生成失败: {str(e)}")
            raise

        finally:
            # 客户端由缓存管理器管理，不需要手动关闭
            logger.debug("非流式对话完成，客户端返回缓存池管理")

    async def process_parse(self, enhanced_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        处理非流式解析
        
        Args:
            enhanced_data: 包含Profile数据的增强请求字典
            
        Returns:
            Dict[str, Any]: 包含处理结果的字典
        """
        uid = enhanced_data.get("uid")
        sid = enhanced_data.get("sid") 
        message = enhanced_data.get("message")
        response_format = enhanced_data.get("response_format")
        
        logger.info(f"开始解析处理: {uid}:{sid}")
        
        try:
            # 记录开始时间
            start_time = datetime.now()
            
            # 构建对话上下文
            context = await self._build_context(enhanced_data)
            
            # 执行非流式解析
            response_content = ""
            usage_info = None
            
            # 调用非流式解析方法
            response_content, usage_info = await self._generate_parse_response(context, enhanced_data)
            
            # 计算处理时间
            end_time = datetime.now()
            processing_duration = (end_time - start_time).total_seconds()
            
            # 构建解析结果
            completion_data = {
                **enhanced_data,
                "response_content": response_content,
                "usage_info": usage_info,
                "tokens_used": usage_info.get("total_tokens", 0) if usage_info else 0,
                "flow_duration": processing_duration,
                "processing_timestamp": end_time,
                "status": create_status_info(
                    ChatStatus.COMPLETED,
                    message="解析处理完成",
                    progress=1.0
                )
            }
            
            logger.info(f"解析处理完成: {uid}:{sid}, tokens: {usage_info.get('total_tokens', 0) if usage_info else 0}, 耗时: {processing_duration:.2f}s")
            
            return completion_data
            
        except Exception as e:
            logger.error(f"解析处理失败 {uid}:{sid}: {str(e)}")
            
            # 创建错误响应
            error_data = {
                **enhanced_data,
                "response_content": f"解析请求时出现问题: {str(e)}",
                "usage_info": None,
                "tokens_used": 0,
                "flow_duration": 0,
                "processing_error": str(e),
                "processing_timestamp": datetime.now(),
                "status": create_status_info(
                    ChatStatus.ERROR,
                    message=f"解析处理失败: {str(e)}",
                    error_details=str(e)
                )
            }
            
            return error_data
    
    async def _generate_parse_response(self, context: str, enhanced_data: Dict[str, Any]) -> tuple[str, Optional[Dict[str, Any]]]:
        """生成非流式解析响应"""
        client = None
        try:
            # 从enhanced_data获取所有配置（都来自数据库）
            model_provider = enhanced_data.get("model_provider", "openai")
            api_key = enhanced_data.get("api_key")
            model = enhanced_data.get("model_name")
            base_url = enhanced_data.get("api_base_url")
            response_format = enhanced_data.get("response_format")
            
            logger.debug(f"准备创建解析客户端: {model_provider}, model: {model}")
            logger.debug(f"Response Format: {response_format}")
            
            # 使用带缓存的ClientFactory创建解析客户端
            logger.debug(f"获取或创建{model_provider}解析客户端实例")
            
            client = await self.cached_client_factory.create_client(
                provider=model_provider,
                api_key=api_key,
                model=model,
                base_url=base_url,
                mcp_urls=[],  # 解析模式不需要MCP
                # 缓存参数（解析模式使用特殊标识）
                uid=enhanced_data.get("uid"),
                sid=enhanced_data.get("sid"),
                agent_id=f"{enhanced_data.get('agent_id')}_parse",
                use_cache=True
            )
            
            logger.debug("解析客户端获取完成")

            # 获取图片URLs和PDF URLs
            image_urls = enhanced_data.get("image_urls", [])
            pdf_urls = enhanced_data.get("pdf_urls", [])

            # 调用非流式API，传入response_format
            logger.debug("开始非流式解析API调用")
            if image_urls:
                logger.debug(f"包含{len(image_urls)}张图片")
            if pdf_urls:
                logger.debug(f"包含{len(pdf_urls)}个PDF文件")
            response_data = await client.chat(context, image_urls=image_urls, pdf_urls=pdf_urls, response_format=response_format)
            
            # 从response_data中提取内容和usage信息
            message = response_data.get("choices", [{}])[0].get("message", {})
            response_content = message.get("content", "")
            usage_info = response_data.get("usage", {})
            
            logger.debug(f"解析完成，响应长度: {len(response_content)} 字符")
            
            return response_content, usage_info
            
        except Exception as e:
            logger.error(f"解析响应生成失败: {str(e)}")
            raise
            
        finally:
            # 解析客户端由缓存管理器管理，不需要手动关闭
            logger.debug("解析完成，客户端返回缓存池管理") 