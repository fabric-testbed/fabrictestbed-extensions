"""First-time configuration on FABRIC JupyterHub.

JupyterHub sets FABRIC_TOKEN_LOCATION to a token file it renews at every server
start. Setup must keep using that file: a token written anywhere else, with
fabric_rc pointing at it, is renewed by nothing and fails once its refresh token
does. A fresh setup must also be able to construct FablibManager before the
bastion username is known, since it is looked up from the Core API.
"""

import json
import os
from unittest.mock import MagicMock

import fabrictestbed.external_api.credmgr_client as credmgr_client
import pytest
from click.testing import CliRunner

import fabrictestbed_extensions.cli.cli as cli_mod
from fabrictestbed_extensions.fablib.config.config import Config, ConfigException
from fabrictestbed_extensions.fablib.fablib import FablibManager

ENV_PREFIXES = ("FABRIC_", "JUPYTERHUB_")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith(ENV_PREFIXES):
            monkeypatch.delenv(key)


class FakeCredmgr:
    """Records token calls; writes a token file the way the real client does."""

    calls = []
    refresh_fails = False

    def __init__(self, **kwargs):
        pass

    def refresh(self, *, refresh_token, file_path, **kwargs):
        FakeCredmgr.calls.append(("refresh", file_path))
        if FakeCredmgr.refresh_fails:
            raise RuntimeError("refresh token is no longer valid")
        _write_token(file_path, "refreshed")

    def create_cli(self, *, file_path, **kwargs):
        FakeCredmgr.calls.append(("create", file_path))
        _write_token(file_path, "created")


def _write_token(path, refresh_token):
    with open(path, "w") as f:
        json.dump({"refresh_token": refresh_token}, f)


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A fresh JupyterHub-like home: the hub's token file and no fabric_rc."""
    config_dir = tmp_path / "work" / "fabric_config"
    monkeypatch.setattr(cli_mod, "_DEFAULT_TOKEN_DIR", str(config_dir))
    monkeypatch.setattr(cli_mod, "_FABRIC_RC_PATH", str(config_dir / "fabric_rc"))
    monkeypatch.setattr(credmgr_client, "CredmgrClient", FakeCredmgr)
    FakeCredmgr.calls = []
    FakeCredmgr.refresh_fails = False

    fm = MagicMock()
    fm.get_user_info.return_value = {"bastion_login": "user_0001"}
    fm.create_ssh_keys.return_value = [
        {"private_openssh": "private", "public_openssh": "public"}
    ]
    monkeypatch.setattr(cli_mod, "__get_fabric_manager", lambda **kw: fm)
    monkeypatch.setattr(cli_mod, "_is_key_valid_on_server", lambda *a: False)

    hub_token = tmp_path / ".tokens.json"
    _write_token(hub_token, "from-hub")
    return tmp_path, config_dir, hub_token


def _setup(*args):
    return CliRunner().invoke(
        cli_mod.cli, ["configure", "setup", "--projectid", "p1", "--no-browser", *args]
    )


def _rc_token(config_dir):
    for line in (config_dir / "fabric_rc").read_text().splitlines():
        if line.startswith("export FABRIC_TOKEN_LOCATION="):
            return line.split("=", 1)[1]


def test_setup_keeps_the_jupyterhub_token(home, monkeypatch):
    _, config_dir, hub_token = home
    monkeypatch.setenv("FABRIC_TOKEN_LOCATION", str(hub_token))

    result = _setup()

    assert result.exit_code == 0, result.output
    assert FakeCredmgr.calls == [("refresh", str(hub_token))]
    assert _rc_token(config_dir) == str(hub_token)
    assert not (config_dir / "id_token.json").exists()


def test_invalid_refresh_token_creates_a_new_token_in_the_jupyterhub_file(
    home, monkeypatch
):
    _, config_dir, hub_token = home
    monkeypatch.setenv("FABRIC_TOKEN_LOCATION", str(hub_token))
    FakeCredmgr.refresh_fails = True

    result = _setup()

    assert result.exit_code == 0, result.output
    assert FakeCredmgr.calls == [
        ("refresh", str(hub_token)),
        ("create", str(hub_token)),
    ]
    assert json.loads(hub_token.read_text())["refresh_token"] == "created"
    assert _rc_token(config_dir) == str(hub_token)


def test_existing_fabric_rc_pointing_elsewhere_is_reported(home, monkeypatch):
    _, config_dir, hub_token = home
    monkeypatch.setenv("FABRIC_TOKEN_LOCATION", str(hub_token))
    config_dir.mkdir(parents=True)
    stale = config_dir / "id_token.json"
    rc = f"export FABRIC_TOKEN_LOCATION={stale}\nexport FABRIC_PROJECT_ID=p1\n"
    (config_dir / "fabric_rc").write_text(rc)

    result = _setup()

    assert result.exit_code == 0, result.output
    assert FakeCredmgr.calls == [("refresh", str(hub_token))]
    assert (config_dir / "fabric_rc").read_text() == rc  # not edited behind the user
    assert f"sets FABRIC_TOKEN_LOCATION={stale}" in result.output
    assert f"export FABRIC_TOKEN_LOCATION={hub_token}" in result.output


def test_config_dir_stays_self_contained(home, monkeypatch, tmp_path):
    _, _, hub_token = home
    monkeypatch.setenv("FABRIC_TOKEN_LOCATION", str(hub_token))
    own_dir = tmp_path / "elsewhere"

    result = _setup("--config-dir", str(own_dir))

    assert result.exit_code == 0, result.output
    assert FakeCredmgr.calls == [("create", str(own_dir / "id_token.json"))]
    assert _rc_token(own_dir) == str(own_dir / "id_token.json")


def test_without_jupyterhub_token_uses_config_dir_default(home):
    _, config_dir, _ = home

    result = _setup()

    assert result.exit_code == 0, result.output
    assert FakeCredmgr.calls == [("create", str(config_dir / "id_token.json"))]
    assert _rc_token(config_dir) == str(config_dir / "id_token.json")


# FablibManager / Config


def test_fablib_manager_constructs_before_bastion_username_is_known(
    tmp_path, monkeypatch
):
    # The first cell of configure_and_validate.ipynb on a fresh JupyterHub home.
    token = tmp_path / ".tokens.json"
    _write_token(token, "from-hub")
    monkeypatch.setenv("FABRIC_TOKEN_LOCATION", str(token))

    fablib = FablibManager(fabric_rc=str(tmp_path / "missing_rc"), project_id="p1")

    assert fablib.get_bastion_username() is None


def test_offline_still_requires_bastion_username(tmp_path):
    with pytest.raises(ConfigException, match="bastion_username"):
        FablibManager(
            fabric_rc=str(tmp_path / "missing_rc"), project_id="p1", offline=True
        )


def _missing_project_id_message(tmp_path, monkeypatch):
    token = tmp_path / ".tokens.json"
    _write_token(token, "from-hub")
    monkeypatch.setenv("FABRIC_TOKEN_LOCATION", str(token))
    monkeypatch.setenv("FABRIC_BASTION_USERNAME", "user_0001")
    with pytest.raises(ConfigException) as err:
        Config(fabric_rc=str(tmp_path / "missing_rc")).required_check()
    return str(err.value)


def test_jupyterhub_hint_points_to_the_notebook_not_the_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("JUPYTERHUB_USER", "someone")
    message = _missing_project_id_message(tmp_path, monkeypatch)
    assert "project_id" in message
    assert "configure_and_validate" in message
    assert "fabric-cli" not in message


def test_cli_hint_outside_jupyterhub(tmp_path, monkeypatch):
    message = _missing_project_id_message(tmp_path, monkeypatch)
    assert "fabric-cli configure setup" in message


def test_missing_token_file_on_jupyterhub_suggests_restarting(tmp_path, monkeypatch):
    monkeypatch.setenv("JUPYTERHUB_USER", "someone")
    monkeypatch.setenv("FABRIC_TOKEN_LOCATION", str(tmp_path / "gone.json"))
    with pytest.raises(ConfigException) as err:
        Config(fabric_rc=str(tmp_path / "missing_rc"), offline=False)
    assert "restart your server" in str(err.value)
    assert "fabric-cli tokens create" not in str(err.value)


# Server mode (e.g. fabric_api_mcp): an id_token passed in, no project ID.


class FakeManagerV2:
    """Stands in for FabricManagerV2, which takes the project ID from the token."""

    token_project = "from-token"

    def __init__(self, *, project_id=None, **kwargs):
        self.project_id = project_id or FakeManagerV2.token_project

    def get_project_id(self):
        return self.project_id

    def get_project_name(self):
        return "name"


@pytest.fixture
def server_mode(tmp_path, monkeypatch):
    import fabrictestbed_extensions.fablib.fablib as fablib_mod

    monkeypatch.setattr(fablib_mod, "FabricManagerV2", FakeManagerV2)
    monkeypatch.setattr(fablib_mod.Utils, "is_reachable", lambda **kw: True)
    monkeypatch.setattr(FablibManager, "determine_bastion_username", lambda self: None)
    FakeManagerV2.token_project = "from-token"

    def make(**kwargs):
        return FablibManager(
            fabric_rc=str(tmp_path / "missing_rc"),
            id_token="dummy",
            no_ssh=True,
            validate_config=False,
            **kwargs,
        )

    return make


def test_id_token_without_project_id_takes_it_from_the_token(server_mode):
    fablib = server_mode()
    assert fablib.get_project_id() is None

    fablib.get_manager()

    assert fablib.get_project_id() == "from-token"


def test_id_token_whose_token_has_no_project_still_fails_clearly(server_mode):
    FakeManagerV2.token_project = None
    fablib = server_mode()

    with pytest.raises(ConfigException, match="project_id"):
        fablib.get_manager()


def test_id_token_offline_still_requires_project_id(server_mode):
    with pytest.raises(ConfigException, match="project_id"):
        server_mode(offline=True, bastion_username="user_0001")


def test_token_file_still_requires_project_id(tmp_path, monkeypatch):
    # Refreshing a token file needs the project, so it cannot be deferred.
    token = tmp_path / ".tokens.json"
    _write_token(token, "from-hub")
    monkeypatch.setenv("FABRIC_TOKEN_LOCATION", str(token))
    with pytest.raises(ConfigException, match="project_id"):
        FablibManager(fabric_rc=str(tmp_path / "missing_rc"))


# Lazy manager build without a bastion username: the build looks the
# username up through get_user_info -> get_manager, which must not re-enter
# the build (it recursed, making network calls, instead of returning).


class FakeUserInfoManager(FakeManagerV2):
    built = 0
    fail_user_info = False

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        FakeUserInfoManager.built += 1

    def get_user_info(self):
        if FakeUserInfoManager.fail_user_info:
            raise RuntimeError("Core API unreachable")
        return {"bastion_login": "user_0001"}


@pytest.fixture
def lazy_build(tmp_path, monkeypatch):
    import fabrictestbed_extensions.fablib.fablib as fablib_mod

    monkeypatch.setattr(fablib_mod, "FabricManagerV2", FakeUserInfoManager)
    monkeypatch.setattr(fablib_mod.Utils, "is_reachable", lambda **kw: True)
    FakeUserInfoManager.built = 0
    FakeUserInfoManager.fail_user_info = False

    def make():
        return FablibManager(
            fabric_rc=str(tmp_path / "missing_rc"),
            id_token="dummy",
            project_id="p1",
            no_ssh=True,
            validate_config=False,
        )

    return make


def test_lazy_build_looks_up_bastion_username_once(lazy_build):
    fablib = lazy_build()
    assert fablib.get_bastion_username() is None

    manager = fablib.get_manager()

    assert manager is fablib.get_manager()
    assert FakeUserInfoManager.built == 1
    assert fablib.get_bastion_username() == "user_0001"


def test_failed_lazy_build_raises_and_is_retried(lazy_build):
    FakeUserInfoManager.fail_user_info = True
    fablib = lazy_build()

    with pytest.raises(RuntimeError, match="Core API unreachable"):
        fablib.get_manager()
    assert FakeUserInfoManager.built == 1

    FakeUserInfoManager.fail_user_info = False
    fablib.get_manager()
    assert FakeUserInfoManager.built == 2
    assert fablib.get_bastion_username() == "user_0001"
