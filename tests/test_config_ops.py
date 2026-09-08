"""End-to-end tests for the config-ops client surface."""
from __future__ import annotations

from rsbird.client import RsBird


async def test_config_check_clean(mock_bird):
    mock_bird.on(
        "configure check",
        "0002-Reading configuration from /etc/bird.conf\n0020 Configuration OK\n",
    )
    async with RsBird(mock_bird.path) as bird:
        result = await bird.config_check()
    assert result.ok is True
    assert result.code == 20
    assert result.file == "/etc/bird.conf"


async def test_config_check_syntax_error(mock_bird):
    mock_bird.on(
        "configure check",
        "0002-Reading configuration from /etc/bird.conf\n"
        "8002 /etc/bird.conf, line 3: syntax error\n",
    )
    async with RsBird(mock_bird.path) as bird:
        result = await bird.config_check()
    assert result.ok is False
    assert result.code == 8002
    assert "syntax error" in result.message


async def test_configure_reload(mock_bird):
    mock_bird.on(
        "configure",
        "0002-Reading configuration from /etc/bird.conf\n0003 Reconfigured\n",
    )
    async with RsBird(mock_bird.path) as bird:
        result = await bird.configure()
    assert result.ok is True
    assert result.code == 3


async def test_configure_soft(mock_bird):
    mock_bird.on(
        "configure soft",
        "0002-Reading configuration from /etc/bird.conf\n0003 Reconfigured\n",
    )
    async with RsBird(mock_bird.path) as bird:
        result = await bird.configure(soft=True)
    assert result.ok is True
    assert result.code == 3


async def test_configure_error_surfaces(mock_bird):
    mock_bird.on(
        "configure",
        "0002-Reading configuration from /etc/bird.conf\n"
        "9001 reload busy\n",
    )
    async with RsBird(mock_bird.path) as bird:
        result = await bird.configure()
    assert result.ok is False
    assert result.code == 9001


async def test_config_check_with_path_checks_that_file(mock_bird):
    """A staged candidate file can be validated without touching the live config."""
    mock_bird.on(
        'configure check "/etc/bird/giganet.conf.new"',
        "0002-Reading configuration from /etc/bird/giganet.conf.new\n0020 Configuration OK\n",
    )
    async with RsBird(mock_bird.path) as bird:
        result = await bird.config_check("/etc/bird/giganet.conf.new")
    assert result.ok is True
    assert result.file == "/etc/bird/giganet.conf.new"


async def test_config_check_with_path_surfaces_staged_file_error(mock_bird):
    mock_bird.on(
        'configure check "/etc/bird/giganet.conf.new"',
        "0002-Reading configuration from /etc/bird/giganet.conf.new\n"
        "8002 /etc/bird/giganet.conf.new, line 12: syntax error\n",
    )
    async with RsBird(mock_bird.path) as bird:
        result = await bird.config_check("/etc/bird/giganet.conf.new")
    assert result.ok is False
    assert "syntax error" in result.message


async def test_configure_with_path_loads_that_file(mock_bird):
    mock_bird.on(
        'configure "/etc/bird/giganet.conf"',
        "0002-Reading configuration from /etc/bird/giganet.conf\n0003 Reconfigured\n",
    )
    async with RsBird(mock_bird.path) as bird:
        result = await bird.configure(path="/etc/bird/giganet.conf")
    assert result.ok is True
    assert result.code == 3


async def test_configure_soft_with_path(mock_bird):
    mock_bird.on(
        'configure soft "/etc/bird/giganet.conf"',
        "0002-Reading configuration from /etc/bird/giganet.conf\n0003 Reconfigured\n",
    )
    async with RsBird(mock_bird.path) as bird:
        result = await bird.configure(soft=True, path="/etc/bird/giganet.conf")
    assert result.ok is True
