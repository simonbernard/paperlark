"""Job kinds, shared by the code that enqueues and the worker that runs them."""

from uuid import NAMESPACE_URL, UUID, uuid5

PROCESS_UPLOAD = "pipeline.process_upload"
# Brings every document up to date with the folders; one coalesced job per tenant's library.
MATCH_LIBRARY = "library.match"


def match_library_job_id(tenant_id: UUID) -> UUID:
    return uuid5(NAMESPACE_URL, f"paperlark:library-match:{tenant_id}")


# Changes within this time after the first one are matched in the same run.
MATCH_LIBRARY_DELAY_SECONDS = 10

# Higher runs first. Uploads never wait behind re-matching the library, which
# yields after each document while an upload waits.
UPLOAD_PRIORITY = 10
LIBRARY_PRIORITY = 0
