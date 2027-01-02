"""Compatibility adapter for legacy PEATSA propagation rows."""
from pathlib import Path

if __package__ and __package__.startswith("PyEMTG."):
    from ..Propulator import Arc, Propulator
else:
    from Propulator import Arc, Propulator


def propagate(driver, options, states, *, timeout=300):
    """Return JD, position, velocity and mass in the original row order."""
    engine = Propulator(options, driver=driver, timeout=timeout)
    results = engine.batch(Arc.from_row(row) for row in states)
    return [(result.state.jd, *result.state.vector) for result in results]


def propagate_legacy(order, suffix):
    """Preserve the input/output filenames consumed by the original PEATSA waiter."""
    root = Path(order.cases_directory)
    source = root / f"PropulationIn{suffix}.csv"
    target = root / f"PropulationOut{suffix}.csv"
    states = [line.split(",") for line in source.read_text().splitlines()
              if line.strip() and not line.startswith("#")]
    installation = Path(order.emtg_root_directory)
    driver = next((folder / name for folder in (installation, installation / "bin")
                   for name in ("PropulatorDriver.exe", "PropulatorDriver") if (folder / name).is_file()), None)
    output = propagate(driver, Path(order.reference_files_location) / order.reference_options_file_name, states)
    with target.open("w", encoding="ascii") as stream:
        stream.write("JD,x,y,z,vx,vy,vz,mass\n")
        for row in output:
            stream.write(",".join(map(str, row)) + "\n")
