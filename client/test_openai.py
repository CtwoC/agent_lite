import os
import sys
import asyncio
from typing import Dict, Any

# 添加项目根目录到Python路径，以便直接运行此文件
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
sys.path.insert(0, parent_dir)

from client.openai_client import OpenAIClient

async def print_stream_chunks(chunk: Dict[str, Any]):
    """打印流式输出的内容
    
    OpenAI API 的流式响应中，有以下主要类型：
    1. response.created - 响应创建
    2. response.in_progress - 响应进行中
    3. response.output_item.added - 添加输出项
    4. response.function_call_arguments.delta - 工具调用参数的增量更新
    5. response.function_call_arguments.done - 工具调用参数完成
    6. response.output_item.done - 输出项完成
    7. response.completed - 响应完成
    """
    chunk_type = chunk.get("type", "unknown")
    
    if chunk_type == "response.function_call_arguments.delta":
        # 如果是工具调用参数的增量更新
        print(chunk.get("delta", ""), end="", flush=True)
    elif chunk_type == "response.output_item.added":
        # 如果是添加输出项
        item = chunk.get("item", {})
        if item.get("type") == "function_call":
            print(f"\n[开始调用工具] {item.get('name', 'unknown')}")
    elif chunk_type == "response.output_item.done":
        # 如果是输出项完成
        item = chunk.get("item", {})
        if item.get("type") == "function_call" and item.get("status") == "completed":
            print(f"\n[工具调用完成] {item.get('name', 'unknown')}")
            print(f"参数: {item.get('arguments', '{}')}")
    elif chunk_type == "response.completed":
        # 如果是响应完成
        print("\n[响应完成]")

    elif chunk_type == "response.created":
        # 打印当前轮数
        print(f"\n[{chunk_type}]", end="", flush=True)
        print(f"\n<开启新一轮思考>")
    elif chunk_type not in ["response.in_progress", "response.function_call_arguments.done"]:
        # 其他非常规类型
        print(f"\n[{chunk_type}]", end="", flush=True)

async def print_chat_response(response: Dict[str, Any]):
    """打印非流式chat响应的内容
    
    Args:
        response: OpenAI chat completions API的响应
    """
    print(f"模型: {response.get('model', 'unknown')}")
    print(f"响应ID: {response.get('id', 'unknown')}")
    
    choices = response.get('choices', [])
    if choices:
        message = choices[0].get('message', {})
        content = message.get('content', '')
        
        # 打印文本内容
        if content:
            print(f"回复内容: {content}")
        
        # 打印工具调用信息
        tool_calls = message.get('tool_calls', [])
        if tool_calls:
            print(f"\n工具调用:")
            for tool_call in tool_calls:
                func_info = tool_call.get('function', {})
                print(f"  - 工具名称: {func_info.get('name', 'unknown')}")
                print(f"  - 调用参数: {func_info.get('arguments', '{}')}")
    
    # 打印使用统计
    usage = response.get('usage', {})
    if usage:
        print(f"\nToken使用统计:")
        print(f"  - 输入tokens: {usage.get('prompt_tokens', 0)}")
        print(f"  - 输出tokens: {usage.get('completion_tokens', 0)}")
        print(f"  - 总计tokens: {usage.get('total_tokens', 0)}")

async def test_chat_non_stream(client: OpenAIClient):
    """测试非流式chat功能
    
    Args:
        client: OpenAI客户端实例
    """
    test_messages = [
        "你好，请做个简短的自我介绍",
        "1850401804 + 1808190385 等于多少？",
        "帮我给 Alice 打个招呼"
    ]
    
    for i, message in enumerate(test_messages, 1):
        print(f"\n=== 非流式测试 {i}: {message} ===")
        try:
            response = await client.chat(message)
            await print_chat_response(response)
        except Exception as e:
            print(f"❌ 测试失败: {str(e)}")
        
        # 添加延迟避免频率限制
        if i < len(test_messages):
            await asyncio.sleep(1)

async def main():
    # 从环境变量获取 API key
    api_key = os.getenv("OPENAI_API_KEY")
    print(f"DEBUG: API key 前8位: {api_key[:8] if api_key else 'None'}")  # 添加调试信息
    if not api_key:
        raise ValueError("请设置环境变量 OPENAI_API_KEY")
        
    # 初始化客户端
    mcp_url = "http://39.103.228.66:8166/mcp/"
    base_url = "http://43.130.31.174:8003/v1"
    
    async with OpenAIClient(api_key=api_key, mcp_urls=[mcp_url], base_url=base_url) as client:
        # 测试非流式chat (暂时注释掉)
        # await test_chat_non_stream(client)
        
        print("\n" + "="*50)
        
        # 测试流式对话
        print("\n=== 测试流式对话1 ===")
        async for chunk in client.stream_chat("有肉毒相关产品推荐吗"):
            await print_stream_chunks(chunk)
            

        # 打印 usage 统计
        print("\n=== Token 使用统计 ===")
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
        
        if thinking_stats['reached_step_limit']:
            print("⚠️ 达到了thinking step限制，使用了最终无工具请求")
        else:
            print("✅ 在step限制内完成，AI主动停止了工具调用")
        
        # 打印详细的thinking process
        thinking_process = client.get_thinking_process()
        if thinking_process:
            print(f"\n=== 详细Thinking Process ===")
            for i, entry in enumerate(thinking_process, 1):
                step = entry.get('thinking_step', 'unknown')
                tool_name = entry.get('tool_name', 'unknown')
                status = entry.get('status', 'unknown')
                print(f"  {i}. [Step {step}] {tool_name} - {status}")
                if status == 'failed':
                    print(f"     错误: {entry.get('error', 'unknown')}")
            
if __name__ == "__main__":
    asyncio.run(main())
