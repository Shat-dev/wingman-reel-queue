"""Turn an Instagram caption from queue.json into a YouTube Shorts title, description and tags.

Pure functions, no network, so they can be tested on the real captions.

The Instagram caption has this shape (every language follows it):

    <hook line>                      -> title, and the first line of the description
    <optional extra paragraphs>      -> kept
    Follow @app.wingman to learn...  -> dropped (an Instagram handle means nothing on YouTube)
    Wingman is the app that...       -> kept
    Become the man that...           -> kept
    Link in bio.                     -> dropped, replaced by the App Store line below
    Keywords:                        -> dropped
    [a, b, c, ...]                   -> becomes tags, and the first three become hashtags
"""
from __future__ import annotations

import re

TITLE_MAX = 100          # YouTube's limit, in characters
DESCRIPTION_MAX = 4900   # YouTube's limit is 5000 bytes; leave room for multibyte text
TAGS_MAX = 450           # YouTube's limit is 500 characters for all tags together
HASHTAGS = 3

# "Link in bio" as each account writes it. Removed wherever it appears in a line.
LINK_IN_BIO = re.compile(
    r"\s*(Link in (?:der )?[Bb]io|Lien en bio|Link en la bio|リンクはプロフィールから)[.。]?",
)
# The header line above the keyword list.
KEYWORDS_HEADER = re.compile(r"^\s*(Keywords|Mots-clés|Palabras clave|キーワード)\s*[:：]\s*$")
# Any line that points at an Instagram handle ("Follow @app.wingman ...", "@wingman.app.jp をフォロー...").
HANDLE = re.compile(r"@[A-Za-z0-9_.]+")

# The line that replaces "Link in bio". The channel's profile links carry the tagged App Store link.
# Written as a native speaker would say it, not translated word for word.
APP_LINE = {
    "en": 'Get Wingman: search "Wingman" on the App Store, or tap the link on our channel.',
    "de": "Hol dir Wingman: Such im App Store nach „Wingman“ oder tipp auf den Link auf unserem Kanal.",
    "fr": "Télécharge Wingman : cherche « Wingman » sur l'App Store, ou touche le lien sur notre chaîne.",
    "es": "Descarga Wingman: busca “Wingman” en la App Store o toca el link de nuestro canal.",
    "ja": "Wingmanのダウンロードは、App Storeで「Wingman」と検索するか、チャンネルのリンクから。",
}


# Used when a caption has no keyword block (a few split-screen skits). Taken from each account's
# usual keyword list, so the hashtags match the rest of the channel.
DEFAULT_KEYWORDS = {
    "en": ["dating confidence", "how to talk to women", "dating advice for men", "how to approach women"],
    "de": ["Selbstvertrauen beim Dating", "Frauen ansprechen", "Flirten lernen", "Dating Tipps für Männer"],
    "fr": ["confiance en soi", "aborder une femme", "séduction", "conseils drague"],
    "es": ["confianza para ligar", "cómo hablarle a una mujer", "cómo acercarse a una mujer", "consejos de citas para hombres"],
    "ja": ["恋愛", "会話術", "話しかけ方", "女性との会話"],
}


def _clean(text: str) -> str:
    """YouTube rejects < and > in titles and descriptions."""
    return text.replace("<", "").replace(">", "").strip()


def _paragraphs(caption: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", caption.strip()) if p.strip()]


def split_caption(caption: str) -> tuple[list[str], list[str]]:
    """(kept paragraphs, keywords)."""
    kept: list[str] = []
    keywords: list[str] = []
    for para in _paragraphs(caption):
        lines = para.split("\n")
        if KEYWORDS_HEADER.match(lines[0]):
            body = " ".join(lines[1:]).strip()
            keywords = [k.strip() for k in body.strip("[]").split(",") if k.strip()]
            continue
        if para.startswith("[") and para.endswith("]") and not keywords:
            keywords = [k.strip() for k in para.strip("[]").split(",") if k.strip()]
            continue
        if HANDLE.search(para):
            continue
        para = LINK_IN_BIO.sub("", para).strip()
        if para:
            kept.append(para)
    return kept, keywords


def hashtag(term: str) -> str:
    """'dating confidence' -> '#DatingConfidence'; '恋愛' -> '#恋愛'."""
    words = re.findall(r"\w+", term)
    if not words:
        return ""
    # Upper-casing a Japanese character is a no-op, so one rule covers every language.
    return "#" + "".join(w[:1].upper() + w[1:] for w in words)


def make_title(hook: str) -> str:
    hook = _clean(hook.split("\n")[0])
    if len(hook) <= TITLE_MAX:
        return hook
    cut = hook[: TITLE_MAX - 1]
    if " " in cut:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,.;:—-") + "…"


def make_tags(keywords: list[str]) -> list[str]:
    tags: list[str] = []
    total = 0
    for k in keywords:
        k = _clean(k)
        # YouTube counts a tag with a space as if it were quoted, two characters more.
        cost = len(k) + (2 if " " in k else 0) + (1 if tags else 0)
        if not k or total + cost > TAGS_MAX:
            continue
        tags.append(k)
        total += cost
    return tags


def youtube_metadata(caption: str, language: str) -> dict:
    """{"title", "description", "tags"} for one queue item's caption."""
    kept, keywords = split_caption(caption)
    keywords = keywords or DEFAULT_KEYWORDS.get(language, DEFAULT_KEYWORDS["en"])
    if not kept:
        raise ValueError("caption has no text left after removing the Instagram-only lines")
    title = make_title(kept[0])
    tags = [h for h in (hashtag(k) for k in keywords[:HASHTAGS]) if h]
    parts = [_clean(p) for p in kept]
    parts.append(APP_LINE.get(language, APP_LINE["en"]))
    if tags:
        parts.append(" ".join(tags))
    description = "\n\n".join(parts)
    if len(description) > DESCRIPTION_MAX:
        description = description[: DESCRIPTION_MAX - 1] + "…"
    return {"title": title, "description": description, "tags": make_tags(keywords)}
