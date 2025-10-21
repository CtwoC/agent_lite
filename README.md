# 🤖 Chat Agent Serverless - 智能对话系统

> 基于 Supabase + 直接SSE流式推送的 Serverless 智能对话系统
> 无Redis依赖，一键部署到Render.com

## ✨ **Serverless版本特性**

- 🚀 **零依赖部署**: 无需Redis，仅依赖Supabase PostgreSQL
- ⚡ **直接流式推送**: SSE直推模式，无中间存储
- 🔒 **内存锁管理**: 单实例内存锁，适合Serverless环境
- 💰 **完全免费**: 部署到Render.com免费计划
- 🌐 **快速启动**: 一键部署，5分钟上线

## 🚀 **快速部署到Render**

### 步骤1: 准备仓库

1. Fork本仓库到你的GitHub账号（如果是私有仓库，确保不要暴露敏感信息）
2. 登录 [Render.com](https://render.com)
3. 点击 "New +" → "Web Service"
4. 连接你的GitHub仓库

### 步骤2: 配置环境变量（重要！🔒）

⚠️ **安全提醒**: 所有敏感信息必须在 Render Dashboard 手动配置，不要硬编码在代码中！

在 Render Dashboard → 你的服务 → Environment 中添加以下变量：

```bash
# === 必填：Supabase 配置 ===
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_ANON_KEY=eyJhb...  # 从Supabase获取的anon key

# === 可选：自定义 OpenAI API ===
OPENAI_BASE_URL=https://your-custom-api.com/v1  # 留空则使用默认官方API
```

**如何获取 Supabase 配置**:
1. 登录 [Supabase Dashboard](https://app.supabase.com)
2. 进入你的项目 → Settings → API
3. 复制 `URL` 和 `anon/public key`
4. 复制 Database 主机地址

## 🏃 **本地开发**

### 1. 环境准备

```bash
# 克隆仓库
git clone <your-repo>
cd agent_lite

# 安装依赖
pip install -r requirements.txt

# 设置环境变量
export POSTGRESQL_PASSWORD="agent@lite"
```

### 2. 数据库初始化

```bash
# 已提供初始化SQL脚本
# 在Supabase Dashboard中执行 supabase_init.sql
# 或使用验证脚本测试连接
python test_supabase_client.py
```

### 3. 启动服务

```bash
# 开发模式
python main.py

# 或使用uvicorn
uvicorn main:app --host 0.0.0.0 --port 8183 --reload
```

## 📊 **API 接口**

### **对话接口**

**流式对话（推荐）**
```bash
POST /chat/stream
Content-Type: application/json

{
    "message": "你好，我想了解抗衰老项目",
    "uid": "123456",
    "sid": "789001",
    "agent_id": 1,
    "image_urls": ["https://example.com/image.jpg"],  # 可选
    "pdf_urls": ["https://example.com/doc.pdf"]       # 可选
}

# 返回 Server-Sent Events
data: {"type": "chunk", "content": "你好！"}
data: {"type": "chunk", "content": "我是专业的美容顾问..."}
data: {"type": "stream_complete", "session_id": "xxx"}
```

**非流式对话**
```bash
POST /chat
Content-Type: application/json

{
    "message": "你好",
    "uid": "123456",
    "sid": "789001",
    "agent_id": 1
}
```

**打断请求**
```bash
POST /interrupt
Content-Type: application/json

{
    "uid": "123456",
    "sid": "789001",
    "reason": "用户主动停止对话"
}
```

**结构化解析**
```bash
POST /parse
Content-Type: application/json

{
    "message": "客户姓名：李小姐，年龄：28岁",
    "uid": "123456",
    "sid": "789001",
    "agent_id": 1
}
```

### **系统监控**
```bash
GET /health          # 健康检查
GET /health/deep     # 深度健康检查
GET /status          # 系统状态
GET /metrics         # 性能指标
```

## 🤖 **Agent 配置**

### **配置步骤**

1. **配置Agent基本信息** (`biz_agent_config`表)
   - `agent_name`: Agent名称
   - `model_provider`: openai/qwen等
   - `model_name`: 模型名称
   - `api_key_ids`: API Key列表（JSON数组）

2. **添加Prompt内容** (`biz_agent_prompt`表)
   - `agent_id`: 关联Agent
   - `version`: 版本号
   - `content`: Prompt内容

3. **激活Prompt版本** (`biz_agent_prompt_env`表)
   - `agent_id`: 关联Agent
   - `env_code`: prod/test/dev
   - `active_version`: 生效版本号

## 🎯 **核心特性**

### **Serverless架构**
- ✅ 无Redis依赖，简化部署
- ✅ 直接SSE流式推送
- ✅ 内存锁管理并发
- ✅ Supabase异步客户端

### **智能对话**
- 🧠 客户对话历史管理
- 🔑 动态API Key负载均衡
- 📝 System Prompt版本控制
- 🎨 多模态支持（图片、PDF）
- 📄 结构化输出（JSON Schema）

### **降级策略**
```
Agent X配置 → Agent 1配置 → 硬编码默认值
```

## 🏗️ **系统架构**

### **Serverless处理流程**
```
客户请求 → LoadProfile → ChatProcessor → StoreProfile → 响应客户
              ↓             ↓              ↓
         Supabase数据库  直接SSE推送   Supabase存储
              ↓             ↓              ↓
         Agent配置加载   AI流式生成    对话记录保存
```

### **vs 企业版对比**

| 特性 | 企业版 | Serverless版 |
|------|--------|--------------|
| 依赖 | Redis + PostgreSQL | 仅Supabase |
| 流式推送 | Redis中转 | 直接SSE推送 |
| 并发控制 | Redis分布式锁 | 内存锁 |
| 部署成本 | 需多个服务 | 完全免费 |
| 适用场景 | 高并发企业 | 个人/小型项目 |

## 📁 **项目结构**

```
agent_lite/
├── main.py                    # FastAPI应用入口（已改造）
├── requirements.txt           # 精简依赖（无Redis）
├── render.yaml               # Render部署配置
├── supabase_init.sql         # 数据库初始化脚本
├── core/                     # 核心业务逻辑
│   ├── load_profile.py       # 客户资料加载（去除Redis）
│   ├── chat_processor.py     # 对话处理（直接yield）
│   ├── store_profile.py      # 对话存储（纯DB）
│   ├── lock_manager.py       # 内存锁管理器（新增）
│   └── agent_key_manager.py  # API Key管理
├── storage/                  # 数据存储层
│   └── supabase_client.py    # Supabase异步客户端（新增）
├── models/                   # 数据模型
├── utils/                    # 工具模块
└── config/                   # 配置管理
    └── settings.py           # 配置（去除Redis）
```

## 🗄️ **数据库表**

### **核心表结构**
- `biz_agent_config`: Agent配置
- `biz_agent_prompt`: Prompt版本管理
- `biz_agent_prompt_env`: 环境版本控制
- `biz_agent_api_key`: API Key池
- `biz_agent_mcp`: MCP服务配置
- `biz_agent_conversation`: 对话记录
- `biz_chat_content`: 聊天内容（可选）

详见 `supabase_init.sql` 完整建表语句

## 🔧 **配置说明**

### **环境变量**

| 变量名 | 说明 | 必填 |
|--------|------|------|
| POSTGRESQL_PASSWORD | Supabase数据库密码 | ✅ |
| SUPABASE_URL | Supabase项目URL | ✅ |
| SUPABASE_ANON_KEY | Supabase匿名密钥 | ✅ |
| POSTGRESQL_HOST | 数据库主机 | ✅ |
| OPENAI_BASE_URL | OpenAI API地址 | ❌ |
| OPENAI_MODEL | 默认模型 | ❌ |

### **settings.py配置**

所有配置已内置默认值，支持环境变量覆盖：
- Supabase连接配置
- OpenAI/Qwen模型配置
- 对话记忆配置
- 并发控制配置

## 📞 **技术支持**

- 问题反馈: GitHub Issues
- 文档: 本README
- 改造计划: `docs/SERVERLESS_REFACTOR_PLAN.md`

## 🎉 **改造完成**

✅ **已完成的核心改造**：
1. Supabase异步客户端实现
2. 内存锁管理器
3. 去除所有Redis依赖
4. 直接SSE流式推送
5. Render一键部署配置

**从企业版迁移到Serverless版**只需5分钟，保持所有核心功能！
