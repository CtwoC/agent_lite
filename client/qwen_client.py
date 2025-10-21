"""Qwen API 客户端"""
import json
from dataclasses import dataclass
from openai import AsyncOpenAI
from typing import Dict, Any, AsyncIterator, List, Optional
from datetime import datetime
from .base_client import BaseLLMClient, Tool, Usage, ModelPrices, ClientCapabilities
from .utils.retry import async_retry, stream_async_retry

@dataclass
class ToolResult:
    """工具调用结果
    
    Args:
        tool_name: 工具名称
        tool_result: 工具调用结果
    """
    tool_name: str
    tool_result: Any

class QwenClient(BaseLLMClient):
    """Qwen API 客户端
    
    专门针对通义千问 API 的客户端实现。
    - 非流式对话与 OpenAI client 完全相同
    - 流式对话使用标准的 Chat Completions API (stream=True)
    """
    
    def __init__(
        self,
        api_key: str,
        model: str = "qwen-max",
        base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1",
        **kwargs
    ):
        # 将 LLM 相关参数从 kwargs 中分离出来
        mcp_kwargs = {}
        if 'mcp_urls' in kwargs:
            mcp_kwargs['mcp_urls'] = kwargs.pop('mcp_urls')
        if 'enable_timeout_retry' in kwargs:
            mcp_kwargs['enable_timeout_retry'] = kwargs.pop('enable_timeout_retry')
            
        super().__init__(api_key, **mcp_kwargs)

        # 初始化 Qwen 客户端（使用 AsyncOpenAI 兼容接口）
        self.model = model
        self.base_url = base_url
        self.client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            **kwargs  # 直接透传其他参数给 SDK
        )

        # Qwen 不支持高级特性（PDF等）
        self.capabilities = set()  # 空集合，表示不支持任何高级特性

        # 对话状态
        self.current_conversation = ""
        self.tool_results: List[ToolResult] = []

        # 思考过程记录
        self.thinking_process: List[Dict[str, Any]] = []

        # 初始化 usage 统计
        self.usage = Usage(
            input_price=ModelPrices.QWEN_MAX_INPUT_PRICE,
            output_price=ModelPrices.QWEN_MAX_OUTPUT_PRICE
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
            openai_tool = {
                "type": "function",
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.input_schema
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
    
    async def _process_stream_tool_call(self, tool_call: Dict[str, Any]) -> Optional[ToolResult]:
        """处理流式响应中的工具调用
        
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
                "thinking_step": getattr(self, '_current_thinking_step', 0),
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
            
            # 记录失败的工具调用
            thinking_entry = {
                "type": "tool_call",
                "tool_name": tool_name,
                "tool_input": tool_input,
                "thinking_step": getattr(self, '_current_thinking_step', 0),
                "timestamp": datetime.now().isoformat(),
                "error": str(e),
                "status": "failed"
            }
            self.thinking_process.append(thinking_entry)
            return None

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
        print("DEBUG: Qwen客户端对话状态已重置")
        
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
            return "\n\n请以JSON格式返回结果"
            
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
        
        # 生成简洁的格式要求
        format_prompt = self._generate_json_format_prompt(response_format)
        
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
        """对话

        Args:
            content: 当前轮次的对话内容
            image_urls: 图片URL列表，可选
            pdf_urls: PDF文件URL列表，可选（Qwen不支持，会抛出异常）

        Returns:
            对话响应

        Raises:
            NotImplementedError: 当传入pdf_urls时
        """
        # 检查不支持的特性
        if pdf_urls:
            raise NotImplementedError(
                f"Qwen API 不支持 PDF 文件输入。如需使用 PDF 功能，请切换到 OpenAI provider。"
            )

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

    @stream_async_retry(max_retries=3, chunk_timeout=60.0)
    async def stream_chat(self, content: str, image_urls: Optional[List[str]] = None, pdf_urls: Optional[List[str]] = None, **kwargs) -> AsyncIterator[Dict[str, Any]]:
        """流式对话和工具调用处理

        Args:
            content: 当前轮次的对话内容
            image_urls: 图片URL列表，可选
            pdf_urls: PDF文件URL列表，可选（Qwen不支持，会抛出异常）

        Yields:
            流式响应的 chunks

        Raises:
            NotImplementedError: 当传入pdf_urls时
        """
        # 检查不支持的特性
        if pdf_urls:
            raise NotImplementedError(
                f"Qwen API 不支持 PDF 文件输入。如需使用 PDF 功能，请切换到 OpenAI provider。"
            )
        # print(f"DEBUG: stream_chat开始处理用户输入: {content[:100]}")  # 调试信息
        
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
            print("DEBUG: 准备创建流式会话...")  # 调试信息
            
            # 存储工具调用信息
            accumulated_tool_calls = {}
            collected_content = ""
            final_response = None
            
            try:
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
                    print(f"DEBUG: 包含{len(image_urls)}张图片的多模态流式消息")
                else:
                    messages = [{"role": "user", "content": self.current_conversation}]
                    print(f"DEBUG: 纯文本流式消息")
                
                # 使用 Chat Completions API 的流式模式
                stream = await self.client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    tools=all_tools if all_tools else None,
                    stream=True,
                    **kwargs
                )
                
                print("DEBUG: 流式会话创建成功")  # 调试信息
                
                # 处理流式响应
                print("DEBUG: 开始处理流式响应...")  # 调试信息
                async for chunk in stream:
                    chunk_data = chunk.model_dump()
                    
                    # 🎯 将OpenAI格式的chunk转换为简单的事件格式
                    if chunk_data.get("choices"):
                        choice = chunk_data["choices"][0]
                        delta = choice.get("delta", {})
                        
                        # 处理文本内容
                        if delta.get("content"):
                            simple_chunk = {
                                "type": "response.output_text.delta",
                                "content": delta["content"]
                            }
                            yield simple_chunk
                            collected_content += delta["content"]
                        
                        # 处理工具调用（保持原格式用于后续处理）
                        if delta.get("tool_calls"):
                            for tool_call in delta["tool_calls"]:
                                tool_index = tool_call.get("index", 0)  # 使用index标识工具调用
                                tool_id = tool_call.get("id")
                                
                                # 如果有tool_id，说明是新的工具调用，初始化
                                if tool_id:
                                    accumulated_tool_calls[tool_index] = {
                                        "id": tool_id,
                                        "type": tool_call.get("type", "function"),
                                        "function": {
                                            "name": "",
                                            "arguments": ""
                                        }
                                    }
                                
                                # 累积工具调用信息（无论是否有tool_id）
                                if tool_index in accumulated_tool_calls and tool_call.get("function"):
                                    func = tool_call["function"]
                                    if func.get("name"):
                                        accumulated_tool_calls[tool_index]["function"]["name"] = func["name"]
                                    if func.get("arguments"):
                                        accumulated_tool_calls[tool_index]["function"]["arguments"] += func["arguments"]
                        
                        # 处理完成信号
                        if choice.get("finish_reason"):
                            # 发送结束信号
                            if choice["finish_reason"] == "stop":
                                yield {"type": "response.output_text.done"}
                            elif choice["finish_reason"] == "tool_calls":
                                yield {"type": "response.tool_calls.done"}
                            
                            final_response = {
                                "choices": [{
                                    "message": {
                                        "role": "assistant",
                                        "content": collected_content,
                                        "tool_calls": list(accumulated_tool_calls.values()) if accumulated_tool_calls else None
                                    },
                                    "finish_reason": choice["finish_reason"]
                                }],
                                "usage": chunk_data.get("usage")
                            }
                    
                    # 注意：OpenAI Chat Completions API的流式模式不支持usage统计
                    # 因此chunk_data.get("usage")在流式模式下始终为None
                    # 这是正常的，我们不在流式模式下累加usage
                    if chunk_data.get("usage"):
                        usage = chunk_data["usage"]
                        self.usage.input_tokens += usage.get("prompt_tokens", 0)
                        self.usage.output_tokens += usage.get("completion_tokens", 0)
                        
                        # 发送usage事件（实际上在流式模式下不会执行到这里）
                        usage_chunk = {
                            "type": "usage",
                            "input_tokens": usage.get("prompt_tokens", 0),
                            "output_tokens": usage.get("completion_tokens", 0)
                        }
                        yield usage_chunk
                
                print("DEBUG: 流式响应处理完成")  # 调试信息
                
                # 处理工具调用
                has_tool_calls = False
                if final_response and accumulated_tool_calls:
                    print(f"DEBUG: 发现{len(accumulated_tool_calls)}个工具调用")
                    
                    # 添加助手消息到对话历史
                    if collected_content:
                        self.current_conversation += f"Assistant: {collected_content}\n"
                    
                    # 处理每个工具调用
                    for tool_call in accumulated_tool_calls.values():
                        result = await self._process_stream_tool_call(tool_call)
                        if result:
                            has_tool_calls = True
                            # 添加工具调用结果到对话内容
                            self.current_conversation += f"Tool <{result.tool_name}> Result Returned: {result.tool_result}\n"
                else:
                    # 没有工具调用，添加助手回复到对话历史
                    if collected_content:
                        self.current_conversation += f"Assistant: {collected_content}\n"
                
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
                
                # 最后一次流式请求，不传tools参数，强制AI给出最终答案
                stream = await self.client.chat.completions.create(
                    model=self.model,
                    messages=final_messages,
                    # 不传tools参数，强制AI输出答案而不是调用工具
                    stream=True,
                    **kwargs
                )
                
                print("DEBUG: 最终无工具流式会话创建成功")
                
                # 处理最终流式响应
                async for chunk in stream:
                    chunk_data = chunk.model_dump()
                    
                    # 🎯 将OpenAI格式的chunk转换为简单的事件格式
                    if chunk_data.get("choices"):
                        choice = chunk_data["choices"][0]
                        delta = choice.get("delta", {})
                        
                        # 处理文本内容
                        if delta.get("content"):
                            simple_chunk = {
                                "type": "response.output_text.delta",
                                "content": delta["content"]
                            }
                            yield simple_chunk
                        
                        # 处理完成信号
                        if choice.get("finish_reason") == "stop":
                            yield {"type": "response.output_text.done"}
                    
                    # 注意：OpenAI Chat Completions API的流式模式不支持usage统计
                    # 因此chunk_data.get("usage")在流式模式下始终为None
                    # 这是正常的，我们不在流式模式下累加usage
                    if chunk_data.get("usage"):
                        usage = chunk_data["usage"]
                        self.usage.input_tokens += usage.get("prompt_tokens", 0)
                        self.usage.output_tokens += usage.get("completion_tokens", 0)
                        print(f"DEBUG: 最终流式请求usage - 输入:{usage.get('prompt_tokens', 0)}, 输出:{usage.get('completion_tokens', 0)}")
                        
                        # 发送usage事件（实际上在流式模式下不会执行到这里）
                        usage_chunk = {
                            "type": "usage",
                            "input_tokens": usage.get("prompt_tokens", 0),
                            "output_tokens": usage.get("completion_tokens", 0)
                        }
                        yield usage_chunk
                
                print("DEBUG: 最终无工具流式请求完成")
                
            except Exception as e:
                print(f"ERROR: 最终无工具流式请求失败: {str(e)}")
                # 如果最终请求失败，至少发送一个完成信号
                yield {"type": "error", "error": f"最终请求失败: {str(e)}"} 