# Model gateway and cost controls

Every model call goes through `app/gateway/gateway.py`. Nothing else in the code base talks to a
model provider.

## Rules it enforces

1. **Paid calls are off by default, twice.** A model with a non-zero price runs only when
   `TRACEFORGE_PAID_CALLS_ENABLED=true` **and** the user's budget policy has paid calls turned on.
   Both default to off. Neither is ever turned on automatically.
2. **Hard limits before every call.** Before a paid call, `BudgetGuard.reserve` locks the user's
   budget row (`SELECT ... FOR UPDATE`), adds the call's worst-case cost (estimated input plus the
   full `max_tokens` of output) to what was already spent, and refuses if that would cross the
   daily, monthly, per-provider, per-model or per-agent limit. Concurrent calls queue on the lock,
   so they can't all pass the check at once.
3. **Settle to the real cost.** After the call, the reservation is replaced with the provider's
   reported token counts. A failed call that billed nothing is released at $0; a call that billed
   tokens and then failed (for example an Anthropic refusal) is settled at its real cost.
4. **No surprise models.** An agent with an explicit model uses exactly that model. If it is
   blocked or fails, the run fails or pauses with the reason; it never switches to another model.
5. **Auto routing prefers free.** With `model: auto`, the router ranks free models first, then
   paid models no larger than the task needs (a summary task never reaches a large model). Every
   paid candidate still goes through rule 2. The offline demo provider is last.
6. **No provider-side fallbacks.** Provider features that retry on another model on the provider's
   side (such as Anthropic's server-side fallbacks) are deliberately not enabled, because the
   fallback model's price would bypass the reservation. SDK retries are also off (`max_retries=0`)
   so each attempt is reserved and recorded.
7. **Unreachable providers are skipped.** If Ollama is down, its other models are marked
   `skipped` instead of each waiting for a timeout.

Every attempt is stored in the execution's `gateway_trace`, and every reserved call is a row in
`usage_records`, so the dashboard can show exactly why a model was or wasn't used.

## Known limits

- Input tokens are estimated as characters / 4 before the call. If the provider counts more, the
  settled cost can exceed the estimate by the difference on input only; output is capped by
  `max_tokens`. A tokenizer-based estimate is planned.
- The catalog is trusted configuration. A paid model wrongly listed with a price of 0 would be
  treated as free, so check prices before adding entries.
- Prices in `registry.py` were taken from the provider's list prices in November 2026. Check
  the provider's pricing page before enabling paid calls.

## Catalog

Built-in entries: `demo/offline`, `ollama/llama3.2` (small), `ollama/llama3.1:8b` (medium),
`ollama/qwen2.5-coder:7b` (medium, code), and three Anthropic models (Haiku 5.5, Sonnet 5.5,
Opus 5.5).

Add or override entries with a JSON file pointed to by `TRACEFORGE_MODEL_CATALOG_PATH` (example entry; check the model id on the provider first):

```json
[
  {
    "id": "openrouter/meta-llama/llama-3.3-70b-instruct:free",
    "display_name": "Llama 3.3 70B (OpenRouter free)",
    "tier": "large",
    "input_per_mtok": 0,
    "output_per_mtok": 0,
    "strengths": ["general", "reasoning"],
    "context_window": 65536
  }
]
```

The part before the first `/` names the provider: `ollama`, `anthropic`, `openrouter`,
`openai_compat` or `demo`.

## Using free local models

Install Ollama, then pull the models you want:

```
ollama pull llama3.2
ollama pull llama3.1:8b
ollama pull qwen2.5-coder:7b
```

If a model isn't pulled, the run records "run: ollama pull <model>" in its trace.
