"""Configured GROMACS integration spans and their material facts."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

TIME_TO_NS = {"fs": Decimal("0.000001"), "ps": Decimal("0.001"), "ns": Decimal(1)}
TIME_INTEGRATORS = {"md", "md-vv", "md-vv-avek", "sd", "bd"}
INPUT_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")
INPUT_STEPS = re.compile(r"\+?[0-9]{1,20}")


@dataclass(frozen=True)
class ConfiguredSpan:
    timestep_ps: Decimal
    steps: int
    duration_ns: Decimal
    timestep_fact: dict
    steps_fact: dict


def mdp_key(fact):
    if fact.get("source_kind") == "config" and Path(fact["file"]).suffix.lower() == ".mdp":
        return fact.get("raw_key", "").lower()
    return ""


def configured_mdp_spans(facts):
    """Yield nominal integration spans from an unambiguous .mdp file."""
    settings = defaultdict(lambda: defaultdict(list))
    for fact in facts:
        key = mdp_key(fact)
        if key in ("dt", "nsteps", "integrator"):
            settings[fact["file"]][key].append(fact)

    for keys in settings.values():
        if len(keys["dt"]) != 1 or len(keys["nsteps"]) != 1 or len(keys["integrator"]) > 1:
            continue
        # GROMACS uses md if the .mdp omits the integrator.
        if keys["integrator"] and keys["integrator"][0]["value"].strip().lower() not in TIME_INTEGRATORS:
            continue
        dt_fact, step_fact = keys["dt"][0], keys["nsteps"][0]
        raw_dt, raw_steps = dt_fact["value"].strip(), step_fact["value"].strip()
        if not INPUT_NUMBER.fullmatch(raw_dt) or not INPUT_STEPS.fullmatch(raw_steps):
            continue
        try:
            timestep = Decimal(raw_dt)
        except InvalidOperation:
            continue
        steps = int(raw_steps)
        if not (timestep > 0 and abs(timestep.adjusted()) <= 100 and steps > 0):
            continue
        duration = timestep * steps * TIME_TO_NS["ps"]
        yield ConfiguredSpan(timestep, steps, duration, dt_fact, step_fact)
