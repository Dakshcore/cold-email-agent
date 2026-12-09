import re

class SpamPrevention:
    SPAM_WORDS = {"act now","action required","buy direct","call now","click here","click below","congratulations","dear friend","dear sir","exclusive deal","extra income","for free","free access","free gift","free info","free instant","free investment","free offer","full refund","get paid","great offer","guaranteed","hidden charges","increase sales","limited time","lose weight","lowest price","make money","million dollars","miracle","money back","no cost","no fees","no obligation","no purchase","no strings attached","not spam","offer expires","once in a lifetime","one time","order now","order today","pre-approved","prize","profit","risk free","satisfaction guaranteed","save big money","special promotion","subscribe now","this isn't spam","urgent","viagra","weight loss","winner","work at home","work from home","you are a winner","zero risk","delve","revolutionize","game changer","unlock","unleash","supercharge","skyrocket","secret sauce"}

    @staticmethod
    def calculate_spam_score(subject: str, body: str) -> dict:
        text = f"{subject} {body}".lower()
        # Whole words only, so "profit" does not flag "profitable" and "winner" does not flag "winners".
        flagged = sorted(w for w in SpamPrevention.SPAM_WORDS if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", text))
        score = len(flagged) * 2
        caps_ratio = sum(1 for c in subject if c.isupper()) / max(len(subject), 1)
        if caps_ratio > 0.5: score += 5; flagged.append("EXCESSIVE_CAPS")
        if "!!!" in subject or "???" in subject: score += 3; flagged.append("EXCESSIVE_PUNCTUATION")
        if len(subject) < 3 or len(subject) > 100: score += 2; flagged.append("SUBJECT_LENGTH")
        return {"score":score,"risk":"high" if score>8 else "medium" if score>4 else "low","flagged_words":flagged,"pass":score<=4}
