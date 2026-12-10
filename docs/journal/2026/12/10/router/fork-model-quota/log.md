# Changes

- 2026-12-10 — `fork_model_quota` screens streamed CielAiRouter answers for non-configured models; the exact quota notice falls back to the configured model and is remembered until its reset. The first router E2E found the fallback open inside the committed retry operation (HTTP 500); fixed with a new retry scope of the same request.
