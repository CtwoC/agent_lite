import os
import sys
import asyncio
from typing import Dict, Any

# 添加项目根目录到Python路径，以便直接运行此文件
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
sys.path.insert(0, parent_dir)

from client.qwen_client import QwenClient

async def print_stream_chunks(chunk: Dict[str, Any]):
    """打印流式输出的内容
    
    Qwen API 的流式响应中，有以下主要类型：
    1. chunk with delta content - 增量内容
    2. chunk with tool_calls - 工具调用
    3. chunk with finish_reason - 完成信号
    """
    chunk_type = chunk.get("object", "unknown")
    
    if chunk.get("choices"):
        choice = chunk["choices"][0]
        delta = choice.get("delta", {})
        
        # 打印内容增量
        if delta.get("content"):
            print(f"Content: {delta['content']}", end="", flush=True)
        
        # 打印工具调用
        if delta.get("tool_calls"):
            for tool_call in delta["tool_calls"]:
                if tool_call.get("function", {}).get("name"):
                    print(f"\n🔧 Tool Call: {tool_call['function']['name']}")
                if tool_call.get("function", {}).get("arguments"):
                    print(f"   Args: {tool_call['function']['arguments']}")
        
        # 打印完成信号
        if choice.get("finish_reason"):
            print(f"\n✅ Finished: {choice['finish_reason']}")
    
    # 打印usage信息
    if chunk.get("usage"):
        usage = chunk["usage"]
        print(f"\n📊 Usage: {usage.get('prompt_tokens', 0)} + {usage.get('completion_tokens', 0)} = {usage.get('total_tokens', 0)} tokens")

async def test_chat_non_stream(client: QwenClient):
    """测试非流式对话"""
    print("=== 测试非流式对话 ===")
    response = await client.chat("你好，请介绍一下你自己")
    print(f"Response: {response['choices'][0]['message']['content']}")
    print(f"Model: {response.get('model', 'unknown')}")
    
async def main():
    # 从环境变量获取 API key
    api_key = os.getenv("QWEN_API_KEY") or os.getenv("DASHSCOPE_API_KEY")
    print(f"DEBUG: API key 前8位: {api_key[:8] if api_key else 'None'}")
    if not api_key:
        raise ValueError("请设置环境变量 QWEN_API_KEY 或 DASHSCOPE_API_KEY")
        
    # 初始化客户端
    mcp_url = "http://39.103.228.66:8166/mcp/"
    
    async with QwenClient(api_key=api_key, mcp_urls=[mcp_url]) as client:
        # 测试非流式chat
        await test_chat_non_stream(client)
        
        print("\n" + "="*50)
        
        # 测试流式对话
        print("\n=== 测试流式对话 ===")
        async for chunk in client.stream_chat("有什么好的投资建议吗？"):
            await print_stream_chunks(chunk)
            
        # 打印 usage 统计
        print("\n\n=== Token 使用统计 ===")
        print(f"Input tokens: {client.usage.input_tokens:,}")
        print(f"Output tokens: {client.usage.output_tokens:,}")
        print(f"Total tokens: {client.usage.total_tokens:,}")
        print(f"\nInput cost: ${client.usage.input_cost:.4f}")
        print(f"Output cost: ${client.usage.output_cost:.4f}")
        print(f"Total cost: ${client.usage.total_cost:.4f}")
        
        # 打印 thinking 统计
        print("\n=== Thinking Process 统计 ===")
        thinking_stats = client.get_thinking_stats()
        print(f"使用的thinking steps: {thinking_stats['thinking_steps_used']}/{thinking_stats['max_thinking_steps']}")
        print(f"工具调用总数: {thinking_stats['total_tool_calls']}")
        print(f"成功的工具调用: {thinking_stats['successful_tool_calls']}")
        print(f"失败的工具调用: {thinking_stats['failed_tool_calls']}")
        print(f"是否达到step限制: {thinking_stats['reached_step_limit']}")

if __name__ == "__main__":
    asyncio.run(main()) 