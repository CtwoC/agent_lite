#!/usr/bin/env python3
"""
Chat Agent主应用 - Serverless版本
基于直接SSE流式推送和智能记忆系统的客户对话服务
无Redis依赖，使用内存锁管理并发
"""

import asyncio
import uuid
import json
from typing import Optional, Dict, Any
from contextlib import asynccontextmanager
from datetime import datetime
import time
import logging

from fastapi import FastAPI, HTTPException, BackgroundTasks, Path
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel
import uvicorn

# 导入核心模块
from core import CoreFlow, process_chat_request, process_parse_request
from config import get_settings
from utils.logger import get_logger
from utils.status_codes import ChatStatus, ErrorCode
from models.api_models import (
    ChatRequest, ChatResponse, HealthResponse,
    SystemStatus, MetricsResponse, ErrorResponse,
    InterruptRequest, InterruptResponse
)
from storage.supabase_client import get_supabase_client, close_supabase_client
from core.agent_key_manager import get_key_manager, close_key_manager
from core.client_cache import close_client_cache_manager
from core.lock_manager import get_lock_manager

logger = get_logger(__name__)
settings = get_settings()

@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理 - Serverless版本"""
    logger.info("启动Chat Agent Serverless服务")

    # 初始化Supabase连接
    try:
        supabase_client = await get_supabase_client()
        logger.info("Supabase连接初始化成功")
    except Exception as e:
        logger.error(f"Supabase连接失败: {str(e)}")
        raise

    # 初始化API Key管理器
    try:
        key_manager = await get_key_manager()
        logger.info("API Key管理器初始化成功")
    except Exception as e:
        logger.error(f"API Key管理器初始化失败: {str(e)}")
        raise

    # 初始化内存锁管理器
    try:
        lock_manager = await get_lock_manager()
        logger.info("内存锁管理器初始化成功")
    except Exception as e:
        logger.error(f"内存锁管理器初始化失败: {str(e)}")
        raise

    # 启动完成
    logger.info(f"Chat Agent Serverless服务启动完成 - {settings.app_name} v{settings.version}")
    logger.info(f"服务地址: http://{settings.host}:{settings.port}")
    logger.info(f"架构: 无Redis依赖，直接SSE流式推送")

    yield

    # 关闭时清理
    logger.info("🔄 正在关闭Chat Agent服务...")
    await close_client_cache_manager()  # 先关闭客户端缓存
    await close_key_manager()
    await close_supabase_client()
    logger.info("服务已安全关闭")

# 创建FastAPI应用
app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    description="基于直接SSE流式推送和智能记忆系统的客户对话服务 (Serverless版本)",
    lifespan=lifespan
)

# 配置CORS中间件
# 生产环境建议修改allow_origins为具体的前端域名
CORS_ORIGINS = [
    "*",  # 开发环境使用，生产环境请替换为具体域名
    # "http://localhost:3000",  # React 开发服务器
    # "http://localhost:8080",  # Vue 开发服务器
    # "https://yourdomain.com", # 生产环境域名
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=[
        "*",
        "Authorization",
        "Content-Type", 
        "X-Requested-With",
        "Accept",
        "Origin",
        "User-Agent",
        "DNT",
        "Cache-Control",
        "X-Mx-ReqToken",
        "Keep-Alive",
        "X-CSRF-Token"
    ],
    expose_headers=["*"],  # 允许前端访问的响应头
    max_age=86400  # 预检请求缓存时间（秒）
)

# 用户并发控制函数（基于内存锁 - Serverless版本）
async def check_and_mark_user_processing(user_key: str, session_id: str) -> tuple[bool, Optional[str]]:
    """
    检查并标记用户处理状态（内存锁）

    Args:
        user_key: 用户键 (uid:sid)
        session_id: 当前请求的session_id

    Returns:
        tuple[bool, Optional[str]]: (可以处理, 被打断的旧session_id)
    """
    try:
        lock_manager = await get_lock_manager()

        # 尝试获取锁
        acquired, old_holder = await lock_manager.acquire(user_key, session_id)

        if not acquired:
            logger.warning(f"用户 {user_key} 已在处理中（session: {old_holder}），拒绝新请求（session: {session_id}）")
            return False, None

        logger.info(f"用户 {user_key} 获得处理锁，session: {session_id}")
        return True, old_holder

    except Exception as e:
        logger.error(f"内存锁检查失败 {user_key}: {str(e)}")
        # 在失败的情况下，为了服务可用性，允许处理
        return True, None

async def unmark_user_processing(user_key: str, session_id: str):
    """
    取消用户处理标记（内存锁 - Serverless版本）

    Args:
        user_key: 用户键 (uid:sid)
        session_id: 当前请求的session_id
    """
    try:
        lock_manager = await get_lock_manager()

        # 释放锁
        released = await lock_manager.release(user_key, session_id)

        if released:
            logger.info(f"用户 {user_key} 锁已释放，session: {session_id}")
        else:
            logger.warning(f"用户 {user_key} 锁释放失败（可能已被其他session持有），session: {session_id}")

    except Exception as e:
        logger.error(f"内存锁释放失败 {user_key}:{session_id}: {str(e)}")
        # 锁释放失败不影响业务流程，只记录日志

async def mark_request_deprecated(request_key: str):
    """
    标记请求为废弃状态（内存标记 - Serverless版本）

    Args:
        request_key: 请求唯一标识 (uid:sid:session_id)
    """
    try:
        lock_manager = await get_lock_manager()

        # 标记为废弃
        await lock_manager.mark_deprecated(request_key)
        logger.info(f"标记请求为废弃: {request_key}")

    except Exception as e:
        logger.error(f"设置废弃标记失败 {request_key}: {str(e)}")

async def check_if_deprecated(request_key: str) -> bool:
    """
    检查请求是否被标记为废弃（内存检查 - Serverless版本）

    Args:
        request_key: 请求唯一标识 (uid:sid:session_id)

    Returns:
        bool: 是否被废弃
    """
    try:
        lock_manager = await get_lock_manager()

        # 检查是否废弃
        deprecated = await lock_manager.is_deprecated(request_key)
        if deprecated:
            logger.info(f"检测到废弃标记: {request_key}")
        return deprecated

    except Exception as e:
        logger.error(f"检查废弃标记失败 {request_key}: {str(e)}")
        return False

async def interrupt_user_request(uid: str, sid: str, target_session_id: Optional[str] = None) -> tuple[bool, str]:
    """
    打断用户请求：标记指定session为废弃并解除锁（内存锁 - Serverless版本）

    Args:
        uid: 用户ID
        sid: 销售ID
        target_session_id: 目标session_id，如果不提供则打断当前正在处理的session

    Returns:
        tuple[bool, str]: (是否成功打断, 消息)
    """
    user_key = f"{uid}:{sid}"

    try:
        lock_manager = await get_lock_manager()

        # 1. 获取当前正在处理的session_id
        current_session = lock_manager.get_lock_holder(user_key)

        if not current_session:
            return False, f"用户 {uid}:{sid} 当前没有正在处理的请求"

        # 2. 确定要打断的session_id
        if target_session_id:
            # 如果指定了目标session_id，检查是否匹配当前session
            if target_session_id != current_session:
                return False, f"指定的session_id {target_session_id} 不是当前正在处理的session {current_session}"
            session_to_interrupt = target_session_id
        else:
            # 如果没有指定，则打断当前session
            session_to_interrupt = current_session

        # 3. 标记指定session为废弃
        request_key = f"{uid}:{sid}:{session_to_interrupt}"
        await mark_request_deprecated(request_key)

        # 4. 通过LockManager打断
        await lock_manager.interrupt(user_key, session_to_interrupt)

        logger.info(f"成功打断用户请求: {user_key}, 被打断的session: {session_to_interrupt}")
        return True, f"成功打断 session {session_to_interrupt}"

    except Exception as e:
        error_msg = f"打断用户请求失败 {user_key}: {str(e)}"
        logger.error(error_msg)
        return False, error_msg

# API端点定义

@app.options("/{path:path}")
async def handle_cors_preflight(path: str):
    """处理CORS预检请求"""
    return JSONResponse(
        content={"message": "CORS preflight"},
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS, PATCH",
            "Access-Control-Allow-Headers": "*",
            "Access-Control-Allow-Credentials": "true",
            "Access-Control-Max-Age": "86400"
        }
    )

@app.post("/interrupt", response_model=InterruptResponse)
async def interrupt_request(request: InterruptRequest):
    """
    打断请求端点
    解除指定用户的处理锁并标记请求为废弃
    """
    uid = request.uid
    sid = request.sid
    
    logger.info(f"收到打断请求: {uid}:{sid}, 原因: {request.reason or '未提供'}")
    
    try:
        # 执行打断操作
        success, message = await interrupt_user_request(uid, sid, request.session_id)
        
        if success:
            return InterruptResponse(
                success=True,
                message=f"成功打断用户 {uid}:{sid} 的请求",
                uid=uid,
                sid=sid,
                timestamp=datetime.now()
            )
        else:
            return InterruptResponse(
                success=False,
                message=message,
                uid=uid,
                sid=sid,
                timestamp=datetime.now()
            )
            
    except Exception as e:
        logger.error(f"打断请求异常: {uid}:{sid} - {str(e)}")
        return InterruptResponse(
            success=False,
            message=f"打断请求异常: {str(e)}",
            uid=uid,
            sid=sid,
            timestamp=datetime.now()
        )

@app.get("/")
async def root():
    """根路径"""
    return {
        "service": settings.app_name,
        "version": settings.version,
        "features": [
            "智能客户对话",
            "直接SSE流式推送",
            "客户记忆系统",
            "内存锁并发控制",
            "个性化服务"
        ],
        "endpoints": [
            "/chat",
            "/chat/stream",
            "/parse", 
            "/health",
            "/status",
            "/metrics"
        ],
        "documentation": "/docs"
    }

@app.get("/health", response_model=HealthResponse)
@app.head("/health")
async def health_check():
    """快速健康检查 - 不执行慢速操作，支持 GET 和 HEAD 方法"""
    try:
        # 获取处理状态（从内存锁管理器）
        lock_manager = await get_lock_manager()
        active_customers = len(lock_manager._lock_holders)
        processing_customers = list(lock_manager._lock_holders.keys())

        # 检查Supabase连接
        supabase_connected = True
        try:
            supabase_client = await get_supabase_client()
            supabase_connected = supabase_client._client is not None
        except Exception:
            supabase_connected = False

        return HealthResponse(
            status="healthy",
            service=settings.app_name,
            version=settings.version,
            timestamp=datetime.now(),
            redis_connected=supabase_connected,  # 保持字段名兼容性
            active_customers=active_customers,
            processing_customers=processing_customers
        )

    except Exception as e:
        logger.error(f"健康检查失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"健康检查失败: {str(e)}")

@app.get("/health/deep")
async def deep_health_check():
    """深度健康检查 - 包含Supabase查询等慢速操作"""
    try:
        # 获取处理状态（从内存锁管理器）
        active_customers = 0
        processing_customers = []
        # 从内存锁管理器获取状态
        lock_manager = await get_lock_manager()
        active_customers = len(lock_manager._lock_holders)
        processing_customers = list(lock_manager._lock_holders.keys())

        # 深度Supabase检查 - 执行实际查询
        supabase_connected = False
        supabase_ping_time = 0.0
        try:
            start_time = time.time()
            supabase_client = await get_supabase_client()
            # 执行简单查询测试连接
            await supabase_client._client.table("biz_agent_config").select("id").limit(1).execute()
            supabase_connected = True
            supabase_ping_time = time.time() - start_time
        except Exception as e:
            logger.warning(f"Supabase连接检查失败: {str(e)}")

        return {
            "status": "healthy" if supabase_connected else "degraded",
            "service": settings.app_name,
            "version": settings.version,
            "timestamp": datetime.now().isoformat(),
            "redis_connected": supabase_connected,  # 保持字段名兼容性
            "supabase_connected": supabase_connected,
            "supabase_ping_time": f"{supabase_ping_time:.3f}s",
            "active_customers": active_customers,
            "processing_customers": processing_customers,
            "check_type": "deep"
        }
        
    except Exception as e:
        logger.error(f"深度健康检查失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"深度健康检查失败: {str(e)}")

@app.post("/chat", response_model=ChatResponse)
async def chat_non_stream(request: ChatRequest, background_tasks: BackgroundTasks):
    """
    非流式聊天端点
    完整的三步流程：Load Profile -> Chat Processor -> Store Profile
    """
    uid = request.uid
    sid = request.sid
    user_key = f"{uid}:{sid}"  # 使用组合键标识唯一的客服-客户关系
    session_id = request.session_id or str(uuid.uuid4())
    request_key = f"{uid}:{sid}:{session_id}"  # 完整的请求标识
    
    # 检查用户是否已在处理中
    can_process, old_session = await check_and_mark_user_processing(user_key, session_id)
    if not can_process:
        raise HTTPException(
            status_code=429,
            detail=f"客户 {uid} 与销售 {sid} 有请求正在处理中，请等待完成后再试"
        )
    
    try:
        logger.info(f"开始处理非流式聊天: {request_key}")
        
        # 构建请求数据
        request_data = {
            "uid": uid,
            "sid": sid,
            "agent_id": request.agent_id,
            "tenant_id": request.tenant_id,
            "message": request.message,
            "session_id": session_id,
            "image_urls": request.image_urls or [],
            "pdf_urls": request.pdf_urls or [],
            "context": request.context or {},
            "preferences": request.preferences or {}
        }
        
        # 执行核心流程
        result = await process_chat_request(request_data, parallel=False)
        
        # 检查是否被标记为废弃
        is_deprecated = await check_if_deprecated(request_key)
        
        # 构建响应
        if result.get("flow_completed"):
            if is_deprecated:
                # 被废弃的请求返回空内容
                response = ChatResponse(
                    response="",  # 被废弃返回空内容
                    status=ChatStatus.COMPLETED,
                    session_id=result.get("session_id"),
                    timestamp=datetime.now(),
                    metadata={
                        "tokens_used": 0,
                        "flow_duration": result.get("flow_duration", 0),
                        "processing_timestamp": result.get("processing_timestamp"),
                        "deprecated": True
                    }
                )
                logger.info(f"非流式聊天被废弃: {request_key}")
            else:
                # 正常的请求返回完整内容
                response = ChatResponse(
                    response=result.get("response_content", ""),
                    status=ChatStatus.COMPLETED,
                    session_id=result.get("session_id"),
                    timestamp=datetime.now(),
                    metadata={
                        "tokens_used": result.get("tokens_used", 0),
                        "flow_duration": result.get("flow_duration", 0),
                        "processing_timestamp": result.get("processing_timestamp"),
                        "deprecated": False
                    }
                )
                logger.info(f"非流式聊天完成: {request_key}")
            
            return response
        else:
            # 处理失败
            error_msg = result.get("flow_error", "未知错误")
            logger.error(f"非流式聊天失败: {uid}:{sid} - {error_msg}")
            raise HTTPException(status_code=500, detail=error_msg)
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"非流式聊天异常: {request_key} - {str(e)}")
        raise HTTPException(status_code=500, detail=f"处理聊天请求时发生错误: {str(e)}")
    
    finally:
        # 确保释放用户处理标记
        background_tasks.add_task(unmark_user_processing, user_key, session_id)

@app.post("/parse", response_model=ChatResponse)
async def parse_request(request: ChatRequest):
    """
    解析端点 - 使用response_format进行结构化输出
    完整的三步流程：Load Profile -> Parse Processor -> 无需Store（解析工具不存储）
    注意：解析接口不使用锁机制，可以并行处理多个解析请求
    """
    uid = request.uid
    sid = request.sid
    user_key = f"{uid}:{sid}"  # 使用组合键标识唯一的客服-客户关系
    session_id = request.session_id or str(uuid.uuid4())
    request_key = f"{uid}:{sid}:{session_id}"  # 完整的请求标识
    
    try:
        logger.info(f"开始处理解析请求: {request_key}")
        
        # 构建请求数据
        request_data = {
            "uid": uid,
            "sid": sid,
            "agent_id": request.agent_id,
            "tenant_id": request.tenant_id,
            "message": request.message,
            "session_id": session_id,
            "image_urls": request.image_urls or [],
            "pdf_urls": request.pdf_urls or [],
            "context": request.context or {},
            "preferences": request.preferences or {},
            "is_parse_mode": True  # 标记为解析模式
        }
        
        # 执行解析流程
        result = await process_parse_request(request_data)
        
        # 检查是否被标记为废弃
        is_deprecated = await check_if_deprecated(request_key)
        
        # 构建响应
        if result.get("flow_completed"):
            if is_deprecated:
                # 被废弃的请求返回空内容
                response = ChatResponse(
                    response="",  # 被废弃返回空内容
                    status=ChatStatus.COMPLETED,
                    session_id=result.get("session_id"),
                    timestamp=datetime.now(),
                    metadata={
                        "tokens_used": 0,
                        "flow_duration": result.get("flow_duration", 0),
                        "processing_timestamp": result.get("processing_timestamp"),
                        "response_format": result.get("response_format"),
                        "is_parse_result": True,
                        "deprecated": True
                    }
                )
                logger.info(f"解析请求被废弃: {request_key}")
            else:
                # 正常的请求返回完整内容
                response = ChatResponse(
                    response=result.get("response_content", ""),
                    status=ChatStatus.COMPLETED,
                    session_id=result.get("session_id"),
                    timestamp=datetime.now(),
                    metadata={
                        "tokens_used": result.get("tokens_used", 0),
                        "flow_duration": result.get("flow_duration", 0),
                        "processing_timestamp": result.get("processing_timestamp"),
                        "response_format": result.get("response_format"),
                        "is_parse_result": True,
                        "deprecated": False
                    }
                )
                logger.info(f"解析请求完成: {request_key}")
            
            return response
        else:
            # 处理失败
            error_msg = result.get("flow_error", "未知错误")
            logger.error(f"解析请求失败: {uid}:{sid} - {error_msg}")
            raise HTTPException(status_code=500, detail=error_msg)
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"解析请求异常: {uid}:{sid} - {str(e)}")
        raise HTTPException(status_code=500, detail=f"处理解析请求时发生错误: {str(e)}")

@app.post("/chat/stream")
async def stream_chat(request: ChatRequest):
    """
    流式聊天端点
    返回Server-Sent Events格式的流式响应
    """
    uid = request.uid
    sid = request.sid
    user_key = f"{uid}:{sid}"  # 使用组合键标识唯一的客服-客户关系
    session_id = request.session_id or str(uuid.uuid4())
    request_key = f"{uid}:{sid}:{session_id}"  # 完整的请求标识
    
    # 检查用户是否已在处理中
    can_process, old_session = await check_and_mark_user_processing(user_key, session_id)
    if not can_process:
        error_msg = f"客户 {uid} 与销售 {sid} 有请求正在处理中，请等待完成后再试"
        logger.warning(error_msg)
        
        # 返回错误的流式响应
        async def error_response():
            error_data = {
                'type': 'error', 
                'error': error_msg, 
                'uid': uid,
                'sid': sid,
                'timestamp': datetime.now().isoformat()
            }
            yield f"data: {json.dumps(error_data, ensure_ascii=False)}\n\n"
        
        return StreamingResponse(
            error_response(),
            media_type="text/plain",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "*",
                "Access-Control-Allow-Headers": "*",
                "Access-Control-Allow-Credentials": "true"
            }
        )
    
    # Serverless流式处理 - 直接从ChatProcessor获取流
    async def stream_with_cleanup():
        """Serverless流式响应生成器 - 无Redis中转"""
        try:
            logger.info(f"开始流式聊天处理: {uid}:{sid}")

            # 构建请求数据
            request_data = {
                "uid": uid,
                "sid": sid,
                "agent_id": request.agent_id,
                "tenant_id": request.tenant_id,
                "message": request.message,
                "session_id": session_id,
                "image_urls": request.image_urls or [],
                "pdf_urls": request.pdf_urls or [],
                "context": request.context or {},
                "preferences": request.preferences or {}
            }

            # 发送开始事件
            start_event = {
                "type": "start",
                "message": "开始处理客户请求",
                "uid": uid,
                "sid": sid,
                "session_id": session_id,
                "timestamp": datetime.now().isoformat()
            }
            yield f"data: {json.dumps(start_event, ensure_ascii=False)}\n\n"

            # Serverless流式处理：Load → Stream → Store
            from core.load_profile import LoadProfile
            from core.chat_processor import ChatProcessor
            from core.store_profile import StoreProfile

            # 步骤1: 加载Profile
            load_profile = LoadProfile()
            enhanced_data = await load_profile.process(request_data)

            # 步骤2: 流式处理AI对话
            chat_processor = ChatProcessor()
            async for chunk_data in chat_processor.process_stream(enhanced_data):
                # 直接yield chunk数据（SSE格式）
                yield f"data: {json.dumps(chunk_data, ensure_ascii=False)}\n\n"

            # 步骤3: 存储（在后台完成，不阻塞响应）
            # store_profile = StoreProfile()
            # await store_profile.process(enhanced_data)  # 可选：异步存储

            logger.info(f"流式聊天完成: {uid}:{sid}")

        except Exception as e:
            logger.error(f"流式聊天异常: {uid}:{sid} - {str(e)}")

            error_event = {
                "type": "error",
                "error": f"处理请求时发生错误: {str(e)}",
                "uid": uid,
                "sid": sid,
                "timestamp": datetime.now().isoformat()
            }
            yield f"data: {json.dumps(error_event, ensure_ascii=False)}\n\n"

        finally:
            # 确保取消用户处理标记
            await unmark_user_processing(user_key, session_id)
    
    return StreamingResponse(
        stream_with_cleanup(),
        media_type="text/plain",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "*",
            "Access-Control-Allow-Headers": "*",
            "Access-Control-Allow-Credentials": "true"
        }
    )

@app.get("/status", response_model=SystemStatus)
async def get_system_status():
    """获取系统状态 - Serverless版本"""
    try:
        # 从内存锁管理器获取连接状态
        lock_manager = await get_lock_manager()
        active_connections = len(lock_manager._lock_holders)

        # 系统运行时间（简化版）
        uptime = 0.0  # 这里可以记录服务启动时间来计算真实uptime

        return SystemStatus(
            uptime=uptime,
            memory_usage={
                "active_locks": active_connections,
                "memory_info": "Serverless - 内存锁管理"
            },
            redis_info={
                "version": "N/A - Serverless",
                "connected_clients": active_connections,
                "used_memory": 0
            },
            active_connections=active_connections,
            processed_conversations=0,  # 可以从数据库统计
            error_count=0,  # 可以维护错误计数器
            average_satisfaction=None
        )

    except Exception as e:
        logger.error(f"获取系统状态失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"获取系统状态失败: {str(e)}")

@app.get("/metrics", response_model=MetricsResponse)
async def get_metrics():
    """获取性能指标 - Serverless版本"""
    try:
        # 从内存锁管理器获取并发状态
        lock_manager = await get_lock_manager()
        concurrent_customers = len(lock_manager._lock_holders)

        return MetricsResponse(
            timestamp=datetime.now(),
            conversations_per_second=0.0,  # 需要实现统计逻辑
            average_response_time=0.0,     # 需要实现统计逻辑
            concurrent_customers=concurrent_customers,
            redis_operations_per_second=0.0,  # N/A for Serverless
            memory_usage_mb=0.0,  # 可以添加进程内存监控
            cpu_usage_percent=0.0,  # 需要系统资源监控
            customer_satisfaction_rate=None
        )

    except Exception as e:
        logger.error(f"获取性能指标失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"获取性能指标失败: {str(e)}")

@app.get("/stats")
async def get_stats():
    """获取处理统计信息 - Serverless版本"""
    # 从内存锁管理器获取状态
    active_users = 0
    processing_users = []
    try:
        lock_manager = await get_lock_manager()
        active_users = len(lock_manager._lock_holders)
        processing_users = list(lock_manager._lock_holders.keys())
    except Exception as e:
        logger.error(f"查询锁状态失败: {str(e)}")

    return {
        "service_stats": {
            "active_users": active_users,
            "processing_users": processing_users,
            "timestamp": datetime.now().isoformat()
        }
    }

# 异常处理
@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc: HTTPException):
    """HTTP异常处理器"""
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.status_code,
                "message": exc.detail,
                "timestamp": datetime.now().isoformat()
            }
        }
    )

@app.exception_handler(Exception)
async def general_exception_handler(request, exc: Exception):
    """通用异常处理器"""
    logger.error(f"未处理的异常: {str(exc)}")
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": 500,
                "message": "内部服务器错误",
                "timestamp": datetime.now().isoformat()
            }
        }
    )

def main():
    """主函数"""
    print(f"🌊 启动 {settings.app_name} v{settings.version}")
    print("="*60)
    print("📖 Chat Agent特性:")
    print("   ✅ 直接SSE流式推送 - 低延迟响应")
    print("   ✅ 智能记忆系统 - 个性化客户服务")
    print("   ✅ 内存锁并发控制 - 单实例高性能")
    print("   ✅ 三步处理流程 - Load → Process → Store")
    print()
    print("🔗 API端点:")
    print(f"   💬 聊天接口: POST http://{settings.host}:{settings.port}/chat")
    print(f"   🌊 流式接口: POST http://{settings.host}:{settings.port}/chat/stream")
    print(f"   🔍 解析接口: POST http://{settings.host}:{settings.port}/parse")
    print(f"   ❤️ 健康检查: GET http://{settings.host}:{settings.port}/health")
    print(f"   📊 系统状态: GET http://{settings.host}:{settings.port}/status")
    print(f"   📈 性能指标: GET http://{settings.host}:{settings.port}/metrics")
    print(f"   📚 API文档: http://{settings.host}:{settings.port}/docs")
    print()
    print("💡 配置信息:")
    print(f"   Supabase: {settings.supabase.url}")
    print(f"   PostgreSQL: {settings.postgresql.host}:{settings.postgresql.port}")
    print(f"   API配置: 从数据库动态读取")
    print(f"   并发控制: 最大{settings.concurrency.max_concurrent_users}用户")
    print()
    
    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        log_level=settings.monitoring.log_level.lower(),
        timeout_keep_alive=120,
        timeout_graceful_shutdown=30
    )

if __name__ == "__main__":
    main() 