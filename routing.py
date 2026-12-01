MIN_QUALIFYING_CONFIDENCE = 0.75
MIN_READABLE_LETTERS = 10
MIN_LETTER_RATIO = 0.40

CONTACT_FIELDS = ("email", "company_name", "contact_name", "company_domain")


def _has_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def is_gibberish(raw_text: str | None) -> bool:
    text = raw_text or ""
    letter_count = sum(char.isalpha() for char in text)

    if letter_count < MIN_READABLE_LETTERS:
        return True

    non_space_count = sum(not char.isspace() for char in text)
    return letter_count / non_space_count < MIN_LETTER_RATIO


def route_lead(
    raw_text: str | None,
    extracted: dict | None,
    enrichment: dict | None,
    *,
    extraction_failed: bool,
) -> tuple[str, str]:
    if is_gibberish(raw_text):
        return "REJECTED", "The message has too little readable text."

    if extraction_failed or not isinstance(extracted, dict):
        return "NEEDS_REVIEW", "Automatic extraction failed."

    intent = extracted.get("intent") or "UNKNOWN"

    if intent == "SPAM":
        return "REJECTED", "The message was identified as spam."

    if intent == "UNKNOWN" and not any(
        _has_text(extracted.get(field)) for field in CONTACT_FIELDS
    ):
        return "REJECTED", "No actionable business request was identified."

    if intent == "SUPPORT":
        return "NEEDS_REVIEW", "This is a customer support request."

    if intent not in ("SALES", "PARTNERSHIP"):
        return "NEEDS_REVIEW", "The business intent is unclear."

    confidence = extracted.get("confidence_score")
    if type(confidence) not in (int, float) or not 0.0 <= confidence <= 1.0:
        return "NEEDS_REVIEW", "Extraction confidence is invalid."

    if confidence < MIN_QUALIFYING_CONFIDENCE:
        return (
            "NEEDS_REVIEW",
            f"Extraction confidence is below {MIN_QUALIFYING_CONFIDENCE:.2f}.",
        )

    # Extraction has already checked the email format and its presence in the message.
    if not _has_text(extracted.get("email")):
        return "NEEDS_REVIEW", "A contact email is missing."

    checks = enrichment if isinstance(enrichment, dict) else {}
    verified_business_domain = (
        checks.get("domain_valid") is True
        and checks.get("is_free_email") is False
    )

    if verified_business_domain:
        return "AUTO_QUALIFIED", "The contact has a verified business email domain."

    if checks.get("website_live") is True:
        return "AUTO_QUALIFIED", "The company website was verified."

    if checks.get("is_free_email") is True:
        return (
            "NEEDS_REVIEW",
            "The contact uses free or disposable email and has no verified company website.",
        )

    return (
        "NEEDS_REVIEW",
        "Neither the business email domain nor the company website was verified.",
    )