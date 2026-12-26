"""
:class:`RsBird` — high-level async client.

One :class:`RsBird` instance talks to one BIRD daemon (one control socket).
For BIRD 1.6 deployments with separate v4 and v6 daemons, hold two clients.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from rsbird.exceptions import InvalidArgument, RsBirdError
from rsbird.models import Community
from rsbird.parsers.configure import parse_configure
from rsbird.parsers.protocols import parse_protocols
from rsbird.parsers.routes import parse_routes
from rsbird.parsers.status import parse_status
from rsbird.parsers.symbols import parse_symbols
from rsbird.protocol import BirdConnection

if TYPE_CHECKING:
    from rsbird.models import ConfigResult, Protocol, Route, Status, Symbol
    from rsbird.protocol import BirdVersion


# One command-line token: a symbol (table / protocol name, optionally a
# 'quoted' one), an address or a prefix. No whitespace, no double quote, no
# statement punctuation — so an argument can never grow extra clauses.
_TOKEN_RE = re.compile(r"[A-Za-z0-9_.:/'\-]+")
_EXT_KIND_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def _token(value: object, what: str) -> str:
    """Validate ``value`` as a single BIRD command token and return it."""
    if not isinstance(value, str) or not _TOKEN_RE.fullmatch(value):
        raise InvalidArgument(
            f"{what} must be a single token of letters, digits and _ . : / ' - "
            f"(got {value!r})")
    return value


def _quoted_path(path: object) -> str:
    """Return ``path`` as a BIRD double-quoted string, or refuse it.

    BIRD strings have no escape syntax we rely on, so a path containing a
    double quote, a backslash or a control character is rejected rather than
    quoted.
    """
    if (not isinstance(path, str) or not path
            or any(ch in '"\\' or ch < " " or ch == "\x7f" for ch in path)):
        raise InvalidArgument(f"unsafe config path: {path!r}")
    return f'"{path}"'


class RsBird:
    """Async client for one BIRD control socket."""

    def __init__(self, socket_path: str, *, timeout: float = 30.0) -> None:
        self._socket_path = socket_path
        self._timeout = timeout
        self._conn: BirdConnection | None = None

    # ---- lifecycle -----------------------------------------------------

    async def connect(self) -> RsBird:
        """Open the underlying control-socket connection."""
        if self._conn is None or self._conn.closed:
            self._conn = await BirdConnection.open(self._socket_path, timeout=self._timeout)
        return self

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def __aenter__(self) -> RsBird:
        return await self.connect()

    async def __aexit__(self, *exc) -> None:
        await self.close()

    @property
    def bird_version(self) -> BirdVersion | None:
        return self._conn.version if self._conn is not None else None

    @property
    def socket_path(self) -> str:
        return self._socket_path

    # ---- queries -------------------------------------------------------

    async def status(self) -> Status:
        """Return parsed ``show status``."""
        raw = await self._query("show status")
        return parse_status(raw, version=self.bird_version)

    async def symbols(self, kind: str | None = None) -> list[Symbol]:
        """Return parsed ``show symbols [<kind>]``.

        ``kind`` is BIRD's symbol-type filter (``"table"``, ``"protocol"``,
        ``"filter"``, ``"function"``, ``"template"``, ``"roa"``). Omit it
        to enumerate everything.
        """
        command = "show symbols" if kind is None else f"show symbols {_token(kind, 'kind')}"
        raw = await self._query(command)
        return parse_symbols(raw, version=self.bird_version)

    async def tables(self) -> list[str]:
        """Names of routing tables BIRD exposes (e.g. ``master4``, ``example``)."""
        return [s.name for s in await self.symbols(kind="table")]

    async def protocols(
        self, name: str | None = None, *, detail: bool = True,
    ) -> list[Protocol]:
        """Return parsed ``show protocols [all [<name>]]``.

        With ``detail=False`` issues the bare ``show protocols`` (summary table
        only — no channels, no BGP-state block, no route-change stats).
        ``name`` narrows the query to a single protocol; pair it with
        ``detail=True`` (the default) for the full per-peer dump.
        """
        if not detail:
            command = "show protocols"
        elif name is None:
            command = "show protocols all"
        else:
            command = f"show protocols all {_token(name, 'protocol name')}"
        raw = await self._query(command)
        return parse_protocols(raw, version=self.bird_version)

    # -------- routes ---------------------------------------------------

    async def routes(
        self, *,
        table: str | None = None,
        prefix: str | None = None,
        protocol: str | None = None,
        where: str | None = None,
        detail: bool = False,
        best: bool = False,
        filtered: bool = False,
    ) -> list[Route]:
        """Return parsed ``show route ...``.

        Parameters compose into BIRD's filter clauses in order:
        ``show route [for PREFIX] [table T] [protocol P] [where EXPR]
        [primary] [filtered] [all]``. ``where`` is the escape hatch for raw
        BIRD filter expressions that this API doesn't model directly — it is
        sent verbatim (only control characters are refused), so never build it
        from untrusted input. ``table`` / ``prefix`` / ``protocol`` must each
        be a single token (:class:`~rsbird.exceptions.InvalidArgument`).
        """
        parts = ["show route"]
        if prefix is not None:
            parts.append(f"for {_token(prefix, 'prefix')}")
        if table is not None:
            parts.append(f"table {_token(table, 'table')}")
        if protocol is not None:
            parts.append(f"protocol {_token(protocol, 'protocol name')}")
        if where is not None:
            parts.append(f"where {where}")
        if best:
            parts.append("primary")
        if filtered:
            parts.append("filtered")
        if detail:
            parts.append("all")
        raw = await self._query(" ".join(parts))
        return parse_routes(raw, version=self.bird_version)

    async def routes_exported(
        self, protocol: str, *, detail: bool = False,
    ) -> list[Route]:
        """Return the routes lg-front announces *to* ``protocol``.

        BIRD's ``show route export <peer>`` syntax doesn't accept the usual
        ``table`` / ``where`` filters, so this is a focused helper.
        """
        command = f"show route export {_token(protocol, 'protocol name')}"
        if detail:
            command += " all"
        raw = await self._query(command)
        return parse_routes(raw, version=self.bird_version)

    async def routes_filtered(
        self, protocol: str, *, detail: bool = False, **kw,
    ) -> list[Route]:
        """Return the routes BIRD's import filter rejected from ``protocol``."""
        return await self.routes(protocol=protocol, filtered=True, detail=detail, **kw)

    # -------- routes by community --------------------------------------

    async def routes_by_community(
        self,
        community: "Community | str | tuple",
        *, table: str | None = None, detail: bool = False, best: bool = False,
    ) -> list[Route]:
        """Routes matching a standard BGP community (``(asn, value)``)."""
        return await self._routes_where_community(
            "bgp_community", community, table=table, detail=detail, best=best,
        )

    async def routes_by_ext_community(
        self,
        ext_community: "Community | str | tuple",
        *, table: str | None = None, detail: bool = False, best: bool = False,
    ) -> list[Route]:
        """Routes matching an extended BGP community (``(rt, asn, value)``)."""
        return await self._routes_where_community(
            "bgp_ext_community", ext_community, table=table, detail=detail, best=best,
        )

    async def routes_by_large_community(
        self,
        large_community: "Community | str | tuple",
        *, table: str | None = None, detail: bool = False, best: bool = False,
    ) -> list[Route]:
        """Routes matching a large BGP community (``(a, b, c)``)."""
        return await self._routes_where_community(
            "bgp_large_community", large_community, table=table, detail=detail, best=best,
        )

    async def _routes_where_community(
        self, attr: str, value, *, table, detail, best,
    ) -> list[Route]:
        c = Community.parse(value)
        # BIRD wants `(a, b)` / `(rt, a, b)` / `(a, b, c)` — comma-separated.
        for part in c.parts:
            # Parts are ints, except the kind tag of an extended community.
            if not isinstance(part, int) and not _EXT_KIND_RE.fullmatch(str(part)):
                raise InvalidArgument(f"unsafe community element: {part!r}")
        expr = "(" + ", ".join(str(p) for p in c.parts) + ")"
        return await self.routes(
            table=table, where=f"{attr} ~ [{expr}]", detail=detail, best=best,
        )

    # -------- config ops ------------------------------------------------

    async def config_check(self, path: str | None = None) -> ConfigResult:
        """Run ``configure check`` — validate a config without applying it.

        With ``path`` given, BIRD validates *that* file instead of its
        current config source — lets a caller check a staged candidate file
        before it ever becomes the live config (e.g. write to ``foo.conf.new``,
        ``config_check("foo.conf.new")``, only rename over ``foo.conf`` and
        :meth:`configure` on success). Without ``path``, checks whatever BIRD
        is currently configured from.

        Returns ``ok=True`` (terminator ``0020 Configuration OK``) for a clean
        validate, ``ok=False`` for any ``8xxx`` / ``9xxx`` error (typically
        ``8002`` syntax errors) with the BIRD message attached.
        """
        command = "configure check" if path is None else f"configure check {_quoted_path(path)}"
        return parse_configure(await self._query(command))

    async def configure(self, *, soft: bool = False, path: str | None = None) -> ConfigResult:
        """Apply a config to the running BIRD.

        ``soft=True`` performs a graceful reload (``configure soft``) — peers
        stay up while filters / routes are re-evaluated. Default is a regular
        ``configure`` which BIRD finishes with ``0003 Reconfigured`` (or
        ``0004`` if a multi-step reconfiguration is staged). With ``path``
        given, BIRD loads *that* file and it becomes the new config source for
        subsequent bare ``configure`` calls too — omit it to just re-apply
        whatever BIRD is already configured from (the common case once a
        staged file has been renamed into place).
        """
        command = "configure soft" if soft else "configure"
        if path is not None:
            command += f" {_quoted_path(path)}"
        return parse_configure(await self._query(command))

    # ---- internals -----------------------------------------------------

    async def _query(self, command: str) -> str:
        if self._conn is None or self._conn.closed:
            raise RsBirdError("not connected — use `async with RsBird(...)` or call .connect()")
        return await self._conn.query(command)
