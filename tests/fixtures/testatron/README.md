# Testatron inputs

The [scientific regression guide](../../../docs/1_Developers/testatron.md) describes the acceptance policy and known differences. `references.json` records the 137 paired cases in Community revision `13447ff9`. Input and truth digests use original bytes with CRLF normalized to LF. The numerical differences were measured with the Windows release binary identified in [the benchmark](../../../docs/benchmarks/testatron_windows.json). Keys point to the individual fields in `comparatron.fields`. The historical files stay authoritative for all other fields.

## Supplemental ephemeris

The [bounded native kernel](../ephemeris/README.md) already covers Earth, Mars, the Sun and the existing asteroid qualification. `ref.bsp.gz` adds the missing records for Testatron only. The original JPL planetary and satellite SPKs and saved small-body SPK are identified by size, load order and SHA256 in [recipe.json](recipe.json). See [NAIF data](https://naif.jpl.nasa.gov/naif/data.html) and [Horizons](https://ssd.jpl.nasa.gov/horizons/). A fresh Horizons query may produce different records. This is a limited test fixture, unsuitable for general trajectory work or inclusion in runtime packages.

The existing extraction utility uses CSPICE SPKSUB to copy records without refitting them. The fixture retains 19 segments, including center chains and spline initialization windows. The generated options restrict `physicsoptions_add3rdbody` to an upper MJD of 55350 and `park_to_SOI_FBLT` to 59480–59530 for lunar and outer planet coverage. No trajectory dates change. Testatron verifies both files before any run.

| File | Bytes | SHA256 |
| --- | ---: | --- |
| ref.bsp.gz | 12310828 | `7510e650347c5ebd7259743d39c70f9161465a8d7ba5bf92cfa7a8d053930809` |
| ref.bsp | 13650944 | `057f42123769b15d94ca8ebe3cbd8aee0d3112ed8b106846dc6fb6b40656b11e` |

To reproduce from the exact sources with SpiceyPy 8.0.2, CSPICE N0067 and CPython 3.10.11, run from the source root with a fresh output path.

```text
python scripts/build_test_ephemeris.py --sources SOURCE_DIRECTORY --recipe tests/fixtures/testatron/recipe.json --output _local/ref.bsp
```

Compress deterministically with Python's gzip writer. For a different zlib version compare the expanded checksum first.

```python
import gzip
from pathlib import Path

with Path("_local/ref.bsp.gz").open("xb") as stream:
    with gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0) as archive:
        archive.write(Path("_local/ref.bsp").read_bytes())
```
