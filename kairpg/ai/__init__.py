"""AI integration: any OpenAI- or Anthropic-compatible endpoint.

The connection is resolved from config + environment (connection.py); the
provider (provider.py) streams chat completions from whichever API family
the endpoint speaks. Nothing here assumes a specific model or server.
"""