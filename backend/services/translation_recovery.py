"""Recover the single-process queue without replaying interrupted remote calls."""

from db.jobs import get_jobs, update_job

INTERRUPTED = "Server restarted — job interrupted"


def recover(queue, enabled):
    # Redis workers can outlive the web process. Never claim their jobs.
    if queue.get_backend_info().get("type") != "memory":
        return
    from services.translation_jobs import run_job

    for status in ("running", "queued"):
        # Snapshot before submitting so job completions cannot move the pagination.
        page = get_jobs(status=status, per_page=200)
        items = list(page["data"])
        for n in range(2, page.get("total_pages", 1) + 1):
            items.extend(get_jobs(page=n, status=status, per_page=200)["data"])
        for item in reversed(items):
            if queue.get_job(item["id"]) is not None:
                continue
            if status == "running" or item.get("force") or not enabled:
                update_job(item["id"], "failed", error=INTERRUPTED)
                continue
            queue.enqueue(run_job, item, job_id=item["id"])
