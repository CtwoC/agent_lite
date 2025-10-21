#!/usr/bin/env python3
"""
检查Supabase配置是否足够运行chat请求
"""

import asyncio
import json
from storage.supabase_client import get_supabase_client

async def check_config():
    print('正在检查Supabase配置...\n')
    client = await get_supabase_client()

    # 1. 检查Agent配置
    print('='*60)
    print('1. 检查 Agent 配置 (biz_agent_config)')
    print('='*60)
    response = await client._client.table('biz_agent_config').select('*').eq('status', 1).execute()
    if response.data:
        for agent in response.data:
            print(f'✅ Agent ID: {agent["id"]}')
            print(f'   名称: {agent["agent_name"]}')
            print(f'   模型提供商: {agent["model_provider"]}')
            print(f'   模型名称: {agent["model_name"]}')
            print(f'   API Key IDs: {agent["api_key_ids"]}')
            print()
    else:
        print('❌ 没有找到活跃的Agent配置\n')
        return False

    # 2. 检查API Key
    print('='*60)
    print('2. 检查 API Keys (biz_agent_api_key)')
    print('='*60)
    response = await client._client.table('biz_agent_api_key').select('*').eq('status', 1).execute()
    if response.data:
        for key in response.data:
            print(f'✅ Key ID: {key["id"]}')
            print(f'   名称: {key.get("key_name", key.get("name", "未命名"))}')
            print(f'   API Key: {key["api_key"][:20]}...' if key.get("api_key") else '   ⚠️  API Key为空')
            print(f'   提供商: {key.get("provider", key.get("model_provider", "未设置"))}')
            print()
    else:
        print('❌ 没有找到活跃的API Key\n')
        return False

    # 3. 检查Prompt配置
    print('='*60)
    print('3. 检查 Prompt 环境配置 (biz_agent_prompt_env)')
    print('='*60)
    response = await client._client.table('biz_agent_prompt_env').select('*').eq('env_code', 'prod').execute()
    if response.data:
        for env in response.data:
            print(f'✅ Agent ID: {env["agent_id"]}')
            print(f'   环境: {env["env_code"]}')
            print(f'   激活版本: {env["active_version"]}')
            print()

            # 检查对应的Prompt内容
            prompt_response = await client._client.table('biz_agent_prompt').select('*').eq('agent_id', env['agent_id']).eq('version', env['active_version']).execute()
            if prompt_response.data:
                prompt = prompt_response.data[0]
                print(f'   Prompt内容预览: {prompt["content"][:100]}...')
                print()
            else:
                print(f'   ⚠️  没有找到对应的Prompt内容 (版本: {env["active_version"]})')
                print()
    else:
        print('⚠️  没有找到prod环境的Prompt配置（会使用默认Prompt）\n')

    # 4. 验证配置完整性
    print('='*60)
    print('4. 配置完整性验证')
    print('='*60)

    agent_response = await client._client.table('biz_agent_config').select('*').eq('status', 1).limit(1).execute()
    if not agent_response.data:
        print('❌ 缺少Agent配置')
        return False

    agent = agent_response.data[0]
    agent_id = agent['id']
    api_key_ids = agent.get('api_key_ids')

    if not api_key_ids:
        print(f'❌ Agent {agent_id} 没有配置 api_key_ids')
        return False

    # 解析api_key_ids - 可能是字符串、数字或数组
    if isinstance(api_key_ids, str):
        try:
            api_key_ids = json.loads(api_key_ids)
        except:
            # 如果解析失败，尝试作为单个数字
            api_key_ids = [int(api_key_ids)]
    elif isinstance(api_key_ids, int):
        api_key_ids = [api_key_ids]
    elif not isinstance(api_key_ids, list):
        api_key_ids = [api_key_ids]

    # 检查API Key是否存在
    key_response = await client._client.table('biz_agent_api_key').select('*').in_('id', api_key_ids).eq('status', 1).execute()
    if not key_response.data:
        print(f'❌ Agent {agent_id} 配置的API Key都不存在或未启用')
        return False

    print(f'✅ Agent {agent_id} 配置完整')
    print(f'✅ 关联了 {len(key_response.data)} 个有效的API Key')
    print(f'✅ 可以发起chat请求！')
    print()

    # 5. 提供测试命令
    print('='*60)
    print('5. 测试命令')
    print('='*60)
    print(f'可以使用以下命令测试（需要先启动服务）:')
    print()
    print('curl -X POST http://localhost:8183/chat/stream \\')
    print('  -H "Content-Type: application/json" \\')
    print('  -d \'{"message": "你好", "uid": "test_user", "sid": "test_session", "agent_id": ' + str(agent_id) + '}\'')
    print()

    return True

if __name__ == "__main__":
    result = asyncio.run(check_config())
    exit(0 if result else 1)
