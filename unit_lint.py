#!/usr/bin/env python3
"""openvps-unit-lint: lint systemd unit files before they reach the server.

Checks the mistakes that bite later: a service with no ExecStart, a relative
command, a service that will not restart, one that runs as root without saying
so, a unit that cannot be enabled, a timer with no trigger. Exit code 1 when a
high finding is left, so it can gate a deploy.
"""

import argparse
import json
import os
import sys

HIGH = "high"
MEDIUM = "medium"
LOW = "low"

ORDER = {HIGH: 0, MEDIUM: 1, LOW: 2}


def parse_unit(text):
    """Return {section: [(key, value)]} plus a list of parse warnings."""
    sections = {}
    warnings = []
    current = None
    pending_key = None
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip("\n")
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith(";"):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            current = stripped[1:-1].strip()
            sections.setdefault(current, [])
            pending_key = None
            continue
        if current is None:
            warnings.append("line %d is outside any section" % number)
            continue
        if line[:1].isspace() and pending_key is not None:
            key, value = sections[current][-1]
            sections[current][-1] = (key, value + " " + stripped)
            continue
        if "=" not in stripped:
            warnings.append("line %d is not key=value" % number)
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip()
        sections[current].append((key, value))
        pending_key = key
        if not value.endswith("\\"):
            pending_key = None
        else:
            sections[current][-1] = (key, value[:-1].strip())
    return sections, warnings


def values_for(section, key):
    return [value for name, value in section if name == key]


def first(section, key, default=""):
    found = values_for(section, key)
    return found[0] if found else default


def looks_like_path(command):
    first_word = command.split()[0] if command.split() else ""
    return first_word.startswith("/") or first_word.startswith("-/")


def lint_service(sections, warnings, name):
    findings = []

    def add(kind, severity, detail):
        findings.append({"kind": kind, "severity": severity, "detail": detail})

    unit = sections.get("Unit")
    service = sections.get("Service")
    install = sections.get("Install")

    if unit is None:
        add("missing-unit-section", MEDIUM, "no [Unit] section")
    elif not first(unit, "Description"):
        add("missing-description", LOW, "no Description in [Unit]")

    if service is None:
        add("missing-service-section", HIGH, "no [Service] section, so there is nothing to run")
        return findings

    exec_starts = values_for(service, "ExecStart")
    service_type = first(service, "Type", "simple")
    if not exec_starts:
        add("missing-execstart", HIGH, "no ExecStart, so the unit has nothing to run")
    else:
        for command in exec_starts:
            if not looks_like_path(command):
                add("relative-execstart", HIGH,
                    "ExecStart must start with an absolute path: %s" % command[:60])
        if len(exec_starts) > 1 and service_type != "oneshot":
            add("multiple-execstart", MEDIUM,
                "%d ExecStart lines need Type=oneshot, this unit is Type=%s"
                % (len(exec_starts), service_type))

    oneshot = service_type == "oneshot" or first(service, "RemainAfterExit") == "yes"
    restart = first(service, "Restart", "no")
    if not oneshot and restart in ("no", ""):
        if restart == "no":
            add("no-restart", MEDIUM, "Restart=no, so the service stays down after a crash")
        else:
            add("no-restart", MEDIUM, "Restart is not set, so the service stays down after a crash")

    user = first(service, "User")
    if not user:
        add("runs-as-root", MEDIUM, "no User= set, so the service runs as root")
    elif user == "root":
        add("explicit-root", LOW, "User=root is explicit, which is fine only if it needs to be")

    hardening = [first(service, key) for key in
                 ("ProtectSystem", "ProtectHome", "PrivateTmp", "NoNewPrivileges")]
    if not any(hardening):
        add("no-hardening", LOW, "no ProtectSystem, ProtectHome, PrivateTmp or NoNewPrivileges")

    if install is None:
        add("missing-install", MEDIUM, "no [Install] section, so systemctl enable has nothing to do")
    elif not values_for(install, "WantedBy") and not values_for(install, "RequiredBy"):
        add("missing-wantedby", MEDIUM, "no WantedBy in [Install], so the unit cannot be enabled")

    for warning in warnings:
        add("parse-warning", LOW, warning)
    return findings


def lint_timer(sections, warnings, name):
    findings = []

    def add(kind, severity, detail):
        findings.append({"kind": kind, "severity": severity, "detail": detail})

    unit = sections.get("Unit")
    timer = sections.get("Timer")
    install = sections.get("Install")

    if unit is None or not first(unit, "Description"):
        add("missing-description", LOW, "no Description in [Unit]")
    if timer is None:
        add("missing-timer-section", HIGH, "no [Timer] section, so the timer never fires")
        return findings
    triggers = [key for key in ("OnCalendar", "OnBootSec", "OnStartupSec",
                                "OnUnitActiveSec", "OnUnitInactiveSec")
                if values_for(timer, key)]
    if not triggers:
        add("no-trigger", HIGH, "no OnCalendar or On*Sec, so the timer never fires")
    if install is None or not values_for(install, "WantedBy"):
        add("missing-wantedby", MEDIUM, "no WantedBy in [Install], so the timer cannot be enabled")
    for warning in warnings:
        add("parse-warning", LOW, warning)
    return findings


def lint_file(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError as exc:
        sys.stderr.write("openvps-unit-lint: cannot read %s: %s\n" % (path, exc.strerror))
        return None
    name = os.path.basename(path)
    sections, warnings = parse_unit(text)
    if name.endswith(".timer"):
        findings = lint_timer(sections, warnings, name)
    elif name.endswith(".service"):
        findings = lint_service(sections, warnings, name)
    else:
        return {"path": path, "skipped": "not a .service or .timer file", "findings": []}
    findings.sort(key=lambda item: ORDER[item["severity"]])
    return {
        "path": path,
        "unit": name,
        "sections": sorted(sections),
        "findings": findings,
        "high": len([item for item in findings if item["severity"] == HIGH]),
    }


def collect(paths):
    files = []
    for entry in paths:
        if os.path.isdir(entry):
            for name in sorted(os.listdir(entry)):
                if name.endswith(".service") or name.endswith(".timer"):
                    files.append(os.path.join(entry, name))
        elif os.path.isfile(entry):
            files.append(entry)
        else:
            sys.stderr.write("openvps-unit-lint: %s does not exist, skipped\n" % entry)
    return files


def render_text(results):
    out = ["openvps-unit-lint"]
    high = medium = low = 0
    checked = 0
    for result in results:
        if result.get("skipped"):
            out.append("")
            out.append("%s (skipped: %s)" % (result["path"], result["skipped"]))
            continue
        checked += 1
        out.append("")
        out.append(result["path"])
        if not result["findings"]:
            out.append("  OK")
            continue
        for item in result["findings"]:
            out.append("  %-6s %-24s %s" % (item["severity"].upper(), item["kind"], item["detail"]))
        high += len([item for item in result["findings"] if item["severity"] == HIGH])
        medium += len([item for item in result["findings"] if item["severity"] == MEDIUM])
        low += len([item for item in result["findings"] if item["severity"] == LOW])
    out.append("")
    out.append("summary: %d unit%s checked, %d high, %d medium, %d low"
               % (checked, "" if checked == 1 else "s", high, medium, low))
    if high:
        out.append("FAILED: %d high finding%s" % (high, "" if high == 1 else "s"))
    else:
        out.append("OK: no high findings")
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="openvps-unit-lint",
        description="Lint systemd .service and .timer files.",
    )
    parser.add_argument("paths", nargs="+", help="unit files or directories to check")
    parser.add_argument("--fail-on", choices=("high", "any", "none"), default="high",
                        help="which findings fail the run (default: high)")
    parser.add_argument("--json", action="store_true", help="JSON output")
    opts = parser.parse_args(argv)

    files = collect(opts.paths)
    if not files:
        sys.stderr.write("openvps-unit-lint: no unit files found\n")
        return 2
    results = [result for result in (lint_file(path) for path in files) if result]
    high = sum(result.get("high", 0) for result in results)
    any_finding = any(result["findings"] for result in results)

    if opts.json:
        print(json.dumps({
            "fail_on": opts.fail_on,
            "high": high,
            "units": results,
        }, indent=2))
    else:
        print(render_text(results))

    if opts.fail_on == "none":
        return 0
    if opts.fail_on == "any":
        return 1 if any_finding else 0
    return 1 if high else 0


if __name__ == "__main__":
    sys.exit(main())
