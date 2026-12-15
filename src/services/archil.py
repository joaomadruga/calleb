"""Archil compute for Calleb, with the Calleb disk mounted at /mnt/archil.

Sandbox: a persistent Linux microVM (https://docs.archil.com/compute/sandboxes/introduction), created
with the Python SDK, listed in the Archil console, used for several commands and stopped at the end.
run(): a one-shot serverless exec (https://docs.archil.com/compute/serverless-execution), kept as a
fallback, through the REST endpoint POST /api/disks/{disk}/exec.
"""

import asyncio
import time
from dataclasses import dataclass

import httpx

from src.core.config import settings

MOUNT = "/mnt/archil"


@dataclass
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    seconds: float       # end to end, from this server
    execute_ms: int      # inside the microVM
    queue_ms: int        # waiting for a microVM


def base_url() -> str:
    region = settings.archil_region.removeprefix("aws-")  # aws-us-east-1 -> us-east-1
    return settings.archil_control_url or f"https://control.green.{region}.aws.prod.archil.com"


def headers() -> dict:
    if not settings.archil_api_key:
        raise ValueError("ARCHIL_API_KEY is required to run Archil sandboxes")
    return {"Authorization": f"Bearer {settings.archil_api_key}"}


_disk_id: str | None = None


async def disk_id() -> str:
    """ARCHIL_DISK_ID, or the id of the disk named ARCHIL_DISK_NAME."""
    global _disk_id
    if settings.archil_disk_id:
        return settings.archil_disk_id
    if _disk_id:
        return _disk_id
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(f"{base_url()}/api/disks", headers=headers())
        response.raise_for_status()
    for disk in response.json().get("data", []):
        if disk.get("name") == settings.archil_disk_name:
            _disk_id = disk["id"]
            return _disk_id
    raise ValueError(f"No Archil disk named {settings.archil_disk_name}")


async def run(command: str) -> ExecResult:
    """Run one shell command in an Archil sandbox (limit: 5 minutes, 4 MiB of output per stream)."""
    started = time.monotonic()
    async with httpx.AsyncClient(timeout=330) as client:
        response = await client.post(f"{base_url()}/api/disks/{await disk_id()}/exec",
                                     headers=headers(), json={"command": command})
        response.raise_for_status()
    data = response.json()["data"]
    timing = data.get("timing", {})
    return ExecResult(exit_code=data.get("exitCode", -1), stdout=data.get("stdout", ""), stderr=data.get("stderr", ""),
                      seconds=round(time.monotonic() - started, 2), execute_ms=timing.get("executeMs", 0),
                      queue_ms=timing.get("queueMs", 0))


class Sandbox:
    """One Archil sandbox for one automated test. The SDK is synchronous, so calls run in a thread."""

    def __init__(self, name: str, labels: dict[str, str] | None = None):
        self.name = name
        self.labels = labels or {}
        self.sandbox = None
        self.boot_seconds = 0.0

    @property
    def id(self) -> str:
        return getattr(self.sandbox, "id", "")

    async def start(self) -> "Sandbox":
        import archil
        archil.configure(api_key=settings.archil_api_key, region=settings.archil_region)
        disk = await disk_id()
        started = time.monotonic()
        # conditional: the disk can stay mounted elsewhere (a Mac, the server) while the sandbox writes to it.
        self.sandbox = await asyncio.to_thread(
            archil.create_sandbox, name=self.name, labels=self.labels, vcpu_count=1, mem_size_mib=2048,
            max_ttl_seconds=settings.archil_sandbox_ttl_seconds,
            mounts=[archil.SandboxMountSpec(disk=disk, path=MOUNT, conditional=True)], wait=True)
        self.boot_seconds = round(time.monotonic() - started, 2)
        return self

    async def exec(self, command: str, timeout_seconds: int = 120) -> ExecResult:
        started = time.monotonic()
        result = await asyncio.to_thread(self.sandbox.exec, command, cwd=MOUNT, timeout_seconds=timeout_seconds)
        seconds = round(time.monotonic() - started, 2)
        return ExecResult(exit_code=result.exit_code if result.exit_code is not None else -1,
                          stdout=result.stdout or "", stderr=result.stderr or "", seconds=seconds,
                          execute_ms=int(seconds * 1000), queue_ms=0)

    async def close(self) -> str:
        """Stop (kept in the console), delete, or leave running, as ARCHIL_SANDBOX_AFTER says."""
        if self.sandbox is None or settings.archil_sandbox_after == "running":
            return "left running"
        await asyncio.to_thread(self.sandbox.stop)
        if settings.archil_sandbox_after == "delete":
            await asyncio.to_thread(self.sandbox.delete)
            return "stopped and deleted"
        return "stopped (still listed in the Archil console)"
