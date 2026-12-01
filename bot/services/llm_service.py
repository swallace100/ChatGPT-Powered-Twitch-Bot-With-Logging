from __future__ import annotations

import os
from base64 import b64decode
from datetime import datetime
from typing import Optional, Tuple

# The `openai` package is used only as a generic HTTP client: its chat
# completions format is the de facto standard spoken by Ollama, LM Studio,
# llama.cpp, vLLM and most hosted providers.
from openai import OpenAI

DEFAULT_IMAGE_SIZE = "1024x1024"

# Sent as the system message with every AI command; the personality is added to it.
BASE_SYSTEM_PROMPT = (
    "You are a chatbot in a Twitch chat. Keep replies short, friendly and "
    "suitable for a general audience. Reply with the requested text only."
)


# The client library refuses an empty key, but local servers ignore it,
# so this stands in when a base URL is set without a key.
LOCAL_PLACEHOLDER_KEY = "not-needed"


class LLMService:
    """Provider-neutral client for text and image generation.

    Talks to any server that implements the common `/v1/chat/completions` API,
    such as a local Ollama or LM Studio instance or a hosted provider.

    Args:
        api_key: API key for a hosted provider. Not needed for a local server.
        log_dir: Base directory used when saving generated images from base64.
        base_url: Server endpoint (e.g. http://localhost:11434/v1).
        model: Chat model name on that server (e.g. llama3.2).
        personality: Optional description of the bot's personality, added to
            the system message for every chat request.

    Notes:
        - `chat()` returns a plain string (or None on failure).
        - `image()` returns (url_or_path, error_message). If the API returns a URL,
          that is preferred; otherwise, the base64 payload is saved as a PNG under
          `<log_dir>/images/` and the local path is returned.
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str | None = None,
        log_dir: str = "logs",
        personality: str = "",
    ) -> None:
        self._client = OpenAI(api_key=api_key or LOCAL_PLACEHOLDER_KEY, base_url=base_url)
        self._log_dir = log_dir
        self.model = model
        self.personality = personality.strip()

    @property
    def system_prompt(self) -> str:
        """The system message: the base instructions plus the personality."""
        if not self.personality:
            return BASE_SYSTEM_PROMPT
        return f"{BASE_SYSTEM_PROMPT}\n\nYour personality:\n{self.personality}"

    # ---------- Text ----------

    def chat(
        self,
        prompt: str,
        model: Optional[str] = None,
        temperature: float = 1.2,
        timeout: Optional[float] = 30.0,
    ) -> Optional[str]:
        """Generate a short text response for the given prompt.

        Args:
            prompt: What to write (sent as the user message).
            model: Model name to use. Defaults to the service's configured model.
            temperature: Sampling temperature.
            timeout: Optional request timeout in seconds.

        Returns:
            The model’s text response, stripped, or None on failure.
        """
        try:
            resp = self._client.chat.completions.create(
                model=model or self.model,
                messages=[
                    {"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": prompt},
                ],
                temperature=temperature,
                timeout=timeout,
            )
            return (resp.choices[0].message.content or "").strip()
        except Exception as e:
            print("LLM error:", e)
            return None

    # ---------- Image ----------

    def image(
        self,
        prompt: str,
        size: str = DEFAULT_IMAGE_SIZE,
        timeout: Optional[float] = 60.0,
    ) -> Tuple[Optional[str], Optional[str]]:
        """Generate an image for the given prompt.

        Args:
            prompt: Natural language description of the desired image.
            size: Image size (e.g., '1024x1024').
            timeout: Optional request timeout in seconds.

        Returns:
            (url_or_path, error):
              - If API returns a hosted URL, (url, None)
              - If API returns base64, (local_file_path, None)
              - On failure/missing data, (None, error_message)
        """
        try:
            resp = self._client.images.generate(prompt=prompt, size=size, timeout=timeout)
            data = resp.data[0]

            # Prefer a hosted URL if present
            url = getattr(data, "url", None)
            if url:
                return url, None

            # Otherwise handle base64 payload
            b64 = getattr(data, "b64_json", None)
            if b64:
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                out = os.path.join(self._log_dir, "images")
                os.makedirs(out, exist_ok=True)
                path = os.path.join(out, f"image_{ts}.png")
                with open(path, "wb") as f:
                    f.write(b64decode(b64))
                return path, None

            return None, "No image data returned."
        except Exception as e:
            print("LLM image error:", e)
            return None, "Image generation failed."
