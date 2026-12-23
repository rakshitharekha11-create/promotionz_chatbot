import os
import re
import math
import csv
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np
from nltk.stem import PorterStemmer

from .knowledge_base import KNOWLEDGE_BASE, CONFIRM


# ============================================================
# 1. LOAD KNOWLEDGE BASE
# ============================================================

rag_knowledge_base = [
    {
        "id": faq["id"],
        "question": faq["question"],
        "keywords": faq.get("keywords", []),
        "answer": faq["answer"],
    }
    for faq in KNOWLEDGE_BASE
]

print(f"RAG knowledge base loaded: {len(rag_knowledge_base)} FAQs")


# ============================================================
# 2. TEXT PROCESSING
# ============================================================

stemmer = PorterStemmer()

STOP_WORDS = {
    "a", "an", "the",
    "is", "are", "was", "were", "be", "been",
    "can", "could", "would", "should",
    "do", "does", "did",
    "will", "may", "might",
    "my", "your", "our", "their",
    "this", "that", "these", "those",
    "i", "we", "you", "they",
    "me", "us", "them",
    "for", "to", "of", "in", "on", "at",
    "with", "from",
    "and", "or", "but",
    "not", "it", "its",
    "how", "what", "why", "when", "where",
    "who", "which",
    "please",
}


def tokenize_and_stem(text):
    """
    Convert text into meaningful stemmed words.
    """
    words = re.sub(r"[^a-z0-9\s]", " ", text.lower()).split()

    return {
        stemmer.stem(word)
        for word in words
        if word not in STOP_WORDS
    }


# ============================================================
# 3. PRE-COMPUTE FAQ WORDS
# ============================================================

def get_faq_words(faq):
    words = tokenize_and_stem(faq["question"])

    for keyword in faq.get("keywords", []):
        words.update(
            tokenize_and_stem(str(keyword))
        )

    return words


FAQ_WORD_SETS = [
    get_faq_words(faq)
    for faq in rag_knowledge_base
]
# ============================================================
# AUTOMATIC FAQ PHRASE MATCHING
# ============================================================

def normalize_text(text):
    return " ".join(
        re.sub(r"[^a-z0-9\s]", " ", str(text).lower()).split()
    )


def build_phrase_index():

    phrase_index = {}

    for faq in rag_knowledge_base:

        phrases = [faq["question"]]
        phrases.extend(faq.get("keywords", []))

        for phrase in phrases:

            normalized = normalize_text(phrase)

            if normalized:
                phrase_index.setdefault(
                    normalized, set()
                ).add(faq["id"])

    return phrase_index


FAQ_PHRASE_INDEX = build_phrase_index()


def find_unique_phrase_match(user_question):

    normalized = normalize_text(user_question)
    padded_question = f" {normalized} "

    matches = []

    for phrase, faq_ids in FAQ_PHRASE_INDEX.items():

        if f" {phrase} " not in padded_question:
            continue

        if len(faq_ids) != 1:
            continue

        matches.append((
            len(phrase.split()),
            phrase,
            next(iter(faq_ids))
        ))

    if not matches:
        return None

    matches.sort(reverse=True)

    longest_length = matches[0][0]

    best_matches = [
        item for item in matches
        if item[0] == longest_length
    ]

    best_ids = {item[2] for item in best_matches}

    if len(best_ids) != 1:
        return None

    return next(iter(best_ids))
# ============================================================
# 4. IDF
# ============================================================

document_frequency = Counter()

for word_set in FAQ_WORD_SETS:
    for word in word_set:
        document_frequency[word] += 1


TOTAL_FAQS = len(rag_knowledge_base)

IDF = {
    word: math.log(
        (TOTAL_FAQS + 1) / (frequency + 1)
    ) + 1.0
    for word, frequency in document_frequency.items()
}


# ============================================================
# 5. EMBEDDING MODEL
# ============================================================

@lru_cache(maxsize=1)
def _get_model_and_embeddings():
    from sentence_transformers import SentenceTransformer

    print("\nLoading embedding model...")

    model = SentenceTransformer(
       "all-MiniLM-L6-v2",
        device="cpu"
)
    print("Embedding model loaded successfully!")

    # IMPORTANT:
    # Embed the actual FAQ question only.
    faq_texts = [
        faq["question"]
        for faq in rag_knowledge_base
    ]

    embeddings = model.encode(
        faq_texts,
        convert_to_numpy=True,
        normalize_embeddings=True
    )

    embeddings = np.asarray(
        embeddings,
        dtype="float32"
    )

    print("Embeddings created successfully!")
    print(
        "FAQs available for search:",
        len(embeddings)
    )

    return model, embeddings


# ============================================================
# 6. KEYWORD SCORE
# ============================================================

def calculate_keyword_score(
    user_question,
    faq_index
):

    user_words = tokenize_and_stem(
        user_question
    )

    if not user_words:
        return 0.0

    faq_words = FAQ_WORD_SETS[faq_index]

    overlap = user_words.intersection(
        faq_words
    )

    if not overlap:
        return 0.0

    total_weight = sum(
        IDF.get(word, 1.0)
        for word in user_words
    )

    overlap_weight = sum(
        IDF.get(word, 1.0)
        for word in overlap
    )

    if total_weight == 0:
        return 0.0

    return overlap_weight / total_weight


# ============================================================
# 7. EXACT / PHRASE MATCH BONUS
# ============================================================

def calculate_phrase_bonus(
    user_question,
    faq
):

    user_text = re.sub(
        r"[^a-z0-9\s]",
        " ",
        user_question.lower()
    )

    faq_text = re.sub(
        r"[^a-z0-9\s]",
        " ",
        faq["question"].lower()
    )

    user_text = " ".join(user_text.split())
    faq_text = " ".join(faq_text.split())

    # Exact FAQ question
    if user_text == faq_text:
        return 1.0

    # Exact meaningful phrase
    user_words = user_text.split()

    if len(user_words) >= 3:

        for size in (4, 3):

            for i in range(
                len(user_words) - size + 1
            ):

                phrase = " ".join(
                    user_words[i:i + size]
                )

                if phrase in faq_text:
                    return 0.35

    return 0.0


def calculate_keyword_phrase_bonus(user_question, faq):
    user_text = re.sub(
        r"[^a-z0-9\s]",
        " ",
        user_question.lower()
    )
    user_words = " ".join(user_text.split()).split()

    keyword_phrases = [
        " ".join(
            re.sub(r"[^a-z0-9\s]", " ", str(keyword).lower()).split()
        )
        for keyword in faq.get("keywords", [])
    ]

    for size in (4, 3):
        for index in range(len(user_words) - size + 1):
            phrase = " ".join(user_words[index:index + size])
            if any(phrase in keyword for keyword in keyword_phrases):
                return 1.0

    return 0.0

def _search_faqs_lightweight(user_question, top_k=3):

    keyword_scores = np.array([
        calculate_keyword_score(user_question, index)
        for index in range(len(rag_knowledge_base))
    ])

    phrase_scores = np.array([
        calculate_phrase_bonus(user_question, faq)
        for faq in rag_knowledge_base
    ])

    keyword_phrase_scores = np.array([
        calculate_keyword_phrase_bonus(user_question, faq)
        for faq in rag_knowledge_base
    ])

    final_scores = (
        0.50 * keyword_scores
        + 0.20 * phrase_scores
        + 0.30 * keyword_phrase_scores
    )

    top_indices = np.argsort(final_scores)[-top_k:][::-1]

    best_index = top_indices[0]
    best_score = float(final_scores[best_index])

    second_score = (
        float(final_scores[top_indices[1]])
        if len(top_indices) > 1 else 0.0
    )

    score_gap = best_score - second_score

    if best_score < 0.35 or (
        best_score < 0.55 and score_gap < 0.05
    ):
        return [{
            "id": None,
            "question": "Fallback",
            "answer": CONFIRM,
            "semantic_score": 0.0,
            "keyword_score": 0.0,
            "final_score": best_score,
        }]

    results = []

    for index in top_indices:
        faq = rag_knowledge_base[index]

        results.append({
            "id": faq["id"],
            "question": faq["question"],
            "answer": faq["answer"],
            "semantic_score": 0.0,
            "keyword_score": float(keyword_scores[index]),
            "final_score": float(final_scores[index]),
        })

    return results
# ============================================================
# 8. SEARCH FAQs
# ============================================================

EXACT_QUERY_FAQ_IDS = {

    # Company identity
    "who are you": 288,
    "who are u": 288,
    "who r u": 288,
    "what is your role": 288,
    "what is promotionz ai": 226,
    "what is promotionz": 226,

    # Services
    "services": 225,
    "our services": 225,
    "what services do you offer": 225,
    "what are your services": 225,
    "list your services": 225,

    # Branding
    "branding": 87,
    "branding services": 87,
    "brand identity": 87,
    "create a logo": 87,

    # AI solutions
    "ai services": 265,
    "ai solutions": 265,
    "what ai services do you offer": 265,

    # Chatbot
    "can your chatbot collect customer enquiries": 266,

    # Email enquiries
    "can you send enquiries to my email": 270,

    # Website
    "can you redesign my existing website": 12,
    "website building": 256,
    "can you build a website": 256,

    # Education
    "digital marketing for schools": 282,

    # Contact
    "how can i contact your team": 283,
    "how can i speak to your team": 224,

    # Office
    "what is your office address": 285,
    "where is your office located": 286,

    # Advertising
    "do you run online advertising campaigns": 262,

        # Short queries
    "who are you": 288,
    "who are u": 288,
    "who r u": 288,
    "who are ypu": 288,
    "who r you": 288,
    "who are yu": 288,
    "what is your role": 288,
    "google": 287,
    "local seo": 30,
    "website": 281,
    "web": 281,
    "web development": 281,
    "websit": 281,
    "school": 282,
    "college": 282,
    "education": 282,
    "schoo": 282,
    "scholl": 282,
    "contact": 283,
    "team": 283,
    "support": 283,
    "phone": 284,
    "number": 284,
    "mobile": 284,
    "address": 285,
    "office": 285,
    "location": 286,
    "office location": 286,
}



def _direct_match_result(faq):
    return {
        "id": faq["id"],
        "question": faq["question"],
        "answer": faq["answer"],
        "semantic_score": 0.0,
        "keyword_score": 1.0,
        "final_score": 1.0,
    }


def search_faqs(user_question, top_k=3):

    normalized_question = normalize_text(user_question)

    if not normalized_question:
        return [{
            "id": None,
            "question": "Fallback",
            "answer": CONFIRM,
            "semantic_score": 0.0,
            "keyword_score": 0.0,
            "final_score": 0.0,
        }]

    # 1. Exact FAQ question matching
    exact_question_matches = [
        faq for faq in rag_knowledge_base
        if normalized_question == normalize_text(
            faq["question"]
        )
    ]

    if len(exact_question_matches) == 1:
        return [
            _direct_match_result(exact_question_matches[0])
        ]

    # 2. Exact aliases
    exact_query_faq_id = EXACT_QUERY_FAQ_IDS.get(
        normalized_question
    )

    if exact_query_faq_id is not None:

        exact_faq = next(
            (
                faq for faq in rag_knowledge_base
                if faq["id"] == exact_query_faq_id
            ),
            None
        )

        if exact_faq is not None:
            return [_direct_match_result(exact_faq)]

    # 3. Unique FAQ phrase matching
    matched_faq_id = find_unique_phrase_match(
        normalized_question
    )

    if matched_faq_id is not None:

        matched_faq = next(
            (
                faq for faq in rag_knowledge_base
                if faq["id"] == matched_faq_id
            ),
            None
        )

        if matched_faq is not None:
            return [_direct_match_result(matched_faq)]

    # 4. Lightweight RAG
    if os.environ.get(
        "USE_LIGHTWEIGHT_RAG", ""
    ).lower() == "true":

        return _search_faqs_lightweight(
            user_question,
            top_k
        )

    # 5. Embedding-based RAG
    model, embeddings = _get_model_and_embeddings()

    query_embedding = model.encode(
        [user_question],
        convert_to_numpy=True,
        normalize_embeddings=True
    ).astype("float32")

    semantic_scores = np.dot(
        embeddings,
        query_embedding[0]
    )

    keyword_scores = np.array([
        calculate_keyword_score(user_question, index)
        for index in range(len(rag_knowledge_base))
    ])

    phrase_scores = np.array([
        calculate_phrase_bonus(user_question, faq)
        for faq in rag_knowledge_base
    ])

    keyword_phrase_scores = np.array([
        calculate_keyword_phrase_bonus(user_question, faq)
        for faq in rag_knowledge_base
    ])

    final_scores = (
        0.60 * semantic_scores
        + 0.30 * keyword_scores
        + 0.10 * phrase_scores
        + 0.20 * keyword_phrase_scores
    )

    top_indices = np.argsort(
        final_scores
    )[-top_k:][::-1]

    best_index = top_indices[0]
    best_score = float(final_scores[best_index])

    second_score = (
        float(final_scores[top_indices[1]])
        if len(top_indices) > 1 else 0.0
    )

    score_gap = best_score - second_score

    MIN_CONFIDENCE = 0.38
    MIN_GAP = 0.025

    low_confidence = best_score < MIN_CONFIDENCE

    ambiguous = (
        best_score < 0.55
        and score_gap < MIN_GAP
    )

    if low_confidence or ambiguous:
        return [{
            "id": None,
            "question": "Fallback",
            "answer": CONFIRM,
            "semantic_score": best_score,
            "keyword_score": 0.0,
            "final_score": best_score,
        }]

    results = []

    for faq_index in top_indices:

        faq = rag_knowledge_base[faq_index]

        results.append({
            "id": faq["id"],
            "question": faq["question"],
            "answer": faq["answer"],
            "semantic_score": float(
                semantic_scores[faq_index]
            ),
            "keyword_score": float(
                keyword_scores[faq_index]
            ),
            "final_score": float(
                final_scores[faq_index]
            ),
        })

    return results
# ============================================================
# 9. TEST / EVALUATION
# ============================================================

if __name__ == "__main__":

    csv_path = (
        Path(__file__).parent
        / "test_questions.csv"
    )

    if not csv_path.exists():

        print(
            f"Test CSV not found: {csv_path}"
        )

        raise SystemExit

    with open(
        csv_path,
        encoding="utf-8"
    ) as file:

        rows = list(
            csv.DictReader(file)
        )

    top1 = 0
    top3 = 0
    total = 0

    fallback_count = 0

    print("\n")
    print("=" * 70)
    print("PROMOTIONZ.AI RAG EVALUATION")
    print("=" * 70)

    for row in rows:

        expected = (
            row["expected_id"]
            .strip()
        )

        results = search_faqs(
            row["question"],
            top_k=3
        )

        ids = [
            str(result["id"])
            if result["id"] is not None
            else "NONE"
            for result in results
        ]

        # ----------------------------------------------------
        # OFF-TOPIC
        # ----------------------------------------------------

        if expected == "NONE":

            if results[0]["id"] is None:
                fallback_count += 1

            print(
                f"\n[OFF-TOPIC] "
                f"{row['question']}"
            )

            print(
                f"Top score: "
                f"{results[0]['final_score']:.3f}"
            )

            print(
                f"Fallback: "
                f"{results[0]['id'] is None}"
            )

            continue

        total += 1

        # ----------------------------------------------------
        # ACCURACY
        # ----------------------------------------------------

        if ids[0] == expected:
            top1 += 1

        if expected in ids:
            top3 += 1

        # ----------------------------------------------------
        # FAILURE
        # ----------------------------------------------------

        if ids[0] != expected:

            print("\n" + "-" * 70)

            print(
                f"Question: "
                f"{row['question']}"
            )

            print(
                f"Expected FAQ: {expected}"
            )

            print(
                f"Retrieved IDs: {ids}"
            )

            for rank, result in enumerate(
                results,
                start=1
            ):

                print(
                    f"\n{rank}. FAQ {result['id']}"
                )

                print(
                    f"   Final: "
                    f"{result['final_score']:.3f}"
                )

                print(
                    f"   Semantic: "
                    f"{result['semantic_score']:.3f}"
                )

                print(
                    f"   Keyword: "
                    f"{result['keyword_score']:.3f}"
                )

                print(
                    f"   Question: "
                    f"{result['question']}"
                )

    # ========================================================
    # FINAL RESULTS
    # ========================================================

    print("\n")
    print("=" * 70)

    if total > 0:

        print(
            f"Top-1 Accuracy: "
            f"{top1}/{total} "
            f"({top1 / total:.1%})"
        )

        print(
            f"Top-3 Accuracy: "
            f"{top3}/{total} "
            f"({top3 / total:.1%})"
        )

    print(
        f"Off-topic fallbacks: "
        f"{fallback_count}"
    )

    print("=" * 70)