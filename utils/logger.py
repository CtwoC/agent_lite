"""
日志工具模块
提供结构化日志功能，同时输出到控制台和数据库
"""

import logging
import sys
import asyncio
import os
from typing import Optional
from datetime import datetime


class DatabaseHandler(logging.Handler):
    """数据库日志处理器 - 异步写入数据库"""
    
    def __init__(self):
        super().__init__()
        # 延迟导入避免循环依赖，使用环境变量或从settings获取端口
        try:
            from config import get_settings
            settings = get_settings()
            self.instance_id = str(settings.port)
        except ImportError:
            # 如果无法导入settings，使用环境变量作为后备
            self.instance_id = os.environ.get('PORT', '8183')
        self._queue = asyncio.Queue()
        self._task = None
        self._loop = None
    
    def emit(self, record):
        """发送日志记录"""
        try:
            # 格式化日志记录
            log_data = {
                'timestamp': datetime.fromtimestamp(record.created),
                'level': record.levelname,
                'logger_name': record.name,
                'message': self.format(record),
                'instance_id': self.instance_id
            }
            
            # 异步写入数据库
            asyncio.create_task(self._write_to_db(log_data))
            
        except Exception:
            # 数据库写入失败不影响正常日志输出
            self.handleError(record)
    
    async def _write_to_db(self, log_data):
        """异步写入数据库 - Serverless版本暂时禁用日志入库"""
        try:
            # Serverless版本：日志写入数据库功能已禁用
            # 如需启用，可使用Supabase客户端
            # from storage.supabase_client import get_supabase_client
            # client = await get_supabase_client()
            # await client.insert('biz_agent_logs', log_data)
            pass

        except Exception:
            # 静默失败，不影响日志输出
            pass


def get_logger(name: str, level: Optional[str] = None, enable_db: bool = True) -> logging.Logger:
    """获取配置好的logger实例
    
    Args:
        name: logger名称
        level: 日志级别
        enable_db: 是否启用数据库日志存储
    """
    
    logger = logging.getLogger(name)
    
    if not logger.handlers:  # 避免重复添加handler
        # 设置日志级别
        log_level = getattr(logging, (level or "INFO").upper())
        logger.setLevel(log_level)
        
        # 创建console handler
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(log_level)
        
        # 创建formatter
        formatter = logging.Formatter(
            fmt='%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        console_handler.setFormatter(formatter)
        
        # 添加console handler
        logger.addHandler(console_handler)
        
        # 添加数据库handler（如果启用）
        if enable_db:
            try:
                db_handler = DatabaseHandler()
                db_handler.setLevel(log_level)
                db_handler.setFormatter(formatter)
                logger.addHandler(db_handler)
            except Exception:
                # 数据库handler初始化失败时静默忽略
                pass
        
        # 防止日志传播到root logger
        logger.propagate = False
    
    return logger 