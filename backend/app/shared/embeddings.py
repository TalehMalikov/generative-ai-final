# embeddings.py
#
# Turns text into vectors with a small local model, so indexing and search need no
# API key and transcripts never leave our machines for this step.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] FastEmbed: https://github.com/qdrant/fastembed
# [1] BGE small, English, 384 dimensions: https://huggingface.co/BAAI/bge-small-en-v1.5
# [2] asyncio.to_thread: https://docs.python.org/3/library/asyncio-task.html#running-in-threads

import asyncio
import logging

from .logs import log_event

EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"  # [1]
DIMENSIONS = 384
MODEL_DIR = "/srv/models"                   # filled when the image is built (Dockerfile)

log = logging.getLogger("embeddings")


class Embedder:
    """
    The local embedding model, loaded once per process.
    """

    def __init__(self, model):
        self.model = model

    async def embed_chunks(self, texts):
        """
        Helper method for embedding stored text. Runs in a thread: the model uses the CPU.

        :param texts: List of chunk texts
        :return: Either error message in case of failure or list of vectors in case of success.
        """
        # [2]
        return await asyncio.to_thread(self.run, self.model.passage_embed, texts)

    async def embed_question(self, question):
        """
        Helper method for embedding a question; BGE marks queries differently from passages.

        :param question: The user's question
        :return: Either error message in case of failure or one vector in case of success.
        """
        error, vectors = await asyncio.to_thread(self.run, self.model.query_embed, [question])
        if error:
            return error, None
        return None, vectors[0]

    @staticmethod
    def run(embed, texts):
        """
        Helper method for running the model and turning its arrays into plain lists.

        :param embed: passage_embed or query_embed
        :param texts: List of texts
        :return: Either error message in case of failure or list of vectors in case of success.
        """
        try:
            return None, [vector.tolist() for vector in embed(texts)]
        except (RuntimeError, ValueError) as e:
            return f"embedding error: {e}", None


def load_embedder():
    """
    Helper method for loading the model from the image's model folder.

    :return: Either error message in case of failure or Embedder in case of success.
    """
    try:
        # [0] imported here, so services without the AI packages can still import this module
        from fastembed import TextEmbedding
        model = TextEmbedding(EMBEDDING_MODEL, cache_dir=MODEL_DIR)
    except (ImportError, OSError, ValueError, RuntimeError) as e:
        return f"could not load the embedding model: {e}", None
    log_event(log, "embedder_ready", model=EMBEDDING_MODEL)
    return None, Embedder(model)


def to_pgvector(vector):
    """
    Helper method for writing a vector the way pgvector reads it, e.g. '[0.1,0.2]'.

    :param vector: List of floats
    :return: The vector as text
    """
    return "[" + ",".join(f"{x:.6f}" for x in vector) + "]"

### EOF
