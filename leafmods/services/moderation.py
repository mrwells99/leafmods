import re


BANNED_KEYWORDS = [
    "nigg", "fagg", "kike", "chink", "coon", "wetback", "spic", "towelhead",
    "sandnigg", "heil hitler", "white power", "gas the", "kill all", "jewish scum",
    "porn", "xxx", "onlyfans", "nudes", "blowjob", "dick pic", "pussy", "anal", "cum", "cock",
    "buy now", "free robux", "click here", "cash app", "venmo me", "paypal me", "telegram",
    "visit my", "get rich quick", "hot singles", "crypto giveaway",
    "kill yourself", "kys", "die in a fire", "retard", "mentally ill", "autist", "rape",
    "white genocide", "great replacement", "the holocaust didn’t happen",
]
BANNED_COMMENT_PATTERNS = (
    "http://", "https://", ".onion", ".ru", "t.me/", "bit.ly",
    "<script", "</script", "onerror=", "onload=", "document.cookie", "alert(", "eval(", "fetch(", "window.location"
)
# Stems catch every variant ("nigga", "faggot", "retarded"), so they only need
# a boundary in front. Everything else must match as a whole word, so innocent
# words that merely contain one ("document", "analysis", "raccoon") pass.
BANNED_STEMS = ("nigg", "fagg", "sandnigg", "retard", "autist", "porn")
BANNED_WORDS_RE = re.compile(
    r"\b(?:"
    + "|".join(re.escape(stem) for stem in BANNED_STEMS)
    + r")|\b(?:"
    + "|".join(re.escape(word) for word in BANNED_KEYWORDS if word not in BANNED_STEMS)
    + r")\b",
    re.IGNORECASE,
)
MIN_COMMENT_LENGTH = 5


def is_comment_clean(comment):
    lower = comment.lower()
    if len(lower.strip()) < MIN_COMMENT_LENGTH:
        return False, "Comment too short. Add more detail."
    if BANNED_WORDS_RE.search(comment) or any(pattern in lower for pattern in BANNED_COMMENT_PATTERNS):
        return False, "Comment contains restricted content."
    return True, None
