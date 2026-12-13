"""A26 physical routing checks for new process builds."""

from collections import defaultdict, deque

from physics_gate import _number, formula_mw

VERSION = "A26"
PRESSURE_TOL = 0.05
FLOW_TOL = 0.02


def _flows(values):
    return {s: _number(v, 0) for s, v in values.items()}


def _match_flows(one, two):
    return all(abs(one.get(s, 0) - two.get(s, 0)) <= max(1e-6, FLOW_TOL * max(one.get(s, 0), two.get(s, 0)))
               for s in one.keys() | two.keys())


def _sum_streams(streams):
    total = defaultdict(float)
    for stream in streams:
        for species, value in stream.items():
            total[species] += value
    return total


def _separator_outlets(unit):
    def species(port):
        return {s: _number(port["kmol_per_t"], 0) * _number(y, 0) for s, y in port["mol_frac"].items()}

    outlets = [species(o) for o in unit["outlets"]]
    if not _match_flows(species(unit["feed"]), _sum_streams(outlets)):
        raise ValueError(f"{unit['name']}: separator fuel source does not close its species balance")
    return {o["stream_name"]: x for o, x in zip(unit["outlets"], outlets) if o.get("stream_name")}


def fuel_source_balance(physics, flowsheet, fuel):
    """Close named fuel-split inlet and outlet streams before crediting a source."""
    if not fuel["used_GJ_per_t"]:
        return []
    streams = {s["name"]: s for s in flowsheet["streams"]}
    units = {u["name"]: u for u in physics["units"]}
    checked = set()
    for name in fuel["used_GJ_per_t"]:
        source_name = streams[name]["from"]
        if source_name in checked:
            continue
        checked.add(source_name)
        source = units[source_name]
        if source.get("outlets"):
            _separator_outlets(source)  # A24 already tied named fuel outlet to the declared split
            continue
        incoming = source.get("material_inlets_kmol_per_t")
        outgoing = source.get("material_outlets_kmol_per_t")
        expected_in = {s["name"] for s in streams.values() if s["to"] == source_name}
        expected_out = {s["name"] for s in streams.values() if s["from"] == source_name}
        problems = []
        for side, ports, expected in (("inlets", incoming, expected_in), ("outlets", outgoing, expected_out)):
            actual = set(ports or {})
            if actual != expected:
                problems.append(f"material_{side}_kmol_per_t missing {sorted(expected-actual)}, "
                                f"extra {sorted(actual-expected)}")
            for port_name in sorted(expected & actual):
                unknown = set(ports[port_name]) - set(streams[port_name]["species"])
                if unknown:
                    problems.append(f"{port_name}: species absent from the flowsheet stream definition {sorted(unknown)}")
        if not incoming or problems:
            raise ValueError(f"{source_name}: provide molar flows for every inlet and outlet of the fuel split. "
                             + "; ".join(problems))
        for port_name, flow in incoming.items():
            origin = streams[port_name]["from"]
            if origin == "boundary":
                fresh = (physics.get("boundary") or {}).get("in_t_per_t", {})
                if any(n * formula_mw(s) / 1000 > fresh.get(s, 0) * (1 + FLOW_TOL) + 1e-6
                       for s, n in _flows(flow).items()):
                    raise ValueError(f"{port_name}: split inlet exceeds declared fresh feed")
                continue
            upstream = units[origin]
            actual = (upstream.get("material_outlets_kmol_per_t") or {}).get(port_name)
            if upstream.get("outlets"):
                actual = _separator_outlets(upstream).get(port_name)
                if actual is None:
                    raise ValueError(f"{origin}: tag outlet {port_name!r} to validate its fuel split inlet")
            if actual is None or not _match_flows(_flows(flow), _flows(actual)):
                raise ValueError(f"{port_name}: fuel split inlet must match the upstream unit outlet")
        if not _match_flows(_sum_streams(_flows(x) for x in incoming.values()),
                            _sum_streams(_flows(x) for x in outgoing.values())):
            raise ValueError(f"{source_name}: fuel split inlet and outlet species do not balance")
    return sorted(checked)


def feed_routes(physics, flowsheet, feeds, reactants=None):
    """Check pressure for each fresh species on its own physical route to the reactor. From A32 only the reactants
    (species the reaction consumes) are checked: combustion air and fuel feed a heater, never the reactor."""
    units = {u["name"]: u for u in physics["units"]}
    reactor_names = {name for name, u in units.items() if u.get("type") == "reactor"}
    if not reactor_names or not feeds:
        return {}
    primary_name = physics["reactor"].get("name")
    if primary_name in reactor_names:
        reactor_names = {primary_name}
    reactor_pressure = _number(physics["reactor"]["P_bar"], positive=True)
    inflow = (physics.get("boundary") or {}).get("in_t_per_t", {})
    results = {}
    for species, (feed_pressure, _) in feeds.items():
        if reactants is not None and species not in reactants:
            continue
        if inflow.get(species, 0) <= 0 or feed_pressure * (1 + PRESSURE_TOL) >= reactor_pressure:
            continue
        arcs = defaultdict(list)
        for stream in flowsheet["streams"]:
            if species in stream["species"] and stream["to"] in units:
                arcs[stream["from"]].append(stream)

        def walk(start, pressure):
            reached = {}
            pending = deque([(start, pressure)])
            while pending:
                name, p = pending.popleft()
                if p <= reached.get(name, -1):
                    continue
                reached[name] = p
                if name in reactor_names:
                    continue
                u = units[name]
                if u.get("type") in ("compressor", "pump"):
                    pin, pout = u.get("P_in_bar"), u.get("P_out_bar")
                    power = u.get("shaft_power_GJ_per_t", u.get("power_GJ_per_t", 0))
                    if isinstance(pin, (int, float)) and isinstance(pout, (int, float)) and 0 < pin < pout and power > 0:
                        # The inlet must be reachable from the upstream path. A lower pin permits a pressure drop.
                        if pin <= p * (1 + PRESSURE_TOL):
                            p = pout
                pending.extend((s["to"], p) for s in arcs[name])
            return max((reached.get(n, 0) for n in reactor_names), default=0)

        starts = arcs["boundary"]
        best = max((walk(s["to"], feed_pressure) for s in starts), default=0)
        results[species] = dict(feed_P_bar=feed_pressure, reactor_P_bar=reactor_pressure,
                                reachable_P_bar=best if best else None,
                                passed=bool(best and best * (1 + PRESSURE_TOL) >= reactor_pressure))
    return results


def heat_supply(physics, reaction, suppressed, named_reactor=True):
    """Check which thermal services feed the reactor and whether a chiller has enough shaft work."""
    sources = physics.get("thermal_service_owners", {})
    units = {u["name"]: u for u in physics["units"]}
    reactor = physics["reactor"]
    ordered_reactors = [u["name"] for u in units.values() if u.get("type") == "reactor"]
    main = reactor.get("name") or (ordered_reactors[0] if len(ordered_reactors) == 1 else None)
    supplied = 0.0
    for service_id, meta in sources.items():
        owner, field = meta["unit"], meta["field"]
        source = meta.get("source")
        if not isinstance(source, str) or not source.strip():
            raise ValueError(f"thermal service {service_id!r}: declare the energy source")
        u = units[owner]
        duty = _number(u[field], 0)
        if main is not None and meta.get("sink") == main and field in ("heat_duty_GJ_per_t", "recovered_heat_GJ_per_t"):
            if source == "electricity":
                bought = _number(u.get("electricity_GJ_per_t", 0), 0)
                if duty > bought * (1 + FLOW_TOL) + 1e-6:
                    raise ValueError(f"{owner}: reactor heat exceeds electricity supplied")
            elif source == "fuel":
                fired = sum(_number(u.get(f, 0), 0) for f in ("purchased_fuel_GJ_per_t", "internal_fuel_GJ_per_t"))
                if duty > fired * (1 + FLOW_TOL) + 1e-6:
                    raise ValueError(f"{owner}: reactor heat exceeds fuel supplied")
            elif source != "recovered_process_heat" or field != "recovered_heat_GJ_per_t":
                raise ValueError(f"{owner}: thermal_service_owners[{service_id!r}] sends {field} to the reactor with "
                                 f"source={source!r}; allowed: source='fuel' (unit fields purchased_fuel_GJ_per_t "
                                 "and/or internal_fuel_GJ_per_t), source='electricity' (electricity_GJ_per_t), or "
                                 "source='recovered_process_heat' with field='recovered_heat_GJ_per_t'")
            supplied += duty
    q = (reaction or {}).get("heat_GJ_per_t", 0)
    if named_reactor and q > 0 and main not in units:
        raise ValueError(f"set physics.reactor.name to the process reactor in physics.units "
                         f"(reactor candidates: {ordered_reactors}); use that same name in "
                         "physics.thermal_service_owners[service_id].sink")
    if q > 0 and supplied < .9 * q:
        if not named_reactor:
            raise ValueError(f"{main or 'reactor'} needs {q:.5g} GJ/t net heat; only {supplied:.5g} is assigned by thermal service sink")
        raise ValueError(f"{main} needs {q:.5g} GJ/t net heat; only {supplied:.5g} is assigned by thermal service sink. "
                         f"Check physics.thermal_service_owners[service_id]: sink={main!r}, unit=heat source unit, "
                         "field=heat_duty_GJ_per_t or recovered_heat_GJ_per_t, and a matching energy source.")
    for name, u in units.items():
        if u.get("cooling_medium") != "refrigeration" or (name, "cooling_duty_GJ_per_t") in suppressed:
            continue
        duty = _number(u.get("cooling_duty_GJ_per_t", 0), 0)
        if duty <= 1e-6:
            continue
        evaporation = _number(u["T_process_out_K"], positive=True) - 5
        condensation = _number(u.get("T_ambient_K", 298.15), positive=True) + _number(u.get("approach_K", 10), 0)
        if not 0 < evaporation < condensation:
            raise ValueError(f"{name}: invalid refrigeration temperatures")
        reversible = duty * (condensation / evaporation - 1)
        work = _number(u.get("electricity_GJ_per_t", u.get("power_GJ_per_t", 0)), 0)
        if work + 1e-6 < (1 - FLOW_TOL) * reversible:
            raise ValueError(f"{name}: refrigeration electricity {work:.5g} GJ/t below reversible work {reversible:.5g}")
    return supplied


def apply(result, suppressed, physics, flowsheet, feeds, named_reactor=True, reactants=None):
    failures = result["failures"]
    for label, name, check in (
        ("fuel material routing", "fuel_sources_checked",
         lambda: fuel_source_balance(physics, flowsheet, result.get("fuel") or {"used_GJ_per_t": {}})),
        ("thermal routing", "reactor_supplied_GJ_per_t",
         lambda: heat_supply(physics, result.get("reaction"), suppressed, named_reactor)),
        ("feed pressure routing", "fresh_feed_routes", lambda: feed_routes(physics, flowsheet, feeds, reactants)),
    ):
        try:
            result[name] = check()
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            failures.append(f"{label}: {exc}")
    for species, row in result.get("fresh_feed_routes", {}).items():
        if not row["passed"]:
            got = row["reachable_P_bar"]
            failures.append(f"{species}: fresh feed at {row['feed_P_bar']:g} bar reaches "
                            f"{f'{got:g} bar' if got else 'no reactor inlet'} along its flowsheet route; "
                            f"reactor requires {row['reactor_P_bar']:g} bar")


def capital_scope(physics, items):
    """Expose separately sized hardware and gaps without inferring an external installation factor."""
    primary = {"compressor": "shaft", "pump": "shaft", "reactor": "reactor", "furnace": "heat",
               "separation": "vessel", "knockout": "vessel"}
    by_role = defaultdict(float)
    equipment_roles = defaultdict(set)
    for item in items:
        by_role[item["role"]] += item.get("installed_usd", 0)
        if item.get("installed_usd", 0) > 0:
            equipment_roles[item["unit"]].add(item["role"])
    gaps = []
    for u in physics["units"]:
        expected = primary.get(u["type"])
        if expected and expected not in equipment_roles[u["name"]]:
            gaps.append(dict(unit=u["name"], scope=expected, priced_roles=sorted(equipment_roles[u["name"]])))
    return dict(installed_usd_by_role=dict(by_role), units_without_separate_primary_equipment=gaps)


PROMPT = """
A26 physical routing: show P_in_bar, P_out_bar and shaft power for each pump or compressor on the actual
fresh-feed path to the reactor. For a nonseparator fuel splitter include material_inlets_kmol_per_t and
material_outlets_kmol_per_t for all named ports, tied to tagged upstream separator outlets or corresponding
upstream material_outlets. Thermal service owners need a source. To supply endothermic reaction heat, set
sink to the reactor unit name and source to fuel, electricity or recovered_process_heat (with recovered_heat_GJ_per_t).
A refrigerated duty needs final electricity above the reversible work evaluated at its temperatures.
Knockout units carry a separate vessel sized from vapor_kmol_per_t (or feed.kmol_per_t), T_K and P_bar.
"""
