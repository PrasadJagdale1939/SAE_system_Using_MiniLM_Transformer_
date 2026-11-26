from collections import Counter
from dataclasses import dataclass
from math import log, sqrt
from pathlib import Path

import nltk
from nltk.corpus import wordnet
from nltk.stem import WordNetLemmatizer
from nltk.tokenize import PunktSentenceTokenizer

from .stop_words import ENGLISH_STOP_WORDS

nltk.data.path.insert(0, str(Path(__file__).parent / "nltk_data"))
# Load the corpus once before any concurrent requests use the lemmatizer.
wordnet.ensure_loaded()
lemmatizer = WordNetLemmatizer()
sentence_tokenizer = PunktSentenceTokenizer()
# With two documents, smoothed IDF is 1 for shared features and this value otherwise.
UNIQUE_FEATURE_IDF = 1 + log(3 / 2)


@dataclass(frozen=True)
class Grade:
    score: int
    similarity: float
    length_penalty_applied: bool


def _features(text: str) -> list[str]:
    tokens = [
        token
        for sentence in sentence_tokenizer.tokenize(text.lower())
        for token in nltk.word_tokenize(sentence, preserve_line=True)
    ]
    lemmas = [lemmatizer.lemmatize(token) for token in tokens if token.isalnum()]
    words = [word for word in lemmas if word not in ENGLISH_STOP_WORDS]
    bigrams = [f"{first} {second}" for first, second in zip(words, words[1:])]
    return words + bigrams


def _tfidf_norm(counts: Counter[str], shared: set[str]) -> float:
    return sqrt(sum(
        (count if feature in shared else count * UNIQUE_FEATURE_IDF) ** 2
        for feature, count in counts.items()
    ))


def grade_answer(reference: str, answer: str, max_score: int) -> Grade:
    if not answer.strip():
        return Grade(score=0, similarity=0.0, length_penalty_applied=False)

    reference_counts = Counter(_features(reference))
    answer_counts = Counter(_features(answer))
    if not reference_counts and not answer_counts:
        return Grade(score=0, similarity=0.0, length_penalty_applied=False)

    similarity = 0.0
    shared = reference_counts.keys() & answer_counts.keys()
    if shared:
        dot_product = sum(reference_counts[feature] * answer_counts[feature] for feature in shared)
        norms = _tfidf_norm(reference_counts, shared) * _tfidf_norm(answer_counts, shared)
        similarity = min(1.0, dot_product / norms)
    length_ratio = len(answer.split()) / max(len(reference.split()), 1)
    length_penalty_applied = length_ratio < 0.2
    score = similarity * max_score
    if length_penalty_applied:
        score *= 0.6
    return Grade(round(score), similarity, length_penalty_applied)
