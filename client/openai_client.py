"""OpenAI API 客户端"""
import json
from dataclasses import dataclass
from openai import AsyncOpenAI
from typing import Dict, Any, AsyncIterator, List, Optional
from datetime import datetime
from .base_client import BaseLLMClient, Tool, Usage, ModelPrices, ClientCapabilities
from .utils.retry import async_retry, stream_async_retry
from utils.logger import get_logger

logger = get_logger(__name__)

@dataclass
class ToolResult:
    """工具调用结果
    
    Args:
        tool_name: 工具名称
        tool_result: 工具调用结果
    """
    tool_name: str
    tool_result: Any

class OpenAIClient(BaseLLMClient):
    """OpenAI API 客户端"""
    
    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4.1",
        **kwargs
    ):
        # 将 LLM 相关参数从 kwargs 中分离出来
        mcp_kwargs = {}
        if 'mcp_urls' in kwargs:
            mcp_kwargs['mcp_urls'] = kwargs.pop('mcp_urls')
        if 'enable_timeout_retry' in kwargs:
            mcp_kwargs['enable_timeout_retry'] = kwargs.pop('enable_timeout_retry')
            
        super().__init__(api_key, **mcp_kwargs)
        # 初始化 OpenAI 客户端
        self.model = model
        self.client = AsyncOpenAI(
            api_key=api_key,
            **kwargs  # 直接透传其他参数给 SDK
        )

        # 声明 OpenAI 支持的能力
        self.capabilities = {
            ClientCapabilities.SUPPORTS_PDF,
            ClientCapabilities.SUPPORTS_RESPONSES_API,
        }

        # 对话状态
        self.current_conversation = ""
        self.tool_results: List[ToolResult] = []

        # 思考过程记录
        self.thinking_process: List[Dict[str, Any]] = []

        # 初始化 usage 统计
        self.usage = Usage(
            input_price=ModelPrices.GPT41_INPUT_PRICE,
            output_price=ModelPrices.GPT41_OUTPUT_PRICE
        )

    def _convert_mcp_tools_to_openai_format(self, tools: List[Tool]) -> List[Dict[str, Any]]:
        """将 MCP 工具格式转换为 OpenAI 格式
        
        Args:
            tools: MCP 工具列表
            
        Returns:
            OpenAI 格式的工具列表
        """
        openai_tools = []
        for tool in tools:
            # 深拷贝输入schema以避免修改原始数据
            import copy
            cleaned_schema = copy.deepcopy(tool.input_schema)
            
            # 处理参数中的anyOf类型定义
            if 'properties' in cleaned_schema:
                for param_name, param_def in cleaned_schema['properties'].items():
                    if 'anyOf' in param_def:
                        # 提取非null的类型定义
                        non_null_types = [t for t in param_def['anyOf'] if t.get('type') != 'null']
                        if non_null_types:
                            # 使用第一个非null类型，移除anyOf包装
                            new_param_def = non_null_types[0].copy()
                            # 保留其他属性（如title, default等）
                            for key, value in param_def.items():
                                if key not in ['anyOf'] and key not in new_param_def:
                                    new_param_def[key] = value
                            cleaned_schema['properties'][param_name] = new_param_def
            
            openai_tool = {
                "type": "function",
                "name": tool.name,
                "description": tool.description,
                "parameters": cleaned_schema
            }
            openai_tools.append(openai_tool)
        return openai_tools

    def _convert_mcp_tools_to_chat_format(self, tools: List[Tool]) -> List[Dict[str, Any]]:
        """将 MCP 工具格式转换为 Chat Completions API 格式
        
        Args:
            tools: MCP 工具列表
            
        Returns:
            Chat Completions API 格式的工具列表
        """
        chat_tools = []
        for tool in tools:
            chat_tool = {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.input_schema
                }
            }
            chat_tools.append(chat_tool)
        return chat_tools

    async def _process_chat_tool_call(self, tool_call: Dict[str, Any]) -> Optional[ToolResult]:
        """处理非流式对话中的工具调用
        
        Args:
            tool_call: 工具调用信息，格式为 chat completions API 的格式
            
        Returns:
            工具调用结果
        """
        tool_name = tool_call["function"]["name"]
        
        # 只处理 MCP 工具
        if not self.get_tool_by_name(tool_name):
            print(f"DEBUG: 跳过非 MCP 工具: {tool_name}")  # 调试信息
            return None
            
        tool_input = json.loads(tool_call["function"]["arguments"])
        return await self._call_tool(tool_name, tool_input)
    
    async def _process_stream_tool_call(self, output: Dict[str, Any]) -> Optional[ToolResult]:
        """处理流式响应中的工具调用
        
        Args:
            output: 工具调用信息，格式为 response API 的格式
            
        Returns:
            工具调用结果
        """
        if output.get("type") != "function_call" or output.get("status") != "completed":
            return None
            
        tool_name = output.get("name")
        # 只处理 MCP 工具
        if not self.get_tool_by_name(tool_name):
            print(f"DEBUG: 跳过非 MCP 工具: {tool_name}")  # 调试信息
            return None
            
        tool_input = json.loads(output.get("arguments", "{}"))
        return await self._call_tool(tool_name, tool_input)
    
    async def _call_tool(self, tool_name: str, tool_input: Dict[str, Any]) -> Optional[ToolResult]:
        """执行工具调用
        
        Args:
            tool_name: 工具名称
            tool_input: 工具输入参数
            
        Returns:
            工具调用结果
        """
        try:
            print(f"DEBUG: 开始调用工具 {tool_name}，参数: {tool_input}")
            
            # 记录工具调用到思考过程
            thinking_entry = {
                "type": "tool_call",
                "tool_name": tool_name,
                "tool_input": tool_input,
                "thinking_step": getattr(self, '_current_thinking_step', 0),  # 添加thinking step信息
                "timestamp": datetime.now().isoformat()
            }
            
            result = await self.call_mcp_tool(
                tool_name=tool_name,
                params=tool_input
            )
            print(f"DEBUG: 工具 {tool_name} 调用成功，结果: {result}")
            
            # 序列化工具结果以确保可以JSON序列化
            serializable_result = self._make_serializable(result)
            
            # 更新思考过程条目，添加结果
            thinking_entry["tool_result"] = serializable_result
            thinking_entry["status"] = "success"
            self.thinking_process.append(thinking_entry)
            
            # 保存工具调用结果
            tool_result = ToolResult(tool_name, result)
            self.tool_results.append(tool_result)
            return tool_result
            
        except Exception as e:
            print(f"ERROR: 工具调用最终失败 (所有重试都用完)")
            print(f"  工具名称: {tool_name}")
            print(f"  输入参数: {tool_input}")
            print(f"  最终异常: {type(e).__name__}: {str(e)}")
            
            # 记录失败的工具调用到思考过程
            thinking_entry = {
                "type": "tool_call",
                "tool_name": tool_name,
                "tool_input": tool_input,
                "tool_result": None,
                "error": str(e),
                "status": "failed",
                "thinking_step": getattr(self, '_current_thinking_step', 0),  # 添加thinking step信息
                "timestamp": datetime.now().isoformat()
            }
            self.thinking_process.append(thinking_entry)
            
            return None

    def _format_assistant_content(self, content: List[Dict[str, Any]]) -> str:
        """格式化助手的回复内容
        
        Args:
            content: 助手的回复内容列表
            
        Returns:
            格式化后的内容
        """
        formatted_content = ""
        for item in content:
            if item["role"] == "assistant":
                if item.get("content"):
                    formatted_content += item["content"]
                elif item.get("tool_calls"):
                    # OpenAI 的工具调用不会返回对话内容
                    pass
        return formatted_content

    def get_thinking_process(self) -> List[Dict[str, Any]]:
        """获取当前对话的思考过程
        
        Returns:
            包含所有工具调用记录的列表
        """
        return self.thinking_process.copy()
    
    def clear_thinking_process(self):
        """清空思考过程记录"""
        self.thinking_process.clear()
    
    def reset_conversation(self):
        """重置对话状态，准备下一次对话"""
        self.current_conversation = ""
        self.tool_results.clear()
        self.thinking_process.clear()
        self.usage.reset()
        print("DEBUG: OpenAI客户端对话状态已重置")
        
    def get_thinking_stats(self) -> Dict[str, Any]:
        """获取思考过程统计信息
        
        Returns:
            思考过程的统计信息
        """
        total_tools = len(self.thinking_process)
        successful_tools = len([t for t in self.thinking_process if t.get("status") == "success"])
        failed_tools = len([t for t in self.thinking_process if t.get("status") == "failed"])
        
        # 获取使用的thinking step数
        steps_used = set()
        for entry in self.thinking_process:
            if "thinking_step" in entry:
                steps_used.add(entry["thinking_step"])
        
        return {
            "total_tool_calls": total_tools,
            "successful_tool_calls": successful_tools,
            "failed_tool_calls": failed_tools,
            "thinking_steps_used": len(steps_used),
            "max_thinking_steps": 5,
            "reached_step_limit": len(steps_used) >= 5
        }
    
    def _make_serializable(self, obj) -> Any:
        """将对象转换为可JSON序列化的格式
        
        Args:
            obj: 需要序列化的对象
            
        Returns:
            可序列化的对象
        """
        try:
            # 如果是列表，递归处理每个元素
            if isinstance(obj, list):
                return [self._make_serializable(item) for item in obj]
            
            # 如果是字典，递归处理每个值
            elif isinstance(obj, dict):
                return {key: self._make_serializable(value) for key, value in obj.items()}
            
            # 如果是对象且有text属性（如TextContent），提取text
            elif hasattr(obj, 'text'):
                return obj.text
                
            # 如果是对象且有model_dump方法（Pydantic模型），使用model_dump
            elif hasattr(obj, 'model_dump'):
                return obj.model_dump()
                
            # 如果是对象且有__dict__属性，转换为字典
            elif hasattr(obj, '__dict__'):
                return {key: self._make_serializable(value) for key, value in obj.__dict__.items()}
                
            # 其他情况，尝试直接返回（基本类型如str, int, float, bool, None）
            else:
                # 测试是否可以JSON序列化
                import json
                json.dumps(obj)
                return obj
                
        except (TypeError, ValueError):
            # 如果无法序列化，返回字符串表示
            return str(obj)

    def _generate_json_format_prompt(self, schema: Dict[str, Any]) -> str:
        """根据JSON schema生成简洁的格式要求prompt
        
        Args:
            schema: JSON schema定义
            
        Returns:
            简洁的格式要求prompt文本
        """
        if not schema or (schema.get("type") != "json_schema" and schema.get("type") != 'json_object'):
            return ""
        
        json_schema = schema.get("json_schema", {})
        schema_def = json_schema.get("schema", {})
        
        try:
            # 只提取关键信息，生成简洁的提示
            if schema_def.get("type") == "object":
                properties = schema_def.get("properties", {})
                required = schema_def.get("required", [])
                
                if required:
                    # 如果有必需字段，只提及必需字段
                    required_str = ", ".join(required)
                    return f"\n\n请以JSON格式返回，必需包含字段：{required_str}"
                elif properties:
                    # 如果有属性定义，提及可用字段
                    prop_names = list(properties.keys())[:3]  # 最多显示3个
                    props_str = ", ".join(prop_names)
                    more_str = "等" if len(properties) > 3 else ""
                    return f"\n\n请以JSON格式返回，可用字段：{props_str}{more_str}"
            
            # 其他情况使用最简洁的提示
            return "\n\n请以json格式返回结果"
            
        except Exception as e:
            print(f"DEBUG: 生成JSON格式prompt时出错: {e}")
            # 回退到最简单的提示
            return "\n\n请以JSON格式返回结果"

    def _enhance_content_with_json_format(self, content: str, **kwargs) -> str:
        """增强content，如果有response_format则自动添加简洁的JSON格式要求
        
        Args:
            content: 原始content
            **kwargs: 可能包含response_format的参数
            
        Returns:
            增强后的content
        """
        response_format = kwargs.get("response_format")
        if not response_format:
            return content
        
        # 检查content中是否已经包含JSON相关的提示
        content_lower = content.lower()
        has_json_mention = any(keyword in content_lower for keyword in ["json", "格式", "结构"])
        # print(f"DEBUG: prompt: {content};response_format: {response_format}")
        # 生成简洁的格式要求
        format_prompt = self._generate_json_format_prompt(response_format)
        # print(f"DEBUG: 生成简洁的格式要求prompt: {content};response_format: {response_format}")
        if not has_json_mention and format_prompt:
            # 只有在用户没有提及JSON格式时才添加提示
            enhanced_content = content + format_prompt
            print(f"DEBUG: 自动增强prompt，添加了简洁的JSON格式要求")
            return enhanced_content
        else:
            # 如果用户已经提及了格式要求，不添加额外的提示，避免干扰
            print(f"DEBUG: 用户已提及格式要求或无需添加JSON提示，保持原prompt")
            return content

    @async_retry(timeout=60.0)
    async def chat(self, content: str, image_urls: Optional[List[str]] = None, pdf_urls: Optional[List[str]] = None, **kwargs) -> Dict[str, Any]:
        """对话 - 统一入口，内部智能路由

        Args:
            content: 当前轮次的对话内容
            image_urls: 图片URL列表，可选
            pdf_urls: PDF文件URL列表，可选

        Returns:
            对话响应
        """
        # 检查是否需要使用 Responses API
        needs_responses_api = (
            pdf_urls or  # 有PDF输入
            kwargs.get('audio_urls') or  # 有音频输入（预留）
            kwargs.get('force_responses_api', False)  # 强制使用
        )

        if needs_responses_api and self.has_capability(ClientCapabilities.SUPPORTS_RESPONSES_API):
            logger.debug("使用 Responses API（支持高级特性：PDF等）")
            return await self._chat_with_responses_api(content, image_urls, pdf_urls, **kwargs)
        else:
            logger.debug("使用 Chat Completions API（标准模式）")
            return await self._chat_with_completions_api(content, image_urls, **kwargs)

    async def _chat_with_completions_api(self, content: str, image_urls: Optional[List[str]] = None, **kwargs) -> Dict[str, Any]:
        """使用 Chat Completions API 的对话实现

        Args:
            content: 当前轮次的对话内容
            image_urls: 图片URL列表，可选

        Returns:
            对话响应
        """
        # print(f"DEBUG: chat开始处理用户输入: {content}")  # 调试信息
        
        # 🚀 自动增强prompt以支持结构化输出
        enhanced_content = self._enhance_content_with_json_format(content, **kwargs)
        if enhanced_content != content:
            print(f"DEBUG: prompt已自动增强以支持JSON格式输出")
        
        # 更新当前对话内容
        if self.current_conversation:
            self.current_conversation += f"\nUser: {enhanced_content}\n"
        else:
            self.current_conversation = f"User: {enhanced_content}\n"
        
        # print(f"DEBUG: 当前对话内容:\n{self.current_conversation[:100]}")  # 调试信息
        
        # 循环处理，直到没有工具调用（限制最多5个thinking step）
        max_thinking_steps = 5
        current_step = 0
        
        while current_step < max_thinking_steps:
            # 获取可用工具列表
            tools = self.get_available_tools()
            chat_tools = self._convert_mcp_tools_to_chat_format(tools)
            print(f"DEBUG: 可用工具数量: {len(tools)}")  # 调试信息
            
            # 合并用户传入的工具和 MCP 工具
            if 'tools' in kwargs:
                user_tools = kwargs.pop('tools')
                all_tools = chat_tools + user_tools
            else:
                all_tools = chat_tools
            
            current_step += 1
            self._current_thinking_step = current_step  # 设置当前thinking step供工具调用记录使用
            print(f"DEBUG: 开始第{current_step}个thinking step...")  # 调试信息
            print(f"DEBUG: 准备调用chat completions API...")  # 调试信息
            
            # 构建消息内容，支持图片
            if image_urls:
                message_content = [
                    {"type": "text", "text": self.current_conversation}
                ]
                # 添加图片内容
                for url in image_urls:
                    message_content.append({
                        "type": "image_url",
                        "image_url": {"url": url}
                    })
                messages = [{"role": "user", "content": message_content}]
                print(f"DEBUG: 包含{len(image_urls)}张图片的多模态消息")
            else:
                messages = [{"role": "user", "content": self.current_conversation}]
                print(f"DEBUG: 纯文本消息")
            
            # 调用chat completions API
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=all_tools if all_tools else None,  # 如果没有工具就不传tools参数
                **kwargs
            )
            
            response_data = response.model_dump()
            print(f"DEBUG: 收到API响应")  # 调试信息
            
            # 更新usage统计
            if usage := response_data.get("usage"):
                self.usage.input_tokens += usage.get("prompt_tokens", 0)
                self.usage.output_tokens += usage.get("completion_tokens", 0)
                print(f"DEBUG: 更新usage - 输入:{usage.get('prompt_tokens', 0)}, 输出:{usage.get('completion_tokens', 0)}")
            
            message = response_data["choices"][0]["message"]
            
            # 检查是否有工具调用
            has_tool_calls = False
            if message.get("tool_calls"):
                print(f"DEBUG: 发现{len(message['tool_calls'])}个工具调用")  # 调试信息
                
                # 添加助手消息到对话历史
                assistant_content = message.get("content", "")
                if assistant_content:
                    self.current_conversation += f"Assistant: {assistant_content}\n"
                
                # 处理每个工具调用
                for tool_call in message["tool_calls"]:
                    result = await self._process_chat_tool_call(tool_call)
                    if result:
                        has_tool_calls = True
                        # 添加工具调用结果到对话内容
                        tool_response = f"Tool <{result.tool_name}> returned: {result.tool_result}\n"
                        self.current_conversation += tool_response
                        print(f"DEBUG: 工具调用结果已添加到对话")
            else:
                # 没有工具调用，添加助手回复到对话历史
                assistant_content = message.get("content", "")
                if assistant_content:
                    self.current_conversation += f"Assistant: {assistant_content}\n"
                print(f"DEBUG: 没有工具调用，对话结束")
            
            # 如果没有工具调用，返回响应
            if not has_tool_calls:
                print(f"DEBUG: chat函数完成，共执行{current_step}个thinking step")
                return response_data
            else:
                print(f"DEBUG: 继续下一轮对话处理工具调用结果 (第{current_step}个thinking step完成)")
                # 继续循环处理工具调用结果
        
        # 如果达到最大thinking step限制，进行一次不带tools的请求来获取最终答案
        print(f"WARNING: 达到最大thinking step限制({max_thinking_steps})，进行最终无工具请求")
        
        try:
            # 构建最终消息内容，支持图片
            if image_urls:
                final_message_content = [
                    {"type": "text", "text": self.current_conversation}
                ]
                # 添加图片内容
                for url in image_urls:
                    final_message_content.append({
                        "type": "image_url", 
                        "image_url": {"url": url}
                    })
                final_messages = [{"role": "user", "content": final_message_content}]
            else:
                final_messages = [{"role": "user", "content": self.current_conversation}]
            
            # 最后一次请求，不传tools参数，强制AI给出最终答案
            final_response = await self.client.chat.completions.create(
                model=self.model,
                messages=final_messages,
                # 不传tools参数，强制AI输出答案而不是调用工具
                **kwargs
            )
            
            final_response_data = final_response.model_dump()
            
            # 更新usage统计
            if usage := final_response_data.get("usage"):
                self.usage.input_tokens += usage.get("prompt_tokens", 0)
                self.usage.output_tokens += usage.get("completion_tokens", 0)
                print(f"DEBUG: 最终请求usage - 输入:{usage.get('prompt_tokens', 0)}, 输出:{usage.get('completion_tokens', 0)}")
            
            print(f"DEBUG: 最终无工具请求完成，获得答案")
            return final_response_data
            
        except Exception as e:
            print(f"ERROR: 最终无工具请求失败: {str(e)}")
            # 如果最终请求失败，返回最后的有效响应
            return response_data

    @async_retry(timeout=60.0)
    async def _chat_with_responses_api(self, content: str, image_urls: Optional[List[str]] = None, pdf_urls: Optional[List[str]] = None, **kwargs) -> Dict[str, Any]:
        """使用 Responses API 的对话实现（支持PDF等高级特性）- 非流式

        Args:
            content: 当前轮次的对话内容
            image_urls: 图片URL列表，可选
            pdf_urls: PDF文件URL列表，可选

        Returns:
            对话响应（与 Chat Completions API 格式一致）
        """
        print(f"DEBUG: Responses API 开始处理用户输入")

        # 🚀 自动增强prompt以支持结构化输出
        enhanced_content = self._enhance_content_with_json_format(content, **kwargs)
        if enhanced_content != content:
            print(f"DEBUG: prompt已自动增强以支持JSON格式输出")

        # 更新当前对话内容
        if self.current_conversation:
            self.current_conversation += f"\nUser: {enhanced_content}\n"
        else:
            self.current_conversation = f"User: {enhanced_content}\n"

        # 循环处理，直到没有工具调用（限制最多5个thinking step）
        max_thinking_steps = 5
        current_step = 0
        response_data = None

        while current_step < max_thinking_steps:
            # 获取可用工具列表
            tools = self.get_available_tools()
            mcp_tools = self._convert_mcp_tools_to_openai_format(tools)
            print(f"DEBUG: 可用工具数量: {len(tools)}")

            # 合并用户传入的工具和 MCP 工具
            if 'tools' in kwargs:
                user_tools = kwargs.pop('tools')
                all_tools = mcp_tools + user_tools
            else:
                all_tools = mcp_tools

            current_step += 1
            self._current_thinking_step = current_step
            print(f"DEBUG: Responses API 开始第{current_step}个thinking step...")

            # 构建输入内容，支持图片和PDF
            content_list = [
                {"type": "input_text", "text": self.current_conversation}
            ]

            # 添加图片内容
            if image_urls:
                for url in image_urls:
                    content_list.append({
                        "type": "input_image",
                        "image_url": url
                    })
                print(f"DEBUG: 包含{len(image_urls)}张图片")

            # 添加PDF内容
            if pdf_urls:
                for url in pdf_urls:
                    content_list.append({
                        "type": "input_file",
                        "file_url": url
                    })
                print(f"DEBUG: 包含{len(pdf_urls)}个PDF文件")

            input_content = [{"role": "user", "content": content_list}]

            # 调用 Responses API (非流式)
            print(f"DEBUG: 准备调用 Responses API，kwargs: {list(kwargs.keys())}")

            # 转换response_format为Responses API的text.format格式
            text_param = None
            if 'response_format' in kwargs:
                response_format = kwargs.pop('response_format')
                print(f"DEBUG: 检测到 response_format: {response_format.get('type')}")

                # Responses API使用text.format而不是response_format
                if response_format.get('type') == 'json_schema':
                    # 提取json_schema内容并展平到format中
                    json_schema_content = response_format.get('json_schema', {})
                    text_param = {
                        "format": {
                            "type": "json_schema",
                            "name": json_schema_content.get('name'),
                            "strict": json_schema_content.get('strict', True),
                            "schema": json_schema_content.get('schema', {})
                        }
                    }
                    print(f"DEBUG: 转换为 text.format 参数，schema name: {json_schema_content.get('name')}")

            # 明确指定非流式调用
            response = await self.client.responses.create(
                model=self.model,
                input=input_content,
                tools=all_tools if all_tools else None,
                text=text_param,  # 添加text参数用于结构化输出
                stream=False  # 明确非流式
            )

            # 转换为标准格式
            response_data = self._normalize_responses_api_output(response.model_dump())
            print(f"DEBUG: 收到 Responses API 响应")

            # 更新usage统计
            if usage := response_data.get("usage"):
                self.usage.input_tokens += usage.get("prompt_tokens", 0)
                self.usage.output_tokens += usage.get("completion_tokens", 0)
                print(f"DEBUG: 更新usage - 输入:{usage.get('prompt_tokens', 0)}, 输出:{usage.get('completion_tokens', 0)}")

            message = response_data["choices"][0]["message"]

            # 检查是否有工具调用
            has_tool_calls = False
            if message.get("tool_calls"):
                print(f"DEBUG: 发现{len(message['tool_calls'])}个工具调用")

                # 添加助手消息到对话历史
                assistant_content = message.get("content", "")
                if assistant_content:
                    self.current_conversation += f"Assistant: {assistant_content}\n"

                # 处理每个工具调用
                for tool_call in message["tool_calls"]:
                    result = await self._process_chat_tool_call(tool_call)
                    if result:
                        has_tool_calls = True
                        # 添加工具调用结果到对话内容
                        tool_response = f"Tool <{result.tool_name}> returned: {result.tool_result}\n"
                        self.current_conversation += tool_response
                        print(f"DEBUG: 工具调用结果已添加到对话")
            else:
                # 没有工具调用，添加助手回复到对话历史
                assistant_content = message.get("content", "")
                if assistant_content:
                    self.current_conversation += f"Assistant: {assistant_content}\n"
                print(f"DEBUG: 没有工具调用，对话结束")

            # 如果没有工具调用，返回响应
            if not has_tool_calls:
                print(f"DEBUG: Responses API 对话完成，共执行{current_step}个thinking step")
                return response_data
            else:
                print(f"DEBUG: 继续下一轮对话处理工具调用结果 (第{current_step}个thinking step完成)")

        # 如果达到最大thinking step限制，进行一次不带tools的请求来获取最终答案
        print(f"WARNING: 达到最大thinking step限制({max_thinking_steps})，进行最终无工具请求")

        try:
            # 构建最终输入内容
            final_content_list = [
                {"type": "input_text", "text": self.current_conversation}
            ]

            if image_urls:
                for url in image_urls:
                    final_content_list.append({
                        "type": "input_image",
                        "image_url": url
                    })

            if pdf_urls:
                for url in pdf_urls:
                    final_content_list.append({
                        "type": "input_file",
                        "file_url": url
                    })

            final_input_content = [{"role": "user", "content": final_content_list}]

            # 最后一次请求，不传tools参数，也不传其他kwargs
            final_response = await self.client.responses.create(
                model=self.model,
                input=final_input_content,
                stream=False  # 明确非流式
                # 不传kwargs，避免response_format等参数导致问题
            )

            final_response_data = self._normalize_responses_api_output(final_response.model_dump())

            # 更新usage统计
            if usage := final_response_data.get("usage"):
                self.usage.input_tokens += usage.get("prompt_tokens", 0)
                self.usage.output_tokens += usage.get("completion_tokens", 0)
                print(f"DEBUG: 最终请求usage - 输入:{usage.get('prompt_tokens', 0)}, 输出:{usage.get('completion_tokens', 0)}")

            print(f"DEBUG: 最终无工具请求完成，获得答案")
            return final_response_data

        except Exception as e:
            print(f"ERROR: 最终无工具请求失败: {str(e)}")
            # 如果最终请求失败，返回最后的有效响应
            return response_data if response_data else {"error": str(e)}

    def _normalize_responses_api_output(self, response_data: Dict[str, Any]) -> Dict[str, Any]:
        """将 Responses API 的响应转换为 Chat Completions API 标准格式

        Args:
            response_data: Responses API 的原始响应 (来自 response.model_dump())

        Returns:
            Chat Completions API 格式的响应
        """
        # Responses API 的 model_dump() 格式: {id: ..., output: [...], usage: {...}}
        # Chat Completions API 的格式: {choices: [{message: {...}}], usage: {...}}

        # 直接从response_data获取output (不是嵌套在"response"键下)
        output_items = response_data.get("output", [])

        # 提取文本内容和工具调用
        content_parts = []
        tool_calls = []

        for item in output_items:
            item_type = item.get("type")

            if item_type == "message":
                # 文本内容 - 从content数组中提取
                content_list = item.get("content", [])
                for content_item in content_list:
                    if content_item.get("type") == "output_text":
                        content_parts.append(content_item.get("text", ""))

            elif item_type == "function_call":
                # 工具调用
                tool_calls.append({
                    "id": item.get("id", f"call_{len(tool_calls)}"),
                    "type": "function",
                    "function": {
                        "name": item.get("name", ""),
                        "arguments": item.get("arguments", "{}")
                    }
                })

        # 构建标准格式的消息
        message = {
            "role": "assistant",
            "content": "".join(content_parts) if content_parts else None,
        }

        if tool_calls:
            message["tool_calls"] = tool_calls

        # 构建标准格式的响应
        normalized_response = {
            "id": response_data.get("id", ""),
            "object": "chat.completion",
            "created": int(datetime.now().timestamp()),
            "model": self.model,
            "choices": [{
                "index": 0,
                "message": message,
                "finish_reason": response_data.get("status", "stop")
            }],
            "usage": {
                "prompt_tokens": response_data.get("usage", {}).get("input_tokens", 0),
                "completion_tokens": response_data.get("usage", {}).get("output_tokens", 0),
                "total_tokens": response_data.get("usage", {}).get("total_tokens", 0)
            }
        }

        return normalized_response
    async def stream_chat(self, content: str, image_urls: Optional[List[str]] = None, pdf_urls: Optional[List[str]] = None, **kwargs) -> AsyncIterator[Dict[str, Any]]:
        """流式对话和工具调用处理

        Args:
            content: 当前轮次的对话内容
            image_urls: 图片URL列表，可选
            pdf_urls: PDF文件URL列表，可选

        Yields:
            流式响应的 chunks
        """
        # print(f"DEBUG: stream_chat开始处理用户输入: {content[:100]}...")  # 调试信息
        
        # 更新当前对话内容
        if self.current_conversation:
            self.current_conversation += f"\nUser: {content}\n"
        else:
            self.current_conversation = f"User: {content}\n"
            
        # print(f"DEBUG: 当前对话内容:\n{self.current_conversation[:100]}")  # 调试信息
        
        # 限制最多5个thinking step
        max_thinking_steps = 5
        current_step = 0
        
        while current_step < max_thinking_steps:
            # print(f"DEBUG: 当轮发送消息: {self.current_conversation[:100]}")
            # 获取可用工具列表
            tools = self.get_available_tools()
            mcp_tools = self._convert_mcp_tools_to_openai_format(tools)
            print(f"DEBUG: 可用工具数量: {len(tools)}")  # 调试信息
            
            # 合并用户传入的工具和 MCP 工具
            if 'tools' in kwargs:
                user_tools = kwargs.pop('tools')
                all_tools = mcp_tools + user_tools
            else:
                all_tools = mcp_tools
            
            current_step += 1
            self._current_thinking_step = current_step  # 设置当前thinking step供工具调用记录使用
            print(f"DEBUG: 开始第{current_step}个thinking step...")  # 调试信息
            print("DEBUG: 准备创建流式会话...")  # 调试信息
            # print(all_tools)  # 调试信息 - 已注释避免输出过多内容
            try:
                # 构建输入内容，支持图片和PDF - Responses API格式
                content_list = [
                    {"type": "input_text", "text": self.current_conversation}
                ]

                # 添加图片内容
                if image_urls:
                    for url in image_urls:
                        content_list.append({
                            "type": "input_image",
                            "image_url": url
                        })
                    print(f"DEBUG: 包含{len(image_urls)}张图片")

                # 添加PDF内容
                if pdf_urls:
                    for url in pdf_urls:
                        content_list.append({
                            "type": "input_file",
                            "file_url": url
                        })
                    print(f"DEBUG: 包含{len(pdf_urls)}个PDF文件")

                input_content = [{"role": "user", "content": content_list}]
                media_types = []
                if image_urls:
                    media_types.append(f"{len(image_urls)}张图片")
                if pdf_urls:
                    media_types.append(f"{len(pdf_urls)}个PDF")
                if media_types:
                    print(f"DEBUG: 多模态流式消息 - {', '.join(media_types)}")
                else:
                    print(f"DEBUG: 纯文本流式消息")
                
                # 使用上下文管理器创建流式会话 - 对于Responses API，使用input而不是messages
                async with await self.client.responses.create(
                    model=self.model,
                    input=input_content,
                    tools=all_tools,
                    stream=True,
                    **kwargs
                ) as stream:
                    print("DEBUG: 流式会话创建成功")  # 调试信息
                    
                    # 处理流式响应
                    print("DEBUG: 开始处理流式响应...")  # 调试信息
                    final_message = None
                    async for chunk in stream:
                        chunk_data = chunk.model_dump()
                        
                        # 如果是最后一个完整的消息，保存下来
                        if chunk_data.get("type") == "response.completed":
                            final_message = chunk_data.get("response")
                            # 更新 usage 统计
                            if usage := final_message.get("usage"):
                                self.usage.input_tokens += usage.get("input_tokens", 0)
                                self.usage.output_tokens += usage.get("output_tokens", 0)
                        
                        # 将每个 chunk 返回给调用者
                        yield chunk_data
                    
                    # 在同一个上下文中处理工具调用
                    has_tool_calls = False
                    if final_message and final_message.get("output"):
                        for output in final_message["output"]:
                            print(f"DEBUG: 处理工具调用输出: {output}")  # 调试信息
                            result = await self._process_stream_tool_call(output)
                            if result:
                                has_tool_calls = True
                                # 添加工具调用结果到对话内容
                                self.current_conversation += f"Tool <{result.tool_name}> Result Returned: {result.tool_result}\n"
                    
                print("DEBUG: 流式响应处理完成")  # 调试信息
                
                # 如果没有工具调用，退出循环
                if not has_tool_calls:
                    print(f"DEBUG: 没有工具调用，流式对话结束，共执行{current_step}个thinking step")
                    break
                else:
                    print(f"DEBUG: 有工具调用，继续下一轮流式对话处理工具结果 (第{current_step}个thinking step完成)")
                    # 继续while循环，进行下一轮流式对话
                    
            except Exception as e:
                print(f"ERROR: 流式处理异常: {str(e)}")  # 错误信息
                raise
        
        # 如果达到最大thinking step限制，进行一次不带tools的流式请求
        if current_step >= max_thinking_steps:
            print(f"WARNING: 达到最大thinking step限制({max_thinking_steps})，进行最终无工具流式请求")
            
            try:
                # 构建最终输入内容，支持图片和PDF - Responses API格式
                final_content_list = [
                    {"type": "input_text", "text": self.current_conversation}
                ]

                # 添加图片内容
                if image_urls:
                    for url in image_urls:
                        final_content_list.append({
                            "type": "input_image",
                            "image_url": url
                        })

                # 添加PDF内容
                if pdf_urls:
                    for url in pdf_urls:
                        final_content_list.append({
                            "type": "input_file",
                            "file_url": url
                        })

                final_input_content = [{"role": "user", "content": final_content_list}]
                
                # 最后一次流式请求，不传tools参数，强制AI给出最终答案
                async with await self.client.responses.create(
                    model=self.model,
                    input=final_input_content,
                    # 不传tools参数，强制AI输出答案而不是调用工具
                    stream=True,
                    **kwargs
                ) as final_stream:
                    print("DEBUG: 最终无工具流式会话创建成功")
                    
                    # 处理最终流式响应
                    async for chunk in final_stream:
                        chunk_data = chunk.model_dump()
                        
                        # 更新usage统计
                        if chunk_data.get("type") == "response.completed":
                            final_message = chunk_data.get("response")
                            if final_message and final_message.get("usage"):
                                usage = final_message["usage"]
                                self.usage.input_tokens += usage.get("input_tokens", 0)
                                self.usage.output_tokens += usage.get("output_tokens", 0)
                                print(f"DEBUG: 最终流式请求usage - 输入:{usage.get('input_tokens', 0)}, 输出:{usage.get('output_tokens', 0)}")
                        
                        # 将每个chunk返回给调用者
                        yield chunk_data
                    
                    print("DEBUG: 最终无工具流式请求完成")
                    
            except Exception as e:
                print(f"ERROR: 最终无工具流式请求失败: {str(e)}")
                # 如果最终请求失败，至少发送一个完成信号
                yield {"type": "error", "error": f"最终请求失败: {str(e)}"}
