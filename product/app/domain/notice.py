"""The collection notice shown on the apply page (Privacy Act, APP 5).

Versioned: the version a candidate agreed to is stored with their consent. A wording
change is a new version; old versions stay so past consent stays explainable.
Not legal advice; reviewed by an employment lawyer before real use (master plan phase 10).
"""

NOTICE_VERSION = "v1"
RETENTION_MONTHS = 12


def notice_text(company: str) -> list[str]:
    return [
        f"{company} collects your name, contact details, answers and CV to assess your "
        "application for this role.",
        "An AI assisted system helps screen applications: it compares your CV and answers "
        "with the job's requirements and suggests a rating. A person makes every decision "
        "to progress or decline an application.",
        "Shortlisted applicants may receive a phone call from an AI assistant, which will "
        "tell you it is an AI and ask before recording.",
        "Your information is seen only by the hiring team and the services that run this "
        "system. It is not sold or used to train AI models.",
        f"We keep your application for {RETENTION_MONTHS} months after the role closes, then "
        "delete it. You can ask us to delete it sooner, or to see or correct it, at any time.",
        "You do not have to apply, but we cannot consider your application without this "
        "information.",
    ]


CONSENT_LABEL = (
    "I have read this notice and agree to my application being assessed with AI assistance "
    "as described."
)


def screen_invite_text(
    *,
    first_name: str | None,
    company: str,
    job_title: str,
    link: str,
    expires: str,
    reply_to: str,
    attempt: int,
) -> str:
    """Phase 6: the screening call invite. States up front that Sam is an AI and that the
    call is recorded; no decision, no score, no promise. The link is built at delivery."""
    again = " We weren't able to talk last time, so here is a new link." if attempt > 1 else ""
    lines = [
        f"Hi {first_name}," if first_name else "Hi,",
        f"Thank you for your application for the {job_title} role at {company}. We'd like "
        f"to ask you a few quick questions.{again}",
        "Sam, our AI assistant, can do this with you whenever suits you before the link "
        "expires. It takes about ten minutes in your web browser, by voice or by typing:",
        link,
        "Sam will tell you it is an AI and will ask before the call is recorded and "
        "transcribed. If you would rather speak with a person, reply to this email.",
        f"This link is for you only and expires on {expires}.",
        f"Questions, or want us to delete your application and data? Contact {reply_to}.",
        f"{company} Recruitment",
    ]
    return "\n\n".join(lines)


def acknowledgement_text(
    *, first_name: str | None, company: str, job_title: str | None, reply_to: str
) -> str:
    """Sent once to each candidate ingested from a connected inbox (phase 5B brief Q6).
    They never saw the apply page, so this carries the collection notice. No decision,
    no score, no promise."""
    role = f"the {job_title} role" if job_title else "a role with us"
    lines = [
        f"Hi {first_name}," if first_name else "Hi,",
        f"Thank you for your application for {role} at {company}. We have received your CV.",
        "How we handle your application:",
        *(f"- {p}" for p in notice_text(company)),
        f"If you have any questions, or want us to delete your application and data, reply "
        f"to this email or contact {reply_to}.",
        f"{company} Recruitment",
    ]
    return "\n\n".join(lines)
