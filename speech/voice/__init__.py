"""Live voice engines and the voice surfaces that run in Python.

- ``live_engines``: the live (speech-to-speech) engine table, ``auto`` resolution, status and sessions.
- ``live_policy``: the persona, delegation policy, hand-off tools and greeting every live engine shares.
- ``live`` / ``grok_live`` / ``gemini_live`` / ``elevenlabs_live``: the GPT-Live, Grok Voice, Gemini Live
  and ElevenLabs Realtime engines.
- ``grok_live_client``: the Python client of Grok Voice for Discord voice channels.
- ``live_delegation``: live-voice hand-offs to Hermes turns for those Python surfaces.
- ``wake_gate``: the wake-name gate for shared voice channels.
"""
