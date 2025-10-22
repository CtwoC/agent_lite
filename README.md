# Chat Agent Serverless

Serverless multi-agent chat system powered by Supabase. Support streaming responses, conversation history, and multi-modal inputs (images, PDFs).

## Features

- Zero Redis dependency, Supabase only
- Direct SSE streaming (no intermediate storage)
- In-memory lock for single-instance deployment
- Multi-agent configuration via database
- API key load balancing
- Free deployment on Render.com

## Quick Deploy to Render

### 1. Prepare Repository

1. Fork this repository to your GitHub account
2. Login to [Render.com](https://render.com)
3. Click "New +" → "Web Service"
4. Connect your GitHub repository

### 2. Configure Environment Variables

In Render Dashboard → Your Service → Environment, add:

```bash
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_ANON_KEY=your_anon_key_here
```

Get these values from [Supabase Dashboard](https://app.supabase.com) → Your Project → Settings → API.

Optional:
```bash
OPENAI_BASE_URL=https://your-custom-api.com/v1
```

## Local Development

### Setup

```bash
git clone <your-repo>
cd agent_lite
pip install -r requirements.txt
```

Copy `.env.supabase.example` to `.env` and fill in your Supabase credentials.

### Database Initialization

Execute `supabase_init.sql` in Supabase Dashboard → SQL Editor.

### Start Service

```bash
python main.py
# or
uvicorn main:app --host 0.0.0.0 --port 8183 --reload
```

## API Endpoints

### Streaming Chat (Recommended)

```bash
POST /chat/stream
Content-Type: application/json

{
  "message": "Hello",
  "uid": "user_id",
  "sid": "sales_id",
  "agent_id": 1
}
```

Returns Server-Sent Events with AI response chunks.

### Non-Streaming Chat

```bash
POST /chat
Content-Type: application/json

{
  "message": "Hello",
  "uid": "user_id",
  "sid": "sales_id",
  "agent_id": 1
}
```

Returns complete response in JSON.

### Structured Parsing

```bash
POST /parse
Content-Type: application/json

{
  "message": "Extract customer info: John, age 25",
  "uid": "user_id",
  "sid": "sales_id",
  "agent_id": 1
}
```

Returns structured output based on agent's response_format configuration.

### Request Interruption

```bash
POST /interrupt
Content-Type: application/json

{
  "uid": "user_id",
  "sid": "sales_id",
  "reason": "User cancelled"
}
```

### Health Check

```bash
GET /health       # Quick health check
GET /health/deep  # Deep health check with database connection
GET /status       # System status
GET /metrics      # Performance metrics
```

### API Documentation

Visit `/docs` for interactive Swagger UI.

## Agent Configuration

### 1. Create Agent

Insert into `biz_agent_config` table:

```sql
INSERT INTO biz_agent_config (agent_name, model_provider, model_name, api_key_ids, status)
VALUES ('Customer Service Agent', 'openai', 'gpt-4', '[1,2]', 1);
```

### 2. Add Prompt

Insert into `biz_agent_prompt` table:

```sql
INSERT INTO biz_agent_prompt (agent_id, version, content, status)
VALUES (1, 'v1.0.0', 'You are a professional customer service agent...', 1);
```

### 3. Activate Prompt Version

Insert into `biz_agent_prompt_env` table:

```sql
INSERT INTO biz_agent_prompt_env (agent_id, env_code, active_version)
VALUES (1, 'prod', 'v1.0.0');
```

### 4. Add API Keys

Insert into `biz_agent_api_key` table:

```sql
INSERT INTO biz_agent_api_key (key_name, api_key, provider, status)
VALUES ('OpenAI Key 1', 'sk-...', 'openai', 1);
```

## Multi-Tenant Support (Optional)

**Single-tenant mode (default)**: `tenant_id` is optional, defaults to `1`.

**Multi-tenant mode**: Pass different `tenant_id` for each client. Add tenant table and RLS policies for complete data isolation when needed.

## Database Tables

Core tables:
- `biz_agent_config` - Agent configuration
- `biz_agent_prompt` - Prompt version management
- `biz_agent_prompt_env` - Environment-specific prompt versions
- `biz_agent_api_key` - API key pool
- `biz_agent_mcp` - MCP service configuration (optional)
- `biz_agent_conversation` - Conversation records

See `supabase_init.sql` for complete schema.

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| SUPABASE_URL | Yes | Supabase project URL |
| SUPABASE_ANON_KEY | Yes | Supabase anon key |
| OPENAI_BASE_URL | No | Custom OpenAI API endpoint |
| OPENAI_MODEL | No | Default model name |

## Architecture

```
Request → LoadProfile → ChatProcessor → StoreProfile → Response
            ↓              ↓               ↓
         Supabase       SSE Stream      Supabase
        (Config)       (AI Output)     (Storage)
```

**Flow**:
1. Load agent config and conversation history from Supabase
2. Stream AI response directly to client via SSE
3. Store conversation record to Supabase

## License

See LICENSE file.
