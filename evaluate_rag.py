from chatbot.rag_knowledge_base import search_faqs


TEST_QUESTIONS = [
    "How can SEO help my business?",
    "Can you help my business get more customers online?",
    "What is WhatsApp automation?",
    "Can you help with local SEO for my business?",
    "Can you help with website security?",
]


for question in TEST_QUESTIONS:
    print("\n" + "=" * 70)
    print("QUESTION:", question)
    print("=" * 70)

    results = search_faqs(question, top_k=3)

    for i, result in enumerate(results, start=1):
        print(f"\nRank {i}")
        print("FAQ ID:", result["id"])
        print("FAQ:", result["question"])
        print("Semantic:", round(result["semantic_score"], 4))
        print("Keyword:", round(result["keyword_score"], 4))
        print("Final:", round(result["final_score"], 4))