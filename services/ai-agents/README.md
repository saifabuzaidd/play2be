# Future AI authoring boundary

Reserved for offline/asynchronous quest-generation jobs and review tooling. No agent framework or Gemini integration is included in this foundation change. Any future generated quest should conform to `packages/contracts/quest_schema.json`, be reviewed/approved before activation, and be delivered to the game as data; active Godot gameplay must not call an LLM.
