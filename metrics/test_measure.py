from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
import csv
import subprocess
import sys
import xml.etree.ElementTree as ET

from measure import measure


class MetricTests(TestCase):
    def test_static_graph_and_csv(self):
        with TemporaryDirectory() as work:
            folder = Path(work) / "helpdesk"
            (folder / "adapters").mkdir(parents=True)
            sources = {
                "__init__.py": "from . import ports",
                "main.py": "from helpdesk import ports\nfrom helpdesk.adapters import gateway\n"
                           "from .adapters.gateway import Client\nimport json, helpdesk.adaptors\n",
                "ports.py": "from typing import Protocol as Contract, TypeVar\n"
                            "from abc import ABC\nT = TypeVar('T')\n"
                            "class Gateway(Contract[T]): pass\n"
                            "class Another(ABC): pass\n"
                            "class Concrete: pass\n",
                "adapters/__init__.py": "",
                "adapters/gateway.py": "import typing as t\nfrom ..ports import Gateway\n"
                                       "from . import gateway\nclass Client(t.Protocol): pass\n",
                "unrelated.py": "import a_foreign_package.ports\n",
            }
            for name, src in sources.items():
                (folder / name).write_text(src, encoding="utf-8")
            rows = {m.component: m for m in measure(folder)}
            self.assertEqual(list(rows), ["adapters.gateway", "main", "ports", "unrelated"])
            self.assertEqual((rows["ports"].ca, rows["ports"].ce, rows["ports"].a), (2, 0, 2/3))
            self.assertEqual((rows["adapters.gateway"].ca, rows["adapters.gateway"].ce), (1, 1))
            self.assertEqual((rows["main"].ca, rows["main"].ce), (0, 2))
            self.assertEqual((rows["unrelated"].i, rows["unrelated"].a, rows["unrelated"].d), (0, 0, 1))
            output = Path(work) / "results"
            argv = [sys.executable, str(Path(__file__).with_name("measure.py")),
                    str(folder), "v1-coupled", "--output-dir", str(output)]
            subprocess.run(argv, check=True)
            with (output / "v1-coupled.csv").open() as stream:
                reader = csv.DictReader(stream)
                self.assertEqual(reader.fieldnames, ["component", "ca", "ce", "i", "a", "d"])
                values = {row["component"]: row for row in reader}
                self.assertEqual(values["ports"]["a"], "0.67")
                self.assertEqual(values["ports"]["d"], "0.33")
            root = ET.parse(output / "v1-coupled.svg").getroot()
            self.assertTrue(any("stroke-dasharray" in element.attrib for element in root))


if __name__ == "__main__":
    main()

