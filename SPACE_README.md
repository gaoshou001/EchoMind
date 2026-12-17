---
title: EchoMind Customer Support Agent/RAG Demo
emoji: 💬
colorFrom: indigo
colorTo: blue
sdk: gradio
sdk_version: 6.33.1
app_file: app.py
python_version: "3.12"
suggested_hardware: cpu-basic
short_description: CPU-friendly customer support Agent/RAG demo
---

# EchoMind Agent/RAG Demo

Chinese-language customer support demo with general, technical, billing and human-handoff roles. Agent tools and EchoMind Skills are retained. Routing uses lightweight rules; knowledge search uses an in-memory BM25 text index. No model weights, vector database, Redis, or GPU are required.

## Run modes

- **Online Agent chat** calls the configured remote Anthropic Messages-compatible model. The selected role, recent bounded chat history and retrieved text snippets are sent to that provider. Model answers may be inaccurate.
- **Retrieval only** performs local keyword search and does not call a model or require a key.

To limit provider spend, the default cap is 30 online turns per Space process per hour and 8 per Gradio session per hour. Both can be adjusted with environment variables; the in-memory cap resets when the Space restarts. A public Space can be called by anyone, so use private visibility while testing and set any quota controls offered by your model provider.

Uploaded UTF-8 TXT/Markdown files are available to the current Gradio session only. Gradio stages them in a temporary cache, which is cleaned periodically; they are not added to a database or repository. Clear the upload or restart the Space to discard session documents. Do not upload private data unless you are authorized to send matching snippets to the configured provider.

Built-in business documents are fictional examples. The demo is not connected to real orders, payments, refunds, invoices or support tickets, and it must not be treated as a commercial policy source.

## Configure a model provider

In **Settings → Variables and secrets**, create an `ANTHROPIC_API_KEY` **Secret**. Add `ANTHROPIC_BASE_URL` and `ANTHROPIC_MODEL` as Variables. For DeepSeek, its Anthropic-compatible endpoint is `https://api.deepseek.com/anthropic`; choose a model ID that your account can call. The provider account must have available quota. Full steps and local development instructions: [HF_SPACES_DEPLOYMENT.md](HF_SPACES_DEPLOYMENT.md).

The app recognizes provider failures and shows safe guidance: 401 usually indicates an invalid key, 402 insufficient quota/balance, 404 an unknown endpoint or model, and 429 a rate limit.
