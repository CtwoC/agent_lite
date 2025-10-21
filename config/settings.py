"""
Chat Agent配置管理 - Serverless版本
包含PostgreSQL、OpenAI、记忆系统等所有配置选项
已移除Redis依赖，适配Supabase部署
"""

import os
import sys
from typing import Optional, List
from pydantic_settings import BaseSettings
from pydantic import Field

def check_required_env_vars():
    """检查必需的环境变量并提供友好的错误提示"""
    required_vars = {
        "SUPABASE_URL": "Supabase项目URL（从 Supabase Dashboard -> Settings -> API 获取）",
        "SUPABASE_ANON_KEY": "Supabase匿名密钥（从 Supabase Dashboard -> Settings -> API 获取）",
        # POSTGRESQL_PASSWORD 已移除 - 这是遗留配置，实际不需要
        # API Key现在从数据库动态获取，不再依赖环境变量
    }
    
    missing_vars = []
    for var_name, description in required_vars.items():
        if not os.getenv(var_name):
            missing_vars.append(f"  - {var_name}: {description}")
    
    if missing_vars:
        print("❌ 环境变量检查失败！")
        print("\n缺少以下必需的环境变量：")
        for var_info in missing_vars:
            print(var_info)
        
        print("\n请按以下方式设置环境变量：")
        print("\n🔧 方式1：在命令行中设置")
        print("Windows PowerShell:")
        for var_name in required_vars.keys():
            if var_name not in os.environ:
                print(f"  $env:{var_name}=\"your_value_here\"")
        
        print("\nWindows CMD:")
        for var_name in required_vars.keys():
            if var_name not in os.environ:
                print(f"  set {var_name}=your_value_here")
        
        print("\nLinux/Mac:")
        for var_name in required_vars.keys():
            if var_name not in os.environ:
                print(f"  export {var_name}=\"your_value_here\"")
        
        print("\n🔧 方式2：创建 .env 文件")
        print("在项目根目录创建 .env 文件，内容如下：")
        for var_name in required_vars.keys():
            if var_name not in os.environ:
                print(f"  {var_name}=your_value_here")
        
        print("\n💡 提示：")
        print("  - 获取Supabase配置：https://app.supabase.com -> 你的项目 -> Settings -> API")
        print("  - API Key现在从数据库动态获取，无需设置环境变量")
        print("  - 设置环境变量后请重新启动程序")
        
        sys.exit(1)

class SupabaseSettings(BaseSettings):
    """Supabase配置"""
    url: str = Field(default="", description="Supabase项目URL（必填，从环境变量获取）")
    anon_key: str = Field(default="", description="Supabase匿名密钥（必填，从环境变量获取）")

    class Config:
        env_prefix = "SUPABASE_"

class MySQLSettings(BaseSettings):
    """MySQL配置（已废弃）"""
    host: str = Field(default="rm-uf6460x8sj8242fn64o.mysql.rds.aliyuncs.com", description="MySQL主机地址")
    port: int = Field(default=3306, description="MySQL端口")
    user: str = Field(default="yj_app", description="MySQL用户名")
    password: str = Field(default="", description="MySQL密码")
    database: str = Field(default="ml_chat", description="MySQL数据库名")
    charset: str = Field(default="utf8mb4", description="字符集")
    
    # 连接池配置
    max_connections: int = Field(default=20, description="最大连接数")
    min_connections: int = Field(default=1, description="最小连接数")

    class Config:
        env_prefix = "MYSQL_"

class PostgreSQLSettings(BaseSettings):
    """PostgreSQL配置 - 已废弃，仅用于日志显示"""
    host: str = Field(default="", description="PostgreSQL主机地址（已废弃）")
    port: int = Field(default=5432, description="PostgreSQL端口")
    user: str = Field(default="postgres", description="PostgreSQL用户名")
    password: str = Field(default="", description="PostgreSQL密码（已废弃）")
    database: str = Field(default="postgres", description="PostgreSQL数据库名")

    # 连接池配置（已废弃）
    max_connections: int = Field(default=10, description="最大连接数")
    min_connections: int = Field(default=1, description="最小连接数")

    class Config:
        env_prefix = "POSTGRESQL_"

class OpenAISettings(BaseSettings):
    """OpenAI配置"""
    api_key: Optional[str] = Field(default=None, description="OpenAI API密钥（现在从数据库动态获取）")
    base_url: Optional[str] = Field(default="https://api.openai.com/v1", description="API基础URL")
    model: str = Field(default="gpt-4.1", description="默认模型")
    max_tokens: int = Field(default=2000, description="最大token数")
    temperature: float = Field(default=0.7, description="创造性参数")
    timeout: int = Field(default=60, description="请求超时时间")
    
    class Config:
        env_prefix = "OPENAI_"

class QwenSettings(BaseSettings):
    """Qwen配置"""
    api_key: Optional[str] = Field(default=None, description="Qwen API密钥")
    base_url: str = Field(default="https://dashscope.aliyuncs.com/compatible-mode/v1", description="API基础URL")
    model: str = Field(default="qwen-max", description="默认模型")
    max_tokens: int = Field(default=2000, description="最大token数")
    temperature: float = Field(default=0.7, description="创造性参数")
    timeout: int = Field(default=60, description="请求超时时间")
    
    class Config:
        env_prefix = "QWEN_"

class MemorySettings(BaseSettings):
    """客户记忆系统配置"""
    max_history_length: int = Field(default=20, description="最大对话历史长度")
    context_window_size: int = Field(default=4000, description="上下文窗口大小(tokens)")
    compression_threshold: float = Field(default=0.8, description="压缩阈值")
    enable_personalization: bool = Field(default=True, description="启用个性化")
    enable_learning: bool = Field(default=True, description="启用学习功能")
    
    # 记忆类型权重
    short_term_weight: float = Field(default=1.0, description="短期记忆权重")
    long_term_weight: float = Field(default=0.5, description="长期记忆权重")
    preference_weight: float = Field(default=0.3, description="偏好权重")
    
    class Config:
        env_prefix = "MEMORY_"

class ConcurrencySettings(BaseSettings):
    """并发控制配置"""
    max_concurrent_users: int = Field(default=100, description="最大并发客户数")
    max_requests_per_user: int = Field(default=1, description="每客户最大请求数")
    request_timeout: int = Field(default=300, description="请求超时时间")
    cleanup_interval: int = Field(default=60, description="清理间隔(秒)")
    
    class Config:
        env_prefix = "CONCURRENCY_"

class StreamSettings(BaseSettings):
    """流式处理配置 - Serverless直推模式"""
    chunk_size: int = Field(default=50, description="chunk缓存大小")
    enable_compression: bool = Field(default=False, description="启用内容压缩")

    class Config:
        env_prefix = "STREAM_"

class MonitoringSettings(BaseSettings):
    """监控配置"""
    enable_metrics: bool = Field(default=True, description="启用指标收集")
    metrics_port: int = Field(default=9090, description="指标端口")
    log_level: str = Field(default="INFO", description="日志级别")
    enable_health_check: bool = Field(default=True, description="启用健康检查")
    
    class Config:
        env_prefix = "MONITORING_"

class AppSettings(BaseSettings):
    """应用主配置 - Serverless版本"""
    app_name: str = Field(default="Chat Agent Serverless", description="应用名称")
    version: str = Field(default="2.0.0-serverless", description="版本号")
    debug: bool = Field(default=False, description="调试模式")
    host: str = Field(default="0.0.0.0", description="服务主机")
    port: int = Field(default=8183, description="服务端口")

    # 子配置
    supabase: SupabaseSettings = Field(default_factory=SupabaseSettings)
    postgresql: PostgreSQLSettings = Field(default_factory=PostgreSQLSettings)
    openai: OpenAISettings = Field(default_factory=OpenAISettings)
    qwen: QwenSettings = Field(default_factory=QwenSettings)
    memory: MemorySettings = Field(default_factory=MemorySettings)
    concurrency: ConcurrencySettings = Field(default_factory=ConcurrencySettings)
    stream: StreamSettings = Field(default_factory=StreamSettings)
    monitoring: MonitoringSettings = Field(default_factory=MonitoringSettings)

    class Config:
        env_file = ".env"
        case_sensitive = False

def create_settings() -> AppSettings:
    """创建配置实例，包含环境变量检查"""
    try:
        # 先检查必需的环境变量
        check_required_env_vars()
        
        # 创建配置实例
        return AppSettings()
    except Exception as e:
        # 配置初始化错误
        print(f"❌ 配置初始化失败：{e}")
        print("\n💡 提示：API Key 现在从数据库动态获取，不再依赖环境变量")
        sys.exit(1)

# 全局配置实例
settings = create_settings()

def get_settings() -> AppSettings:
    """获取配置实例"""
    return settings 