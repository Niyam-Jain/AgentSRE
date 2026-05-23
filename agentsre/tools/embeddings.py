"""
agentsre/tools/embeddings.py

Generates vector embeddings for text using OpenAI's text-embedding-3-small model.
Used for both seeding incident data and querying similar incidents at runtime.

The async version is used by the agent engine during investigations.
The sync version is used by the seed script to batch-generate embeddings.
"""

import openai


async def generate_embedding(
    text: str,
    api_key: str,
    model: str = "text-embedding-3-small",
) -> list[float]:
    """
    Generate a vector embedding for the given text (async).

    Args:
        text: The text to embed.
        api_key: OpenAI API key.
        model: Embedding model name.

    Returns:
        List of floats representing the 1536-dimensional embedding vector.
    """
    client = openai.AsyncOpenAI(api_key=api_key)
    response = await client.embeddings.create(
        model=model,
        input=text,
    )
    return response.data[0].embedding


def generate_embedding_sync(
    text: str,
    api_key: str,
    model: str = "text-embedding-3-small",
) -> list[float]:
    """
    Synchronous version for use in scripts (seed_clickhouse.py).

    Args:
        text: The text to embed.
        api_key: OpenAI API key.
        model: Embedding model name.

    Returns:
        List of floats representing the 1536-dimensional embedding vector.
    """
    client = openai.OpenAI(api_key=api_key)
    response = client.embeddings.create(
        model=model,
        input=text,
    )
    return response.data[0].embedding
