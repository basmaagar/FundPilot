"""Pure-python BM25 (no dependencies) with accent-folding and light stemming."""
import math, re, unicodedata
from collections import Counter
STOP = set("a an the of to for and or in on at by with is are be do does i my me we you it this that what which who how where when can need get "
           "le la les un une des du de et ou en au aux pour par avec est sont que qui quel quelle quels quelles comment ou pas sur dans ce cette mon ma mes".split())
def norm(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")
def stem(w):
    for suf in ("ations", "ation", "ings", "ing", "ed", "es", "s", "x"):
        if len(w) > len(suf) + 3 and w.endswith(suf): return w[: -len(suf)]
    return w
def tokens(text):
    return [stem(w) for w in re.findall(r"[a-z0-9]+", norm(text)) if w not in STOP]
class BM25:
    def __init__(self, docs, k1=1.5, b=0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(tokens(d)) for d in docs]
        self.len = [sum(c.values()) for c in self.tf]
        self.avg = sum(self.len) / max(1, len(docs))
        df = Counter(t for c in self.tf for t in c)
        n = len(docs)
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}
    def scores(self, query):
        q = tokens(query); out = []
        for tf, ln in zip(self.tf, self.len):
            s = 0.0
            for t in q:
                f = tf.get(t, 0)
                if f: s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * ln / self.avg))
            out.append(s)
        return out