# Pal: per-channel bot settings for Slack and Discord (modelled on the Claude Tag API)

## What Claude Tag does (source: platform.claude.com/docs/en/manage-claude/claude-tag-api, beta 2026-10-23)
- Settings at three levels: Slack defaults, then workspace, then channel. Each level stores the same 5 fields: `enabled`, `instructions`, `model`, `environment_id`, `guest_policy` (restrict / channel_only / allow).
- `null` means "inherit". `?include_inherited=true` returns the effective value plus `sources`, which says which level each value came from.
- A channel is "set up" only once a record exists. Its own id (`slch_…`) is separate from Slack's id (`C…`), and lookup goes by the Slack id.
- Access bundles (connectors, skills) are attached to a target (channel or workspace) as a separate resource.
- Scoped keys: `read:` and `write:`. Everything is driven from code or an approval workflow, and the UI writes through the same API.

## Pal today (read from hermes-agent on the Pi)
- Flat per-platform keys in config.yaml: `require_mention`, `free_response_channels`, `channel_prompts`, `channel_skill_bindings`, `audience` (gateway/config_loader.py:219-230).
- There is no workspace or guild level, no per-channel model or enable switch, no guest policy and no "where does this come from" view. Slack and Discord parse their own copies.

## Shape A: extend YAML
`platforms.slack.workspaces.<T…>.channels.<C…>: {enabled, instructions, model, …}`, with the same for Discord guilds.
- Cheap, but the owner edits YAML by hand, the Pal app cannot change it safely while the gateway runs, there is no audit, and each adapter keeps its own parsing.

## Shape B (recommended): one settings store + resolver + API
- **Types**
  - `Scope = Defaults | Space(platform, space_id) | Channel(platform, space_id, channel_id)`. Space is the Slack team or Discord guild. Channel is the Slack channel or Discord channel or thread parent.
  - `ChannelSettings{enabled, instructions, model, skills, mode(mention|free), audience(owner|members|guests)}`. Every field is optional, and `None` means inherit.
  - `Effective{values, sources: field -> Scope}`.
- **One owner of state:** `gateway/channel_settings/store.py` (per profile, one JSON file, atomic write, one revision counter).
- **One way to resolve:** `resolve(platform, space_id, channel_id) -> Effective`. Both adapters call only this on each inbound message. Nothing else reads the old keys.
- **API (api_server, owner-auth):** `GET/POST /v1/channels?platform=&space=&channel=` (find, set up, change), `GET …?effective=1` (values plus sources), `DELETE` (back to inherit), `GET /v1/spaces` (Slack teams and Discord guilds).
- **Migration:** at load, the existing `require_mention`, `free_response_channels`, `channel_prompts` and `channel_skill_bindings` are imported once into Defaults and Channel records. The old keys are then deleted (migrate callers, then delete).
- **Pal app:** a Channels tab per bot. It lists the Slack and Discord channels the bot is in, each with on/off, instructions, model, skills and mention mode, and an "inherited from …" label under each field.
- **Claude Tag UX carried over:** when tagged in a thread, the bot posts one "On it" line plus a live checklist message, edited in place, and the final result in the same thread. This reuses part 430 (background subagents) and part 440 (full Slack replies).

## Why B
Each field has one owner (the store). One resolver replaces two adapter parsers. Callers know only `resolve()`. The app, YAML import and any future approval flow all write through the same API.

## Out of scope for the first PR
Access bundles as a separate resource (skills stay a field for now), spend limits, and Slack Enterprise Grid.
