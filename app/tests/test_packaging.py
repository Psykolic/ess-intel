"""Pacote enxuto (regra do dono) e app Qt sem Tk."""

from __future__ import annotations

import os
import shutil
import site
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import build_preview  # noqa: E402

DEV_MARKERS = ("tests/", "AGENTS.md", "CHANGELOG", "HANDOFF", "verify.sh", "/tools/",
               "pyproject.toml", "Makefile", ".forgejo", ".github")
REPO = Path(__file__).resolve().parents[2]


def _package_arcs() -> list[str]:
    return [arc for _path, arc in build_preview.package_files()]


def test_closure_has_only_runtime_code():
    arcs = _package_arcs()
    assert "app/ess_intel/__main__.py" in arcs
    assert "app/ess_intel/dashboard_page.py" in arcs
    assert "ess/evetimer/services/dashboard_model.py" in arcs
    assert not [a for a in arcs if any(m in a for m in DEV_MARKERS)]
    assert not [a for a in arcs if a.startswith("ess/evetimer/ui/")]   # telas Tk ficam de fora
    assert any(a.endswith("OFL-Inter.txt") for a in arcs)


def test_character_picker_is_in_the_package():
    """A tela de escolha é importada pelo __main__: tem de ir para a prévia."""
    assert "app/ess_intel/character_picker.py" in _package_arcs()


def test_runtime_data_files_are_in_the_package():
    """Schema e ícone lidos por caminho relativo ao módulo vão no zip."""
    arcs = _package_arcs()
    assert "intel/eve_intel/db/schema.sql" in arcs
    assert "intel/eve_intel/ui/assets/check.svg" in arcs
    for icon in ("check-on-accent.svg", "arrow-up.svg", "arrow-down.svg"):
        assert f"intel/eve_intel/ui/assets/{icon}" in arcs


def test_every_runtime_data_file_is_included():
    """Nenhum dado de runtime (ess/, intel/ ou app/) fica fora por esquecimento."""
    arcs = set(_package_arcs())
    roots = (REPO / "app" / "ess_intel", REPO / "ess" / "evetimer",
             REPO / "intel" / "eve_intel")
    missing = []
    for root in roots:
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix == ".py":
                continue
            if "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            arc = build_preview._arc(path)
            if arc not in arcs:
                missing.append(arc)
    assert not missing


def test_preview_zip_has_pyw_launcher_and_no_bat(tmp_path):
    readme = tmp_path / "README.txt"
    readme.write_text("ESS-Intel\n", encoding="utf-8")
    out = tmp_path / "preview.zip"
    names = build_preview.build(out, readme)
    assert "ESS-Intel.pyw" in names
    with zipfile.ZipFile(out) as zf:
        files = zf.namelist()
    assert "ESS-Intel-preview/ESS-Intel.pyw" in files
    assert not [f for f in files if Path(f).suffix.lower() in (".bat", ".cmd")]


def test_build_preview_no_longer_accepts_launcher(tmp_path):
    readme = tmp_path / "README.txt"
    readme.write_text("ESS-Intel\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        build_preview.main([str(tmp_path / "x.zip"), "--readme", str(readme),
                            "--launcher", str(tmp_path / "x.bat")])
    assert exc.value.code != 0


def test_release_zip_uses_versioned_root_and_leia_me(tmp_path):
    """O pacote de release tem raiz ESS-Intel-VERSAO e o LEIA-ME como README."""
    out = tmp_path / "release.zip"
    assert build_preview.main([str(out), "--release", "9.0.0"]) == 0
    with zipfile.ZipFile(out) as zf:
        files = zf.namelist()
    root = "ESS-Intel-9.0.0/"
    assert f"{root}ESS-Intel.pyw" in files
    assert f"{root}LEIA-ME.txt" in files
    assert not [f for f in files if Path(f).suffix.lower() in (".bat", ".cmd")]
    assert not [f for f in files if not f.startswith(root)]
    # Itens de desenvolvimento nunca entram no pacote.
    assert not [f for f in files if any(marker in f for marker in DEV_MARKERS)]


def test_release_zip_has_every_runtime_module_and_data_file(tmp_path):
    """Todo módulo do app e da CLI do intel, mais os dados, dentro do ZIP final."""
    out = tmp_path / "release.zip"
    assert build_preview.main([str(out), "--release", "9.0.0"]) == 0
    root = "ESS-Intel-9.0.0/"
    with zipfile.ZipFile(out) as zf:
        names = {n[len(root):] for n in zf.namelist() if n.startswith(root)}
        raw_readme = zf.read(f"{root}LEIA-ME.txt")
    readme = raw_readme.decode("utf-8")
    required = (
        "app/ess_intel/__main__.py",
        "intel/eve_intel/__main__.py",
        "intel/eve_intel/app.py",
        "intel/eve_intel/sde/importer.py",
        "intel/eve_intel/sde/parsers.py",
        "intel/eve_intel/zkill/client.py",
        "intel/eve_intel/zkill/processor.py",
        "intel/eve_intel/db/schema.sql",
        "intel/eve_intel/ui/assets/check.svg",
        "intel/eve_intel/ui/assets/check-on-accent.svg",
        "intel/eve_intel/ui/assets/arrow-up.svg",
        "intel/eve_intel/ui/assets/arrow-down.svg",
        "app/ess_intel/assets/fonts/Inter.ttf",
    )
    assert not (set(required) - names)
    assert not [a for a in names if any(marker in a for marker in DEV_MARKERS)]
    # O LEIA-ME do pacote é sempre o texto de release, com fim de linha CRLF
    # (abre bem no Bloco de Notas do Windows), em qualquer sistema que gere o zip.
    assert readme.splitlines() == build_preview.RELEASE_README.read_text(
        encoding="utf-8").splitlines()
    assert b"\n" not in raw_readme.replace(b"\r\n", b"")


# Sem ``-S`` o interpretador processa os ``.pth`` do site: uma instalação
# editável do checkout entraria no ``sys.path`` e esconderia módulo faltando no
# zip. Os subprocessos rodam com ``-S`` e recebem as dependências externas
# explicitamente no ``PYTHONPATH`` (sem ``.pth``). A auditoria percorre *todos*
# os módulos carregados, inclusive as dependências transitivas. Os namespaces
# do próprio ESS-Intel não têm isenção: todo módulo ``ess_intel``,
# ``eve_intel`` e ``evetimer`` carregado tem de vir da pasta extraída, nunca de
# uma instalação em site-packages (que mascararia um pacote ausente no zip).
AUDIT_CODE = r'''
import os
import sys
from pathlib import Path

assert sys.flags.no_site, "site ligado no subprocesso (faltou -S)"
package = Path(sys.argv[1]).resolve()
repo = Path(sys.argv[2]).resolve()
external = [Path(p).resolve() for p in sys.argv[3].split(os.pathsep) if p]
source_roots = [repo / "app", repo / "ess", repo / "intel"]
runtime_namespaces = ("ess_intel", "eve_intel", "evetimer")


def _module_paths(module):
    """Arquivo e pastas de um módulo, inclusive as porções de namespace."""
    paths = []
    location = getattr(module, "__file__", None)
    if location:
        paths.append(Path(location).resolve())
    for entry in getattr(module, "__path__", None) or ():
        candidate = Path(entry).resolve()
        if candidate not in paths:
            paths.append(candidate)
    return paths


def _inside(path, base):
    return path == base or base in path.parents


def loaded_outside_package():
    """Módulos do runtime carregados fora da pasta extraída.

    Site-packages só vale para dependências de terceiros; para os namespaces
    do ESS-Intel a origem é sempre o zip extraído, mesmo que o pacote também
    esteja instalado no ambiente. Pacotes namespace (sem ``__file__``) são
    auditados pelas pastas de ``__path__``: uma porção instalada no ambiente
    também conta como origem externa.
    """
    leaks = []
    for name, module in list(sys.modules.items()):
        paths = _module_paths(module)
        if not paths:
            continue
        if name.partition(".")[0] in runtime_namespaces:
            outside = [path for path in paths if not _inside(path, package)]
            if outside:
                leaks.append(f"{name} -> " + ", ".join(str(p) for p in outside))
            continue
        if all(any(_inside(path, dep) for dep in external) for path in paths):
            continue
        from_checkout = [path for path in paths
                         if any(_inside(path, root) for root in source_roots)]
        if from_checkout:
            leaks.append(f"{name} -> " + ", ".join(str(p) for p in from_checkout))
    return leaks
'''

# Reportar o módulo e a origem externa é parte do contrato: o teste negativo
# confere os dois no stderr.
IMPORT_BODY = r'''
for sub in ("intel", "ess", "app"):
    sys.path.insert(0, str(package / sub))

# Importa o app inteiro (as janelas puxam ``evetimer``) e a CLI do intel: um
# pacote ausente no zip não pode ser suprido pela instalação do ambiente.
import ess_intel.__main__
import ess_intel.character_picker
import ess_intel.dashboard_page
import ess_intel.esi_accounts
import ess_intel.intel_service
import ess_intel.main_window
import ess_intel.timer_window
import eve_intel.app
import eve_intel.__main__
import eve_intel.sde.importer
import eve_intel.sde.parsers
import eve_intel.zkill.client
import eve_intel.zkill.processor

leaks = loaded_outside_package()
assert not leaks, "modulos do runtime fora da pasta extraida: " + "; ".join(leaks)
expected = os.environ.get("EXPECT_EXTERNAL_MODULE")
if expected:
    # Controle do teste negativo: prova que a cópia instalada supre o módulo.
    location = Path(sys.modules[expected].__file__).resolve()
    assert any(_inside(location, dep) for dep in external), location
    print("fallback ok")
else:
    print("imports ok")
'''

IMPORT_CODE = AUDIT_CODE + IMPORT_BODY
NAMESPACE_RULE = 'runtime_namespaces = ("ess_intel", "eve_intel", "evetimer")'

# O ``-m`` do segundo processo é o mesmo ``runpy.run_module``, mas com a
# auditoria depois: o ``--help`` também não pode carregar código de fora.
HELP_CODE = AUDIT_CODE + r'''
import runpy

for sub in ("intel", "ess", "app"):
    sys.path.insert(0, str(package / sub))

# ``runpy`` executa o módulo como ``__main__`` e o tira de ``sys.modules`` no
# fim; a importação explícita antes garante que a origem do ``eve_intel.__main__``
# seja auditada mesmo depois do ``--help``.
import eve_intel.__main__
origin = Path(eve_intel.__main__.__file__).resolve()
assert package in origin.parents, f"eve_intel.__main__ fora da pasta extraida: {origin}"
leaks = loaded_outside_package()
assert not leaks, "modulos do runtime fora da pasta extraida: " + "; ".join(leaks)

sys.argv = ["eve_intel", "--help"]
try:
    runpy.run_module("eve_intel", run_name="__main__")
except SystemExit as exc:
    assert exc.code in (0, None), exc.code

leaks = loaded_outside_package()
assert not leaks, "modulos do runtime fora da pasta extraida: " + "; ".join(leaks)
print("help ok")
'''


def _audit_without_namespace_rule(code: str) -> str:
    """Mesma auditoria com a trava dos três namespaces desligada (controle)."""
    assert NAMESPACE_RULE in code
    return code.replace(NAMESPACE_RULE, "runtime_namespaces = ()")


def _external_dependency_dirs() -> list[str]:
    """Pastas de terceiros (site-packages) para o ``PYTHONPATH`` explícito."""
    directories: list[str] = []
    for raw in (*site.getsitepackages(), site.getusersitepackages()):
        path = Path(raw)
        if path.is_dir() and str(path) not in directories:
            directories.append(str(path))
    return directories


def _isolated_env(tmp_path: Path, package: Path,
                  external: list[str]) -> dict[str, str]:
    env = dict(os.environ)
    home = tmp_path / "home"
    home.mkdir()
    env.update({
        "HOME": str(home),
        "USERPROFILE": str(home),
        "APPDATA": str(home),
        "LOCALAPPDATA": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "EVE_INTEL_HOME": str(tmp_path / "eve-intel"),
        "QT_QPA_PLATFORM": "offscreen",
        "PYTHONDONTWRITEBYTECODE": "1",
        # Só o zip e as dependências externas: nenhum caminho do checkout.
        "PYTHONPATH": os.pathsep.join(
            [*(str(package / sub) for sub in ("app", "ess", "intel")),
             *external]),
    })
    env.pop("PYTHONHOME", None)
    env.pop("EXPECT_EXTERNAL_MODULE", None)
    return env


def _release_package_extracted(tmp_path: Path) -> Path:
    out = tmp_path / "release.zip"
    assert build_preview.main([str(out), "--release", "9.0.0"]) == 0
    extract = tmp_path / "extract"
    with zipfile.ZipFile(out) as zf:
        zf.extractall(extract)
    return extract / "ESS-Intel-9.0.0"


def _installed_site_packages(tmp_path: Path) -> Path:
    """Instalação não editável de mentira: os três pacotes em site-packages."""
    installed = tmp_path / "site-packages"
    installed.mkdir()
    for source, name in ((REPO / "app" / "ess_intel", "ess_intel"),
                         (REPO / "intel" / "eve_intel", "eve_intel"),
                         (REPO / "ess" / "evetimer", "evetimer")):
        shutil.copytree(source, installed / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return installed


def test_release_zip_runs_outside_the_repository(tmp_path):
    """O zip extraído importa e roda sozinho: o teste não usa o import_closure."""
    out = tmp_path / "release.zip"
    assert build_preview.main([str(out), "--release", "9.0.0"]) == 0
    extract = tmp_path / "extract"
    with zipfile.ZipFile(out) as zf:
        zf.extractall(extract)
    package = extract / "ESS-Intel-9.0.0"

    for data in ("intel/eve_intel/db/schema.sql",
                 "intel/eve_intel/ui/assets/check.svg",
                 "intel/eve_intel/ui/assets/check-on-accent.svg",
                 "intel/eve_intel/ui/assets/arrow-up.svg",
                 "intel/eve_intel/ui/assets/arrow-down.svg"):
        assert (package / data).is_file(), data

    external = _external_dependency_dirs()
    env = _isolated_env(tmp_path, package, external)
    args = [str(package), str(REPO), os.pathsep.join(external)]
    imports = subprocess.run(
        [sys.executable, "-S", "-c", IMPORT_CODE, *args],
        cwd=package, env=env, capture_output=True, text=True, timeout=60)
    assert imports.returncode == 0, (
        f"stdout:\n{imports.stdout}\nstderr:\n{imports.stderr}")

    help_result = subprocess.run(
        [sys.executable, "-S", "-m", "eve_intel", "--help"],
        cwd=package, env=env, capture_output=True, text=True, timeout=60)
    assert help_result.returncode == 0, (
        f"stdout:\n{help_result.stdout}\nstderr:\n{help_result.stderr}")
    assert "usage: eve_intel" in help_result.stdout.lower()

    audited_help = subprocess.run(
        [sys.executable, "-S", "-c", HELP_CODE, *args],
        cwd=package, env=env, capture_output=True, text=True, timeout=60)
    assert audited_help.returncode == 0, (
        f"stdout:\n{audited_help.stdout}\nstderr:\n{audited_help.stderr}")


def test_audit_rejects_namespace_package_from_site_packages(tmp_path):
    """Módulo sem ``__file__`` também é auditado pelas pastas de ``__path__``."""
    package = (tmp_path / "package").resolve()
    installed = (tmp_path / "site-packages" / "eve_intel").resolve()
    (package / "intel" / "eve_intel").mkdir(parents=True)
    installed.mkdir(parents=True)
    code = AUDIT_CODE + r'''
import types

namespace = types.ModuleType("eve_intel")
namespace.__path__ = [str(package / "intel" / "eve_intel"), sys.argv[4]]
sys.modules["eve_intel"] = namespace
leaks = loaded_outside_package()
assert leaks, "namespace externo nao auditado"
assert any("eve_intel ->" in leak and sys.argv[4] in leak for leak in leaks), leaks
print("namespace ok")
'''
    result = subprocess.run(
        [sys.executable, "-S", "-c", code, str(package), str(REPO),
         str(installed), str(installed)],
        cwd=package, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, (
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}")
    assert "namespace ok" in result.stdout


@pytest.mark.parametrize(
    ("missing", "fallback_module", "extend_path"),
    (("ess/evetimer", "evetimer.core.timer", False),
     ("intel/eve_intel/zkill", "eve_intel.zkill.client", True)),
)
def test_release_audit_rejects_runtime_modules_from_site_packages(
        tmp_path, missing, fallback_module, extend_path):
    """Pacote ausente do zip não pode ser suprido pela instalação do ambiente.

    Simula uma instalação não editável em ``site-packages`` (os três pacotes
    copiados para uma pasta no ``PYTHONPATH``) e tira do zip extraído o
    ``evetimer`` ou o ``zkill``. Sem a trava dos namespaces a isenção de
    site-packages deixaria o teste verde, mas o controle abaixo prova primeiro
    que a cópia instalada realmente supre o módulo ausente.
    """
    package = _release_package_extracted(tmp_path)
    shutil.rmtree(package / missing)
    installed = _installed_site_packages(tmp_path)
    if extend_path:
        # Um pacote regular extraído não procura submódulos no ``__path__`` da
        # cópia instalada: só remover o ``zkill`` daria ``ModuleNotFoundError``
        # sem exercitar a auditoria. Anunciar a cópia instalada no ``__path__``
        # (mecanismo de pacote namespace) deixa o fallback alcançável e também
        # cobre a auditoria dos caminhos de ``__path__``.
        init = package / "intel" / "eve_intel" / "__init__.py"
        init.write_text(
            init.read_text(encoding="utf-8")
            + f"\n__path__.append({str(installed / 'eve_intel')!r})\n",
            encoding="utf-8")

    external = [*_external_dependency_dirs(), str(installed)]
    env = _isolated_env(tmp_path, package, external)
    args = [str(package), str(REPO), os.pathsep.join(external)]

    # Controle: desligada a trava, o import inteiro passa e o módulo que falta
    # no zip vem mesmo da cópia externa.
    control = subprocess.run(
        [sys.executable, "-S", "-c", _audit_without_namespace_rule(IMPORT_CODE), *args],
        cwd=package, env=dict(env, EXPECT_EXTERNAL_MODULE=fallback_module),
        capture_output=True, text=True, timeout=60)
    assert control.returncode == 0, (
        f"o controle não carregou {fallback_module} da cópia instalada:\n"
        f"stdout:\n{control.stdout}\nstderr:\n{control.stderr}")
    assert "fallback ok" in control.stdout

    result = subprocess.run(
        [sys.executable, "-S", "-c", IMPORT_CODE, *args],
        cwd=package, env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode != 0, (
        f"a auditoria aceitou {missing} ausente do zip "
        f"(site-packages no PYTHONPATH):\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}")
    assert "imports ok" not in result.stdout
    # A falha tem de ser da auditoria e apontar o módulo e a origem externa,
    # não um ModuleNotFoundError que deixaria o teste verde sem auditar nada.
    assert "modulos do runtime fora da pasta extraida" in result.stderr
    assert fallback_module in result.stderr
    assert str(installed.resolve()) in result.stderr


def test_release_accepts_release_candidate_version(tmp_path):
    assert build_preview.release_package_name("9.0.0-rc.1") == "ESS-Intel-9.0.0-rc.1"
    out = tmp_path / "release.zip"
    assert build_preview.main([str(out), "--release", "9.0.0-rc.1"]) == 0
    with zipfile.ZipFile(out) as zf:
        assert all(n.startswith("ESS-Intel-9.0.0-rc.1/") for n in zf.namelist())


@pytest.mark.parametrize("version", ("", "9.0.0-rc.", "9.0.0-", "../9.0",
                                     "9.0.0 beta", "9.0.0-rc.1.2"))
def test_release_rejects_invalid_version(version):
    with pytest.raises(ValueError):
        build_preview.release_package_name(version)


def test_release_cli_rejects_invalid_version_with_message(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        build_preview.main([str(tmp_path / "release.zip"), "--release", "9.0.0-rc."])
    assert exc.value.code != 0
    assert "versão inválida" in capsys.readouterr().err


def test_release_rejects_custom_readme(tmp_path):
    """No modo --release o LEIA-ME é fixo: não dá para empacotar outro texto."""
    readme = tmp_path / "outro.txt"
    readme.write_text("outro texto\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        build_preview.main([str(tmp_path / "release.zip"), "--release", "9.0.0",
                            "--readme", str(readme)])
    assert exc.value.code != 0


def test_app_never_loads_tkinter():
    code = ("import sys; sys.modules['tkinter'] = None\n"
            "import ess_intel.__main__, ess_intel.main_window, ess_intel.timer_window\n"
            "print('ok')")
    repo = Path(__file__).resolve().parents[2]
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
               PYTHONPATH=os.pathsep.join(str(repo / sub) for sub in ("app", "ess")))
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                            env=env)
    assert result.returncode == 0, result.stderr
