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
