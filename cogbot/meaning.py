"""Local concept search with term weighting and corpus-specific latent semantic indexing."""
from collections import Counter, defaultdict
from functools import lru_cache
from heapq import nlargest
import math
import hashlib
import re

from . import provision

# Seed synonyms for new repositories with too little text to learn associations.
FAMILIES = (
    "authentication authenticate auth login signin signon credentials",
    "authorization authorize permission acl access roles",
    "logout signout revoke", "signup register registration onboarding",
    "payment payments billing invoice invoices checkout charge charges",
    "notification notifications notify alert alerts push",
    "email mail smtp inbox", "customer customers user users account accounts",
    "database db persistence persist storage sql repository",
    "password passwords passphrase passwd", "exception error errors failure failures failed",
    "cache caching memoize memoization cached", "queue jobs worker background scheduler",
    "retry retries backoff reconnect", "timeout deadline expiry expire expires ttl expiration",
    "configuration settings config preferences", "image images picture photos avatar thumbnail",
    "cart basket shopping", "currency money price amount cents pricing",
    "encrypt encryption ciphertext", "delete remove discard deletion",
    "navigate navigation routing router routes redirect", "download fetch retrieve",
    "update modify edit change", "parse parser parsing decode deserialize",
    "test tests testing spec unittest pytest", "validation validate validator check",
    "upload uploads attachment attachments", "logger log logging telemetry",
)
CONCEPT = {word: group.split()[0] for group in FAMILIES for word in group.split()}
IGNORE = set("""the and for with from this that return import class const var let true false none export
def fn func pub public void int string self new function async await how what where does which find
please fix implement add make code project change file files use into not are using about its can
when our but all will should you what who get set data have edit update only without""".split())
TOKENS = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\b)|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")
PHRASES = re.compile(r"\b(sign|log)[\s_-]+(in|up|out|on)\b", re.I)


def words(text):
    text = PHRASES.sub(r"\1\2", text)
    for match in TOKENS.finditer(text):
        token = match[0].lower()
        if 2 <= len(token) <= 48 and token not in IGNORE:
            yield CONCEPT.get(token, token)


@lru_cache(maxsize=1)
def matrix_library():
    provision.enable()
    try:
        import numpy
    except (ImportError, OSError):
        return None
    return numpy


def term_id(word):
    # Persist weighted term identifiers instead of source snippets.
    return hashlib.blake2b(word.encode(), digest_size=12).hexdigest()


class Meaning:
    def __init__(self):
        self.vectors = {}
        self.postings = defaultdict(set)
        self.cache = {}

    def remove(self, path):
        self.cache.clear()
        for term in self.vectors.pop(path, {}):
            bucket = self.postings[term]
            bucket.discard(path)
            if not bucket:
                del self.postings[term]

    def vector(self, path, source, symbols):
        vec = Counter(words(source[:24576]))
        vec.update(list(words(path)) * 4)
        vec.update(list(words(' '.join(name for name, _ in symbols))) * 6)
        return {term_id(k): v for k, v in vec.most_common(160)}

    def add(self, path, source, symbols, vector=None):
        self.cache.clear()
        self.vectors[path] = vector if vector is not None else self.vector(path, source, symbols)
        for term in self.vectors[path]:
            self.postings[term].add(path)

    def rank(self, query, limit=10):
        tokens = tuple(term_id(w) for w in sorted(set(words(query[:600])))[:32])
        if tokens not in self.cache:
            if len(self.cache) >= 32:
                self.cache.clear()
            self.cache[tokens] = self._scores(tokens)
        return self.cache[tokens][:limit]

    def _scores(self, tokens):
        count = len(self.vectors)
        direct = Counter()
        for word in tokens:
            matches = self.postings.get(word, ())
            weight = math.log1p(count / (1 + len(matches)))
            for path in matches:
                direct[path] += weight * (1 + math.log(self.vectors[path][word]))
        if not direct:
            return []
        order = sorted(direct, key=lambda p: (-direct[p], len(p), p))
        pool = list(order[:96])
        # Include documents sharing distinctive vocabulary with the best matches.
        related = Counter()
        for path in order[:6]:
            for word, tf in self.vectors[path].items():
                hits = self.postings[word]
                if 1 < len(hits) <= min(128, max(3, count // 3)):
                    for other in sorted(hits):
                        if other not in direct:
                            related[other] += tf / len(hits)
        pool.extend(nlargest(128-len(pool), related, key=related.get))
        peak = direct[order[0]]
        scores = {path: direct[path] / peak for path in pool}
        np = matrix_library() if len(pool) >= 4 else None
        if np is not None:
            self.project(np, tokens, pool, scores)
        return sorted([(path, score) for path, score in scores.items() if score > 0.09],
                      key=lambda row: (-row[1], len(row[0]), row[0]))

    def project(self, np, tokens, pool, scores):
        """Cosine similarity in a truncated TF-IDF document eigenspace."""
        freq = Counter(term for p in pool for term in self.vectors[p])
        vocab = list(dict.fromkeys([*tokens, *(term for term, _ in freq.most_common(512))]))
        matrix = np.zeros((len(pool), len(vocab)))
        for i, path in enumerate(pool):
            vector = self.vectors[path]
            matrix[i] = [math.log1p(vector.get(t, 0)) * math.log1p(len(pool)/(1+freq[t])) for t in vocab]
        matrix /= np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-9)
        try:
            eig, basis = np.linalg.eigh(matrix @ matrix.T)
        except np.linalg.LinAlgError:
            return
        k = min(24, max(2, len(pool)//3))
        axes = basis[:, -k:]
        singular = np.sqrt(np.maximum(eig[-k:], 1e-10))
        latent = axes * singular
        query = (axes.T @ matrix[:, :len(tokens)].sum(axis=1)) / singular
        cos = (latent @ query) / np.maximum(np.linalg.norm(latent, axis=1)*np.linalg.norm(query), 1e-9)
        for p, sim in zip(pool, cos):
            scores[p] = 0.72*scores[p] + 0.28*max(0, float(sim))
