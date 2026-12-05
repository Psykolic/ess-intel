"""Leitura do SDE: container local (zip ou pasta) ou download remoto.

O SDE completo tem ~1 GB; baixar tudo uma vez é aceitável para uso pessoal, mas
o container também suporta importar de um zip/pasta já presente no disco (útil
para testes e para quem não quer esperar o download). O download remoto é
*opcional* e isolado nesta camada.
"""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import Protocol

REGIONS_MEMBER = "mapRegions.yaml"
SYSTEMS_MEMBER = "mapSolarSystems.yaml"
GATES_MEMBER = "mapStargates.yaml"
SECURITY_MEMBERS = ("mapSolarSystemSecurity.yaml", "mapSolarSystemSecurity.csv")

_BUILD_RE = re.compile(r"(\d{5,})")


class SdeReadError(RuntimeError):
    """Falha ao abrir/ler o SDE (arquivo inexistente, corrompido, membro ausente)."""


class SdeContainer(Protocol):
    """Origem dos arquivos do SDE (alinhado por sufixo de nome de membro)."""

    def member_names(self) -> list[str]: ...

    def read_member(self, path: str) -> bytes: ...

    def build(self) -> str: ...

    def describe(self) -> str: ...


class ZipContainer:
    """SDE empacotado (formato oficial de distribuição)."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        try:
            self._zip = zipfile.ZipFile(self.path)
        except (zipfile.BadZipFile, FileNotFoundError, OSError) as exc:
            raise SdeReadError(f"nao foi possivel abrir o zip do SDE: {self.path} ({exc})") from exc

    def member_names(self) -> list[str]:
        return self._zip.namelist()

    def read_member(self, path: str) -> bytes:
        return self._zip.read(path)

    def build(self) -> str:
        try:
            phobos = json.loads(self._zip.read("phobos").decode("utf-8", "replace"))
            for key in ("buildNumber", "build", "releaseDate"):
                if key in phobos:
                    return str(phobos[key])
        except Exception:
            pass
        match = _BUILD_RE.search(self.path.stem)
        return match.group(1) if match else "desconhecido"

    def describe(self) -> str:
        return f"zip:{self.path.name}"

    def close(self) -> None:
        self._zip.close()


class DirContainer:
    """SDE já extraído em uma pasta."""

    def __init__(self, path: Path | str):
        root = Path(path)
        if not root.is_dir():
            raise SdeReadError(f"pasta do SDE nao encontrada: {root}")
        self.path = root
        self._files = [
            f for f in root.rglob("*")
            if f.is_file() and "__MACOSX" not in str(f) and not f.name.startswith(".")
        ]

    def member_names(self) -> list[str]:
        return [str(f.relative_to(self.path).as_posix()) for f in self._files]

    def read_member(self, path: str) -> bytes:
        return (self.path / path).read_bytes()

    def build(self) -> str:
        phobos = self.path / "phobos"
        if phobos.is_file():
            try:
                data = json.loads(phobos.read_text(encoding="utf-8", errors="replace"))
                for key in ("buildNumber", "build", "releaseDate"):
                    if key in data:
                        return str(data[key])
            except Exception:
                pass
        match = _BUILD_RE.search(self.path.name)
        return match.group(1) if match else "desconhecido"

    def describe(self) -> str:
        return f"dir:{self.path.name}"


def open_container(path: Path | str) -> SdeContainer:
    """Abre um container local por extensão (.zip) ou pasta."""
    target = Path(path)
    if target.is_dir():
        return DirContainer(target)
    if target.suffix.lower() == ".zip":
        return ZipContainer(target)
    raise SdeReadError(
        f"formato de SDE nao suportado: {target} (use um .zip ou uma pasta extraida)"
    )


def find_member(container: SdeContainer, wanted: str) -> str | None:
    """Localiza um arquivo pelo sufixo do nome (SDE usa prefixos como sde/map/)."""
    names = container.member_names()
    for name in names:
        if name.endswith(wanted) and not name.endswith("/"):
            return name
    return None


def read_member_text(container: SdeContainer, wanted: str, required: bool = True) -> str | None:
    """Lê e decodifica um membro. Retorna None se ausente e não obrigatório."""
    member = find_member(container, wanted)
    if member is None:
        if required:
            raise SdeReadError(f"arquivo ausente no SDE: {wanted}")
        return None
    data = container.read_member(member)
    return data.decode("utf-8", errors="replace")


def security_member(container: SdeContainer) -> str | None:
    """Arquivo de segurança do sistema (YAML ou CSV, conforme a versão do SDE)."""
    for wanted in SECURITY_MEMBERS:
        member = find_member(container, wanted)
        if member is not None:
            return member
    return None


def download_sde(url: str, dest_dir: Path | str, progress_every_mb: float = 64.0) -> Path:
    """Baixa o SDE para o cache local e devolve o caminho do zip.

    Isolado aqui para não contaminar o resto do app; `httpx` só é importado
    quando esta função é chamada. O build é derivado do nome do arquivo.
    """
    try:
        import httpx
    except ImportError as exc:  # pragma: no cover - dependência declarada
        raise SdeReadError(f"download requer httpx: {exc}") from exc

    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    filename = url.rstrip("/").split("/")[-1] or "sde.zip"
    target = dest / filename

    downloaded = 0
    next_report = progress_every_mb * 1024 * 1024
    with httpx.stream("GET", url, follow_redirects=True, timeout=60.0) as response:
        if response.status_code >= 400:
            raise SdeReadError(f"download falhou ({response.status_code}): {url}")
        with open(target, "wb") as handle:
            for chunk in response.iter_bytes():
                handle.write(chunk)
                downloaded += len(chunk)
                if downloaded >= next_report:
                    next_report = downloaded + progress_every_mb * 1024 * 1024
    return target
