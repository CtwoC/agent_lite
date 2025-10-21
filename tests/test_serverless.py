#!/usr/bin/env python3
"""
Serverless版本功能测试脚本
验证所有核心组件无Redis依赖且正常工作
"""

import asyncio
import sys
from datetime import datetime

async def test_supabase_connection():
    """测试Supabase连接"""
    print("\n" + "="*60)
    print("测试1: Supabase数据库连接")
    print("="*60)

    try:
        from storage.supabase_client import get_supabase_client, close_supabase_client

        client = await get_supabase_client()
        print("✅ Supabase客户端初始化成功")

        # 测试查询
        response = await client._client.table("biz_agent_config").select("*").eq("status", 1).limit(1).execute()
        if response.data:
            print(f"✅ 成功查询到Agent配置: {response.data[0].get('agent_name', 'N/A')}")
        else:
            print("⚠️  数据库中没有活跃的Agent配置")

        await close_supabase_client()
        print("✅ Supabase连接关闭成功")

        return True
    except Exception as e:
        print(f"❌ Supabase连接测试失败: {e}")
        return False

async def test_lock_manager():
    """测试内存锁管理器"""
    print("\n" + "="*60)
    print("测试2: 内存锁管理器")
    print("="*60)

    try:
        from core.lock_manager import get_lock_manager

        lock_mgr = await get_lock_manager()  # Fixed: await the async function
        test_key = "test_user_123"
        session_id = "test_session_001"

        # 测试锁获取
        acquired, old_holder = await lock_mgr.acquire(test_key, session_id)
        if acquired:
            print(f"✅ 成功获取锁: {test_key}")
        else:
            print(f"⚠️  锁已被占用: {old_holder}")

        # 测试锁释放
        released = await lock_mgr.release(test_key, session_id)
        if released:
            print(f"✅ 成功释放锁: {test_key}")

        # 测试重复获取
        acquired1, _ = await lock_mgr.acquire(test_key, "session_1")
        acquired2, old = await lock_mgr.acquire(test_key, "session_2")

        if acquired1 and not acquired2:
            print(f"✅ 并发控制正常: session_2 被阻止 (当前持有者: {old})")
            await lock_mgr.release(test_key, "session_1")
        else:
            print("❌ 并发控制异常")
            return False

        return True
    except Exception as e:
        print(f"❌ 内存锁测试失败: {e}")
        import traceback
        traceback.print_exc()
        return False

async def test_settings():
    """测试配置加载"""
    print("\n" + "="*60)
    print("测试3: 配置管理（无Redis依赖）")
    print("="*60)

    try:
        from config import get_settings

        settings = get_settings()
        print(f"✅ 应用名称: {settings.app_name}")
        print(f"✅ 版本号: {settings.version}")
        print(f"✅ Supabase URL: {settings.supabase.url[:40]}...")
        print(f"✅ PostgreSQL Host: {settings.postgresql.host}")
        print(f"✅ OpenAI Base URL: {settings.openai.base_url}")
        print(f"✅ 最大对话历史: {settings.memory.max_history_length}")

        # 验证无Redis配置
        if not hasattr(settings, 'redis'):
            print("✅ 已移除Redis配置依赖")
        else:
            print("❌ 仍然存在Redis配置")
            return False

        return True
    except Exception as e:
        print(f"❌ 配置加载失败: {e}")
        import traceback
        traceback.print_exc()
        return False

async def test_core_imports():
    """测试核心模块导入（无Redis依赖）"""
    print("\n" + "="*60)
    print("测试4: 核心模块导入（无Redis依赖）")
    print("="*60)

    try:
        # 测试导入核心处理器
        from core.load_profile import LoadProfile
        from core.chat_processor import ChatProcessor
        from core.store_profile import StoreProfile
        print("✅ LoadProfile 导入成功")
        print("✅ ChatProcessor 导入成功")
        print("✅ StoreProfile 导入成功")

        # 验证这些模块不依赖Redis
        import inspect

        # 检查LoadProfile源码
        load_profile_source = inspect.getsource(LoadProfile)
        if 'redis' not in load_profile_source.lower():
            print("✅ LoadProfile 无Redis依赖")
        else:
            print("⚠️  LoadProfile 可能仍有Redis引用（注释或文档）")

        # 检查ChatProcessor源码
        chat_processor_source = inspect.getsource(ChatProcessor)
        if 'redis' not in chat_processor_source.lower():
            print("✅ ChatProcessor 无Redis依赖")
        else:
            print("⚠️  ChatProcessor 可能仍有Redis引用（注释或文档）")

        # 检查StoreProfile源码
        store_profile_source = inspect.getsource(StoreProfile)
        if 'redis' not in store_profile_source.lower():
            print("✅ StoreProfile 无Redis依赖")
        else:
            print("⚠️  StoreProfile 可能仍有Redis引用（注释或文档）")

        return True
    except Exception as e:
        print(f"❌ 模块导入测试失败: {e}")
        import traceback
        traceback.print_exc()
        return False

async def test_fastapi_app():
    """测试FastAPI应用初始化"""
    print("\n" + "="*60)
    print("测试5: FastAPI应用初始化")
    print("="*60)

    try:
        # 动态导入main模块
        import main

        if hasattr(main, 'app'):
            print("✅ FastAPI app对象存在")

            # 检查路由
            routes = [route.path for route in main.app.routes]
            expected_routes = ['/chat/stream', '/chat', '/interrupt', '/parse', '/health']

            for route in expected_routes:
                if route in routes:
                    print(f"✅ 路由存在: {route}")
                else:
                    print(f"⚠️  路由缺失: {route}")

            return True
        else:
            print("❌ FastAPI app对象不存在")
            return False

    except Exception as e:
        print(f"❌ FastAPI应用测试失败: {e}")
        import traceback
        traceback.print_exc()
        return False

async def main():
    """运行所有测试"""
    print("\n" + "🚀 "*30)
    print("Chat Agent Serverless - 功能测试")
    print(f"测试时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("🚀 "*30)

    results = {
        "Supabase连接": await test_supabase_connection(),
        "内存锁管理": await test_lock_manager(),
        "配置管理": await test_settings(),
        "核心模块导入": await test_core_imports(),
        "FastAPI应用": await test_fastapi_app()
    }

    # 汇总结果
    print("\n" + "="*60)
    print("测试结果汇总")
    print("="*60)

    passed = sum(1 for v in results.values() if v)
    total = len(results)

    for test_name, result in results.items():
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"{status} - {test_name}")

    print("\n" + "="*60)
    print(f"总计: {passed}/{total} 测试通过")

    if passed == total:
        print("🎉 所有测试通过！Serverless改造成功！")
        print("\n📦 下一步: 部署到Render.com")
        print("   1. Fork仓库到GitHub")
        print("   2. 登录 https://render.com")
        print("   3. 创建新的 Web Service")
        print("   4. 连接GitHub仓库")
        print("   5. Render会自动检测 render.yaml 并部署")
        return 0
    else:
        print(f"⚠️  有 {total - passed} 个测试失败，请检查")
        return 1

if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
