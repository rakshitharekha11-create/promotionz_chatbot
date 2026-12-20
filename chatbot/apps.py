from django.apps import AppConfig


class ChatbotConfig(AppConfig):
    name = 'chatbot'

    def ready(self):
        from .rag_knowledge_base import _get_model_and_embeddings

        print("Preloading RAG embedding model...")
        _get_model_and_embeddings()
        print("RAG model is ready!")
