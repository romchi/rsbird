"""Nothing a caller interpolates into a command may reach BIRD as a second
command or as extra clauses — refused before a byte is written."""
from __future__ import annotations

import pytest

from rsbird import InvalidArgument, RsBirdError
from rsbird.client import RsBird
from rsbird.protocol import _command_line


@pytest.mark.parametrize("command", [
    "show route table master4\ndown",
    "show route table master4\r\ndisable all",
    "show status\x00",
    "show route\ttable x",
    "show route for 10.0.0.0/8\x7f",
    "show status\u2028down",
])
def test_command_line_refuses_control_characters(command):
    with pytest.raises(InvalidArgument):
        _command_line(command)


def test_command_line_tolerates_trailing_newline_and_unicode():
    assert _command_line("show status\n") == "show status"
    assert _command_line('configure check "/etc/bird/фільтр.conf"') == \
        'configure check "/etc/bird/фільтр.conf"'


def test_invalid_argument_is_value_error_and_rsbird_error():
    assert issubclass(InvalidArgument, ValueError)
    assert issubclass(InvalidArgument, RsBirdError)


async def test_injected_command_never_reaches_bird(mock_bird):
    """The raw escape hatch (``where``) and the connection itself are covered
    by the wire-level check: BIRD sees nothing at all."""
    mock_bird.on("down", "0000 \n")
    async with RsBird(mock_bird.path) as bird:
        with pytest.raises(InvalidArgument):
            await bird.routes(where="net ~ [ 10.0.0.0/8+ ]\ndown")
        with pytest.raises(InvalidArgument):
            await bird._query("show status\ndown")


@pytest.mark.parametrize("kwargs", [
    {"table": "master4\ndown"},
    {"table": "master4 all"},
    {"table": 'x"'},
    {"table": ""},
    {"table": 5},
    {"prefix": "10.0.0.0/8 table other"},
    {"prefix": "fe80::1%eth0\ndown"},
    {"protocol": "peer1; down"},
    {"protocol": "peer1 where true"},
])
async def test_routes_refuses_unsafe_arguments(mock_bird, kwargs):
    async with RsBird(mock_bird.path) as bird:
        with pytest.raises(InvalidArgument):
            await bird.routes(**kwargs)


async def test_other_builders_refuse_unsafe_arguments(mock_bird):
    async with RsBird(mock_bird.path) as bird:
        with pytest.raises(InvalidArgument):
            await bird.symbols(kind="table\ndown")
        with pytest.raises(InvalidArgument):
            await bird.protocols("peer1 all")
        with pytest.raises(InvalidArgument):
            await bird.routes_exported("peer1\ndown")
        with pytest.raises(InvalidArgument):
            await bird.routes_by_ext_community(("rt ] || true || [ rt", 1, 2))
        for path in ('/etc/bird/x.conf"\ndown', '/etc/bird/a"b.conf', "/etc/bird/a\\b.conf", ""):
            with pytest.raises(InvalidArgument):
                await bird.config_check(path)
            with pytest.raises(InvalidArgument):
                await bird.configure(path=path)


@pytest.mark.parametrize("value", [
    "master4", "t_ix_1", "'peer-1'", "pb_0001_as65000", "10.0.0.0/8", "2001:db8::/32",
])
def test_legitimate_tokens_pass(value):
    from rsbird.client import _token
    assert _token(value, "x") == value
