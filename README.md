# Cold Email Agent v2.0

AI-powered cold email automation platform. Upload leads, enrich with LinkedIn data, generate personalized emails with Claude, send with deliverability best practices, and track everything.

## Features

- **Lead Management**: CSV import, email verification, lead scoring
- **AI Enrichment**: LinkedIn scraping (Playwright + ProxyCurl), company website analysis (Firecrawl)
- **Email Generation**: Claude 3.5 Sonnet powered personalization
- **Campaign Engine**: Multi-step sequences, A/B testing, multi-channel
- **Deliverability**: Multi-mailbox rotation, warmup engine, spam prevention
- **Analytics**: Real-time dashboard, conversion funnel, campaign performance
- **Compliance**: CAN-SPAM footer injection, unsubscribe handling
- **Security**: JWT auth, API keys, workspace multi-tenancy
- **Observability**: Structured JSON logging, Prometheus metrics, request tracing
- **Resilience**: Circuit breakers, exponential backoff, retry logic

## Quick Start

```bash
cp .env.example .env  # Edit with your keys
docker-compose up -d
```

- Frontend: http://localhost:3000
- API Docs: http://localhost:8000/docs
- Metrics: http://localhost:8000/metrics

## Architecture

- **Backend**: FastAPI + Celery + PostgreSQL + Redis
- **Frontend**: Next.js + Tailwind
- **AI**: Claude 3.5 Sonnet
- **Infrastructure**: Docker Compose
