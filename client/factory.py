"""
LLM客户端工厂
根据不同的provider类型创建对应的客户端实例
"""

from typing import Dict, Any, Optional, List, Union
from .base_client import BaseLLMClient
from .openai_client import OpenAIClient
from .qwen_client import QwenClient
from utils.logger import get_logger

logger = get_logger(__name__)

class ClientFactory:
    """LLM客户端工厂类"""
    
    # 支持的provider映射
    PROVIDER_MAPPING = {
        "openai": OpenAIClient,
        "qwen": QwenClient,
        # 后续可以添加更多provider
        "gpt": OpenAIClient,  # 别名
        "chatgpt": OpenAIClient,  # 别名
        "tongyi": QwenClient,  # 别名
        "通义千问": QwenClient,  # 中文别名
    }
    
    @classmethod
    def get_supported_providers(cls) -> List[str]:
        """获取支持的provider列表"""
        return list(set(cls.PROVIDER_MAPPING.values()))
    
    @classmethod
    def is_provider_supported(cls, provider: str) -> bool:
        """检查provider是否支持"""
        return provider.lower() in cls.PROVIDER_MAPPING
    
    @classmethod
    async def create_client(
        cls,
        provider: str,
        api_key: str,
        model: str,
        base_url: Optional[str] = None,
        mcp_urls: Optional[Union[str, List[str]]] = None,
        **kwargs
    ) -> BaseLLMClient:
        """
        创建LLM客户端实例
        
        Args:
            provider: provider类型 (如 "openai", "qwen")
            api_key: API密钥
            model: 模型名称
            base_url: API基础URL（可选）
            mcp_urls: MCP服务URL列表（可选）
            **kwargs: 其他客户端参数
            
        Returns:
            BaseLLMClient: 客户端实例
            
        Raises:
            ValueError: 当provider不支持时
            Exception: 客户端创建失败时
        """
        provider_lower = provider.lower().strip()
        
        if not cls.is_provider_supported(provider_lower):
            supported = list(cls.PROVIDER_MAPPING.keys())
            raise ValueError(f"不支持的provider: {provider}. 支持的provider: {supported}")
        
        client_class = cls.PROVIDER_MAPPING[provider_lower]
        
        logger.debug(f"创建{provider}客户端: {client_class.__name__}")
        logger.debug(f"   - 模型: {model}")
        logger.debug(f"   - Base URL: {base_url}")
        logger.debug(f"   - MCP URLs: {mcp_urls}")
        
        try:
            # 准备客户端参数
            client_kwargs = {
                "api_key": api_key,
                "model": model,
                **kwargs
            }
            
            # 添加可选参数
            if base_url:
                client_kwargs["base_url"] = base_url
            
            if mcp_urls:
                client_kwargs["mcp_urls"] = mcp_urls
            
            # 创建客户端实例
            client = client_class(**client_kwargs)
            
            logger.debug(f"{provider}客户端创建成功")
            return client
            
        except Exception as e:
            logger.error(f"{provider}客户端创建失败: {str(e)}")
            raise Exception(f"创建{provider}客户端失败: {str(e)}") from e
    
    @classmethod
    def get_provider_config_mapping(cls) -> Dict[str, str]:
        """
        获取provider与配置字段的映射关系
        
        Returns:
            Dict[str, str]: provider -> config_key的映射
        """
        return {
            "openai": "openai",
            "qwen": "qwen",
            "gpt": "openai",
            "chatgpt": "openai",
            "tongyi": "qwen",
            "通义千问": "qwen"
        }
    
    @classmethod
    def get_config_key_for_provider(cls, provider: str) -> str:
        """
        根据provider获取对应的配置键
        
        Args:
            provider: provider名称
            
        Returns:
            str: 配置键名称
            
        Raises:
            ValueError: 当provider不支持时
        """
        provider_lower = provider.lower().strip()
        config_mapping = cls.get_provider_config_mapping()
        
        if provider_lower not in config_mapping:
            supported = list(config_mapping.keys())
            raise ValueError(f"不支持的provider: {provider}. 支持的provider: {supported}")
        
        return config_mapping[provider_lower] 