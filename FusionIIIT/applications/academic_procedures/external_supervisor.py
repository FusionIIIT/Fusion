"""The external co-supervisor on a thesis proposal.

Thesis Proposal has an optional box for one, and students took it for
their own details: in December 2026 all 23 entries were the students
themselves. Such an entry is refused on the form and ignored where it exists.
"""


def _words(name):
    return sorted((name or '').casefold().split())


def is_own_entry(student, name, email):
    """Whether these "external co-supervisor" details are the student's own:
    the same name in any order, or the email of their own roll number."""
    own_name = _words(student.id.user.get_full_name())
    mailbox = (email or '').split('@')[0].strip().casefold()
    return ((bool(own_name) and _words(name) == own_name)
            or mailbox == student.pk.casefold())


def external_co_supervisor(student, proposal):
    """Name of the co-supervisor from outside, or '' if there is none."""
    name = (proposal.external_name or '').strip()
    return '' if is_own_entry(student, name, proposal.external_email) else name
