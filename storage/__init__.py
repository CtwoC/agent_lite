# Storage components package - Serverless版本
# 使用Supabase客户端替代PostgreSQL和Redis
from .supabase_client import (
    get_supabase_client,
    close_supabase_client,
    # 兼容性别名
    get_postgresql_client,
    close_postgresql_client
)

__all__ = [
    "get_supabase_client",
    "close_supabase_client",
    # 兼容性导出（指向Supabase客户端）
    "get_postgresql_client",
    "close_postgresql_client"
]