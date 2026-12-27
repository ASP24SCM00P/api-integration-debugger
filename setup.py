# Fallback for old pip/setuptools (e.g. stock macOS Python 3.9)
# that cannot read the [project] table in pyproject.toml.
from setuptools import find_packages, setup

setup(
    name="contract-debugger",
    version="0.5.0",
    description="Catch API contract drift and diagnose "
                "integration failures",
    package_dir={"": "src"},
    packages=find_packages(where="src"),
    python_requires=">=3.9",
    extras_require={"yaml": ["PyYAML>=6"]},
    entry_points={
        "console_scripts": [
            "contract-debugger=contract_debugger.cli:main",
            "contract-debugger-mcp="
            "contract_debugger.mcp_server:main",
        ]
    },
)
