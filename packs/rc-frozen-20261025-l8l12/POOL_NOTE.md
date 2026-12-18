# Pool note

With one seat per level (the release setting), DS-1017 (`deepseek-v4-1-flash-1017`) is seated only when the seating is chosen at launch, and only if every judge above it
in that level's pool is unavailable. During a run, when a seated judge becomes unavailable, DS-1017 is not promoted: the
order pauses with POOL_EXHAUSTED even though DS-1017 is still listed in the pool.

This pack lists only the three open judges: mistral-small-3-2-24b-instruct, z-ai-glm-5-3-flash and deepseek-v4-1-flash-1017.

At L11, DS-1017's pair with Mistral has unknown dependence, so the picker never seats the two together. L11 therefore seats one
judge. L12 lists no judge, so the picker pauses there with POOL_INVALID ("the pack has no judge pool at L12"). L10's pool order is
Mistral, then GLM, then DS-1017. At the release setting L10 seats one judge, Mistral; if Mistral becomes unavailable, GLM is the
first failover, and DS-1017 stays only a launch-time fallback. With `--seats 2`, L10 seats Mistral and GLM together. Under the single-judge rule, the open pack makes level claims at L10 and L11. L12 is not covered.
