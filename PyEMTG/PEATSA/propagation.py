"""Optional adapter for the native PropulatorDriver CSV interface."""
import math
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


def propagate(driver, options, states, *, timeout=300):
    """Propagate 12-column coast or 15-column controlled rows in their original order."""
    rows = [tuple(map(float, state)) for state in states]
    if not rows:
        return []
    for row in rows:
        if (len(row) not in (12, 15) or not all(map(math.isfinite, row))
                or row[1] < 0 or not row[1].is_integer() or not 0 <= row[2] <= 1
                or row[3] <= 0 or row[10] <= 0):
            raise ValueError("Invalid Propulator state, journey, duty cycle, step or mass")
    with TemporaryDirectory(prefix="peatsa-propagation-") as tmp:
        source = Path(tmp) / "input.csv"
        target = Path(tmp) / "output.csv"
        source.write_text("".join(",".join(map(str, row)) + "\n" for row in rows), encoding="ascii")
        result = subprocess.run([str(driver), str(options), str(source), str(target)],
                                capture_output=True, timeout=timeout, check=True)
        # The historical driver catches native exceptions and returns success.
        if b"Propulator failed" in result.stdout or not target.is_file():
            raise RuntimeError("Propulator failed to produce states")
        lines = target.read_text(encoding="ascii").splitlines()
        header = next((i for i, line in enumerate(lines) if line.startswith("JD,")), None)
        if header is None:
            raise ValueError("Missing Propulator output header")
        output = [tuple(map(float, line.split(","))) for line in lines[header+1:] if line.strip()]
        if len(output) != len(rows):
            raise ValueError("Propulator returned a different number of states")
        for original, state in zip(rows, output):
            if (len(state) != 8 or not all(map(math.isfinite, state)) or state[-1] <= 0
                    or abs(state[0] - (original[0] + original[-1] / 86400)) > 1e-6):
                raise ValueError("Invalid propagated state or epoch")
        return output


def propagate_legacy(order, suffix):
    """Preserve the input/output filenames consumed by the original PEATSA waiter."""
    root = Path(order.cases_directory)
    source = root / f"PropulationIn{suffix}.csv"
    target = root / f"PropulationOut{suffix}.csv"
    states = [line.split(",") for line in source.read_text().splitlines()
              if line.strip() and not line.startswith("#")]
    driver = Path(order.emtg_root_directory) / "PropulatorDriver"
    if driver.with_suffix(".exe").is_file():
        driver = driver.with_suffix(".exe")
    output = propagate(driver, Path(order.reference_files_location) / order.reference_options_file_name, states)
    with target.open("w", encoding="ascii") as stream:
        stream.write("JD,x,y,z,vx,vy,vz,mass\n")
        for row in output:
            stream.write(",".join(map(str, row)) + "\n")
