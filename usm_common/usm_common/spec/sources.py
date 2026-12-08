"""Where a component's code comes from.

At release time the Central Manager pins every source: git ref -> commit, image tag ->
digest, bundle -> sha256. The pinned fields are what make a release reproducible.
"""

import re
from typing import Annotated, Literal, Union

from pydantic import Field, field_validator, model_validator

from usm_common.spec.base import Strict

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_COMMIT = re.compile(r"^[0-9a-f]{7,40}$")


class DirectorySource(Strict):
    """A folder that already exists on the target node."""

    type: Literal["directory"]
    path: str
    # in_place: run from `path` directly (no copy, no rollback); release: copy into a release dir
    mode: Literal["in_place", "release"] = "in_place"


class BundleSource(Strict):
    """A directory uploaded by the CLI as a zip; agents download it from central by hash."""

    type: Literal["bundle"]
    path: str | None = None  # developer-side directory (CLI only)
    artifact_id: str | None = None  # set by central after upload
    sha256: str | None = None

    @field_validator("sha256")
    @classmethod
    def check_sha(cls, v: str | None) -> str | None:
        if v is not None and not _SHA256.match(v):
            raise ValueError("sha256 must be 64 lowercase hex characters")
        return v


class GitSource(Strict):
    type: Literal["git"]
    repo: str
    ref: str = "main"  # branch, tag or commit
    subdir: str | None = None
    commit: str | None = None  # pinned at release time
    auth: str | None = None  # secret reference, e.g. "${secret:github_deploy_key}"

    @field_validator("commit")
    @classmethod
    def check_commit(cls, v: str | None) -> str | None:
        if v is not None and not _COMMIT.match(v):
            raise ValueError("commit must be a hex git SHA")
        return v


class ArchiveSource(Strict):
    type: Literal["archive"]
    url: str
    sha256: str | None = None
    subdir: str | None = None

    @field_validator("url")
    @classmethod
    def check_url(cls, v: str) -> str:
        if not v.startswith(("http://", "https://")):
            raise ValueError("url must start with http:// or https://")
        return v


class DockerImageSource(Strict):
    type: Literal["docker_image"]
    image: str  # acme/app:1.2, ghcr.io/acme/app:tag, registry:5000/app@sha256:...
    digest: str | None = None  # pinned at release time: "sha256:<64 hex>"
    registry_auth: str | None = None  # secret reference
    pull: Literal["if_missing", "always"] = "if_missing"

    @field_validator("digest")
    @classmethod
    def check_digest(cls, v: str | None) -> str | None:
        if v is not None and not (v.startswith("sha256:") and _SHA256.match(v[7:])):
            raise ValueError("digest must look like sha256:<64 hex>")
        return v

    @property
    def pinned_ref(self) -> str:
        """What to pull: the digest when known, else the image as written."""
        if self.digest:
            return f"{image_name(self.image)}@{self.digest}"
        return self.image


class DockerfileSource(Strict):
    type: Literal["dockerfile"]
    context: GitSource | BundleSource | DirectorySource = Field(discriminator="type")
    dockerfile: str = "Dockerfile"
    build_args: dict[str, str] = Field(default_factory=dict)
    push_to: str | None = None


class ComposeSource(Strict):
    """Passthrough: run an existing docker-compose project as-is."""

    type: Literal["compose"]
    files: list[str] = Field(default_factory=lambda: ["docker-compose.yml"], min_length=1)
    context: GitSource | BundleSource | DirectorySource = Field(discriminator="type")

    @model_validator(mode="after")
    def check_files(self) -> "ComposeSource":
        if any(not f.strip() for f in self.files):
            raise ValueError("compose file names must not be empty")
        return self


Source = Annotated[
    Union[DirectorySource, BundleSource, GitSource, ArchiveSource, DockerImageSource, DockerfileSource, ComposeSource],
    Field(discriminator="type"),
]
CONTAINER_SOURCES = {"docker_image", "dockerfile", "compose"}


def image_name(image: str) -> str:
    """Image without tag/digest: 'ghcr.io/a/b:1.0' -> 'ghcr.io/a/b', 'reg:5000/a' -> 'reg:5000/a'."""
    name = image.split("@", 1)[0]
    last = name.rsplit("/", 1)[-1]
    if ":" in last:
        name = name[: len(name) - len(last)] + last.split(":", 1)[0]
    return name


def is_pinned(source) -> bool:
    match source.type:
        case "directory":
            return True  # lives on the node; nothing to pin
        case "bundle":
            return source.sha256 is not None
        case "git":
            return source.commit is not None
        case "archive":
            return source.sha256 is not None
        case "docker_image":
            return source.digest is not None or "@sha256:" in source.image
        case "dockerfile" | "compose":
            return is_pinned(source.context)
    return False
