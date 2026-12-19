# Model Agents and Usage
Skyrimnet leverages different models to perform different functions like NPC roleplaying, memory generation and retrieval, and meta evaluation.

All of these models work together to bring Skyrim to life in seamless fashion.

Models and their parameters can be viewed and changed under Advanced Configuration>OpenRouter in the UI.

## Default Model

### Text Generation
Takes the character and scene context of the NPC that is speaking and generates dialogue.

### Game Master
The Game Master analyzes the current scene, characters, events and actions to initiate a dynamic, natural interaction between NPCs and/or the player character.

### Memory Generation
Memories are generated from recent dialogue and events. Memories are evaluated based on their importance and given a score, ranking them against other memories for that character. Memories are explorable under the Memories section of the UI

## Character Profile Generation

### Profile Generation
This will create a profile automatically for NPC's that do not have a pre-built Profile (IE. non vanilla NPCs that aren't already included)

### Dynamic Profile Updates
Character profiles are periodically updated, using recent events and important memories. The sections it updates can be configured under Advanced Configuration>DynamicBio

## Action_Evaluation

### Action Usage
Evaluating the context of the current dialogue, this model will determine the appropriate action to use, (IE. Follow player, Wait, Slap_target)

## Meta

### Mood Evaluation
This function analyzes the NPC's mood, determining the emotional state of NPCs based on their dialogue and recent interactions. It analyzes dialogue context, speaker information, and recent events to determine the most appropriate mood for voice modulation and facial expressions.

### Speaking Turn Evaluation
This will determine which single Skyrim NPC should speak next, if anyone. This determination is made dynamically but evaluating social interactions, relationships, personalities, and current events. NPCs who have a clear and compelling reason to react, comment, or interject will do so by this models determination. If nobody has a strong reason to speak, the dialogue chain ends.

### Memory Search
Based on the recent events and current context, this generates a search query optimized for semantic similarity and keyword matching. These memories are then used for the context of the default model.

## Measuring and reducing inference spend

The game-plugin repo owns prompt text and model presets. The separately built `SkyrimNet.dll` owns request scheduling, retries, caching integration and backend selection. This repo can shorten rendered input; it cannot eliminate native calls or change how Fateless bills credits.

For a controlled before/after, replay the same scenes with the same save, mods, provider, model, and settings. Include one-on-one dialogue, a crowded scene, a recent-memory follow-up, action execution, and translated dialogue with subtitles. Compare **cost per useful completed turn**, counting every call and retry (not just the dialogue call), alongside median and 95th-percentile time to first audio. Review in-character dialogue, addressee choice, memory accuracy, action correctness and subtitle formatting before accepting savings.

- **Measure by variant first.** For OpenRouter, use [Activity and usage details](https://openrouter.ai/docs/guides/best-practices/prompt-caching#inspecting-cache-usage). Record prompt, cached-read, cache-write and completion tokens (including reasoning), plus actual cost. A cache hit discounts input; it doesn't remove tokens from the context. Compare cold and warm runs separately.
- **Keep repeatable prefixes stable.** Same-model requests can reuse matching prefixes on a supported route. Verify the hit rate before changing model rotation or setting more breakpoints; some endpoints charge extra for writes. Do not reuse completed NPC replies just because the last line matches: speaker, game state, and available actions may differ.
- **Save larger amounts by avoiding paid calls.** If local hardware can handle it, first A/B a local backend on simple auxiliary jobs your build can route separately; keep the cloud dialogue model until local quality passes. Local TTS is another way to remove cloud charges without changing the dialogue text. For a native-engine follow-up, profile duplicate requests, prefer existing deterministic results before asking a model, and coalesce identical in-flight work only when the underlying actor/state and output contract match.
- **Cap reasoning selectively.** Test low or no reasoning for simple classification and short transformations only on models that explicitly support it. [Hiding reasoning](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens#excluding-reasoning-tokens-chat-completions-only) does not stop it from being billed. Tight output caps can truncate dialogue or structured results and increase retries, so check finish reasons and compare end-to-end costs before changing a preset.

### Optional local usage tracker

`utilities/usage_tracker.py` requires only Python 3.9+ and does not run inside Skyrim. Keep **Record Requests** off during ordinary play; this tracker does not require it for OpenRouter.

**OpenRouter:** Set `OPENROUTER_MANAGEMENT_KEY` in your shell to a read-only management key with activity access. Use the **hash** of the API key SkyrimNet already uses (not its secret). If that key also serves other apps, the report includes those requests too; use a SkyrimNet-only key for clean attribution. Re-run the first command periodically to retain history beyond the provider's previous 30 completed UTC days. A repeated pull updates the matching daily rows, not their totals a second time. This mode cannot tell which prompt, variant or add-on used a shared model.

```sh
python utilities/usage_tracker.py openrouter --api-key-hash YOUR_KEY_HASH
python utilities/usage_tracker.py report --group model --sort charge
python utilities/usage_tracker.py report --group day --sort tokens
```

**Per-request data (any provider):** If you have request-level usage from your client or provider, normalize it to JSON Lines (one object per actual attempt, including retries; stable unique `id` across files in the same scope). Example:

```json
{"date":"2026-12-19","id":"req-1","provider":"Fateless","variant":"default","prompt":"dialogue_response","model":"model-label","input_tokens":2200,"output_tokens":125,"cached_tokens":1800,"reasoning_tokens":10,"cost":0.25,"unit":"Fateless credits"}
```

```sh
python utilities/usage_tracker.py import after.jsonl --scope after
python utilities/usage_tracker.py report --scope after --group prompt --sort tokens
```

Use separate scopes for before/after runs and for unrelated capture sources. Omit metrics or charges that the source doesn't report; the tracker displays `?` (missing) or `*` (partial) rather than inventing them. Input and output counts are totals, not exclusive of cached and reasoning tokens. The tracker records only identifiers, dimensions and usage counters, not dialogue, request payloads, or API credentials. `--db PATH` (before the command) selects the local SQLite file. BYOK charges and OpenRouter charges are shown separately. This is not a parser for raw SkyrimNet logs or a Fateless credit feed; automatic per-prompt accounting for providers that don't expose it requires usage instrumentation in the native engine.

### What the offline benchmark can and cannot tell us

Using mocked game decorators, a short conversation, sample add-on bio fragments and two eligible actions, the base action selector went from 817 to 410 input tokens and its category drill-down from 423 to 291 (plain-text mode; `o200k_base`, excluding chat role markers). The rendered user payload was unchanged. Both also format the latest player line just once instead of formatting every candidate line. Memory generation had the largest pre-change prompt among the sampled full requests (1,723 → 591); speaker selection had the largest remaining prompt in this fixture (727–811, across strictness settings). Neither is necessarily the biggest bill: request frequency, output/reasoning, cache hits, and prices can change the ranking.

Next test in an actual save before trimming more context: compare a normal action, a SeverActions category that executes exactly once, and an IntelEngine appointment/quest follow-up that still reaches dialogue; also check the Content Library for a higher-priority prompt override. The offline tests use add-on-shaped fixtures, not running copies of the two mods. Preserve action schemas and profile/history decorators until live traces show which inputs are consistently redundant.

## MO2 and MultiProxy

**One download:** Install `SkyrimNet-1.4.2-Efficient-1.4.0-MO2.zip` using MO2’s **Install a new mod from an archive**. It includes the official SkyrimNet 1.4.2 runtime, optimized prompts, usage tools, and MultiProxy 5.1.0 (Windows installer plus both companion DLLs). You still need SkyrimNet’s usual prerequisites, including SKSE.

1. Back up your MO2 profile and SkyrimNet settings. Enable the new mod and disable the old SkyrimNet, standalone Efficient Prompts, and separate MultiProxy companion entries to avoid duplicate DLLs and the ESP. If there are no active SkyrimNet settings yet, launch Skyrim with SKSE through MO2 once, then close it.
2. Right-click the new mod, select **Open in Explorer**, and double-click **Setup Claude.cmd**. It discovers the active YAML files (including Overwrite), registers SkyrimNet, and starts MultiProxy or opens its bundled installer if needed. You don’t need to install the companion again, install Python, or find a YAML folder.
3. If asked, connect Claude in MultiProxy’s own **Claude (Anthropic)** page, then return to setup and press Enter. The launcher needs an existing authorized connection; it never asks for passwords or tokens and does not change authentication. Keep MultiProxy running when you launch Skyrim.

The launcher assigns one Claude Sonnet model to **Dialogue**, **Vision**, and **Vision – Quality**, replacing backups on those flows. It does not reroute unrelated explicit tasks, though tasks inheriting SkyrimNet’s default can now follow Dialogue. The bundled MultiProxy app is the upstream build: its other provider pages and existing auxiliary/character routes remain. No inference runs during setup. MultiProxy can list built-in models when live discovery is unavailable, so the displayed model is not a live account capability check.

For a portable MO2 instance with its `ModOrganizer.ini` outside the mods tree, drag the instance folder onto **Setup Claude.cmd**. For a nondefault local port, pass `--port PORT`. Setup stops before writing SkyrimNet YAML if MultiProxy groups a target with an unrelated task; separate them with named routes before retrying. The proxy saves each route separately, so if a later save fails, earlier changes can remain. SkyrimNet’s first backups are saved as `*.before-multiproxy-vision.bak` beside the changed YAML files. Keep these private; they can contain provider secrets.

The prompt pack `palakkaalakak.efficient-prompts` appears under **External** in SkyrimNet’s Content Library. Personal edits and higher-priority content can still override it. You can disable the pack without removing SkyrimNet.

### MultiProxy usage reporting

MultiProxy 5.1+ already records usage in **Speeds → Tokens**. For an independent history and repeatable before/after reports, run these commands in the MO2 mod's `EfficientPrompts-Tools` directory (Windows, using the bundled Python):

```powershell
.\runtime\python.exe -B usage_tracker.py multiproxy "C:\path\to\MultiProxy settings\speed_history.db"
.\runtime\python.exe -B usage_tracker.py report --scope multiproxy --group variant --sort tokens
```

The database is next to MultiProxy's settings; `settings-location.txt` beside its program names that folder when it is elsewhere. If `MULTIPROXY_SETTINGS_DIR` is set, the path argument can be omitted. Use `multiproxy ... --subscription-only --scope claude-subscription` on a Claude-only subscription setup, then report on `claude-subscription`. The filter selects rows explicitly tagged subscription (not just Claude; older untagged rows are omitted). `variant` shows MultiProxy's task label, not an exact prompt filename. The importer counts the recorded attempts, not just final answers; repeat imports of the same history into the same scope do not double-count rows. Use a new scope for a replacement history file. Leave MultiProxy's **Speed tracking** on; SkyrimNet **Record Requests** can stay off.

Claude's reported cache reads and writes are added to input totals when the proxy captures them; they are also shown separately. Missing counters are not estimated. Subscription usage is not a per-request dollar charge and cannot be converted reliably into remaining plan allowance. Compare token/attempt totals locally, and use Claude's own usage display for plan limits. The tracker does not read sign-in credentials, change routing, upload anything or send model requests.

### Claude account and screenshots

- The launcher uses MultiProxy’s existing Claude connection; it does not grant or guarantee Claude Pro access. Anthropic [limits third-party subscription credential use](https://code.claude.com/docs/en/legal-and-compliance). Confirm your use is allowed. For an officially supported integration, use a Claude API-backed provider and configure its vision routes instead. Usage under an API plan is billed separately from Claude Pro.
- The launcher sets named image routes without relying on SkyrimNet’s Claude model picker. In MultiProxy **Routing**, test **Vision** and **Vision – Quality**, then capture a fresh OmniSight scene in SkyrimNet and check **Speeds** for the actual answerer. Correct configuration and local image conversion do not guarantee live provider success.
- Optional: from `EfficientPrompts-Tools`, run `.\runtime\python.exe -B check_multiproxy_vision.py --expect-model MODEL` to send both routes a test image. Use the model ID printed by setup. This can use quota and does not replace an in-game test.
