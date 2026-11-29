"""python3 -m perfrepair.data_handler.inbound — a device's manifest → rows, measurements, run log beside it."""
from __future__ import annotations

import argparse
import sys

from ...config.args import add_config_arg, load_settings
from ...config.device_results import add_device_results_arg, fill_device_results
from ...device.inbound import write_inbound
from ...failure import reported
from ...log import attach
from cryptobench.shared.log.flags import LogParser
from cryptobench.shared.log.tty import answer


def main(argv: list[str] | None = None) -> int:
    attach()
    ap = LogParser(prog="perfrepair.data_handler.inbound", description=__doc__)
    add_device_results_arg(ap)
    add_config_arg(ap)
    a = ap.parse_args(argv)
    return reported(lambda: _inbound(ap, a))


def _inbound(ap: argparse.ArgumentParser, a: argparse.Namespace) -> None:
    # loaded even with --device-results: stops.no_required_metric is read when the code fires
    fill_device_results(ap, a, load_settings(ap, a))
    attach(a.device_results)
    for line in write_inbound(a.device_results):
        answer(line)


if __name__ == "__main__":
    sys.exit(main())
