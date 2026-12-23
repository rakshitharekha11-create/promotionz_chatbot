
import os
from django.apps import AppConfig


class ChatbotConfig(AppConfig):
    name = 'chatbot'

    def ready(self):
        if os.environ.get("USE_LIGHTWEIGHT_RAG", "").lower() == "true":
            print("Lightweight RAG enabled. Skipping embedding model preload.")
            return

        from .rag_knowledge_base import _get_model_and_embeddings

        print("Preloading RAG embedding model...")
        _get_model_and_embeddings()
        print("RAG model is ready!")
