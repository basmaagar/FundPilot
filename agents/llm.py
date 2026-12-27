"""The only place the agents talk to a language model. Every call can fail or be absent: callers always
have a deterministic fallback, and no LLM output is used without validation."""
import json

from rag import gemini


class LLM:
    """extract(prompt, system) -> dict or None (JSON mode, small model); write(prompt, system) -> str or None."""

    def extract(self, prompt, system=""):
        return None

    def write(self, prompt, system=""):
        return None

    def extract_many(self, prompt, system=""):
        """Like extract, for a longer JSON answer (several texts at once). Same fallback: None."""
        return self.extract(prompt, system)

    @property
    def available(self):
        return False


class GeminiLLM(LLM):
    def __init__(self, key=None, model=None, fast_model=None):
        self.key = gemini.api_key(key)
        self.model, self.fast_model = model or gemini.MODEL, fast_model or gemini.FAST_MODEL
        self.errors = []

    @property
    def available(self):
        return bool(self.key)

    def extract(self, prompt, system=""):
        if not self.key:
            return None
        try:
            out = json.loads(gemini.generate(prompt, system=system, model=self.fast_model, json_mode=True,
                                             key=self.key, max_tokens=800, temperature=0))
            return out if isinstance(out, dict) else None
        except (gemini.GeminiError, ValueError) as e:
            self.errors.append(str(e)[:120])
            return None

    def extract_many(self, prompt, system=""):
        """One JSON answer holding several texts: the main model, room for a few paragraphs."""
        if not self.key:
            return None
        try:
            out = json.loads(gemini.generate(prompt, system=system, model=self.model, json_mode=True,
                                             key=self.key, max_tokens=4096, temperature=0.2))
            return out if isinstance(out, dict) else None
        except (gemini.GeminiError, ValueError) as e:
            self.errors.append(str(e)[:120])
            return None

    def write(self, prompt, system=""):
        if not self.key:
            return None
        try:
            return gemini.generate(prompt, system=system, model=self.model, key=self.key, max_tokens=900, temperature=0.2).strip()
        except gemini.GeminiError as e:
            self.errors.append(str(e)[:120])
            return None