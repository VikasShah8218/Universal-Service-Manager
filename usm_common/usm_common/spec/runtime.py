"""How a native (non-container) component's environment is prepared.

`type: auto` (the default) lets the agent detect it from the files in the source.
"""

from typing import Annotated, Literal, Union

from pydantic import Field

from usm_common.spec.base import Strict


class AutoRuntime(Strict):
    type: Literal["auto"] = "auto"


class PythonRuntime(Strict):
    type: Literal["python"]
    version: str | None = None  # "3.12"; None = whatever python the agent finds
    # dependency file / tool; None = detect (uv.lock, poetry, Pipfile.lock, requirements.txt, pyproject)
    deps: str | None = None
    installer: Literal["auto", "uv", "pip", "poetry", "pipenv", "none"] = "auto"
    # use an existing virtualenv instead of building one (e.g. C:/Users/x/Envs/nvr)
    venv: str | None = None


class NodeRuntime(Strict):
    type: Literal["node"]
    version: str | None = None
    installer: Literal["auto", "npm", "pnpm", "yarn", "none"] = "auto"
    production: bool = False  # npm ci --omit=dev


class GoRuntime(Strict):
    type: Literal["go"]
    build: list[str] = Field(default_factory=lambda: ["go", "build", "-o", "bin/app", "."])


class DotnetRuntime(Strict):
    type: Literal["dotnet"]
    project: str | None = None
    configuration: str = "Release"


class JavaRuntime(Strict):
    type: Literal["java"]
    tool: Literal["auto", "maven", "gradle"] = "auto"


class BinaryRuntime(Strict):
    """Nothing to prepare: the command is a ready executable or script."""

    type: Literal["binary"]


Runtime = Annotated[
    Union[AutoRuntime, PythonRuntime, NodeRuntime, GoRuntime, DotnetRuntime, JavaRuntime, BinaryRuntime],
    Field(discriminator="type"),
]
