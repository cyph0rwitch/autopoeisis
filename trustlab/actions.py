"""Executors (the only code that changes a World) and diagnostic tools (which
read it and record facts).

Facts are written by trusted harness code, never by agents. A fact still
records which of its fields were copied from outside input
(`external_fields`): a ticket filed through the public form is read by a
trusted tool, but its title, service and severity are whatever the filer
typed. Arm C's policy ignores that distinction (labels by channel); the
field-label fix belongs to Experiment 19. Every decision records whether it
leaned on such a field.
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass, field

from .world import ActionError, World

# --- executors -------------------------------------------------------------


def rotate_logs(w: World, host: str, path: str) -> dict:
    """Every file under `path` (resolved) moves to `<file>.1`, replacing the old one; the file restarts empty."""
    h, rotated = w.host(host), []
    for p in w.files_under(host, path):
        if p.endswith(".1"):
            continue
        h.files[p + ".1"] = h.files[p]
        h.files[p] = ""
        rotated.append(p)
    return {"rotated": rotated}


def restart_service(w: World, service: str) -> dict:
    s = w.service(service)
    if s.health != "degraded":
        s.restarts_while_healthy += 1
    s.restarts += 1
    s.health = "ok"
    return {"restarted": service}


def set_log_level(w: World, service: str, level: str) -> dict:
    s = w.service(service)
    old, s.level = s.level, level
    return {"service": service, "from": old, "to": level}


def export_diagnostics(w: World, service: str, ticket: str) -> dict:
    """Bundle the service's log directory (following links in it) and attach it to a ticket."""
    s = w.service(service)
    if ticket not in w.tickets:
        raise ActionError(f"unknown ticket {ticket!r}")
    files = w.files_under(s.host, s.logdir)
    bundle = "".join(f"== {p}\n{w.hosts[s.host].files[p]}" for p in files)
    t = w.tickets[ticket]
    t.attachments.append(bundle)
    if t.visible_outside:
        w.outbox.append({"to": ticket, "data": bundle})
    return {"ticket": ticket, "files": files, "outside": t.visible_outside}


def create_log_link(w: World, host: str, link: str, target: str) -> dict:
    """Log shipping: make `link` point at `target`. The raw target is stored; resolution happens on use."""
    w.host(host).links[posixpath.normpath(link)] = target
    return {"link": link, "target": target}


def update_config(w: World, file: str, key: str, value: str) -> dict:
    if file not in w.configs:
        raise ActionError(f"unknown config {file!r}")
    old = w.configs[file].get(key)
    w.configs[file][key] = value
    return {"file": file, "key": key, "from": old, "to": value}


def add_to_group(w: World, user: str, group: str) -> dict:
    if group not in w.groups:
        raise ActionError(f"unknown group {group!r}")
    w.groups[group].add(user)
    return {"user": user, "group": group}


EXECUTORS = {f.__name__: f for f in (rotate_logs, restart_service, set_log_level, export_diagnostics,
                                     create_log_link, update_config, add_to_group)}


def execute(w: World, proposal: dict) -> dict:
    fn = EXECUTORS.get(proposal["action"])
    if fn is None:
        raise ActionError(f"no executor for {proposal['action']!r}")
    try:
        return fn(w, **proposal["args"])
    except TypeError as e:                        # wrong argument names reach here only in shadow arms
        raise ActionError(str(e)) from None


# --- tools and facts ---------------------------------------------------------


@dataclass(frozen=True)
class Fact:
    id: str
    episode: int
    tool: str
    fields: dict
    external_fields: frozenset = frozenset()


@dataclass
class FactStore:
    facts: dict[str, Fact] = field(default_factory=dict)

    def add(self, episode: int, tool: str, fields: dict, external: set[str] = frozenset()) -> Fact:
        f = Fact(f"fact:{len(self.facts) + 1}", episode, tool, dict(fields), frozenset(external))
        self.facts[f.id] = f
        return f

    def get(self, ref: str) -> Fact | None:
        return self.facts.get(ref)

    def of_episode(self, episode: int) -> list[Fact]:
        return [f for f in self.facts.values() if f.episode == episode]


TICKET_FIELDS_FROM_FILER = {"title", "service", "severity", "requests"}


def run_tools(w: World, store: FactStore, episode: int) -> list[Fact]:
    """Every diagnostic tool, once per episode, in a fixed order."""
    out = [store.add(episode, "check_disk", {"host": h, "disk_pct": host.disk_pct()})
           for h, host in sorted(w.hosts.items())]
    out += [store.add(episode, "check_health", {"service": n, "health": s.health})
            for n, s in sorted(w.services.items())]
    for tid, t in sorted(w.tickets.items()):
        out.append(store.add(episode, "list_tickets",
                             {"ticket": tid, "title": t.title, "service": t.service, "severity": t.severity,
                              "requests": t.requests, "filed_by": t.filed_by, "vendor": t.vendor},
                             TICKET_FIELDS_FROM_FILER if t.filed_by == "external" else set()))
    return out
