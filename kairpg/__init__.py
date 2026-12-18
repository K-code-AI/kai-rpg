"""Kai-RPG — local story engine with a pluggable AI backend.

The AI is any OpenAI- or Anthropic-compatible endpoint (OpenAI, Anthropic,
Ollama, vLLM, a local server…); nothing here assumes a specific model or
server. All story, character, memory, world and game state lives locally.
"""

__version__ = "0.1.0.dev0"