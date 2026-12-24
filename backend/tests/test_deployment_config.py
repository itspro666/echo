"""The deployment configuration, checked where it cannot be run.

Docker is not available in CI, so the Compose file and the images are checked as
data: the facts that broke the runtime once (a worker that could not reach Redis,
an export archive written in one container and read in another) are asserted
here so they cannot come back unnoticed.
"""

from importlib.metadata import requires
from pathlib import Path

import yaml
from packaging.requirements import Requirement
from packaging.version import Version

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text())
SERVICES = COMPOSE["services"]
EXPORT_PATH = "/app/var/exports"


def volumes_of(service: str) -> list[str]:
    return list(SERVICES[service].get("volumes", []))


def environment_of(service: str) -> dict:
    return dict(SERVICES[service].get("environment", {}))


# --------------------------------------------------------------------------- #
# Services
# --------------------------------------------------------------------------- #


def test_the_compose_project_defines_every_service_the_stack_needs():
    assert {"db", "redis", "backend", "worker", "beat", "frontend"} <= set(SERVICES)


def test_every_service_has_a_healthcheck():
    for name in ("db", "redis", "backend", "worker", "beat"):
        assert SERVICES[name].get("healthcheck"), name


def test_the_api_waits_for_its_dependencies_to_be_ready():
    depends = SERVICES["backend"]["depends_on"]
    assert depends["db"]["condition"] == "service_healthy"
    assert depends["redis"]["condition"] == "service_healthy"


def test_the_worker_and_beat_wait_for_database_and_broker():
    for name in ("worker", "beat"):
        depends = SERVICES[name]["depends_on"]
        assert depends["db"]["condition"] == "service_healthy", name
        assert depends["redis"]["condition"] == "service_healthy", name


# --------------------------------------------------------------------------- #
# Configuration the processes must agree on
# --------------------------------------------------------------------------- #


def test_the_api_worker_and_beat_select_the_environment_explicitly():
    for name in ("backend", "worker", "beat"):
        assert "ECHO_ENV" in environment_of(name), name


def test_the_api_and_worker_share_the_database_and_broker():
    assert (
        environment_of("backend")["ECHO_DATABASE_URL"]
        == environment_of("worker")["ECHO_DATABASE_URL"]
    )
    assert environment_of("backend")["ECHO_REDIS_URL"] == environment_of("worker")["ECHO_REDIS_URL"]
    assert (
        environment_of("beat")["ECHO_DATABASE_URL"]
        == environment_of("backend")["ECHO_DATABASE_URL"]
    )
    assert environment_of("beat")["ECHO_REDIS_URL"] == environment_of("backend")["ECHO_REDIS_URL"]


def test_the_database_and_broker_urls_point_at_the_compose_services():
    assert "@db:5432/echo" in environment_of("backend")["ECHO_DATABASE_URL"]
    assert environment_of("backend")["ECHO_REDIS_URL"].startswith("redis://redis:6379/")


# --------------------------------------------------------------------------- #
# Export storage: one volume, one path, both containers
# --------------------------------------------------------------------------- #


def test_the_api_and_the_worker_share_the_export_directory():
    """The worker writes the archive and the API serves it: same filesystem."""
    for name in ("backend", "worker"):
        assert environment_of(name)["ECHO_EXPORT_STORAGE_DIR"] == EXPORT_PATH, name
        assert f"exportdata:{EXPORT_PATH}" in volumes_of(name), name


def test_the_export_volume_is_named_and_declared():
    assert "exportdata" in COMPOSE["volumes"]
    assert any(volume.startswith("exportdata:") for volume in volumes_of("backend"))


def test_the_export_directory_is_not_the_frontend_build_directory():
    assert not EXPORT_PATH.startswith("/app/dist")
    assert "dist" not in EXPORT_PATH


# --------------------------------------------------------------------------- #
# Frontend image
# --------------------------------------------------------------------------- #


def test_the_frontend_image_serves_the_production_build():
    dockerfile = (REPO_ROOT / "frontend" / "Dockerfile").read_text()

    assert "npm run build" in dockerfile
    assert 'vite", "preview' in dockerfile or "vite preview" in dockerfile
    assert "npm run dev" not in dockerfile


def test_the_frontend_api_base_url_is_a_build_argument():
    """Vite inlines VITE_* at build time; a runtime variable would do nothing."""
    args = SERVICES["frontend"]["build"].get("args", {})
    assert "VITE_API_BASE_URL" in args
    assert "environment" not in SERVICES["frontend"]


# --------------------------------------------------------------------------- #
# Dependencies the worker needs to start
# --------------------------------------------------------------------------- #


def _pinned(requirement_name: str) -> Version:
    for line in (REPO_ROOT / "backend" / "requirements.txt").read_text().splitlines():
        line = line.strip()
        if line.lower().startswith(f"{requirement_name}=="):
            return Version(line.split("==", 1)[1])
    raise AssertionError(f"{requirement_name} is not pinned in requirements.txt")


def test_the_installed_kombu_accepts_the_pinned_redis():
    """kombu 5.7 refuses redis-py below 6.4, which crashed the worker at startup."""
    redis_version = _pinned("redis")
    kombu_requires = [r for r in requires("kombu") or [] if "redis" in r.lower()]

    assert kombu_requires, "kombu no longer declares a redis requirement to check"
    requirement = Requirement(kombu_requires[0].split(";")[0].strip())
    assert requirement.specifier.contains(
        redis_version, prereleases=True
    ), f"kombu requires {requirement.specifier} but requirements.txt pins redis {redis_version}"


def test_kombu_and_celery_are_pinned():
    _pinned("kombu")
    _pinned("celery")
    _pinned("redis")


# --------------------------------------------------------------------------- #
# Local AI provider networking
# --------------------------------------------------------------------------- #


def test_the_containers_reach_ollama_on_the_host():
    """localhost inside a container is the container: the host needs a name."""
    for name in ("backend", "worker"):
        environment = environment_of(name)
        assert "host.docker.internal" in environment["ECHO_OLLAMA_BASE_URL"], name
        assert "host.docker.internal:host-gateway" in SERVICES[name]["extra_hosts"], name


def test_the_default_provider_is_local():
    from app.core.config import Settings

    defaults = Settings()
    assert defaults.ai_provider == "ollama"
    assert defaults.ollama_base_url.startswith("http://localhost:11434")
    assert defaults.embedding_dimensions == 768
