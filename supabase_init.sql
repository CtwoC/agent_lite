-- =====================================================
-- Supabase数据库初始化SQL脚本
-- 使用方法：复制此文件内容到Supabase Dashboard -> SQL Editor 中执行
-- =====================================================

-- 1. biz_agent_api_key - API Key池
-- =====================================================
DROP TABLE IF EXISTS biz_agent_api_key CASCADE;
CREATE TABLE biz_agent_api_key(
    id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
    provider varchar(32) NOT NULL,
    api_key varchar(255) NOT NULL,
    status smallint NOT NULL DEFAULT 1,
    usage_count integer DEFAULT 0,
    last_used_time timestamp without time zone,
    error_count integer DEFAULT 0,
    created_time timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_time timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(id)
);

COMMENT ON TABLE biz_agent_api_key IS 'API Key池';
COMMENT ON COLUMN biz_agent_api_key.provider IS '模型提供商，如 openai、qwen';
COMMENT ON COLUMN biz_agent_api_key.api_key IS 'API Key';
COMMENT ON COLUMN biz_agent_api_key.status IS '状态：0-禁用 1-启用';
COMMENT ON COLUMN biz_agent_api_key.usage_count IS '使用次数';

CREATE INDEX idx_api_key_provider ON biz_agent_api_key(provider);
CREATE INDEX idx_api_key_status ON biz_agent_api_key(status);

-- =====================================================
-- 2. biz_agent_config - Agent基础配置表
-- =====================================================
DROP TABLE IF EXISTS biz_agent_config CASCADE;
CREATE TABLE biz_agent_config(
    id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
    agent_name varchar(100) NOT NULL,
    description text,
    model_provider varchar(32) NOT NULL DEFAULT 'openai',
    model_name varchar(64) NOT NULL DEFAULT 'gpt-4',
    api_base_url varchar(255) DEFAULT 'https://api.openai.com/v1',
    max_tokens integer DEFAULT 2000,
    temperature numeric DEFAULT 0.70,
    mcp_ids json,
    status smallint NOT NULL DEFAULT 1,
    created_time timestamp without time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_time timestamp without time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    tenant_id integer NOT NULL DEFAULT 1,
    api_key_ids json,
    agent_type varchar(255) DEFAULT 'chat',
    PRIMARY KEY(id)
);

COMMENT ON TABLE biz_agent_config IS 'Agent基础配置表';
COMMENT ON COLUMN biz_agent_config.agent_name IS 'Agent名称';
COMMENT ON COLUMN biz_agent_config.model_provider IS '模型提供商';
COMMENT ON COLUMN biz_agent_config.api_key_ids IS '可用API Key的ID列表';
COMMENT ON COLUMN biz_agent_config.mcp_ids IS '关联的MCP服务ID列表';

CREATE INDEX idx_agent_config_status ON biz_agent_config(status);

-- =====================================================
-- 3. biz_agent_prompt - Agent Prompt版本表
-- =====================================================
DROP TABLE IF EXISTS biz_agent_prompt CASCADE;
CREATE TABLE biz_agent_prompt(
    id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
    agent_id bigint NOT NULL,
    version varchar(32) NOT NULL,
    title varchar(200) NOT NULL,
    content text NOT NULL,
    remark text,
    status smallint NOT NULL DEFAULT 1,
    created_time timestamp without time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_time timestamp without time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    response_format json,
    PRIMARY KEY(id)
);

CREATE INDEX idx_agent_prompt_agent_id ON biz_agent_prompt(agent_id);
CREATE UNIQUE INDEX uk_agent_version ON biz_agent_prompt(agent_id, version);

COMMENT ON TABLE biz_agent_prompt IS 'Agent Prompt版本表';
COMMENT ON COLUMN biz_agent_prompt.agent_id IS 'Agent ID';
COMMENT ON COLUMN biz_agent_prompt.version IS '版本号';
COMMENT ON COLUMN biz_agent_prompt.response_format IS '不为空时，content必须包含"json"';

-- =====================================================
-- 4. biz_agent_prompt_env - Agent环境版本配置表
-- =====================================================
DROP TABLE IF EXISTS biz_agent_prompt_env CASCADE;
CREATE TABLE biz_agent_prompt_env(
    id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
    agent_id bigint NOT NULL,
    env_code varchar(32) NOT NULL,
    active_version varchar(32) NOT NULL,
    switch_time timestamp without time zone,
    created_time timestamp without time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_time timestamp without time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(id)
);

CREATE UNIQUE INDEX uk_agent_env ON biz_agent_prompt_env(agent_id, env_code);

COMMENT ON TABLE biz_agent_prompt_env IS 'Agent环境版本配置表';
COMMENT ON COLUMN biz_agent_prompt_env.env_code IS '环境标识:dev,test,prod';
COMMENT ON COLUMN biz_agent_prompt_env.active_version IS '生效版本号';

-- =====================================================
-- 5. biz_agent_mcp - MCP服务配置表
-- =====================================================
DROP TABLE IF EXISTS biz_agent_mcp CASCADE;
CREATE TABLE biz_agent_mcp(
    id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
    mcp_name varchar(100) NOT NULL,
    mcp_url varchar(255) NOT NULL,
    description text,
    tools json,
    resources json,
    prompts json,
    timeout_seconds integer DEFAULT 30,
    retry_count smallint DEFAULT 3,
    status smallint NOT NULL DEFAULT 1,
    created_time timestamp without time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_time timestamp without time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(id)
);

CREATE INDEX idx_mcp_status ON biz_agent_mcp(status);

COMMENT ON TABLE biz_agent_mcp IS 'MCP服务配置表';
COMMENT ON COLUMN biz_agent_mcp.mcp_name IS 'MCP服务名称';
COMMENT ON COLUMN biz_agent_mcp.tools IS '提供的工具列表';

-- =====================================================
-- 6. biz_agent_conversation - Agent对话记录表
-- =====================================================
DROP TABLE IF EXISTS biz_agent_conversation CASCADE;
CREATE TABLE biz_agent_conversation(
    id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
    agent_id bigint NOT NULL,
    uid varchar(64) NOT NULL,
    sid varchar(64) NOT NULL,
    user_message text NOT NULL,
    agent_message text,
    thinking_process json,
    tokens_used json,
    prompt_version varchar(32),
    processing_time integer,
    created_time timestamp without time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(id)
);

CREATE INDEX idx_conversation_agent_id ON biz_agent_conversation(agent_id);
CREATE INDEX idx_conversation_created_time ON biz_agent_conversation(created_time);
CREATE INDEX idx_conversation_uid_sid_agent ON biz_agent_conversation(uid, sid, agent_id);

COMMENT ON TABLE biz_agent_conversation IS 'Agent对话记录表';
COMMENT ON COLUMN biz_agent_conversation.agent_id IS 'Agent ID';
COMMENT ON COLUMN biz_agent_conversation.uid IS '客户ID';
COMMENT ON COLUMN biz_agent_conversation.sid IS '销售ID';
COMMENT ON COLUMN biz_agent_conversation.thinking_process IS '完整的思考和工具调用过程';

-- =====================================================
-- 7. biz_chat_content - 聊天记录表（兼容旧代码）
-- =====================================================
DROP TABLE IF EXISTS biz_chat_content CASCADE;
CREATE TABLE biz_chat_content(
    id_ bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
    content_ varchar(500),
    biz_user_id bigint,
    customer_id bigint,
    direction_ integer,
    is_agent integer DEFAULT 0,
    is_delete smallint NOT NULL DEFAULT 0,
    create_time timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    update_time timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    create_user_id bigint,
    update_user_id bigint,
    tenant_id bigint DEFAULT -1,
    PRIMARY KEY(id_)
);

COMMENT ON TABLE biz_chat_content IS '聊天记录表';
COMMENT ON COLUMN biz_chat_content.direction_ IS '聊天方向（1.聊天人发起，2.客户发起）';
COMMENT ON COLUMN biz_chat_content.is_agent IS '是否AI生成';

CREATE INDEX idx_chat_content_user ON biz_chat_content(biz_user_id, customer_id);
CREATE INDEX idx_chat_content_time ON biz_chat_content(create_time);

-- =====================================================
-- 8. 创建自动更新时间触发器
-- =====================================================
CREATE OR REPLACE FUNCTION update_updated_time_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_time = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- 为需要的表添加触发器
CREATE TRIGGER trigger_update_agent_api_key
    BEFORE UPDATE ON biz_agent_api_key
    FOR EACH ROW EXECUTE FUNCTION update_updated_time_column();

CREATE TRIGGER trigger_update_agent_config
    BEFORE UPDATE ON biz_agent_config
    FOR EACH ROW EXECUTE FUNCTION update_updated_time_column();

CREATE TRIGGER trigger_update_agent_prompt
    BEFORE UPDATE ON biz_agent_prompt
    FOR EACH ROW EXECUTE FUNCTION update_updated_time_column();

CREATE TRIGGER trigger_update_agent_prompt_env
    BEFORE UPDATE ON biz_agent_prompt_env
    FOR EACH ROW EXECUTE FUNCTION update_updated_time_column();

CREATE TRIGGER trigger_update_agent_mcp
    BEFORE UPDATE ON biz_agent_mcp
    FOR EACH ROW EXECUTE FUNCTION update_updated_time_column();

-- =====================================================
-- 9. 插入示例数据
-- =====================================================

-- 插入默认Agent配置
INSERT INTO biz_agent_config (agent_name, description, model_provider, model_name, tenant_id, status)
VALUES ('默认AI助手', '通用AI对话助手', 'openai', 'gpt-4', 1, 1);

-- 插入默认Prompt (agent_id=1)
INSERT INTO biz_agent_prompt (agent_id, version, title, content, status)
VALUES
    (1, 'v1.0.0', '默认系统提示词', '你是一个专业的AI助手，能够为用户提供优质的服务和支持。请用中文回复，保持友好和专业的态度。', 1);

-- 插入环境配置
INSERT INTO biz_agent_prompt_env (agent_id, env_code, active_version, switch_time)
VALUES
    (1, 'prod', 'v1.0.0', CURRENT_TIMESTAMP),
    (1, 'test', 'v1.0.0', CURRENT_TIMESTAMP),
    (1, 'dev', 'v1.0.0', CURRENT_TIMESTAMP);

-- =====================================================
-- 完成！
-- =====================================================
SELECT 'Database initialization completed successfully!' AS status;
