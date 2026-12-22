"""Recover the translation queue after a restart without replaying interrupted remote calls."""

from db.jobs import get_jobs, update_job

INTERRUPTED = "Server restarted — job interrupted"


def _all(status):
    # Snapshot before submitting so job completions cannot move the pagination.
    page = get_jobs(status=status, per_page=200)
    items = list(page["data"])
    for n in range(2, page.get("total_pages", 1) + 1):
        items.extend(get_jobs(page=n, status=status, per_page=200)["data"])
    return items


def recover(queue, enabled):
    memory = queue.get_backend_info().get("type") == "memory"
    if not memory:
        # A Redis worker can outlive the web process, so only a job with no
        # Redis entry is ours: wanted search and the post-processor run their
        # translation inline in this process and set it 'running' themselves.
        # RQ's get_job answers None on a connection error too, so prove the
        # connection first; an unreachable Redis claims nothing.
        client = getattr(queue, "redis_client", None)
        if client is not None:
            client.ping()
    from services.translation_jobs import run_job

    for status in ("running", "queued") if memory else ("running",):
        for item in reversed(_all(status)):
            if queue.get_job(item["id"]) is not None:
                continue
            if status == "running" or item.get("force") or not enabled:
                update_job(item["id"], "failed", error=INTERRUPTED)
                continue
            queue.enqueue(run_job, item, job_id=item["id"])
